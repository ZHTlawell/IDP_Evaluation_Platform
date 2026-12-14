"""Durable upload capacity: count uncertain or remotely unfinished batches."""
from sqlalchemy import select, func, or_, and_, update, case
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.case_polling import CasePollState, CaseRecord
from app.modules.recognition.upload_state import UploadBatch, UploadState, UploadStateConflict
from app.models.worker_job import utcnow
from app.models.phase2 import RecognitionItem
from app.modules.recognition.upload_orchestrator import UploadBatchItem

class CapacityUnavailable(UploadStateConflict):
    pass

MAX_ACTIVE_BATCHES = 5
REMOTE_TERMINAL = ("COMPLETED", "EXCEPTION", "FAILED", "ERROR", "CANCELLED", "CANCELED")

def active_query(environment):
    # Count uploads whose local unit of work is not safely settled.
    # A skipped WAITING case never means IDP stopped remote work.
    from app.modules.recognition.case_polling import WAIT_ENTITY
    from app.models.worker_job import OperationLog

    # A WAITING timeout is valid only if it is the latest WAITING event for
    # that case and has not been superseded by a reset/re-entry.
    latest_event = (
        select(OperationLog.action)
        .where(OperationLog.entity_type == WAIT_ENTITY,
               OperationLog.entity_id == CaseRecord.id,
               OperationLog.action.in_(("wait_started", "wait_reset", "waiting_timeout")))
        .order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
        .limit(1).correlate(CaseRecord).scalar_subquery()
    )
    locally_terminal = or_(
        CaseRecord.case_status.in_(REMOTE_TERMINAL),
        and_(CaseRecord.case_status == "WAITING", latest_event == "waiting_timeout"),
    )
    nonterminal = select(CaseRecord.id).where(
        CaseRecord.batch_id == UploadBatch.id,
        ~locally_terminal
    ).correlate(UploadBatch).exists()
    has_cases = select(CaseRecord.id).where(
        CaseRecord.batch_id == UploadBatch.id
    ).correlate(UploadBatch).exists()
    # Normally COMPLETED cases free capacity as before. A skipped WAITING case
    # can free capacity only after every uploaded source file has reached a
    # terminal *local import/review* state. The case endpoint does not expose
    # individual file statuses, so a single timed-out case must never stand
    # in for unfinished files within that case.
    unfinished_source = (
        select(UploadBatchItem.id)
        .join(RecognitionItem, RecognitionItem.id == UploadBatchItem.item_id)
        .where(UploadBatchItem.batch_id == UploadBatch.id,
               RecognitionItem.status.not_in(("EXPORTS_IMPORTED", "NEEDS_REVIEW")))
        .correlate(UploadBatch).exists()
    )
    has_source = select(UploadBatchItem.id).where(
        UploadBatchItem.batch_id == UploadBatch.id
    ).correlate(UploadBatch).exists()
    waiting_skipped = select(CaseRecord.id).where(
        CaseRecord.batch_id == UploadBatch.id,
        CaseRecord.case_status == "WAITING",
        latest_event == "waiting_timeout"
    ).correlate(UploadBatch).exists()
    all_remote_terminal = select(CaseRecord.id).where(
        CaseRecord.batch_id == UploadBatch.id,
        CaseRecord.case_status.not_in(REMOTE_TERMINAL)
    ).correlate(UploadBatch).exists()
    terminal = select(CasePollState.id).where(
        CasePollState.batch_id == UploadBatch.id,
        CasePollState.aggregation_status == "COMPLETED",
        has_cases,
        or_(
            ~all_remote_terminal,
            and_(CasePollState.status.in_(("WAITING", "TIMED_OUT", "NEEDS_REVIEW")),
                 CasePollState.last_checked_at.is_not(None),
                 CasePollState.last_error_code.is_(None),
                 ~nonterminal, waiting_skipped,
                 has_source, ~unfinished_source)
        )
    ).correlate(UploadBatch).exists()
    # A confirmed aggregation failure is terminal even when no cases were created.
    # A successful status query exhausting the aggregation wait budget is a
    # local scheduling timeout, not an assertion of remote cancellation.
    # Even if some remote case rows exist, the *local* concurrency slot may be
    # reclaimed after the configured polling budget expires. Keep case records
    # intact: any later remote completion requires explicit reconciliation.
    aggregation_stopped = select(CasePollState.id).where(
        CasePollState.batch_id == UploadBatch.id,
        CasePollState.last_checked_at.is_not(None),
        CasePollState.last_error_code.is_(None),
        or_(CasePollState.aggregation_status.in_(REMOTE_TERMINAL[1:]),
            and_(CasePollState.status == "TIMED_OUT",
                 CasePollState.aggregation_status.is_not(None),
                 CasePollState.aggregation_status != "COMPLETED"))
    ).correlate(UploadBatch).exists()
    # A single-source batch with a confirmed WAITING timeout has no other
    # source file to protect. Keep mixed/multi-source safeguards unchanged.
    source_count = select(func.count(UploadBatchItem.id)).where(
        UploadBatchItem.batch_id == UploadBatch.id
    ).correlate(UploadBatch).scalar_subquery()
    single_wait_stopped = select(CasePollState.id).where(
        CasePollState.batch_id == UploadBatch.id,
        CasePollState.status == "TIMED_OUT",
        CasePollState.aggregation_status == "COMPLETED",
        CasePollState.last_checked_at.is_not(None),
        CasePollState.last_error_code.is_(None),
        source_count == 1, waiting_skipped, ~nonterminal,
    ).correlate(UploadBatch).exists()
    terminal = or_(terminal, aggregation_stopped, single_wait_stopped)
    env = func.json_extract(ApiTaskPlan.snapshot_json, "$.environment_code")
    return (select(UploadBatch.id)
            .join(ApiTaskPlan, ApiTaskPlan.task_id == UploadBatch.task_id)
            .where(or_(env == environment, env.is_(None)),
                or_(UploadBatch.status.in_([UploadState.SENDING, UploadState.UPLOAD_UNKNOWN]),
                    and_(UploadBatch.status == UploadState.UPLOADED, ~terminal))))

