"""Local simulation changes task state only, never invents extracted OCR values."""
from __future__ import annotations
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.phase2 import RecognitionTask, RecognitionItem
from app.models.worker_job import utcnow


def run_mock_recognition(db: Session, task_id: str) -> dict:
    task = db.get(RecognitionTask, task_id)
    if task is None or task.mode != "MOCK" or task.status != "PENDING":
        raise ValueError("Task is absent or not pending MOCK mode")
    items = list(db.scalars(select(RecognitionItem).where(RecognitionItem.task_id == task.id)))
    for item in items:
        item.status = "MOCK_COMPLETED"
    task.status = "MOCK_COMPLETED"
    task.updated_at = utcnow()
    db.flush()
    return {"mode": "MOCK", "item_count": len(items), "external_calls": 0,
            "artifacts_exported": 0, "annotation_ready": False}
