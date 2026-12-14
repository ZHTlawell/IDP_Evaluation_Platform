"""Effective local scheduling terminal state for mixed case batches.

A locally skipped WAITING case is NOT a remotely completed or cancelled case.
This projection controls the *local upload window only*. No remote cancellation,
source file status, or case status is inferred.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.recognition.case_polling import CasePollState, CaseRecord, waiting_skips
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_orchestrator import UploadBatchItem
from app.models.phase2 import RecognitionItem

_REMOTE_TERMINAL = frozenset({"COMPLETED", "EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED"})


def locally_settled(db: Session, batch_id: str) -> bool:
    """True only after successful polling proves all known cases terminal or skipped.

    Fail closed for unknown case count, failed GET, or nonterminal PROCESSING.
    A timeout applies to an observed case, not to individual files inside it.
    """
    batch = db.get(UploadBatch, batch_id)
    if not batch or batch.status != UploadState.UPLOADED:
        return False
    state = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    if state is None or state.aggregation_status != "COMPLETED":
        return False
    if state.status not in {"WAITING", "READY_FOR_EXPORT", "TIMED_OUT", "NEEDS_REVIEW"}:
        return False
    if state.last_error_code or not state.last_checked_at:
        return False
    cases = list(db.scalars(select(CaseRecord).where(CaseRecord.batch_id == batch_id)))
    if not cases:
        return False
    skipped = waiting_skips(db, cases)
    if all(record.case_status in _REMOTE_TERMINAL for record in cases):
        return True
    if not skipped or not all(
        record.case_status in _REMOTE_TERMINAL
        or (record.case_status == "WAITING" and record.id in skipped)
        for record in cases
    ):
        return False
    items = list(db.scalars(
        select(RecognitionItem)
        .join(UploadBatchItem, UploadBatchItem.item_id == RecognitionItem.id)
        .where(UploadBatchItem.batch_id == batch_id)
    ))
    return bool(items) and all(
        item.status in {"EXPORTS_IMPORTED", "NEEDS_REVIEW"} for item in items
    )
