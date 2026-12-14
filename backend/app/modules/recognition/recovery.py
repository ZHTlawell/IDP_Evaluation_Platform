"""Read-only recovery diagnostics. Never retries non-idempotent upload or export."""
from __future__ import annotations

from collections import Counter
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import RecognitionTask
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.export_state import ExportTask, ExportState


def recovery_status(db: Session, task_id: str) -> dict | None:
    task = db.get(RecognitionTask, task_id)
    if task is None:
        return None
    uploads = list(db.scalars(
        select(UploadBatch).where(UploadBatch.task_id == task_id).order_by(UploadBatch.created_at, UploadBatch.id)
    ))
    exports = list(db.scalars(
        select(ExportTask).where(ExportTask.batch_id.in_([batch.id for batch in uploads]))
    )) if uploads else []
    upload_unknown = {UploadState.SENDING, UploadState.UPLOAD_UNKNOWN}
    export_unknown = {ExportState.REQUESTING, ExportState.REQUEST_UNKNOWN}
    return {
        "task_id": task_id,
        "read_only": True,
        "automatic_retry_enabled": False,
        "external_calls": 0,
        "manual_reconciliation_required": (
            any(batch.status in upload_unknown for batch in uploads)
            or any(export.status in export_unknown for export in exports)
        ),
        "upload_summary": dict(Counter(x.status for x in uploads)),
        "export_summary": dict(Counter(x.status for x in exports)),
        "uploads": [{
            "id": batch.id, "scene_id": batch.scene_id, "batch_no": batch.batch_no,
            "status": batch.status, "can_resume_upload": False,
            "next_action": (
                "RECONCILE_WITH_IDP_NO_RESEND" if batch.status in upload_unknown
                else "CONTINUE_CONFIRMED_BATCH_ONLY" if batch.status == UploadState.UPLOADED
                else "WAIT_FOR_MANUAL_APPROVAL"
            ),
        } for batch in uploads],
        "exports": [{
            "id": job.id, "batch_id": job.batch_id, "case_no": job.case_no,
            "content_type": job.content_type, "status": job.status,
            "external_task_id": job.external_task_id,
            "zip_path": job.zip_path if job.status == ExportState.VERIFIED else None,
            "next_action": (
                "RECONCILE_WITH_IDP_NO_RESEND" if job.status in export_unknown
                else "LOCAL_ARCHIVE_VERIFIED" if job.status == ExportState.VERIFIED
                else "MANUAL_REVIEW_REQUIRED"
            ),
        } for job in exports],
    }
