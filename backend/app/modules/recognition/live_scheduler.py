"""Phase 11.8: durable per-batch, one-step scheduler.

External POSTs remain non-idempotent: unknown results are NEVER replayed.
A bad batch is isolated while other batches continue to poll, export and import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import socket
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.engine import Engine

from app.core.settings import get_platform_config
from app.core.logging_config import emit_event, bind_task, reset_task
from app.core.time_guard import assert_customer_access_allowed, CutoffReached
from app.models.phase11_schedule import LiveTaskSchedule
from app.models.worker_job import OperationLog, utcnow
from app.models.phase2 import RecognitionItem
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.case_polling import CasePollState, recover_interrupted_poll
from app.modules.recognition.export_state import ExportTask, ExportState
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_window import active_count, effective_limit, MAX_ACTIVE_BATCHES, CapacityUnavailable
from app.modules.recognition.upload_orchestrator import UploadBatchItem, plan_upload_batches
from app.modules.recognition.export_orchestrator import prepare_export_slots, partial_cases, TYPES
from hashlib import sha256
from app.modules.recognition.task_diagnostics import inspect_verified_zip
from app.modules.recognition.live_execution import (
    live_preflight, live_upload_one, live_poll_one, live_export_one, live_import_one,
)


class ScheduleConflict(ValueError):
    pass


def _enabled() -> None:
    if get_platform_config().get("security", {}).get("idp_api_enabled") is not True:
        raise ScheduleConflict("Real IDP execution remains disabled")


def _log(db: Session, task_id: str, action: str, result: str) -> None:
    db.add(OperationLog(entity_type="phase11_schedule", entity_id=task_id,
                        action=action, result=result))


def _problem_ids(db: Session, batch_ids: list[str]) -> set[str]:
    if not batch_ids:
        return set()
    return set(db.scalars(select(OperationLog.entity_id).where(
        OperationLog.entity_type == "phase118_batch",
        OperationLog.entity_id.in_(batch_ids),
        OperationLog.action == "step_failed",
    )))


def _batches(db: Session, task_id: str) -> list[UploadBatch]:
    return list(db.scalars(select(UploadBatch).where(
        UploadBatch.task_id == task_id).order_by(UploadBatch.created_at, UploadBatch.id)))


def schedule_status(db: Session, task_id: str) -> dict:
    row = db.scalar(select(LiveTaskSchedule).where(LiveTaskSchedule.task_id == task_id))
    batches = _batches(db, task_id)
    exports = list(db.scalars(select(ExportTask).where(
        ExportTask.batch_id.in_([b.id for b in batches])))) if batches else []
    states = {s.batch_id: s.status for s in db.scalars(select(CasePollState).where(
        CasePollState.batch_id.in_([b.id for b in batches]))) } if batches else {}
    issues = _problem_ids(db, [b.id for b in batches])
    # Historic WAITING rows can already contain EXCEPTION cases. Calculate
    # effective status from the latest durable case snapshot, without a GET.
    from app.modules.recognition.case_polling import CaseRecord, _derive_status, waiting_skips
    case_rows = list(db.scalars(select(CaseRecord).where(
        CaseRecord.batch_id.in_([b.id for b in batches])
    ))) if batches else []
    by_batch: dict[str, list[tuple[str, str]]] = {}
    for case in case_rows:
        by_batch.setdefault(case.batch_id, []).append((case.case_no, case.case_status))
    aggregation = {s.batch_id: s.aggregation_status for s in db.scalars(select(CasePollState).where(
        CasePollState.batch_id.in_([b.id for b in batches])
    ))} if batches else {}
    blocked = {
        b.id for b in batches if b.id in issues or
        b.status in {UploadState.UPLOAD_UNKNOWN, UploadState.SENDING, UploadState.FAILED_PRE_SEND}
        or states.get(b.id) in {"NEEDS_REVIEW", "TIMED_OUT", "POLLING"}
        or _derive_status(by_batch.get(b.id, []), aggregation.get(b.id)) == "NEEDS_REVIEW"
    }
    # A schedule containing unknown uploads cannot make progress merely
    # because other INTENT batches are still queued. Surface BLOCKED instead
    # of reporting RUNNING indefinitely while capacity is exhausted.
    blocked.update(s.batch_id for s in exports if s.status in {
        ExportState.REQUESTING, ExportState.REQUEST_UNKNOWN,
        ExportState.ACKNOWLEDGED, ExportState.DOWNLOADED, ExportState.FAILED,
    } or (s.status == ExportState.VERIFIED and inspect_verified_zip(s) != "NONEMPTY"))
    capacity = active_count(db, task_id) if batches else 0
    limit = effective_limit(db, task_id) if batches else MAX_ACTIVE_BATCHES
    queued = sum(b.status == UploadState.INTENT for b in batches)
    exhausted_by_unknown = (
        bool(row and row.status == "RUNNING") and not row.lease_owner
        and queued > 0 and capacity >= limit
        and any(b.status in {UploadState.SENDING, UploadState.UPLOAD_UNKNOWN} for b in batches)
    )
    display_status = "BLOCKED" if exhausted_by_unknown else (row.status if row else "NOT_STARTED")
    # Read-only projection. A blocked batch never causes an implicit retry.
    next_action, _ = _next_action(db, task_id) if row else ("not_started", None)
    return {
        "task_id": task_id,
        "status": display_status,
        "stored_status": row.status if row else "NOT_STARTED",
        "last_action": row.last_action if row else None,
        "last_result": row.last_result if row else None,
        "in_flight": bool(row and row.lease_owner),
        "manual_reconciliation": bool(blocked),
        "blocked_batches": len(blocked),
        "batches": len(batches),
        "environment_active_batches": active_count(db, task_id) if batches else 0,
        "max_active_batches": effective_limit(db, task_id) if batches else MAX_ACTIVE_BATCHES,
        "queued_batches": sum(b.status == UploadState.INTENT for b in batches),
        "next_safe_action": next_action,
        "waiting_for_capacity": bool(queued and capacity >= limit),
        "waiting_timeout_cases": len(waiting_skips(db, case_rows)),
        "uploaded": sum(b.status == UploadState.UPLOADED for b in batches),
        "exports": len(exports),
        # Count only archives containing files. Legacy empty ZIPs were
        # previously labelled VERIFIED and must not inflate progress.
        "verified": sum(
            e.status == ExportState.VERIFIED and inspect_verified_zip(e) == "NONEMPTY"
            for e in exports
        ),
    }


def change_schedule(db: Session, task_id: str, *, run: bool) -> dict:
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    if plan is None:
        raise ScheduleConflict("Prepared API task not found")
    row = db.scalar(select(LiveTaskSchedule).where(LiveTaskSchedule.task_id == task_id))
    if run:
        _enabled()
        live_preflight(db, task_id)
        if row and row.status == "COMPLETED":
            raise ScheduleConflict("Completed schedule cannot restart")
        if row and row.lease_owner:
            raise ScheduleConflict("Step in progress; scheduling cannot be changed")
        if row and row.status == "BLOCKED":
            raise ScheduleConflict("Blocked schedule requires controlled reconciliation")
        if row is None:
            row = LiveTaskSchedule(task_id=task_id, status="RUNNING")
            db.add(row)
        else:
            row.status = "RUNNING"
    else:
        if row is None:
            raise ScheduleConflict("No scheduled task exists")
        row.status = "PAUSED"
    row.updated_at = utcnow()
    _log(db, task_id, "schedule_resume" if run else "schedule_pause", row.status)
    db.commit()
    emit_event("task", "schedule_resumed" if run else "schedule_paused",
               task_id=task_id, stage="schedule",
               status="RESUMED" if run else "PAUSED")
    return schedule_status(db, task_id)


def _upload_allowed() -> bool:
    security = get_platform_config()["security"]
    try:
        assert_customer_access_allowed(
            timezone=security["customer_timezone"], cutoff=security["access_cutoff"])
    except (CutoffReached, KeyError, ValueError, TypeError):
        return False
    return True


def _partial_import_key(slots):
    return sha256("|".join(sorted(s.id for s in slots)).encode()).hexdigest()[:32]


def _partial_imported(db, batch_id, slots):
    return db.scalar(select(OperationLog.id).where(
        OperationLog.entity_type == "phase1118_batch", OperationLog.entity_id == batch_id,
        OperationLog.action == "imported_slots", OperationLog.result == _partial_import_key(slots)
    ).limit(1)) is not None


def _next_action(db: Session, task_id: str):
    batches = _batches(db, task_id)
    if not batches:
        return ("plan", None)
    issues = _problem_ids(db, [b.id for b in batches])
    capacity = active_count(db, task_id) < effective_limit(db, task_id)
    candidates: list[tuple[int, str, str]] = []
    blocked = waiting = False
    for batch in batches:
        if batch.id in issues or batch.status in {
            UploadState.SENDING, UploadState.UPLOAD_UNKNOWN, UploadState.FAILED_PRE_SEND,
        }:
            blocked = True
            continue
        if batch.status == UploadState.INTENT:
            if capacity and _upload_allowed():
                candidates.append((4, "upload", batch.id))
            else:
                waiting = True
            continue
        if batch.status != UploadState.UPLOADED:
            blocked = True
            continue
        state = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch.id))
        partial = partial_cases(db, batch.id)
        if partial:
            slots = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch.id)))
            expected = {(c.case_no, k.value) for c in partial for k in TYPES}
            existing = {(s.case_no, s.content_type) for s in slots}
            if existing < expected:
                candidates.append((2, "plan_exports", batch.id))
                continue
            if existing == expected:
                planned = next((s for s in slots if s.status == ExportState.PLANNED
                                and s.content_type == "VERIFICATION_RESULTS"), None)
                planned = planned or next((s for s in slots if s.status == ExportState.PLANNED), None)
                if planned:
                    candidates.append((1, "export", planned.id))
                    continue
                if all(s.status == ExportState.VERIFIED and inspect_verified_zip(s) == "NONEMPTY"
                       or (s.content_type == "PREPROCESSED" and s.status == ExportState.FAILED)
                       for s in slots) and not _partial_imported(db, batch.id, slots):
                    candidates.append((0, "import_partial", batch.id))
                    continue
            # Continue observing remote WAITING cases; don't free capacity on a local skip.
        if state is not None and state.status in {"WAITING", "PENDING", "QUERY_ERROR"}:
            from app.modules.recognition.case_polling import CaseRecord, _derive_status
            cases = list(db.scalars(select(CaseRecord).where(
                CaseRecord.batch_id == batch.id
            )))
            if cases and _derive_status(
                [(c.case_no, c.case_status) for c in cases], state.aggregation_status
            ) == "NEEDS_REVIEW":
                # Skip GET and apply a safe local state reconciliation.
                candidates.append((3, "reconcile_case", batch.id))
                continue
        if state is None or state.status in {"PENDING", "QUERY_ERROR"}:
            if state and state.next_poll_at and datetime.now(timezone.utc) < datetime.fromisoformat(state.next_poll_at):
                waiting = True
            else:
                candidates.append((5, "poll", batch.id))
            continue
        if state.status == "WAITING":
            if state.next_poll_at and datetime.now(timezone.utc) < datetime.fromisoformat(state.next_poll_at):
                waiting = True
            else:
                candidates.append((5, "poll", batch.id))
            continue
        if state.status != "READY_FOR_EXPORT":
            blocked = True
            continue
        slots = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch.id)
                                .order_by(ExportTask.case_no, ExportTask.content_type)))
        from app.modules.recognition.case_polling import CaseRecord
        case_numbers = set(db.scalars(select(CaseRecord.case_no).where(
            CaseRecord.batch_id == batch.id, CaseRecord.case_status == "COMPLETED")))
        if not slots or {(s.case_no, s.content_type) for s in slots} < {
            (case, kind.value) for case in case_numbers for kind in TYPES
        }:
            candidates.append((2, "plan_exports", batch.id))
            continue
        if any(s.status in {
            ExportState.REQUESTING, ExportState.REQUEST_UNKNOWN, ExportState.ACKNOWLEDGED,
            ExportState.DOWNLOADED,
        } or (s.content_type == "VERIFICATION_RESULTS" and s.status == ExportState.FAILED)
            for s in slots):
            blocked = True
            continue
        planned = next((s for s in slots
                        if s.content_type == "VERIFICATION_RESULTS" and s.status == ExportState.PLANNED), None)
        if planned is None:
            planned = next((s for s in slots if s.status == ExportState.PLANNED), None)
        if planned:
            candidates.append((1, "export", planned.id))
            continue
        if not all(s.status == ExportState.VERIFIED or (
                s.content_type == "PREPROCESSED" and s.status == ExportState.FAILED
            ) for s in slots):
            blocked = True
            continue
        # A legacy 22-byte empty ZIP may have been marked VERIFIED before
        # business-artifact validation existed. Never import that batch.
        if any(s.status == ExportState.VERIFIED and inspect_verified_zip(s) != "NONEMPTY"
               for s in slots):
            blocked = True
            continue
        item_ids = list(db.scalars(select(UploadBatchItem.item_id).where(
            UploadBatchItem.batch_id == batch.id)))
        statuses = [db.get(RecognitionItem, item_id).status for item_id in item_ids]
        # A late completion can add new verified slots after a partial import.
        prior_partial = db.scalar(select(OperationLog.id).where(
            OperationLog.entity_type == "phase1118_batch", OperationLog.entity_id == batch.id,
            OperationLog.action == "imported_slots").limit(1))
        if prior_partial and not _partial_imported(db, batch.id, slots):
            candidates.append((0, "import_partial", batch.id))
        elif not statuses or any(s == "NEEDS_REVIEW" for s in statuses):
            blocked = True
        elif any(s != "EXPORTS_IMPORTED" for s in statuses):
            candidates.append((0, "import", batch.id))
    if candidates:
        _, action, target = min(candidates, key=lambda item: item[0])
        return (action, target)
    if waiting:
        return ("wait", None)
    return ("block", None) if blocked else ("done", None)


def _batch_for_action(db: Session, action: str, target: str | None) -> str | None:
    if target is None:
        return None
    if action == "export":
        slot = db.get(ExportTask, target)
        return slot.batch_id if slot else None
    if action in {"upload", "poll", "reconcile_case", "plan_exports", "import", "import_partial"}:
        return target
    return None


def run_schedule_once(engine: Engine) -> bool:
    """At most one lease-guarded step; only explicit schedules are eligible."""
    _enabled()
    owner = socket.gethostname()[:36] + "-" + uuid4().hex[:16]
    with Session(engine) as db:
        row_id = db.scalar(select(LiveTaskSchedule.id).where(
            LiveTaskSchedule.status == "RUNNING",
            LiveTaskSchedule.lease_owner.is_(None),
        ).order_by(LiveTaskSchedule.updated_at, LiveTaskSchedule.created_at).limit(1))
        if row_id is None:
            return False
        claimed = db.execute(update(LiveTaskSchedule).where(
            LiveTaskSchedule.id == row_id, LiveTaskSchedule.status == "RUNNING",
            LiveTaskSchedule.lease_owner.is_(None),
        ).values(lease_owner=owner,
                 lease_until=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
                 updated_at=utcnow())).rowcount
        db.commit()
        if claimed != 1:
            return False
        row = db.get(LiveTaskSchedule, row_id)
        task_id = row.task_id
        action = "preflight"
        target = None
        audit_tokens = bind_task(task_id)
        try:
            live_preflight(db, task_id)
            action, target = _next_action(db, task_id)
            # Commit the selected action before any possible external request.
            # Recovery must not rely on an uncommitted in-memory action label.
            row.last_action = action
            row.updated_at = utcnow()
            db.commit()
            reset_task(audit_tokens)
            audit_tokens = bind_task(task_id, _batch_for_action(db, action, target) or "")
            if action not in {"wait", "done"}:
                emit_event("task", "schedule_step_started", stage=action, status="STARTED")
            if action == "plan":
                plan_upload_batches(db, task_id)
            elif action == "upload":
                live_upload_one(db, task_id, target)
            elif action == "poll":
                live_poll_one(db, task_id, target)
            elif action == "reconcile_case":
                from app.modules.recognition.case_polling import reconcile_terminal_case_state
                reconcile_terminal_case_state(db, target)
            elif action == "plan_exports":
                prepare_export_slots(db, target)
            elif action == "export":
                live_export_one(db, task_id, target)
            elif action in {"import", "import_partial"}:
                live_import_one(db, task_id, target)
                if action == "import_partial":
                    slots = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == target)))
                    db.add(OperationLog(entity_type="phase1118_batch", entity_id=target,
                                        action="imported_slots", result=_partial_import_key(slots)))
                    db.commit()
            elif action == "block":
                row.status = "BLOCKED"
            elif action == "done":
                row.status = "COMPLETED"
            row.last_result = ("MANUAL_RECONCILIATION" if action == "block" else
                               "CAPACITY_WAIT" if action == "wait" and
                               active_count(db, task_id) >= effective_limit(db, task_id) and
                               any(b.status == UploadState.INTENT for b in _batches(db, task_id))
                               else "OK")
            if action not in {"wait", "done", "block"}:
                next_action, _ = _next_action(db, task_id)
                if next_action == "block":
                    row.status = "BLOCKED"
                    row.last_result = "MANUAL_RECONCILIATION"
                elif next_action == "done":
                    row.status = "COMPLETED"
        except CapacityUnavailable:
            # Another task/manual upload reserved the last slot. No POST happened.
            action = "wait"
            row.last_result = "CAPACITY_WAIT"
        except Exception as exc:
            from app.modules.recognition.failure_diagnostics import safe_exception_code
            emit_event("error", "schedule_step_failed", level="ERROR",
                       stage=action, status="FAILED", error_code=safe_exception_code(exc),
                       exception=exc)
            batch_id = _batch_for_action(db, action, target)
            if batch_id:
                db.add(OperationLog(entity_type="phase118_batch", entity_id=batch_id,
                                    action="step_failed", result="STEP_ERROR"))
            else:
                row.status = "BLOCKED"
            row.last_result = "STEP_ERROR"
        finally:
            try:
                row.lease_owner = None
                row.lease_until = None
                row.updated_at = utcnow()
                if action != "wait":
                    _log(db, task_id, "schedule_step", row.last_result or "UNKNOWN")
                db.commit()
                if action not in {"wait", "done"}:
                    emit_event("task", "schedule_step_finished", stage=action,
                               status="FAILED" if row.last_result == "STEP_ERROR" else
                                      "BLOCKED" if row.status == "BLOCKED" else "SUCCEEDED")
            finally:
                reset_task(audit_tokens)
    return action != "wait"


def reconcile_interrupted_safe_poll(db: Session, task_id: str) -> dict:
    """Explicit local-only recovery of an interrupted idempotent GET.

    This never contacts IDP, retries a POST, or resumes scheduling itself.
    The caller may separately choose to resume after inspecting the result.
    """
    row = db.scalar(select(LiveTaskSchedule).where(LiveTaskSchedule.task_id == task_id))
    if not row or row.status != "BLOCKED" or row.lease_owner is not None:
        raise ScheduleConflict("Schedule is not a stopped interrupted step")
    if row.last_result != "INTERRUPTED_STEP_RECONCILE" or row.last_action != "poll":
        raise ScheduleConflict("Only a durably checkpointed interrupted GET may be reconciled")
    batches = _batches(db, task_id)
    if not batches or any(b.status in {
        UploadState.SENDING, UploadState.UPLOAD_UNKNOWN
    } for b in batches):
        raise ScheduleConflict("Uncertain upload requires manual remote reconciliation")
    batch_ids = [b.id for b in batches]
    if db.scalar(select(ExportTask.id).where(
        ExportTask.batch_id.in_(batch_ids),
        ExportTask.status.in_((
            ExportState.REQUESTING, ExportState.REQUEST_UNKNOWN,
            ExportState.ACKNOWLEDGED, ExportState.DOWNLOADED,
        )),
    ).limit(1)) is not None:
        raise ScheduleConflict("Uncertain export requires manual remote reconciliation")
    states = list(db.scalars(select(CasePollState).where(
        CasePollState.batch_id.in_(batch_ids), CasePollState.status == "POLLING"
    )))
    if len(states) != 1:
        raise ScheduleConflict("Exactly one interrupted GET checkpoint is required")
    from app.modules.recognition.case_polling import recover_interrupted_poll
    recover_interrupted_poll(db, states[0].batch_id)
    row.status = "PAUSED"
    row.last_result = "SAFE_POLL_RECONCILED"
    row.updated_at = utcnow()
    _log(db, task_id, "schedule_recover_poll", "PAUSED")
    db.commit()
    return schedule_status(db, task_id)


def recover_expired_schedules(db: Session, *, now: datetime | None = None) -> int:
    """Uncertain in-flight POSTs require manual reconciliation before resuming."""
    current = (now or datetime.now(timezone.utc)).isoformat()
    rows = list(db.scalars(select(LiveTaskSchedule).where(
        LiveTaskSchedule.lease_owner.is_not(None),
        LiveTaskSchedule.lease_until.is_not(None),
        LiveTaskSchedule.lease_until <= current,
    )))
    for row in rows:
        row.status = "BLOCKED"
        row.last_result = "INTERRUPTED_STEP_RECONCILE"
        row.lease_owner = None
        row.lease_until = None
        row.updated_at = utcnow()
        _log(db, row.task_id, "schedule_recovery", "BLOCKED")
    db.commit()
    return len(rows)
