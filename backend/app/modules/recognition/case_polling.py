"""Phase 10.7: restart-safe case polling with injected IDP adapter.

No public endpoint calls IDP; callers must inject an adapter explicitly.
Polls already-uploaded batch numbers only; never re-uploads or reads X.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any
from sqlalchemy import (
    CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.models.base import Base
from app.models.phase2 import RecognitionTask, new_id
from app.models.worker_job import OperationLog, utcnow
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.integrations.idp.contracts import CaseSnapshot
from app.core.settings import get_platform_config


class CasePollState(Base):
    __tablename__ = "phase10_case_poll_states"
    __table_args__ = (
        UniqueConstraint("batch_id", name="uq_phase10_case_poll_batch"),
        CheckConstraint(
            "status IN ('PENDING','POLLING','WAITING','READY_FOR_EXPORT','NEEDS_REVIEW','TIMED_OUT','QUERY_ERROR')",
            name="ck_phase10_case_poll_status"),
        CheckConstraint("attempts >= 0 AND max_attempts >= 1 AND interval_seconds >= 1",
                        name="ck_phase10_case_poll_attempts"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("upload_batches.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PENDING")
    aggregation_status: Mapped[str | None] = mapped_column(String(48))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    last_error_code: Mapped[str | None] = mapped_column(String(48))
    last_checked_at: Mapped[str | None] = mapped_column(String(40))
    next_poll_at: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class CaseRecord(Base):
    __tablename__ = "phase10_case_records"
    __table_args__ = (
        UniqueConstraint("batch_id", "case_no", name="uq_phase10_case_number_per_batch"),
        Index("ix_phase10_case_records_batch", "batch_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("upload_batches.id"), nullable=False)
    case_no: Mapped[str] = mapped_column(String(120), nullable=False)
    case_status: Mapped[str] = mapped_column(String(48), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class CasePollEvent(Base):
    __tablename__ = "phase10_case_poll_events"
    __table_args__ = (
        UniqueConstraint("batch_id", "attempt", name="uq_phase10_case_poll_attempt"),
        Index("ix_phase10_case_poll_events_batch", "batch_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("upload_batches.id"), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    aggregation_status: Mapped[str | None] = mapped_column(String(48))
    case_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class CasePollConflict(ValueError):
    pass


TERMINAL_STATUSES = frozenset({"READY_FOR_EXPORT", "NEEDS_REVIEW", "TIMED_OUT"})
MAX_CASES_PER_BATCH = 10000


def _get_uploaded_batch(db: Session, batch_id: str) -> UploadBatch:
    batch = db.get(UploadBatch, batch_id)
    if not batch or batch.status != UploadState.UPLOADED or not batch.batch_no:
        raise CasePollConflict("Only confirmed UPLOADED batches with batchNo may be polled")
    return batch


def _get_state(db: Session, batch_id: str) -> CasePollState:
    state = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    if state is None:
        raise CasePollConflict("Case polling is not initialized")
    return state


def initialize_case_polling(
    db: Session, batch_id: str, *, interval_seconds: int = 10, max_attempts: int = 30,
) -> CasePollState:
    _get_uploaded_batch(db, batch_id)
    existing = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    if existing is not None:
        return existing
    if (type(interval_seconds) is not int or not 1 <= interval_seconds <= 3600
            or type(max_attempts) is not int or not 1 <= max_attempts <= 10000):
        raise CasePollConflict("Invalid polling interval or max attempts")
    state = CasePollState(batch_id=batch_id, interval_seconds=interval_seconds,
                          max_attempts=max_attempts, status="PENDING")
    db.add(state)
    db.commit()
    return state


def _validate_snapshot(snapshot: CaseSnapshot, batch_no: str) -> tuple[list[tuple[str, str]], str | None]:
    if not isinstance(snapshot, CaseSnapshot) or snapshot.batch_no != batch_no:
        raise CasePollConflict("IDP case response batch number mismatch")
    if len(snapshot.cases) > MAX_CASES_PER_BATCH:
        raise CasePollConflict("IDP returned too many cases")
    aggregation = snapshot.status
    if aggregation is not None and (
        not isinstance(aggregation, str) or len(aggregation) > 48
    ):
        raise CasePollConflict("Invalid aggregation status")
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for case in snapshot.cases:
        no, status = case.get("caseNo"), case.get("caseStatus")
        if (not isinstance(no, str) or not 1 <= len(no.strip()) <= 120
                or not isinstance(status, str) or not 1 <= len(status.strip()) <= 48):
            raise CasePollConflict("Invalid IDP caseNo/caseStatus")
        if no in seen:
            raise CasePollConflict("Duplicate caseNo in one IDP response")
        seen.add(no)
        rows.append((no, status))
    return rows, aggregation


def _derive_status(rows: list[tuple[str, str]], aggregation: str | None) -> str:
    # Completion must use both indicators: a batch may finish aggregation
    # while individual cases have not reached COMPLETED.
    if rows and all(status == "COMPLETED" for _, status in rows) and aggregation == "COMPLETED":
        return "READY_FOR_EXPORT"
    if any(status in {"EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED"} for _, status in rows) or aggregation in {
        "EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED"
    }:
        return "NEEDS_REVIEW"
    return "WAITING"


WAIT_TIMEOUT_SECONDS = 30
WAIT_ENTITY = "phase1118_case_wait"


def waiting_skips(db: Session, cases: list[CaseRecord]) -> set[str]:
    ids = [case.id for case in cases]
    if not ids:
        return set()
    records = list(db.scalars(select(OperationLog).where(
        OperationLog.entity_type == WAIT_ENTITY, OperationLog.entity_id.in_(ids),
        OperationLog.action.in_(["waiting_timeout", "wait_started", "wait_reset"])
    ).order_by(OperationLog.created_at, OperationLog.id)))
    latest = {event.entity_id: event.action for event in records}
    return {ident for ident, action in latest.items() if action == "waiting_timeout"}


def _track_wait(db: Session, record: CaseRecord, status: str, clock: datetime, reset: bool = False, timeout_seconds: int = WAIT_TIMEOUT_SECONDS):
    # Log state transitions, not every poll. Start from first successful WAITING observation.
    events = list(db.scalars(select(OperationLog).where(
        OperationLog.entity_type == WAIT_ENTITY, OperationLog.entity_id == record.id
    ).order_by(OperationLog.created_at, OperationLog.id)))
    # Use event order by semantic clock in result; fixture clocks can differ from wall clock.
    last = next((event for event in reversed(events) if event.action in {"wait_started", "wait_reset"}), None)
    historical_timeout = any(event.action == "waiting_timeout" for event in events)
    timed = bool(last and any(event.action == "waiting_timeout" and event.created_at >= last.created_at
                             for event in events))
    late = any(event.action == "late_completed" for event in events)
    def log(action):
        db.add(OperationLog(entity_type=WAIT_ENTITY, entity_id=record.id, action=action,
                            result=clock.isoformat(), created_at=clock.isoformat()))
    if reset or status != "WAITING":
        if last and last.action == "wait_started":
            log("wait_reset")
        if not reset and status == "COMPLETED" and historical_timeout and not late:
            log("late_completed")
        return
    if last is None or last.action != "wait_started":
        log("wait_started")
    elif not timed and (clock - datetime.fromisoformat(last.result)).total_seconds() > timeout_seconds:
        log("waiting_timeout")


def _sync_task_status(db: Session, task_id: str) -> None:
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    task = db.get(RecognitionTask, task_id)
    if plan is None or task is None:
        return
    batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task_id)))
    if not batches:
        return
    states = {s.batch_id: s.status for s in db.scalars(
        select(CasePollState).where(CasePollState.batch_id.in_([b.id for b in batches]))
    )}
    if any(b.status == UploadState.UPLOAD_UNKNOWN for b in batches):
        return  # never conceal upload uncertainty
    if any(states.get(b.id) in {"NEEDS_REVIEW", "TIMED_OUT"} for b in batches):
        next_status = "BLOCKED"
    elif all(b.status == UploadState.UPLOADED and states.get(b.id) == "READY_FOR_EXPORT" for b in batches):
        next_status = "READY_FOR_EXPORT"
    elif any(states.get(b.id) in {"WAITING", "POLLING", "PENDING", "QUERY_ERROR"} for b in batches):
        next_status = "POLLING"
    else:
        return
    plan.status = task.status = next_status
    plan.updated_at = task.updated_at = utcnow()


def case_poll_progress(db: Session, batch_id: str) -> dict[str, Any]:
    batch = db.get(UploadBatch, batch_id)
    if batch is None:
        raise CasePollConflict("Upload batch not found")
    state = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch_id)
                            .order_by(CaseRecord.case_no)))
    return {
        "batch_id": batch.id, "batch_no": batch.batch_no, "upload_status": batch.status,
        "status": state.status if state else "NOT_STARTED",
        "aggregation_status": state.aggregation_status if state else None,
        "attempts": state.attempts if state else 0,
        "max_attempts": state.max_attempts if state else 0,
        "interval_seconds": state.interval_seconds if state else 0,
        "last_checked_at": state.last_checked_at if state else None,
        "next_poll_at": state.next_poll_at if state else None,
        "last_error_code": state.last_error_code if state else None,
        "total_cases": len(cases),
        "completed_cases": sum(case.case_status == "COMPLETED" for case in cases),
        "cases": [{"case_no": case.case_no, "case_status": case.case_status} for case in cases],
    }


def poll_injected_cases(
    db: Session, batch_id: str, *, adapter: Any, allow_injected_execution: bool = False,
    now: datetime | None = None, live_execution: bool = False,
) -> dict[str, Any]:
    """One scheduled poll at a time; no source reads, no upload, no network without injected adapter."""
    if not allow_injected_execution:
        raise CasePollConflict("Injected case polling is not enabled")
    enabled = get_platform_config().get("security", {}).get("idp_api_enabled")
    if enabled is not (True if live_execution else False):
        raise CasePollConflict("Case polling mode does not match API safety switch")
    batch = _get_uploaded_batch(db, batch_id)
    state = _get_state(db, batch_id)
    if state.status in TERMINAL_STATUSES:
        raise CasePollConflict("Terminal polling state cannot be automatically replayed")
    # Historical records created before EXCEPTION was recognized as terminal
    # must not spend hundreds more GET requests polling a known failed case.
    existing = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch.id)))
    if existing and _derive_status(
        [(r.case_no, r.case_status) for r in existing], state.aggregation_status
    ) == "NEEDS_REVIEW":
        return reconcile_terminal_case_state(db, batch.id)
    clock = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if state.status == "POLLING":
        raise CasePollConflict("In-flight poll needs reconciliation before continuing")
    if state.next_poll_at and clock < datetime.fromisoformat(state.next_poll_at):
        raise CasePollConflict("Polling interval has not elapsed")
    if state.attempts >= state.max_attempts:
        raise CasePollConflict("Max polling attempts reached")
    state.status = "POLLING"
    state.attempts += 1
    state.updated_at = utcnow()
    db.commit()  # durable checkpoint before external GET

    rows: list[tuple[str, str]] = []
    aggregation: str | None = None
    error_code: str | None = None
    try:
        response = adapter.cases(batch.batch_no)
        rows, aggregation = _validate_snapshot(response, batch.batch_no)
        # A later response cannot silently forget previously observed caseNos.
        previous = set(db.scalars(select(CaseRecord.case_no).where(CaseRecord.batch_id == batch.id)))
        if not previous.issubset({no for no, _ in rows}):
            raise CasePollConflict("IDP response dropped previously observed cases")
        status = _derive_status(rows, aggregation)
    except Exception:
        status = "QUERY_ERROR"
        error_code = "CASE_POLL_RESPONSE_ERROR"

    checked_at = clock.isoformat(timespec="seconds")
    state.status = status
    state.last_checked_at = checked_at
    state.last_error_code = error_code
    if error_code is None:
        state.aggregation_status = aggregation
        current = {
            record.case_no: record
            for record in db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch.id))
        }
        for case_no, case_status in rows:
            record = current.get(case_no)
            if record is None:
                record = CaseRecord(batch_id=batch.id, case_no=case_no,
                                    case_status=case_status, updated_at=checked_at)
                db.add(record)
                db.flush()
            else:
                record.case_status = case_status
                record.updated_at = checked_at
            plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == batch.task_id))
            timeout = json.loads(plan.snapshot_json).get("wait_timeout_seconds", WAIT_TIMEOUT_SECONDS) if plan else WAIT_TIMEOUT_SECONDS
            _track_wait(db, record, case_status, clock, timeout_seconds=timeout)
    else:
        # A failed GET is not evidence that a case remained waiting.
        for record in db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch.id)):
            _track_wait(db, record, record.case_status, clock, reset=True)
    if status in {"WAITING", "QUERY_ERROR"}:
        if state.attempts >= state.max_attempts:
            state.status = "TIMED_OUT"
            state.next_poll_at = None
        else:
            state.next_poll_at = (clock + timedelta(seconds=state.interval_seconds)).isoformat(timespec="seconds")
    else:
        state.next_poll_at = None
    state.updated_at = utcnow()
    case_count = len(rows)
    # Errors preserve existing case record counts instead of replacing them.
    if error_code:
        records = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch.id)))
        case_count = len(records)
        completed_count = sum(r.case_status == "COMPLETED" for r in records)
    else:
        completed_count = sum(s == "COMPLETED" for _, s in rows)
    db.add(CasePollEvent(batch_id=batch.id, attempt=state.attempts,
                         status=state.status, aggregation_status=state.aggregation_status,
                         case_count=int(case_count), completed_count=completed_count,
                         error_code=error_code, created_at=checked_at))
    _sync_task_status(db, batch.task_id)
    db.commit()
    return case_poll_progress(db, batch.id)


def recover_interrupted_poll(db: Session, batch_id: str) -> dict[str, Any]:
    """Read-only server-status uncertainty recovery: a GET may be rerun safely.

    We record QUERY_ERROR and require an explicit next poll; never touch uploads.
    """
    batch = _get_uploaded_batch(db, batch_id)
    state = _get_state(db, batch_id)
    if state.status != "POLLING":
        return case_poll_progress(db, batch_id)
    state.status = "QUERY_ERROR"
    state.last_error_code = "POLL_INTERRUPTED"
    state.next_poll_at = None
    state.updated_at = utcnow()
    _sync_task_status(db, batch.task_id)
    db.commit()
    return case_poll_progress(db, batch_id)


def reconcile_terminal_case_state(db: Session, batch_id: str) -> dict[str, Any]:
    """Reconcile previously observed terminal EXCEPTION without any IDP call.

    Never changes upload status or invents COMPLETED. Idempotent and safe for
    legacy WAITING snapshots created before EXCEPTION was handled.
    """
    batch = _get_uploaded_batch(db, batch_id)
    state = _get_state(db, batch_id)
    if state.status not in {"WAITING", "PENDING", "QUERY_ERROR", "NEEDS_REVIEW"}:
        raise CasePollConflict("Only historical pending/failed states may be reconciled")
    cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch_id)))
    if not cases or _derive_status(
        [(case.case_no, case.case_status) for case in cases], state.aggregation_status
    ) != "NEEDS_REVIEW":
        raise CasePollConflict("No terminal exception in previously observed case snapshot")
    state.status = "NEEDS_REVIEW"
    state.last_error_code = "CASE_TERMINAL_EXCEPTION"
    state.next_poll_at = None
    state.updated_at = utcnow()
    _sync_task_status(db, batch.task_id)
    db.commit()
    return case_poll_progress(db, batch_id)