def environment_for(db, task_id):
    value = db.scalar(select(func.json_extract(ApiTaskPlan.snapshot_json,"$.environment_code"))
                      .where(ApiTaskPlan.task_id == task_id))
    if not value:
        raise UploadStateConflict("Missing environment for upload window")
    return value

def active_count(db, task_id):
    return db.scalar(select(func.count()).select_from(active_query(environment_for(db, task_id)).subquery())) or 0

def configured_limit_expr():
    value = func.json_extract(ApiTaskPlan.snapshot_json, "$.max_active_batches")
    return case((and_(func.json_type(ApiTaskPlan.snapshot_json, "$.max_active_batches") == "integer",
                      value >= 1, value <= MAX_ACTIVE_BATCHES), value), else_=MAX_ACTIVE_BATCHES)


def effective_limit_query(env, task_id):
    active_tasks = select(UploadBatch.task_id).where(UploadBatch.id.in_(active_query(env)))
    return select(func.coalesce(func.min(configured_limit_expr()), MAX_ACTIVE_BATCHES)).where(
        or_(ApiTaskPlan.task_id == task_id, ApiTaskPlan.task_id.in_(active_tasks)))


def effective_limit(db, task_id):
    return int(db.scalar(effective_limit_query(environment_for(db, task_id), task_id)))


def reserve_upload(db, batch):
    # The capacity check and SENDING transition are one SQL write statement.
    # SQLite serializes writes; a competing caller cannot reserve the same slot.
    env = environment_for(db,batch.task_id)
    batch_id = batch.id
    count = select(func.count()).select_from(active_query(env).subquery()).scalar_subquery()
    claimed = db.execute(update(UploadBatch).where(
        UploadBatch.id == batch_id, UploadBatch.status == UploadState.INTENT,
        count < effective_limit_query(env, batch.task_id).scalar_subquery()
    ).values(status=UploadState.SENDING, updated_at=utcnow()).execution_options(synchronize_session=False)).rowcount
    if claimed != 1:
        db.rollback()
        raise CapacityUnavailable("Upload capacity full or batch no longer INTENT")
    db.commit()
    db.refresh(batch)
