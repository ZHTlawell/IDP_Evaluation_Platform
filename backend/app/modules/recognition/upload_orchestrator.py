"""Phase 10.6: persistent upload intents, offline simulation and fail-closed execution.

The production API transport is intentionally not wired to HTTP or the mock worker.
Callers must explicitly inject a transport and enable the server-side switch; the
public API exposes only planning and read-only progress.
"""
from __future__ import annotations

from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint, Index, select
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.exc import IntegrityError

from app.models.base import Base
from app.models.phase2 import Dataset, RecognitionItem, RecognitionTask, SourceFile, new_id
from app.models.worker_job import utcnow, OperationLog
from app.modules.recognition.api_task_plan import ApiTaskPlan, PlanConflict, _check_upload_window
from app.modules.recognition.upload_state import (
    UploadBatch, UploadState, UploadStateConflict, mark_upload_sending,
    mark_upload_success, mark_upload_unknown,
)
from app.modules.data_source.service import dataset_directory, validate_file_unchanged, SourceError
from app.modules.data_source.customer_guard import CustomerAccessDenied, customer_access_allowed
from app.core.settings import get_platform_config
from app.integrations.idp.contracts import UploadedBatch
from app.integrations.idp.operations import UnknownUploadResult
from app.core.logging_config import emit_event


class UploadBatchItem(Base):
    __tablename__ = "phase10_upload_batch_items"
    __table_args__ = (
        UniqueConstraint("item_id", name="uq_phase10_upload_item_once"),
        UniqueConstraint("batch_id", "ordinal", name="uq_phase10_upload_batch_position"),
        Index("ix_phase10_upload_batch_items_batch", "batch_id"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(String(36), ForeignKey("upload_batches.id"), nullable=False)
    item_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_items.id"), nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)


class UploadPlanError(ValueError):
    pass


def _snapshot(plan: ApiTaskPlan) -> dict[str, Any]:
    try:
        snapshot = json.loads(plan.snapshot_json)
        if (not isinstance(snapshot, dict)
                or not isinstance(snapshot.get("source_file_ids"), list)
                or not snapshot.get("source_file_ids")
                or not isinstance(snapshot.get("remote_scene_id"), str)
                or not snapshot["remote_scene_id"]
                or type(snapshot.get("batch_size")) is not int
                or not 1 <= snapshot["batch_size"] <= 10):
            raise ValueError
        return snapshot
    except (ValueError, TypeError, KeyError) as exc:
        raise UploadPlanError("Prepared task snapshot is invalid") from exc


def _fingerprint(task_id: str, ids: list[str], snapshot: dict[str, Any]) -> str:
    file_lookup = {item["id"]: item for item in snapshot["file_manifest"]}
    content = {
        "task_id": task_id,
        "scene_id": snapshot.get("_batch_scene_id", snapshot["remote_scene_id"]),
        "files": [{"id": file_id, "sha256": file_lookup[file_id]["sha256"],
                   "size": file_lookup[file_id]["size"]} for file_id in ids],
    }
    return sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def list_upload_batches(db: Session, task_id: str) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task_id)
                           .order_by(UploadBatch.created_at, UploadBatch.id)))
    result = []
    for batch in rows:
        members = db.execute(
            select(UploadBatchItem, RecognitionItem, SourceFile)
            .join(RecognitionItem, RecognitionItem.id == UploadBatchItem.item_id)
            .join(SourceFile, SourceFile.id == RecognitionItem.source_file_id)
            .where(UploadBatchItem.batch_id == batch.id)
            .order_by(UploadBatchItem.ordinal)
        ).all()
        result.append({
            "id": batch.id, "batch_no": batch.batch_no, "scene_id": batch.scene_id,
            "status": batch.status, "fingerprint": batch.fingerprint,
            "file_count": len(members), "created_at": batch.created_at,
            "files": [{"source_file_id": f.id, "relative_path": f.relative_path,
                       "item_id": item.id} for _, item, f in members],
        })
    return result


