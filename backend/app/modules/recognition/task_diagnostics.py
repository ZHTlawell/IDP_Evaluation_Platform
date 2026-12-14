"""Phase 11.9 read-only diagnosis for legacy or current batches.

No upload or export POST is performed here. Historical ZIPs and their DB
metadata remain immutable, including previously mislabelled 22-byte ZIPs.
"""
from __future__ import annotations

from pathlib import Path
from zipfile import ZipFile, BadZipFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE
from app.models.worker_job import OperationLog
from app.modules.recognition.case_polling import CasePollState, CaseRecord, _derive_status, waiting_skips
from app.modules.recognition.export_state import ExportTask, ExportState
from app.modules.recognition.upload_state import UploadBatch


def inspect_verified_zip(slot: ExportTask) -> str:
    """Report business-file presence without mutating a legacy export."""
    if slot.status != ExportState.VERIFIED or not slot.zip_path:
        return "NOT_VERIFIED"
    try:
        archive_path = (WORKSPACE / slot.zip_path).resolve(strict=True)
        if not archive_path.is_relative_to(WORKSPACE.resolve()):
            raise ValueError()
        with ZipFile(archive_path) as archive:
            members = [x for x in archive.infolist() if not x.is_dir()]
            return "NONEMPTY" if members else "EMPTY_ZIP"
    except (OSError, BadZipFile, ValueError):
        return "INVALID_ZIP"


def diagnose_task(db: Session, task_id: str) -> dict:
    batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task_id)
                              .order_by(UploadBatch.created_at, UploadBatch.id)))
    items = []
    counts = {"COMPLETED": 0, "WAITING": 0, "PROCESSING": 0, "EXCEPTION": 0, "OTHER": 0}
    for batch in batches:
        state = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch.id))
        cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch.id)))
        slots = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch.id)
                                .order_by(ExportTask.content_type)))
        export_rows = []
        problems = []
        if (state and state.status == "TIMED_OUT"
                and state.aggregation_status not in (None, "COMPLETED")
                and state.last_error_code is None):
            problems.append("AGGREGATION_WAIT_BUDGET_EXHAUSTED")
        if db.scalar(select(OperationLog.id).where(
            OperationLog.entity_type == "phase118_batch",
            OperationLog.entity_id == batch.id,
            OperationLog.action == "step_failed",
        ).limit(1)) is not None:
            problems.append("SCHEDULER_STEP_FAILED")
        skipped = waiting_skips(db, cases)
        late_ids = set(db.scalars(select(OperationLog.entity_id).where(
            OperationLog.entity_type == "phase1118_case_wait",
            OperationLog.entity_id.in_([c.id for c in cases]),
            OperationLog.action == "late_completed"
        ))) if cases else set()
        if any(c.id in skipped and c.case_status == "WAITING" for c in cases):
            problems.append("CASE_WAIT_TIMEOUT")
        for case in cases:
            key = case.case_status if case.case_status in counts and case.case_status != "OTHER" else "OTHER"
            counts[key] += 1
        if any(c.case_status in {"EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED"} for c in cases):
            problems.append("CASE_EXCEPTION")
        for slot in slots:
            issues = list(db.scalars(select(OperationLog).where(
                OperationLog.entity_type == "phase119_export",
                OperationLog.entity_id == slot.id,
            ).order_by(OperationLog.created_at.desc()).limit(1)))
            code = issues[0].result if issues else None
            artifact_status = None
            if slot.status == ExportState.VERIFIED:
                artifact_status = inspect_verified_zip(slot)
                if artifact_status != "NONEMPTY":
                    problems.append(artifact_status)
            if slot.status == ExportState.REQUEST_UNKNOWN:
                problems.append("EXPORT_REQUEST_UNKNOWN")
            if slot.status == ExportState.REQUESTING:
                problems.append("EXPORT_REQUEST_IN_FLIGHT")
            if slot.status == ExportState.DOWNLOADED:
                problems.append("EXPORT_DOWNLOADED_UNVERIFIED")
            if slot.status == ExportState.ACKNOWLEDGED:
                problems.append("EXPORT_PENDING")
            export_rows.append({
                "content_type": slot.content_type,
                "status": slot.status,
                "error_code": code,
                "artifact_status": artifact_status,
                "case_no": slot.case_no,
            })
        upload_issue = db.scalar(select(OperationLog.result).where(
            OperationLog.entity_type == "phase119_upload",
            OperationLog.entity_id == batch.id,
            OperationLog.action == "upload_failure",
        ).order_by(OperationLog.created_at.desc(), OperationLog.id.desc()).limit(1))
        if upload_issue:
            problems.append("UPLOAD_" + upload_issue)
        elif batch.status == "UPLOAD_UNKNOWN":
            problems.append("UPLOAD_UNKNOWN_NO_DIAGNOSTICS")
        items.append({
            "upload_error_code": upload_issue,
            "batch_id": batch.id,
            "batch_no": batch.batch_no,
            "upload_status": batch.status,
            "poll_status": state.status if state else "NOT_STARTED",
            "aggregation_status": state.aggregation_status if state else None,
            "attempts": state.attempts if state else 0,
            "max_attempts": state.max_attempts if state else 0,
            "effective_case_status": (
                _derive_status([(c.case_no, c.case_status) for c in cases],
                               state.aggregation_status) if state else "NOT_STARTED"
            ),
            "cases": [{"case_no": c.case_no, "status": c.case_status,
                       "waiting_timeout": c.id in skipped and c.case_status == "WAITING",
                       "late_completed": c.id in late_ids and c.case_status == "COMPLETED"} for c in cases],
            "exports": export_rows,
            "problems": sorted(set(problems)),
        })
    return {"task_id": task_id, "batches": items, "counts": counts,
            "external_calls": 0, "automatic_retries": 0}
