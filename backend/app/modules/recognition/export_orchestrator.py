"""Phase 10.8: dual export slots and offline injected ZIP archiving.

No public API triggers external export or downloads. The signed URL is used
only in memory, never written to DB, logs or API output.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from hashlib import sha256
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.settings import WORKSPACE, get_platform_config
from app.models.worker_job import utcnow
from app.models.phase2 import RecognitionTask
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.case_polling import CasePollState, CaseRecord, waiting_skips
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.export_state import (
    ExportTask, ExportState, mark_requesting, mark_request_unknown, mark_receipt,
    mark_downloaded, mark_verified,
)
from app.modules.recognition.export_archiver import archive_export, ExportArchiveError
from app.integrations.idp.contracts import ExportContent, ExportReceipt
from app.modules.recognition.failure_diagnostics import safe_exception_code, log_export_issue


TYPES = (ExportContent.PREPROCESSED, ExportContent.VERIFICATION_RESULTS)


class ExportPlanConflict(ValueError):
    pass


def partial_cases(db: Session, batch_id: str) -> list[CaseRecord]:
    """Do not infer file identity or change the remote case state."""
    poll = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    if not poll or poll.aggregation_status != "COMPLETED" or poll.status not in {
        "WAITING", "TIMED_OUT", "NEEDS_REVIEW"
    }:
        return []
    cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch_id)))
    skipped = waiting_skips(db, cases)
    if not skipped:
        return []
    terminal = {"COMPLETED", "EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED"}
    if any(c.case_status not in terminal and not (
        c.case_status == "WAITING" and c.id in skipped) for c in cases):
        return []
    return [c for c in cases if c.case_status == "COMPLETED"]


def _ready(db: Session, batch_id: str) -> tuple[UploadBatch, list[CaseRecord]]:
    batch = db.get(UploadBatch, batch_id)
    if not batch or batch.status != UploadState.UPLOADED or not batch.batch_no:
        raise ExportPlanConflict("Export requires confirmed UPLOADED batch")
    poll = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch_id)
                            .order_by(CaseRecord.case_no)))
    if (not poll or poll.status != "READY_FOR_EXPORT"
            or poll.aggregation_status != "COMPLETED" or not cases
            or any(case.case_status != "COMPLETED" for case in cases)):
        completed = partial_cases(db, batch_id)
        if not completed:
            raise ExportPlanConflict("Export requires all completed cases and aggregation")
        return batch, completed
    return batch, cases


def prepare_export_slots(db: Session, batch_id: str) -> list[ExportTask]:
    """Reserve one pair of export slots per completed case; idempotent."""
    batch, cases = _ready(db, batch_id)
    current = list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch_id)
                              .order_by(ExportTask.case_no, ExportTask.content_type)))
    expected = {(case.case_no, kind.value) for case in cases for kind in TYPES}
    existing = {(row.case_no, row.content_type) for row in current}
    if not existing.issubset(expected):
        raise ExportPlanConflict("Existing export slots mismatch case snapshot")
    if existing == expected:
        return current
    for case in cases:
        for kind in TYPES:
            if (case.case_no, kind.value) not in existing:
                db.add(ExportTask(batch_id=batch_id, case_no=case.case_no,
                                  content_type=kind.value, status=ExportState.PLANNED))
    db.commit()
    return list(db.scalars(select(ExportTask).where(ExportTask.batch_id == batch_id)
                           .order_by(ExportTask.case_no, ExportTask.content_type)))


def list_export_slots(db: Session, task_id: str) -> list[dict[str, Any]]:
    batches = list(db.scalars(select(UploadBatch.id).where(UploadBatch.task_id == task_id)))
    if not batches:
        return []
    rows = list(db.scalars(select(ExportTask).where(ExportTask.batch_id.in_(batches))
                           .order_by(ExportTask.created_at, ExportTask.id)))
    return [{
        "id": row.id, "batch_id": row.batch_id, "case_no": row.case_no,
        "content_type": row.content_type, "status": row.status,
        "external_task_id": row.external_task_id, "case_export_status": row.case_export_status,
        "zip_path": row.zip_path, "sha256": row.sha256, "zip_size": row.zip_size,
        "created_at": row.created_at,
    } for row in rows]


def _test_only(*, live_execution: bool = False) -> None:
    enabled = get_platform_config().get("security", {}).get("idp_api_enabled")
    if enabled is not (True if live_execution else False):
        raise ExportPlanConflict("Export executor mode does not match API safety switch")


def _slot(db: Session, slot_id: str) -> ExportTask:
    slot = db.get(ExportTask, slot_id)
    if slot is None:
        raise ExportPlanConflict("Export slot not found")
    if slot.content_type not in {kind.value for kind in TYPES}:
        raise ExportPlanConflict("Legacy export slot is not a Phase 10 export")
    _, cases = _ready(db, slot.batch_id)
    if slot.case_no not in {case.case_no for case in cases}:
        raise ExportPlanConflict("Only completed cases may be exported")
    return slot


def run_injected_export(
    db: Session, slot_id: str, *, adapter: Any,
    allow_injected_execution: bool = False, live_execution: bool = False,
) -> ExportReceipt | None:
    """One export POST with in-memory ephemeral receipt; unknown is never retried."""
    if not allow_injected_execution:
        raise ExportPlanConflict("Export execution is disabled")
    _test_only(live_execution=live_execution)
    slot = _slot(db, slot_id)
    if slot.status != ExportState.PLANNED:
        raise ExportPlanConflict("Export already requested; blind retry prohibited")
    mark_requesting(db, slot)
    try:
        receipt = adapter.export(case_nos=(slot.case_no,),
                                 content_type=ExportContent(slot.content_type))
        if not isinstance(receipt, ExportReceipt):
            raise ValueError("Unexpected export receipt")
        if (receipt.content_type.value != slot.content_type
                or (receipt.cases and {row.case_no for row in receipt.cases} != {slot.case_no})
                or (receipt.status == "SUCCEEDED" and len(receipt.cases) != 1)):
            raise ValueError("Export receipt conflicts with reserved slot")
        # A pending/failed export is an acknowledged response, not an unknown
        # network result. Preserve its task ID for manual reconciliation.
        mark_receipt(db, slot, receipt)
        return receipt
    except Exception as exc:
        # A POST may have reached the server. Record a safe error code, not the
        # response body, URL, bearer token, or a potentially sensitive message.
        code = safe_exception_code(exc)
        mark_request_unknown(db, slot)
        log_export_issue(db, slot_id=slot.id, code=code)
        return None


def archive_injected_export(
    db: Session, slot_id: str, *, receipt: ExportReceipt, downloader: Any,
    allow_injected_execution: bool = False, workspace: Path | None = None,
    max_bytes: int = 2 * 1024**3, live_execution: bool = False,
) -> dict[str, Any]:
    """Download and verify the receipt's ZIP in the local C workspace, once."""
    if not allow_injected_execution:
        raise ExportPlanConflict("ZIP download is disabled")
    _test_only(live_execution=live_execution)
    slot = _slot(db, slot_id)
    if (slot.status != ExportState.ACKNOWLEDGED or
            slot.external_task_id != receipt.export_task_id or
            slot.content_type != receipt.content_type.value or
            slot.case_no not in receipt.successful_cases or
            slot.expire_at_ms != receipt.expire_at_ms):
        raise ExportPlanConflict("Receipt does not match acknowledged export slot")
    if receipt.status != "SUCCEEDED":
        raise ExportPlanConflict("Receipt is not successful")
    root = (workspace or WORKSPACE).resolve()
    # Only C's workspace is writable here; tests pass isolated workspaces by
    # explicitly injecting the root along with a fake downloader.
    if workspace is not None and not root.is_dir():
        raise ExportPlanConflict("Injected workspace must already exist")
    try:
        archived = archive_export(receipt=receipt, downloader=downloader,
                                  workspace=root, max_bytes=max_bytes)
        destination = root / PurePosixPath(archived.zip_relative_path)
        with zipfile.ZipFile(destination) as zip_file:
            bad = zip_file.testzip()
            if bad is not None:
                raise ExportArchiveError("Downloaded ZIP CRC integrity check failed")
        digest = sha256(destination.read_bytes()).hexdigest()
        if digest != archived.sha256:
            raise ExportArchiveError("Downloader-provided ZIP digest mismatch")
        mark_downloaded(db, slot, relative_path=archived.zip_relative_path, sha256=digest)
        slot.zip_size = archived.size
        db.commit()
        mark_verified(db, slot)
        return {
            "id": slot.id, "status": slot.status,
            "zip_path": archived.zip_relative_path,
            "sha256": digest, "zip_size": archived.size,
            "file_count": len(archived.extracted_relative_paths),
        }
    except Exception as exc:
        # Preserve failure category without ever replaying the export POST.
        code = "EMPTY_ZIP" if isinstance(exc, ExportArchiveError) and "no files" in str(exc) else (
            "ZIP_INVALID" if isinstance(exc, (ExportArchiveError, zipfile.BadZipFile)) else
            safe_exception_code(exc)
        )
        log_export_issue(db, slot_id=slot.id, code=code)
        # Keep original bytes for forensics and do not replay unknown/non-idempotent export.
        if slot.status == ExportState.ACKNOWLEDGED:
            slot.status = ExportState.FAILED
            slot.updated_at = utcnow()
            db.commit()
        raise ExportPlanConflict("ZIP download/validation failed") from None