def plan_upload_batches(db: Session, task_id: str) -> list[dict[str, Any]]:
    """Deterministic and idempotent intent allocation. No source reads or HTTP calls."""
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    if plan is None:
        raise UploadPlanError("API task is missing")
    task = db.get(RecognitionTask, task_id)
    if task is None or task.mode != "API":
        raise UploadPlanError("Not a prepared API task")
    existing = list_upload_batches(db, task_id)
    if existing:
        if any(x["status"] == UploadState.UPLOAD_UNKNOWN for x in existing):
            return existing  # inspect, never replace or resend
        return existing
    if plan.status != "PREPARED" or task.status != "PREPARED":
        raise UploadPlanError("Cannot allocate batches for a non-prepared task")
    snap = _snapshot(plan)
    file_ids = snap["source_file_ids"]
    if len(file_ids) != len(set(file_ids)):
        raise UploadPlanError("Duplicate source file IDs in snapshot")
    items = list(db.scalars(select(RecognitionItem).where(RecognitionItem.task_id == task_id)))
    lookup = {item.source_file_id: item for item in items}
    if set(file_ids) != set(lookup):
        raise UploadPlanError("Prepared items do not match snapshot")
    size = snap["batch_size"]
    groups: dict[str, list[str]] = {}
    routes = snap.get("file_routes", []) if snap.get("routing_mode") == "AUTO" else []
    route_map = {route["source_file_id"]: route["remote_scene_id"] for route in routes}
    if routes and (len(route_map) != len(file_ids) or set(route_map) != set(file_ids)):
        raise UploadPlanError("Incomplete frozen file routing")
    for file_id in file_ids:
        remote = route_map.get(file_id, snap["remote_scene_id"])
        if not remote or lookup[file_id].scene_id != remote:
            raise UploadPlanError("Frozen scene routing does not match prepared items")
        groups.setdefault(remote, []).append(file_id)
    try:
        for remote_scene_id, group_ids in sorted(groups.items()):
            for start in range(0, len(group_ids), size):
                chunk = group_ids[start:start + size]
                scoped_snapshot = {**snap, "_batch_scene_id": remote_scene_id}
                batch = UploadBatch(task_id=task_id, scene_id=remote_scene_id,
                                    fingerprint=_fingerprint(task_id, chunk, scoped_snapshot),
                                    status=UploadState.INTENT)
                db.add(batch)
                db.flush()
                for offset, file_id in enumerate(chunk):
                    db.add(UploadBatchItem(batch_id=batch.id,
                                           item_id=lookup[file_id].id, ordinal=offset))
        db.commit()
    except (IntegrityError, KeyError, TypeError) as exc:
        db.rollback()
        raise UploadPlanError("Batch allocation failed; no partial plan accepted") from exc
    return list_upload_batches(db, task_id)


def _batch_sources(db: Session, batch: UploadBatch) -> tuple[Dataset, list[tuple[RecognitionItem, SourceFile]]]:
    task = db.get(RecognitionTask, batch.task_id)
    if task is None or task.mode != "API":
        raise UploadPlanError("API task not found")
    dataset = db.get(Dataset, task.dataset_id)
    if dataset is None:
        raise UploadPlanError("Dataset not found")
    rows = db.execute(
        select(RecognitionItem, SourceFile)
        .join(UploadBatchItem, UploadBatchItem.item_id == RecognitionItem.id)
        .join(SourceFile, SourceFile.id == RecognitionItem.source_file_id)
        .where(UploadBatchItem.batch_id == batch.id)
        .order_by(UploadBatchItem.ordinal)
    ).all()
    if not rows:
        raise UploadPlanError("Upload batch has no files")
    return dataset, [(item, file) for item, file in rows]


def _status_from_batches(db: Session, task_id: str) -> None:
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    task = db.get(RecognitionTask, task_id)
    if plan is None or task is None:
        raise UploadPlanError("Missing task or plan")
    statuses = [r for r in db.scalars(
        select(UploadBatch.status).where(UploadBatch.task_id == task_id)
    )]
    if not statuses:
        return
    if UploadState.UPLOAD_UNKNOWN in statuses or UploadState.SENDING in statuses:
        status = "UPLOAD_UNKNOWN"  # do not claim safe recovery from a crash
    elif all(s == UploadState.UPLOADED for s in statuses):
        status = "UPLOADED"
    elif UploadState.FAILED_PRE_SEND in statuses:
        status = "BLOCKED"
    else:
        status = "PREPARED"
    plan.status = task.status = status
    plan.updated_at = task.updated_at = utcnow()
    db.commit()


