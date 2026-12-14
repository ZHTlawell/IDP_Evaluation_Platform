"""Persistent recognition scheduling; LIVE mode intentionally disabled."""
from __future__ import annotations

from datetime import date
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.phase2 import Dataset, RecognitionItem, RecognitionTask, SourceFile
from app.models.worker_job import WorkerJob
from app.modules.data_source.service import SourceError, validate_file_unchanged
from app.modules.data_source.customer_guard import CustomerAccessDenied


class RecognitionConflict(ValueError):
    pass


def create_mock_recognition(db: Session, *, dataset: Dataset, recognition_date: date,
                            file_ids: list[str] | None) -> tuple[RecognitionTask, int]:
    query = select(SourceFile).where(SourceFile.dataset_id == dataset.id).order_by(SourceFile.relative_path)
    available = list(db.scalars(query))
    indexed = {f.id: f for f in available}
    if file_ids is not None:
        if not file_ids or len(set(file_ids)) != len(file_ids) or any(i not in indexed for i in file_ids):
            raise RecognitionConflict("No files selected, duplicate IDs, or file is outside this dataset")
        files = [indexed[i] for i in file_ids]
    else:
        files = available
    if not files:
        raise RecognitionConflict("No local source files have been scanned")

    duplicates = list(db.scalars(select(RecognitionItem.source_file_id).where(
        RecognitionItem.source_file_id.in_([f.id for f in files]),
        RecognitionItem.recognition_date == recognition_date.isoformat()
    )))
    if duplicates:
        raise RecognitionConflict("DUPLICATE_RECOGNITION: same source already scheduled on this date")

    for f in files:
        try:
            validate_file_unchanged(dataset, f)
        except CustomerAccessDenied as exc:
            raise RecognitionConflict("CUSTOMER_TIME_GUARD: X drive access closed") from exc
        except (OSError, SourceError) as exc:
            raise RecognitionConflict("SOURCE_HASH_MISMATCH: file changed since scan") from exc

    task = RecognitionTask(
        dataset_id=dataset.id, recognition_date=recognition_date.isoformat(),
        mode="MOCK", status="PENDING"
    )
    db.add(task)
    db.flush()
    for f in files:
        db.add(RecognitionItem(
            task_id=task.id, source_file_id=f.id,
            recognition_date=recognition_date.isoformat(),
            source_hash=f.sha256, status="PENDING"
        ))
    db.add(WorkerJob(job_type="recognition_mock", entity_id=task.id, status="PENDING"))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise RecognitionConflict("DUPLICATE_RECOGNITION: concurrent task already exists") from exc
    db.refresh(task)
    return task, len(files)
