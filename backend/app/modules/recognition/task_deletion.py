"""Delete only local recognition-task records. Never call IDP or touch source files."""
from __future__ import annotations

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.phase2 import (
    RecognitionTask, RecognitionItem, RecognitionException, Bill, BillAnnotation,
    BillArtifact, BillArtifactFile, BillTableRowEvent, BillTableRowRelation,
    BillClassificationEvent,
)
from app.models.phase10 import RecognitionDraft
from app.models.phase11_schedule import LiveTaskSchedule
from app.models.worker_job import OperationLog, WorkerJob, utcnow
from app.core.logging_config import emit_event
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_orchestrator import UploadBatchItem
from app.modules.recognition.case_polling import CasePollState, CaseRecord, CasePollEvent
from app.modules.recognition.export_state import ExportTask, ExportState


class TaskDeleteConflict(ValueError):
    pass


def delete_local_task(db: Session, task_id: str) -> dict:
    """Single transaction, fail closed on live leases and human annotations.

    Unknown/remote work is not cancelled. Keep a durable, minimal reconciliation
    trail in operation_logs before deleting local scheduling records.
    """
    task = db.get(RecognitionTask, task_id)
    if task is None:
        raise LookupError("Task not found")
    schedule = db.scalar(select(LiveTaskSchedule).where(LiveTaskSchedule.task_id == task_id))
    if schedule is not None:
        if schedule.lease_owner is not None:
            raise TaskDeleteConflict("A scheduler step is in flight; wait until the lease is released")
        if schedule.status == "RUNNING":
            raise TaskDeleteConflict("Pause the task before deletion")
    # Serialize with the scheduler lease claim before reading/deleting children.
    # A competing scheduler cannot turn this paused row into RUNNING mid-delete.
    if schedule is not None:
        reserved = db.execute(update(LiveTaskSchedule).where(
            LiveTaskSchedule.id == schedule.id,
            LiveTaskSchedule.lease_owner.is_(None),
            LiveTaskSchedule.status != "RUNNING",
        ).values(status="PAUSED" if schedule.status == "PAUSED" else schedule.status,
                 updated_at=utcnow())).rowcount
        if reserved != 1:
            db.rollback()
            raise TaskDeleteConflict("Task scheduler state changed; retry after pausing")
    if db.scalar(select(WorkerJob.id).where(
        WorkerJob.entity_id == task_id, WorkerJob.status == "RUNNING"
    ).limit(1)) is not None:
        db.rollback()
        raise TaskDeleteConflict("Task worker is still running")

    items = list(db.scalars(select(RecognitionItem.id).where(RecognitionItem.task_id == task_id)))
    bills = list(db.scalars(select(Bill.id).where(Bill.item_id.in_(items)))) if items else []
    if bills and db.scalar(select(BillAnnotation.id).where(
        BillAnnotation.bill_id.in_(bills)
    ).limit(1)) is not None:
        raise TaskDeleteConflict("Task contains saved standard answers; deletion is blocked to protect annotations")
    if bills and db.scalar(select(Bill.id).where(
        Bill.id.in_(bills), Bill.annotation_state == "ANNOTATED"
    ).limit(1)) is not None:
        raise TaskDeleteConflict("Task contains annotated bills; deletion is blocked")
    # Immutable reports may refer to a bill without a foreign key. Never
    # destroy a bill that has been used as evidence for an evaluation.
    if bills:
        from app.models.phase2 import QualityIssueBillLink
        if db.scalar(select(QualityIssueBillLink.id).where(
            QualityIssueBillLink.snapshot_bill_id.in_(bills)
        ).limit(1)) is not None:
            raise TaskDeleteConflict("Task contains referenced quality evidence; deletion is blocked")

    batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task_id)))
    batch_ids = [b.id for b in batches]
    slot_ids = list(db.scalars(select(ExportTask.id).where(
        ExportTask.batch_id.in_(batch_ids)
    ))) if batch_ids else []
    case_ids = list(db.scalars(select(CaseRecord.id).where(
        CaseRecord.batch_id.in_(batch_ids)
    ))) if batch_ids else []

    # Preserve reconciliable details without storing credentials or customer data.
    unknown_uploads = [b for b in batches if b.status in {
        UploadState.SENDING, UploadState.UPLOAD_UNKNOWN
    }]
    pending_remote = [b for b in batches if b.status == UploadState.UPLOADED]
    open_exports = list(db.scalars(select(ExportTask).where(
        ExportTask.id.in_(slot_ids),
        ExportTask.status.in_((ExportState.REQUESTING, ExportState.REQUEST_UNKNOWN,
                              ExportState.ACKNOWLEDGED, ExportState.DOWNLOADED)),
    ))) if slot_ids else []
    for batch in unknown_uploads:
        db.add(OperationLog(entity_type="deleted_upload", entity_id=batch.id,
                            action="needs_remote_check", result=batch.status))
    for batch in batches:
        db.add(OperationLog(entity_type="deleted_task_batch", entity_id=task_id,
                            action="batch_reference", result=batch.id))
    for batch in pending_remote:
        db.add(OperationLog(entity_type="deleted_upload", entity_id=batch.id,
                            action="remote_not_cancelled", result="UPLOADED"))
    # Preserve exact remote batch number in bounded log chunks (max 40 chars).
    # IDs may be longer than the OperationLog.result field allows.
    for batch in batches:
        if batch.batch_no:
            for index, offset in enumerate(range(0, len(batch.batch_no), 40)):
                db.add(OperationLog(entity_type="deleted_upload", entity_id=batch.id,
                                    action=f"remote_batch_part{index}",
                                    result=batch.batch_no[offset:offset + 40]))
    for slot in open_exports:
        db.add(OperationLog(entity_type="deleted_export", entity_id=slot.id,
                            action="remote_not_cancelled", result=slot.status))
    db.add(OperationLog(entity_type="deleted_task", entity_id=task_id,
                        action="local_delete", result=("REVIEW_REQUIRED"
                        if unknown_uploads or pending_remote or open_exports else "OK")))

    # Existing diagnostics use indirect entity IDs. Delete them only after
    # copying reconciliation markers so no orphaned operational state remains.
    entity_ids_by_type = {
        "phase11_schedule": [task_id],
        "phase118_batch": batch_ids,
        "phase1118_batch": batch_ids,
        "phase119_upload": batch_ids,
        "phase119_export": slot_ids,
        "phase1118_case_wait": case_ids,
    }
    for kind, ids in entity_ids_by_type.items():
        if ids:
            db.execute(delete(OperationLog).where(
                OperationLog.entity_type == kind, OperationLog.entity_id.in_(ids)
            ))

    if batches:
        db.execute(delete(CasePollEvent).where(CasePollEvent.batch_id.in_(batch_ids)))
        db.execute(delete(CaseRecord).where(CaseRecord.batch_id.in_(batch_ids)))
        db.execute(delete(CasePollState).where(CasePollState.batch_id.in_(batch_ids)))
        db.execute(delete(ExportTask).where(ExportTask.batch_id.in_(batch_ids)))
        db.execute(delete(UploadBatchItem).where(UploadBatchItem.batch_id.in_(batch_ids)))
    if bills:
        for model in (BillClassificationEvent, BillTableRowEvent, BillTableRowRelation,
                      BillArtifactFile, BillArtifact):
            db.execute(delete(model).where(model.bill_id.in_(bills)))
    db.execute(delete(RecognitionException).where(RecognitionException.task_id == task_id))
    if bills:
        db.execute(delete(RecognitionException).where(RecognitionException.bill_id.in_(bills)))
        db.execute(delete(Bill).where(Bill.id.in_(bills)))
    if batches:
        db.execute(delete(UploadBatch).where(UploadBatch.task_id == task_id))
    # Jobs must not survive as runnable references to the deleted task.
    db.execute(delete(WorkerJob).where(WorkerJob.entity_id == task_id))
    if schedule is not None:
        db.delete(schedule)
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    draft_id = plan.draft_id if plan else None
    if plan:
        db.delete(plan)
    db.flush()
    db.execute(delete(RecognitionItem).where(RecognitionItem.task_id == task_id))
    db.delete(task)
    db.flush()
    if draft_id is not None and db.scalar(select(ApiTaskPlan.id).where(
        ApiTaskPlan.draft_id == draft_id
    ).limit(1)) is None:
        db.execute(delete(RecognitionDraft).where(RecognitionDraft.id == draft_id))
    result = {
        "task_id": task_id, "deleted_batches": len(batches),
        "deleted_items": len(items),
        "unknown_uploads": len(unknown_uploads),
        "remote_batches_not_cancelled": len(pending_remote),
        "remote_exports_not_cancelled": len(open_exports),
        "source_files_preserved": True, "standard_answers_preserved": True,
        "external_calls": 0,
    }
    db.commit()
    emit_event("task", "local_task_deleted", stage="delete", status="SUCCEEDED",
               task_id=task_id, file_count=len(batches))
    return result