def run_injected_upload_batch(
    db: Session, batch_id: str, *, adapter: Any, allow_injected_execution: bool = False,
    live_execution: bool = False,
) -> dict[str, Any]:
    """Execute exactly one batch with an explicitly injected adapter.

    Public APIs never call this function; no retry of SENDING/UNKNOWN/UPLOADED
    and no use of production requests by default.
    """
    if not allow_injected_execution:
        raise UploadPlanError("Upload execution not enabled; transport injection is required")
    enabled = get_platform_config().get("security", {}).get("idp_api_enabled")
    if enabled is not (True if live_execution else False):
        raise UploadPlanError("Upload executor mode does not match API safety switch")
    batch = db.get(UploadBatch, batch_id)
    if batch is None:
        raise UploadPlanError("Upload batch not found")
    if batch.status != UploadState.INTENT:
        raise UploadPlanError("Unsafe resend prohibited")
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == batch.task_id))
    if plan is None:
        raise UploadPlanError("No prepared task plan")
    snap = _snapshot(plan)
    routes = snap.get("file_routes", []) if snap.get("routing_mode") == "AUTO" else []
    expected = {r["source_file_id"]: r["remote_scene_id"] for r in routes}
    if not routes and batch.scene_id != snap["remote_scene_id"]:
        raise UploadPlanError("Scene ID differs from task snapshot")
    dataset, rows = _batch_sources(db, batch)
    try:
        _check_upload_window()
        for item, file in rows:
            _check_upload_window()
            if (item.source_hash != file.sha256 or item.scene_id != batch.scene_id
                    or (routes and expected.get(file.id) != batch.scene_id)):
                raise UploadPlanError("Recognition item does not match source scene snapshot")
            validate_file_unchanged(dataset, file)
        _check_upload_window()
    except (SourceError, CustomerAccessDenied, OSError, PlanConflict) as exc:
        batch.status = UploadState.FAILED_PRE_SEND
        batch.updated_at = utcnow()
        db.commit()
        _status_from_batches(db, batch.task_id)
        raise UploadPlanError("Pre-send validation failed; no upload attempted") from exc
    try:
        root = dataset_directory(dataset)
        with ExitStack() as stack:
            files = []
            for _, source in rows:
                _check_upload_window()
                if dataset.source_kind == "CUSTOMER_X":
                    customer_access_allowed()
                path = root / Path(source.relative_path)
                stream = stack.enter_context(path.open("rb"))
                files.append(("files", (path.name, stream)))
            _check_upload_window()
            if live_execution:
                from app.modules.recognition.upload_window import reserve_upload
                reserve_upload(db, batch)
            else:
                mark_upload_sending(db, batch)  # durable commit BEFORE any POST
            emit_event("task", "upload_attempt_started", stage="upload", status="STARTED",
                       task_id=batch.task_id, batch_id=batch.id, file_count=len(rows))
            try:
                receipt: UploadedBatch = adapter.upload(
                    scene_id=batch.scene_id, files=files,
                    post_fields={"preAggregated": "true" if snap.get("case_aggregation") else "false"},
                )
                if not isinstance(receipt, UploadedBatch):
                    raise ValueError("Upload adapter returned unexpected receipt")
                mark_upload_success(db, batch, receipt.batch_no)
            except Exception as exc:
                # A request might have reached IDP. Persist a sanitized error
                # code, but never replay this non-idempotent POST automatically.
                from app.modules.recognition.failure_diagnostics import upload_issue_code, log_upload_issue
                code = upload_issue_code(exc)
                mark_upload_unknown(db, batch)
                log_upload_issue(db, batch_id=batch.id, code=code)
                _status_from_batches(db, batch.task_id)
                return {"id": batch.id, "status": UploadState.UPLOAD_UNKNOWN,
                        "batch_no": None, "external_calls": 1,
                        "error_code": code, "recovery": "MANUAL_RECONCILIATION"}
    except (SourceError, CustomerAccessDenied, OSError, PlanConflict):
        # Pre-send failure only if nothing was sent; SENDING already durable is
        # considered UNKNOWN by design.
        if batch.status == UploadState.INTENT:
            batch.status = UploadState.FAILED_PRE_SEND
            batch.updated_at = utcnow()
            db.commit()
        elif batch.status == UploadState.SENDING:
            mark_upload_unknown(db, batch)
        _status_from_batches(db, batch.task_id)
        raise UploadPlanError("Failed opening sources or upload time guard") from None
    for item, _ in rows:
        item.status = "UPLOADED"
    db.commit()
    _status_from_batches(db, batch.task_id)
    emit_event("task", "upload_confirmed", stage="upload", status="UPLOADED",
               task_id=batch.task_id, batch_id=batch.id, file_count=len(rows))
    return {"id": batch.id, "status": UploadState.UPLOADED,
            "batch_no": batch.batch_no, "external_calls": 1}


def run_live_upload_batch(db: Session, batch_id: str, *, adapter: Any) -> dict[str, Any]:
    """One authorized real upload; shares the existing no-retry state machine."""
    return run_injected_upload_batch(
        db, batch_id, adapter=adapter, allow_injected_execution=True, live_execution=True,
    )
