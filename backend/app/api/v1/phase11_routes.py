"""Explicit Phase 11 live task controls.

Every external POST is a separate intentional action. No endpoint auto-retries
unknown uploads/exports and nothing runs from background UI polling.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.database import get_session
from app.core.settings import get_platform_config
from app.modules.recognition.live_execution import (
    LiveExecutionConflict, live_preflight, live_upload_one, live_poll_one,
    live_export_one, live_import_one,
)
from app.modules.recognition.case_polling import CasePollConflict
from app.modules.recognition.export_orchestrator import (
    ExportPlanConflict, prepare_export_slots, list_export_slots,
)
from app.modules.recognition.api_artifact_import import ApiArtifactImportError
from app.modules.recognition.upload_state import UploadBatch
from app.modules.recognition.upload_window import CapacityUnavailable

from app.modules.recognition.live_scheduler import (
    ScheduleConflict, schedule_status, change_schedule, reconcile_interrupted_safe_poll,
)
from app.models.worker_job import OperationLog

router = APIRouter(prefix="/api/v1/phase11", tags=["Phase 11 live execution"])


def _active() -> None:
    if get_platform_config().get("security", {}).get("idp_api_enabled") is not True:
        raise HTTPException(409, "Live IDP API execution disabled by platform configuration")


@router.get("/api-tasks/{task_id}/preflight")
def preflight(task_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        return {"data": live_preflight(db, str(task_id))}
    except LiveExecutionConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api-tasks/{task_id}/batches/{batch_id}/upload")
def upload_one(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        return {"data": live_upload_one(db, str(task_id), str(batch_id))}
    except (LiveExecutionConflict, CapacityUnavailable) as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api-tasks/{task_id}/batches/{batch_id}/poll")
def poll_one(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        return {"data": live_poll_one(db, str(task_id), str(batch_id))}
    except LiveExecutionConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api-tasks/{task_id}/batches/{batch_id}/prepare-exports")
def prepare_exports(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    _active()
    batch = db.get(UploadBatch, str(batch_id))
    if batch is None or batch.task_id != str(task_id):
        raise HTTPException(404, "Batch does not belong to task")
    try:
        slots = prepare_export_slots(db, str(batch_id))
    except ExportPlanConflict as exc:
        raise HTTPException(409, str(exc)) from None
    return {"data": {"total": len(slots), "external_calls": 0}}


@router.post("/api-tasks/{task_id}/exports/{slot_id}/execute")
def export_one(task_id: UUID, slot_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        return {"data": live_export_one(db, str(task_id), str(slot_id))}
    except LiveExecutionConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api-tasks/{task_id}/batches/{batch_id}/import")
def import_one(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        result = live_import_one(db, str(task_id), str(batch_id))
    except (LiveExecutionConflict, ApiArtifactImportError, OSError, ValueError):
        raise HTTPException(409, "Verified ZIP import failed; inspect exports and matching exceptions") from None
    return {"data": result}


@router.get("/api-tasks/{task_id}/schedule")
def read_schedule(task_id: UUID, db: Session = Depends(get_session)):
    return {"data": schedule_status(db, str(task_id))}


@router.post("/api-tasks/{task_id}/schedule/start")
def start_schedule(task_id: UUID, db: Session = Depends(get_session)):
    _active()
    try:
        return {"data": change_schedule(db, str(task_id), run=True)}
    except (ScheduleConflict, LiveExecutionConflict):
        raise HTTPException(409, "Schedule cannot start; review current task state") from None


@router.post("/api-tasks/{task_id}/schedule/pause")
def pause_schedule(task_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": change_schedule(db, str(task_id), run=False)}
    except ScheduleConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/api-tasks/{task_id}/schedule/recover-poll")
def recover_poll_schedule(task_id: UUID, db: Session = Depends(get_session)):
    """Local-only idempotent GET checkpoint recovery; never sends an IDP request."""
    try:
        return {"data": reconcile_interrupted_safe_poll(db, str(task_id))}
    except ScheduleConflict:
        raise HTTPException(409, "Interrupted poll is not safely recoverable; inspect task state") from None


@router.get("/api-tasks/{task_id}/schedule/events")
def schedule_events(task_id: UUID, db: Session = Depends(get_session)):
    events = list(db.scalars(select(OperationLog).where(
        OperationLog.entity_type == "phase11_schedule",
        OperationLog.entity_id == str(task_id),
    ).order_by(OperationLog.created_at.desc(), OperationLog.id.desc()).limit(100)))
    return {"data": {"items": [
        {"action": e.action, "result": e.result, "created_at": e.created_at}
        for e in events
    ], "total": len(events)}}
