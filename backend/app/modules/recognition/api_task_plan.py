"""Phase 10.5: durable conversion from immutable draft to a non-uploading API task."""
from __future__ import annotations

import json
from datetime import datetime
from uuid import UUID
from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, Session
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models.base import Base
from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem, new_id
from app.models.phase10 import RecognitionDraft
from app.models.worker_job import utcnow
from app.modules.data_source.service import validate_file_unchanged, SourceError
from app.modules.data_source.customer_guard import CustomerAccessDenied
from app.core.time_guard import assert_customer_access_allowed, CutoffReached
from app.core.settings import get_platform_config


class ApiTaskPlan(Base):
    __tablename__ = "phase10_api_task_plans"
    __table_args__ = (
        UniqueConstraint("draft_id", name="uq_api_task_plan_draft"),
        UniqueConstraint("task_id", name="uq_api_task_plan_task"),
        CheckConstraint("status IN ('PREPARED','BLOCKED','UPLOAD_UNKNOWN','UPLOADED','POLLING','READY_FOR_EXPORT','EXPORTING','COMPLETED','EXPORTS_IMPORTED','FAILED')",
                        name="ck_api_task_plan_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    draft_id: Mapped[str] = mapped_column(String(36), ForeignKey("phase10_recognition_drafts.id"), nullable=False)
    task_id: Mapped[str] = mapped_column(String(36), ForeignKey("recognition_tasks.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PREPARED")
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utcnow)


class PlanConflict(ValueError):
    pass


def _check_upload_window() -> None:
    security = get_platform_config().get("security", {})
    try:
        assert_customer_access_allowed(
            timezone=security["customer_timezone"], cutoff=security["access_cutoff"]
        )
    except (KeyError, TypeError, ValueError, CutoffReached) as exc:
        raise PlanConflict("New uploads are prohibited by customer time guard") from exc


def _validate_draft_snapshot(db: Session, draft: RecognitionDraft) -> tuple[Dataset, list[SourceFile], dict]:
    try:
        snapshot = json.loads(draft.snapshot_json)
        required = ("dataset_id", "recognition_date", "scene_id", "environment_code",
                    "remote_scene_id", "source_file_ids", "file_manifest", "batch_size")
        if any(k not in snapshot for k in required):
            raise ValueError("Missing draft snapshot fields")
        if (snapshot["dataset_id"] != draft.dataset_id or
                snapshot["recognition_date"] != draft.recognition_date or
                snapshot["scene_id"] != draft.scene_id or
                snapshot["environment_code"] != draft.environment_code):
            raise ValueError("Draft identity mismatch")
        datetime.strptime(draft.recognition_date, "%Y-%m-%d")
        raw_ids = snapshot["source_file_ids"]
        if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) != len(set(raw_ids)):
            raise ValueError("Invalid source file scope")
        if not isinstance(snapshot["batch_size"], int) or not 1 <= snapshot["batch_size"] <= 10:
            raise ValueError("Invalid batch size")
        manifest = snapshot["file_manifest"]
        if not isinstance(manifest, list) or len(manifest) != len(raw_ids):
            raise ValueError("Invalid file manifest")
        rows = {entry["id"]: entry for entry in manifest}
        if len(rows) != len(manifest) or set(rows) != set(raw_ids):
            raise ValueError("Manifest mismatch")
    except (TypeError, AttributeError, ValueError, KeyError) as exc:
        raise PlanConflict("Draft snapshot is malformed or inconsistent") from exc

    dataset = db.get(Dataset, draft.dataset_id)
    if dataset is None:
        raise PlanConflict("Source dataset is missing")
    files = list(db.scalars(select(SourceFile).where(SourceFile.id.in_(raw_ids))))
    found = {f.id: f for f in files}
    if len(found) != len(raw_ids):
        raise PlanConflict("Source file is missing")
    for file_id in raw_ids:
        f = found[file_id]
        old = rows[file_id]
        if (f.dataset_id != draft.dataset_id or f.sha256 != old.get("sha256")
                or f.size != old.get("size") or f.relative_path != old.get("relative_path")):
            raise PlanConflict("Scanned source file metadata changed since draft")
    return dataset, [found[i] for i in raw_ids], snapshot


def prepare_api_task(db: Session, draft_id: str) -> tuple[RecognitionTask, ApiTaskPlan]:
    """Reserve all source-file/date keys atomically. Does NOT enqueue or send anything."""
    _check_upload_window()
    draft = db.get(RecognitionDraft, draft_id)
    if draft is None:
        raise PlanConflict("Draft does not exist")
    if draft.status != "VALIDATED":
        raise PlanConflict("Draft is not validated")
    if db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.draft_id == draft_id)) is not None:
        raise PlanConflict("Draft already converted into an API task")
    dataset, files, snapshot = _validate_draft_snapshot(db, draft)
    auto = snapshot.get("routing_mode") == "AUTO"
    routes = {route["source_file_id"]: route for route in snapshot.get("file_routes", [])} if auto else {}
    if auto:
        if len(routes) != len(files) or set(routes) != {file.id for file in files}:
            raise PlanConflict("Frozen file scene routing is incomplete")
        from app.models.phase10 import SceneEnvironment
        for file in files:
            route = routes[file.id]
            if route["relative_path"] != file.relative_path:
                raise PlanConflict("Frozen file scene route does not match source")
            # Scene ID must be frozen. Never recompute it from a mutable
            # catalog once the draft has been created.
            if not route.get("remote_scene_id") or not route.get("scene_id"):
                raise PlanConflict("Frozen file scene route is malformed")
    duplicates = list(db.scalars(select(RecognitionItem.source_file_id).where(
        RecognitionItem.recognition_date == draft.recognition_date,
        RecognitionItem.source_file_id.in_([f.id for f in files]),
    )))
    if duplicates:
        raise PlanConflict("DUPLICATE_RECOGNITION: same source is already scheduled on this date")

    for file in files:
        _check_upload_window()
        try:
            validate_file_unchanged(dataset, file)
        except CustomerAccessDenied as exc:
            raise PlanConflict("Customer X drive access closed") from exc
        except (OSError, SourceError) as exc:
            raise PlanConflict("Source file content changed since scan") from exc
    _check_upload_window()

    task = RecognitionTask(dataset_id=dataset.id, recognition_date=draft.recognition_date,
                           mode="API", status="PREPARED")
    db.add(task)
    db.flush()
    for file in files:
        db.add(RecognitionItem(task_id=task.id, source_file_id=file.id,
                               recognition_date=draft.recognition_date, status="PREPARED",
                               source_hash=file.sha256, scene_id=(
                                   routes[file.id]["remote_scene_id"] if auto
                                   else snapshot["remote_scene_id"])))
    plan = ApiTaskPlan(draft_id=draft.id, task_id=task.id, snapshot_json=draft.snapshot_json,
                       status="PREPARED")
    db.add(plan)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise PlanConflict("Duplicate source/date, concurrent plan or database conflict") from exc
    return task, plan
