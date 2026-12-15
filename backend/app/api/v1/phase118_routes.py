"""Phase 11.8 one-click local-folder recognition.

The HTTP request only scans and commits a resumable task/schedule. Network
POSTs are performed by the separately running scheduler after this request.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256
from pathlib import PureWindowsPath
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.integrations.idp.live_factory import build_live_operations, LiveIDPConfigurationError
from app.models.phase2 import Dataset
from app.modules.data_source.service import local_directory, scan_dataset, SourceError
from app.modules.data_source.customer_guard import customer_directory, CustomerAccessDenied
from app.modules.recognition.api_task_plan import prepare_api_task, PlanConflict, _check_upload_window
from app.modules.recognition.upload_orchestrator import plan_upload_batches, UploadPlanError
from app.modules.recognition.live_scheduler import change_schedule, ScheduleConflict
from app.api.v1.phase10_routes import DraftInput, create_draft


router = APIRouter(prefix="/api/v1/phase118", tags=["Phase 11.8 one-click recognition"])


class QuickStartInput(BaseModel):
    source_root: str = Field(min_length=3, max_length=1000)
    source_kind: str = Field(default="LOCAL_DIRECTORY", pattern="^(LOCAL_DIRECTORY|CUSTOMER_X)$")
    environment_code: str = Field(default="TEST", pattern="^(TEST|SAAS)$")
    scene_id: UUID
    recognition_date: date = Field(default_factory=date.today)
    batch_size: int = Field(default=5, ge=1, le=10)
    max_active_batches: int = Field(default=5, ge=1, le=5)
    wait_timeout_seconds: int = Field(default=30, ge=1, le=3600)
    poll_interval_seconds: int = Field(default=10, ge=1, le=3600)
    max_poll_attempts: int = Field(default=360, ge=1, le=10000)
    case_aggregation: bool = False


@router.post("/quick-start", status_code=201)
def quick_start(body: QuickStartInput, db: Session = Depends(get_session)):
    """Schedule an explicit local or authorized read-only X source; no HTTP upload here."""
    try:
        _check_upload_window()
        # Reject unsafe environments/credentials before scanning any source file.
        build_live_operations(db, body.environment_code)
        is_x_path = PureWindowsPath(body.source_root).drive.upper() == "X:"
        if is_x_path != (body.source_kind == "CUSTOMER_X"):
            raise SourceError("Source kind must match X drive selection")
        root = (customer_directory(body.source_root) if body.source_kind == "CUSTOMER_X"
                else local_directory(body.source_root))
        canonical = str(root)
        dataset = db.scalar(select(Dataset).where(
            Dataset.source_kind == body.source_kind, Dataset.source_root == canonical))
        if dataset is None:
            suffix = sha256((body.source_kind + ":" + canonical.casefold()).encode("utf-8")).hexdigest()[:12]
            dataset = Dataset(
                name=("AUTO_" + root.name[:110] + "_" + suffix),
                source_root=canonical, source_kind=body.source_kind)
            db.add(dataset)
            db.commit()
        scan = scan_dataset(db, dataset)
        if scan["total"] == 0:
            raise ValueError("Selected directory contains no supported files")
        draft_response = create_draft(DraftInput(
            dataset_id=UUID(dataset.id),
            recognition_date=body.recognition_date,
            scene_id=body.scene_id,
            environment_code=body.environment_code,
            batch_size=body.batch_size,
            concurrency=5,
            max_active_batches=body.max_active_batches,
            wait_timeout_seconds=body.wait_timeout_seconds,
            poll_interval_seconds=body.poll_interval_seconds,
            max_poll_attempts=body.max_poll_attempts,
            case_aggregation=body.case_aggregation,
            export_types=["PREPROCESSED", "VERIFICATION_RESULTS"],
        ), db)
        draft_id = draft_response["data"]["id"]
        task, _ = prepare_api_task(db, draft_id)
        batches = plan_upload_batches(db, task.id)
        progress = change_schedule(db, task.id, run=True)
    except HTTPException:
        raise
    except CustomerAccessDenied as exc:
        raise HTTPException(403, str(exc)) from None
    except (SourceError, PlanConflict, UploadPlanError, LiveIDPConfigurationError,
            ScheduleConflict, OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from None
    return {"data": {
        "task_id": task.id, "dataset_id": dataset.id,
        "status": progress["status"], "source_files": scan["total"],
        "batches": len(batches), "external_calls": 0,
        "next_action": "WORKER_EXECUTES_AUTOMATICALLY",
    }}


@router.get("/tasks")
def recent_quick_tasks(db: Session = Depends(get_session)):
    from app.models.phase2 import RecognitionTask, RecognitionItem
    from app.modules.recognition.api_task_plan import ApiTaskPlan
    import json
    from app.models.phase11_schedule import LiveTaskSchedule
    from app.modules.recognition.live_scheduler import schedule_status
    rows = list(db.scalars(select(LiveTaskSchedule).order_by(
        LiveTaskSchedule.created_at.desc()).limit(100)))
    items = []
    for schedule in rows:
        task = db.get(RecognitionTask, schedule.task_id)
        if task is None:
            continue
        dataset = db.get(Dataset, task.dataset_id)
        files = list(db.scalars(select(RecognitionItem).where(
            RecognitionItem.task_id == task.id)))
        status = schedule_status(db, task.id)
        plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task.id))
        environment_code = None
        if plan:
            try:
                environment_code = json.loads(plan.snapshot_json).get("environment_code")
            except (ValueError, TypeError, AttributeError):
                environment_code = None
        items.append({
            **status,
            "environment_code": environment_code,
            "recognition_date": task.recognition_date,
            "dataset_name": dataset.name if dataset else "unknown",
            "file_total": len(files),
            "file_imported": sum(item.status == "EXPORTS_IMPORTED" for item in files),
            "file_needs_review": sum(item.status == "NEEDS_REVIEW" for item in files),
        })
    return {"data": {"items": items, "total": len(items)}}


@router.get("/runtime")
def runtime_flags():
    from app.core.settings import get_platform_config
    security = get_platform_config()["security"]
    return {"data": {"live_api_enabled": security.get("idp_api_enabled") is True,
                     "customer_source_enabled": security.get("customer_source_enabled") is True}}


@router.delete("/tasks/{task_id}")
def delete_quick_task(task_id: UUID, db: Session = Depends(get_session)):
    from app.modules.recognition.task_deletion import delete_local_task, TaskDeleteConflict
    try:
        return {"data": delete_local_task(db, str(task_id))}
    except LookupError:
        raise HTTPException(404, "Task not found") from None
    except TaskDeleteConflict as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/tasks/{task_id}/diagnostics")
def read_task_diagnostics(task_id: UUID, db: Session = Depends(get_session)):
    from app.modules.recognition.task_diagnostics import diagnose_task
    from app.models.phase2 import RecognitionTask
    if db.get(RecognitionTask, str(task_id)) is None:
        raise HTTPException(404, "Task not found")
    return {"data": diagnose_task(db, str(task_id))}
