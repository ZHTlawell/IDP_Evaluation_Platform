"""Phase 11: explicit, fail-closed, single-step live IDP execution.

Never use this module as an auto-start worker. A caller explicitly selects the
task and action. All existing Phase 10 durable state transitions remain intact.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import get_platform_config
from app.integrations.idp.live_factory import build_live_operations, LiveIDPConfigurationError
from app.models.phase10 import ApiEnvironment
from app.models.phase2 import RecognitionTask
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.case_polling import (
    CasePollConflict, CasePollState,
    initialize_case_polling, recover_interrupted_poll, poll_injected_cases,
)
from app.modules.recognition.export_orchestrator import (
    ExportPlanConflict, archive_injected_export,
    run_injected_export,
)
from app.modules.recognition.export_state import ExportState, ExportTask
from app.modules.recognition.upload_orchestrator import (
    UploadPlanError, list_upload_batches,
)
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.api_artifact_import import import_verified_batch


class LiveExecutionConflict(ValueError):
    """Safe status message; never embed credentials, URLs with signatures or response bodies."""


def _context(db: Session, task_id: str) -> tuple[ApiTaskPlan, dict, Any]:
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
    task = db.get(RecognitionTask, task_id)
    if plan is None or task is None or task.mode != "API":
        raise LiveExecutionConflict("API task not found")
    try:
        snapshot = json.loads(plan.snapshot_json)
        code = snapshot["environment_code"]
        frozen_url = snapshot["environment_url"]
        if not isinstance(code, str) or not isinstance(frozen_url, str):
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise LiveExecutionConflict("Invalid task environment snapshot") from None
    row = db.get(ApiEnvironment, code)
    if row is None or not row.enabled or row.base_url.rstrip("/") != frozen_url.rstrip("/"):
        raise LiveExecutionConflict("Environment endpoint changed since task preparation")
    try:
        adapter = build_live_operations(db, code)
    except (LiveIDPConfigurationError, ValueError, KeyError):
        raise LiveExecutionConflict("Real API is disabled or environment credentials/policy are invalid") from None
    if adapter.base.rstrip("/") != frozen_url.rstrip("/"):
        raise LiveExecutionConflict("Task endpoint does not match configured API client")
    return plan, snapshot, adapter


def _batch(db: Session, task_id: str, batch_id: str) -> UploadBatch:
    row = db.get(UploadBatch, batch_id)
    if row is None or row.task_id != task_id:
        raise LiveExecutionConflict("Upload batch does not belong to this task")
    return row


def _slot(db: Session, task_id: str, slot_id: str) -> ExportTask:
    row = db.get(ExportTask, slot_id)
    if row is None:
        raise LiveExecutionConflict("Export slot not found")
    _batch(db, task_id, row.batch_id)
    return row


def live_preflight(db: Session, task_id: str) -> dict[str, Any]:
    """Read-only preflight. Never reads source bytes or makes HTTP calls."""
    plan, snap, adapter = _context(db, task_id)
    batches = list_upload_batches(db, task_id)
    return {
        "task_id": task_id,
        "status": plan.status,
        "environment_code": snap["environment_code"],
        "endpoint_host": urlsplit(adapter.base).hostname,
        "file_count": len(snap.get("source_file_ids", [])),
        "batches": len(batches),
        "ready_to_upload": sum(row["status"] == UploadState.INTENT for row in batches),
        "unknown_uploads": sum(row["status"] in {UploadState.UPLOAD_UNKNOWN, UploadState.SENDING} for row in batches),
        "external_calls": 0,
        "automatic_upload": False,
    }


def live_upload_one(db: Session, task_id: str, batch_id: str) -> dict[str, Any]:
    """Explicit one-batch upload, with durable SENDING/UNKNOWN protection."""
    _batch(db, task_id, batch_id)
    _, _, adapter = _context(db, task_id)
    # Reuse the Phase 10 carefully audited upload transaction semantics;
    # only its injected-test check is replaced by an explicit live switch.
    from app.modules.recognition.upload_orchestrator import run_live_upload_batch
    try:
        return run_live_upload_batch(db, batch_id, adapter=adapter)
    except UploadPlanError:
        raise LiveExecutionConflict("Upload precheck failed; inspect batch state") from None


def live_poll_one(db: Session, task_id: str, batch_id: str) -> dict[str, Any]:
    batch = _batch(db, task_id, batch_id)
    if batch.status != UploadState.UPLOADED:
        raise LiveExecutionConflict("Poll requires confirmed uploaded batch")
    _, snapshot, adapter = _context(db, task_id)
    current = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch_id))
    if current is None:
        initialize_case_polling(db, batch_id, interval_seconds=snapshot.get("poll_interval_seconds",10),
                                max_attempts=snapshot.get("max_poll_attempts",360))
    elif current.status == "POLLING":
        return recover_interrupted_poll(db, batch_id)
    try:
        return poll_injected_cases(db, batch_id, adapter=adapter,
                                   allow_injected_execution=True, live_execution=True)
    except CasePollConflict:
        raise LiveExecutionConflict("Polling is not due, or batch needs review") from None


def live_export_one(db: Session, task_id: str, slot_id: str) -> dict[str, Any]:
    """Exactly one export POST + signed ZIP download, no network retry."""
    slot = _slot(db, task_id, slot_id)
    _, _, adapter = _context(db, task_id)
    if slot.status != ExportState.PLANNED:
        raise LiveExecutionConflict("Export slot already started; never replay POST")
    receipt = run_injected_export(db, slot_id, adapter=adapter,
                                  allow_injected_execution=True, live_execution=True)
    if receipt is None:
        return {"slot_id": slot_id, "status": "REQUEST_UNKNOWN", "next_action": "MANUAL_RECONCILIATION"}
    if receipt.status != "SUCCEEDED":
        return {"slot_id": slot_id, "status": db.get(ExportTask, slot_id).status,
                "next_action": "MANUAL_RECONCILIATION"}
    try:
        return archive_injected_export(
            db, slot_id, receipt=receipt, downloader=adapter.transport,
            allow_injected_execution=True, live_execution=True,
            max_bytes=int(get_platform_config()["idp"]["download_max_bytes"]),
        )
    except ExportPlanConflict:
        return {"slot_id": slot_id, "status": db.get(ExportTask, slot_id).status,
                "next_action": "MANUAL_RECONCILIATION_OR_ARCHIVE_REVIEW"}


def live_import_one(db: Session, task_id: str, batch_id: str) -> dict[str, Any]:
    _batch(db, task_id, batch_id)
    # No network or source-drive access; only verified local immutable archives.
    return import_verified_batch(db, batch_id)
