"""Phase 10 manually configured catalog and validated, non-executing task drafts."""
from __future__ import annotations

import json
import re
from datetime import date
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core.database import get_session
from app.core.settings import get_platform_config
from app.core.credential_vault import protect_api_key, CredentialVaultError
from app.integrations.idp.transport import RequestsTransport
from app.integrations.idp.connectivity import probe_idp_tls
from app.models.phase2 import Dataset, SourceFile
from app.models.phase10 import (
    BillTypeDefinition, BusinessScene, SceneBillType, ApiEnvironment,
    SceneEnvironment, RecognitionDraft, BillTypeScenePreference,
)
from app.models.worker_job import utcnow
from app.modules.recognition.api_task_plan import ApiTaskPlan, PlanConflict, prepare_api_task
from app.modules.recognition.upload_orchestrator import UploadPlanError, plan_upload_batches, list_upload_batches
from app.modules.recognition.case_polling import CasePollConflict, CasePollState, CasePollEvent, initialize_case_polling, case_poll_progress, recover_interrupted_poll
from app.modules.recognition.export_orchestrator import ExportPlanConflict, prepare_export_slots, list_export_slots
from app.modules.recognition.api_artifact_import import ApiArtifactImportError, import_verified_batch
from app.modules.recognition.scene_routing import (bindings, reconcile_scene_links, assign_default, resolve_file_routes, RoutingConflict)

router = APIRouter(prefix="/api/v1/phase10", tags=["Phase 10 manual configuration"])
ENV_CODES = {"TEST", "SAAS"}
CREDENTIAL_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{2,99}$")
SCENE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


class BillTypeInput(BaseModel):
    code: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=500)
    enabled: bool = True


class EnvironmentInput(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=500)
    credential_env_var: str | None = Field(default=None, max_length=100)
    api_key: str | None = Field(default=None, max_length=4096)
    enabled: bool = True


class SceneInput(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=500)
    enabled: bool = True
    bill_type_codes: list[str] = Field(min_length=1)
    environment_scene_ids: dict[str, str] = Field(min_length=1)


class DraftInput(BaseModel):
    dataset_id: UUID
    recognition_date: date
    scene_id: UUID
    environment_code: str
    source_file_ids: list[UUID] | None = None
    auto_route: bool = False
    file_scene_overrides: dict[str, str] = Field(default_factory=dict)
    file_bill_types: dict[str, str] = Field(default_factory=dict)
    batch_size: int = Field(default=1, ge=1, le=10)
    concurrency: int = Field(default=1, ge=1, le=5)
    max_active_batches: int = Field(default=5, ge=1, le=20)
    wait_timeout_seconds: int = Field(default=30, ge=1, le=3600)
    poll_interval_seconds: int = Field(default=10, ge=1, le=3600)
    max_poll_attempts: int = Field(default=360, ge=1, le=10000)
    case_aggregation: bool = False
    export_types: list[str] = Field(default_factory=lambda: ["PREPROCESSED", "VERIFICATION_RESULTS"])


def _conflict(exc: IntegrityError):
    raise HTTPException(409, "Duplicate code/name or referenced record") from exc


def _bill_type(row: BillTypeDefinition):
    return {"code": row.code, "name": row.name, "description": row.description,
            "enabled": row.enabled, "created_at": row.created_at}


def _environment(row: ApiEnvironment):
    return {"code": row.code, "name": row.name, "base_url": row.base_url,
            "credential_env_var": row.credential_env_var or None,
            "api_key_configured": row.credential_ciphertext is not None,
            "credential_source": "local" if row.credential_ciphertext is not None else "environment",
            "enabled": row.enabled}


def _scene(db: Session, row: BusinessScene):
    types = db.scalars(select(SceneBillType.bill_type_code).where(SceneBillType.scene_id == row.id)).all()
    envs = db.scalars(select(SceneEnvironment).where(SceneEnvironment.scene_id == row.id)).all()
    return {"id": row.id, "name": row.name, "description": row.description,
            "enabled": row.enabled, "version": row.version, "created_at": row.created_at,
            "bill_type_codes": sorted(types),
            "environment_scene_ids": {e.environment_code: e.remote_scene_id for e in envs}}


@router.get("/bill-types")
def list_bill_types(db: Session = Depends(get_session)):
    rows = db.scalars(select(BillTypeDefinition).order_by(BillTypeDefinition.code)).all()
    return {"data": {"items": [_bill_type(row) for row in rows], "total": len(rows)}}


@router.post("/bill-types", status_code=201)
def create_bill_type(body: BillTypeInput, db: Session = Depends(get_session)):
    code = body.code.strip().upper()
    if not code or not body.name.strip():
        raise HTTPException(422, "Bill type code and name are required")
    if db.get(BillTypeDefinition, code):
        raise HTTPException(409, "Bill type code already exists")
    row = BillTypeDefinition(code=code, name=body.name.strip(),
                             description=body.description.strip(), enabled=body.enabled)
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _conflict(exc)
    return {"data": _bill_type(row)}


@router.put("/bill-types/{code}")
def update_bill_type(code: str, body: BillTypeInput, db: Session = Depends(get_session)):
    row = db.get(BillTypeDefinition, code)
    if row is None:
        raise HTTPException(404, "Bill type not found")
    if body.code.strip().upper() != row.code:
        raise HTTPException(422, "Bill type code is immutable")
    if not body.name.strip():
        raise HTTPException(422, "Bill type name is required")
    row.name = body.name.strip()
    row.description = body.description.strip()
    row.enabled = body.enabled
    row.updated_at = utcnow()
    db.commit()
    return {"data": _bill_type(row)}


def _validate_environment(body: EnvironmentInput):
    code = body.code.strip().upper()
    if code not in ENV_CODES:
        raise HTTPException(422, "Environment code must be TEST or SAAS")
    parsed = urlsplit(body.base_url.strip())
    if parsed.username or parsed.password or parsed.query or parsed.fragment or not parsed.hostname:
        raise HTTPException(422, "Invalid environment URL; credentials/query are forbidden")
    security = get_platform_config()["security"]
    allowed = security.get("allowed_test_hosts", [])
    if code == "SAAS":
        if parsed.scheme != "https":
            raise HTTPException(422, "SAAS environment requires HTTPS")
    elif parsed.scheme != "https":
        if not (parsed.scheme == "http" and security.get("allow_test_http") is True
                and parsed.hostname in allowed):
            raise HTTPException(422, "TEST HTTP requires explicit host allowlist")
    credential = body.credential_env_var.strip() if body.credential_env_var else ""
    if credential and not CREDENTIAL_PATTERN.fullmatch(credential):
        raise HTTPException(422, "Credential reference must be an environment variable name")
    if body.api_key is not None and (not body.api_key.strip() or '\n' in body.api_key or '\r' in body.api_key):
        raise HTTPException(422, "Invalid API Key")
    if not credential and body.api_key is None:
        raise HTTPException(422, "API Key is required")
    if not body.name.strip():
        raise HTTPException(422, "Environment display name required")
    return code


@router.get("/environments")
def list_environments(db: Session = Depends(get_session)):
    rows = db.scalars(select(ApiEnvironment).order_by(ApiEnvironment.code)).all()
    return {"data": {"items": [_environment(row) for row in rows], "total": len(rows)}}


@router.post("/environments/{code}/test-connection")
def test_environment_connection(code: str, db: Session = Depends(get_session)):
    """Read-only, no-credential TLS probe to an already saved environment.

    Does not upload, retrieve cases, fetch signed exports or inspect X drive.
    This is a local-only administrative capability and never returns response
    content, remote addresses, secrets or raw exception strings.
    """
    from app.integrations.idp.live_factory import LiveIDPConfigurationError, build_live_operations
    if code.upper() not in ENV_CODES:
        raise HTTPException(404, "Unknown environment")
    row = db.get(ApiEnvironment, code.upper())
    if row is None or not row.enabled:
        raise HTTPException(404, "Environment not available")
    try:
        # Construct exactly as live tasks would, including TLS policy. No HTTP
        # calls occur in the factory.
        adapter = build_live_operations(db, code.upper())
        result = probe_idp_tls(adapter.base, adapter.transport)
    except LiveIDPConfigurationError as exc:
        # Safe, bounded error: never expose key or internal requests detail.
        raise HTTPException(409, str(exc)) from None
    return {"data": {"connected": result.ok, "http_status": result.status_code,
                     "error_code": result.error_code,
                     "duration_ms": result.duration_ms,
                     "tls_trust_mode": result.trust_mode,
                     "request_method": "GET", "external_calls": 1}}


@router.post("/environments", status_code=201)
def create_environment(body: EnvironmentInput, db: Session = Depends(get_session)):
    code = _validate_environment(body)
    if db.get(ApiEnvironment, code):
        raise HTTPException(409, "Environment already configured; edit it")
    row = ApiEnvironment(code=code, name=body.name.strip(),
                         base_url=body.base_url.strip().rstrip("/") + "/",
                         credential_env_var=(body.credential_env_var or '').strip(),
                         enabled=body.enabled)
    if body.api_key is not None:
        try:
            row.credential_ciphertext = protect_api_key(body.api_key)
        except CredentialVaultError:
            raise HTTPException(422, "Unable to protect API Key on this Windows user") from None
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _conflict(exc)
    return {"data": _environment(row)}


@router.put("/environments/{code}")
def update_environment(code: str, body: EnvironmentInput, db: Session = Depends(get_session)):
    row = db.get(ApiEnvironment, code.upper())
    if not row:
        raise HTTPException(404, "Environment not found")
    if body.api_key is None and not body.credential_env_var:
        # Editing metadata without supplying a new key must retain an existing
        # DPAPI credential or a legacy environment variable reference.
        if row.credential_ciphertext is None and not row.credential_env_var:
            raise HTTPException(422, "API Key is required")
        canonical = _validate_environment(body.model_copy(
            update={"credential_env_var": row.credential_env_var or "LOCAL_DPAPI_KEY"}
        ))
    else:
        canonical = _validate_environment(body)
    if canonical != row.code:
        raise HTTPException(422, "Environment code is immutable")
    row.name = body.name.strip()
    row.base_url = body.base_url.strip().rstrip("/") + "/"
    # Do not discard an existing legacy reference when the edit form omits it.
    if body.credential_env_var is not None:
        row.credential_env_var = body.credential_env_var.strip()
    if body.api_key is not None:
        try:
            row.credential_ciphertext = protect_api_key(body.api_key)
        except CredentialVaultError:
            raise HTTPException(422, "Unable to protect API Key on this Windows user") from None
    row.enabled = body.enabled
    row.updated_at = utcnow()
    db.commit()
    return {"data": _environment(row)}


def _validate_scene(body: SceneInput, db: Session):
    if not body.name.strip():
        raise HTTPException(422, "Scene name is required")
    codes = [code.strip().upper() for code in body.bill_type_codes]
    if any(not code for code in codes) or len(set(codes)) != len(codes) or len(codes) > 100:
        raise HTTPException(422, "Bill types must be nonempty and unique")
    for code in codes:
        row = db.get(BillTypeDefinition, code)
        if not row or not row.enabled:
            raise HTTPException(422, f"Bill type unavailable: {code}")
    scenes = {}
    for env_key, remote_id in body.environment_scene_ids.items():
        key = env_key.strip().upper()
        if key in scenes or key not in ENV_CODES or not SCENE_ID_PATTERN.fullmatch(remote_id.strip()):
            raise HTTPException(422, "Invalid or duplicate environment Scene ID")
        env = db.get(ApiEnvironment, key)
        if not env or not env.enabled:
            raise HTTPException(422, f"Environment unavailable: {key}")
        scenes[key] = remote_id.strip()
    return codes, scenes


@router.get("/scenes")
def list_scenes(db: Session = Depends(get_session)):
    rows = db.scalars(select(BusinessScene).order_by(BusinessScene.created_at)).all()
    return {"data": {"items": [_scene(db, row) for row in rows], "total": len(rows)}}


@router.post("/scenes", status_code=201)
def create_scene(body: SceneInput, db: Session = Depends(get_session)):
    codes, envs = _validate_scene(body, db)
    row = BusinessScene(name=body.name.strip(), description=body.description.strip(), enabled=body.enabled)
    db.add(row)
    db.flush()
    for code in codes:
        db.add(SceneBillType(scene_id=row.id, bill_type_code=code))
    for code, remote in envs.items():
        db.add(SceneEnvironment(scene_id=row.id, environment_code=code, remote_scene_id=remote))
    reconcile_scene_links(db, row.id, codes, envs)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _conflict(exc)
    return {"data": _scene(db, row)}


@router.put("/scenes/{scene_id}")
def update_scene(scene_id: UUID, body: SceneInput, db: Session = Depends(get_session)):
    row = db.get(BusinessScene, str(scene_id))
    if row is None:
        raise HTTPException(404, "Scene not found")
    codes, envs = _validate_scene(body, db)
    row.name = body.name.strip()
    row.description = body.description.strip()
    row.enabled = body.enabled
    row.version += 1
    row.updated_at = utcnow()
    for assoc in db.scalars(select(SceneBillType).where(SceneBillType.scene_id == row.id)).all():
        db.delete(assoc)
    for assoc in db.scalars(select(SceneEnvironment).where(SceneEnvironment.scene_id == row.id)).all():
        db.delete(assoc)
    db.flush()
    for code in codes:
        db.add(SceneBillType(scene_id=row.id, bill_type_code=code))
    for code, remote in envs.items():
        db.add(SceneEnvironment(scene_id=row.id, environment_code=code, remote_scene_id=remote))
    reconcile_scene_links(db, row.id, codes, envs)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        _conflict(exc)
    return {"data": _scene(db, row)}


@router.get("/drafts")
def list_drafts(db: Session = Depends(get_session)):
    rows = db.scalars(select(RecognitionDraft).order_by(RecognitionDraft.created_at.desc())).all()
    return {"data": {"items": [
        {"id": row.id, "dataset_id": row.dataset_id, "recognition_date": row.recognition_date,
         "status": row.status, "snapshot": json.loads(row.snapshot_json), "created_at": row.created_at}
        for row in rows], "total": len(rows)}}


@router.post("/drafts", status_code=201)
def create_draft(body: DraftInput, db: Session = Depends(get_session)):
    if set(body.export_types) != {"PREPROCESSED", "VERIFICATION_RESULTS"} or len(body.export_types) != 2:
        raise HTTPException(422, "Both image and JSON exports are required")
    dataset = db.get(Dataset, str(body.dataset_id))
    scene = db.get(BusinessScene, str(body.scene_id))
    env = db.get(ApiEnvironment, body.environment_code.upper())
    if not dataset or not env or (not scene and not body.auto_route):
        raise HTTPException(404, "Dataset, scene or environment not found")
    if not env.enabled or (not body.auto_route and not scene.enabled):
        raise HTTPException(409, "Inactive scene or environment")
    binding = None
    codes: list[str] = []
    if not body.auto_route:
        binding = db.scalar(select(SceneEnvironment).where(
            SceneEnvironment.scene_id == scene.id, SceneEnvironment.environment_code == env.code))
        if not binding:
            raise HTTPException(422, "Selected scene has no Scene ID for this environment")
        codes = list(db.scalars(select(SceneBillType.bill_type_code).where(SceneBillType.scene_id == scene.id)))
        if not codes or any(not db.get(BillTypeDefinition, code).enabled for code in codes):
            raise HTTPException(409, "Scene contains inactive or missing bill types")
    if dataset.source_kind == "CUSTOMER_X":
        from app.modules.data_source.customer_guard import customer_access_allowed, CustomerAccessDenied
        try:
            customer_access_allowed()
        except CustomerAccessDenied as exc:
            raise HTTPException(403, str(exc)) from exc
    files = list(db.scalars(select(SourceFile).where(SourceFile.dataset_id == dataset.id)))
    selected = {str(file_id) for file_id in body.source_file_ids} if body.source_file_ids is not None else None
    if selected is not None and (not selected or len(selected) != len(body.source_file_ids)):
        raise HTTPException(422, "Selected source file IDs must be unique and nonempty")
    if selected is not None and not selected.issubset({item.id for item in files}):
        raise HTTPException(422, "Source file does not belong to selected dataset")
    scope = [f for f in files if selected is None or f.id in selected]
    if not scope:
        raise HTTPException(422, "No source files have been scanned")
    if len(scope) > 10000:
        raise HTTPException(422, "Too many files for one draft")
    from app.models.phase2 import RecognitionItem
    existing = list(db.scalars(select(RecognitionItem.source_file_id).where(
        RecognitionItem.recognition_date == body.recognition_date.isoformat(),
        RecognitionItem.source_file_id.in_([f.id for f in scope]))))
    if existing:
        raise HTTPException(409, "Some files already scheduled for this recognition date")
    file_routes: list[dict] = []
    if body.auto_route:
        try:
            file_routes = resolve_file_routes(
                db, scope, env.code, body.file_scene_overrides, body.file_bill_types
            )
        except RoutingConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        scene = db.get(BusinessScene, file_routes[0]["scene_id"])
        binding = db.scalar(select(SceneEnvironment).where(
            SceneEnvironment.scene_id == scene.id, SceneEnvironment.environment_code == env.code))
        codes = sorted({route["bill_type_code"] for route in file_routes if route["bill_type_code"]})
    elif body.file_scene_overrides or body.file_bill_types:
        raise HTTPException(422, "File-specific routing requires automatic routing")
    snapshot = {
        "routing_mode": "AUTO" if body.auto_route else "MANUAL",
        "file_routes": sorted(file_routes, key=lambda route: route["source_file_id"]),
        "dataset_id": dataset.id, "dataset_name": dataset.name, "source_kind": dataset.source_kind,
        "recognition_date": body.recognition_date.isoformat(), "scene_id": scene.id,
        "scene_name": scene.name, "scene_version": scene.version,
        "bill_type_codes": sorted(codes), "environment_code": env.code,
        "environment_url": env.base_url, "credential_env_var": env.credential_env_var,
        "remote_scene_id": binding.remote_scene_id,
        "source_file_ids": sorted(f.id for f in scope),
        "file_manifest": [{"id": f.id, "relative_path": f.relative_path, "sha256": f.sha256, "size": f.size}
                          for f in sorted(scope, key=lambda r: r.relative_path)],
        "batch_size": body.batch_size, "concurrency": body.concurrency,
        "max_active_batches": body.max_active_batches, "wait_timeout_seconds": body.wait_timeout_seconds,
        "poll_interval_seconds": body.poll_interval_seconds, "max_poll_attempts": body.max_poll_attempts,
        "case_aggregation": body.case_aggregation, "export_types": sorted(body.export_types),
        "external_calls": 0, "upload_enabled": False,
    }
    draft = RecognitionDraft(dataset_id=dataset.id, recognition_date=body.recognition_date.isoformat(),
                             scene_id=scene.id, environment_code=env.code,
                             snapshot_json=json.dumps(snapshot, ensure_ascii=False, sort_keys=True))
    db.add(draft)
    db.commit()
    return {"data": {"id": draft.id, "status": draft.status, "snapshot": snapshot,
                     "external_calls": 0, "execution_enabled": False}}



@router.post("/drafts/{draft_id}/prepare", status_code=201)
def prepare_draft_as_api_task(draft_id: UUID, db: Session = Depends(get_session)):
    """Create an API task and reserve date/source records, without upload."""
    try:
        task, plan = prepare_api_task(db, str(draft_id))
    except PlanConflict as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"data": {
        "task_id": task.id, "draft_id": plan.draft_id,
        "status": plan.status, "mode": task.mode,
        "external_calls": 0, "upload_enabled": False,
    }}


@router.get("/api-tasks")
def list_prepared_api_tasks(db: Session = Depends(get_session)):
    plans = db.scalars(select(ApiTaskPlan).order_by(ApiTaskPlan.created_at.desc())).all()
    return {"data": {"items": [{
        "id": item.id, "draft_id": item.draft_id, "task_id": item.task_id,
        "status": item.status, "snapshot": json.loads(item.snapshot_json),
        "created_at": item.created_at, "external_calls": 0,
    } for item in plans], "total": len(plans)}}


@router.get("/api-tasks/{task_id}")
def get_prepared_api_task(task_id: UUID, db: Session = Depends(get_session)):
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == str(task_id)))
    if plan is None:
        raise HTTPException(404, "API task not found")
    from app.models.phase2 import RecognitionTask, RecognitionItem
    task = db.get(RecognitionTask, plan.task_id)
    items = db.scalars(select(RecognitionItem).where(RecognitionItem.task_id == plan.task_id)).all()
    return {"data": {
        "task_id": plan.task_id, "draft_id": plan.draft_id,
        "mode": task.mode, "status": plan.status, "snapshot": json.loads(plan.snapshot_json),
        "items": [{"id": item.id, "source_file_id": item.source_file_id,
                   "status": item.status, "scene_id": item.scene_id} for item in items],
        "external_calls": 0, "upload_enabled": False,
    }}



@router.post("/api-tasks/{task_id}/upload-batches/plan", status_code=201)
def create_upload_batch_intents(task_id: UUID, db: Session = Depends(get_session)):
    """Persist upload intent batches. No HTTP upload, no worker scheduling."""
    try:
        batches = plan_upload_batches(db, str(task_id))
    except UploadPlanError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"data": {"task_id": str(task_id), "items": batches, "total": len(batches),
                     "external_calls": 0, "execution_enabled": False}}


@router.get("/api-tasks/{task_id}/upload-batches")
def get_upload_batch_intents(task_id: UUID, db: Session = Depends(get_session)):
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == str(task_id)))
    if plan is None:
        raise HTTPException(404, "API task not found")
    batches = list_upload_batches(db, str(task_id))
    counts = {status: sum(1 for item in batches if item["status"] == status)
              for status in ("INTENT", "SENDING", "UPLOAD_UNKNOWN", "UPLOADED", "FAILED_PRE_SEND")}
    return {"data": {"task_id": str(task_id), "items": batches, "total": len(batches),
                     "counts": counts, "external_calls": 0, "execution_enabled": False}}



class CasePollSetupInput(BaseModel):
    interval_seconds: int = Field(default=10, ge=1, le=3600)
    max_attempts: int = Field(default=30, ge=1, le=10000)


@router.post("/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling", status_code=201)
def create_case_poll_checkpoint(
    task_id: UUID, batch_id: UUID, body: CasePollSetupInput,
    db: Session = Depends(get_session),
):
    from app.modules.recognition.upload_state import UploadBatch
    batch = db.get(UploadBatch, str(batch_id))
    if batch is None or batch.task_id != str(task_id):
        raise HTTPException(404, "Batch not found in task")
    try:
        initialize_case_polling(
            db, str(batch_id), interval_seconds=body.interval_seconds,
            max_attempts=body.max_attempts,
        )
    except CasePollConflict as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"data": {**case_poll_progress(db, str(batch_id)),
                     "external_calls": 0, "execution_enabled": False}}


@router.get("/api-tasks/{task_id}/case-polling")
def get_case_polling_progress(task_id: UUID, db: Session = Depends(get_session)):
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == str(task_id)))
    if plan is None:
        raise HTTPException(404, "API task not found")
    from app.modules.recognition.upload_state import UploadBatch
    batches = list(db.scalars(
        select(UploadBatch).where(UploadBatch.task_id == str(task_id))
        .order_by(UploadBatch.created_at, UploadBatch.id)
    ))
    progress = [case_poll_progress(db, batch.id) for batch in batches]
    return {"data": {
        "task_id": str(task_id), "items": progress, "total": len(progress),
        "batches_ready": sum(item["status"] == "READY_FOR_EXPORT" for item in progress),
        "batches_needing_review": sum(item["status"] in {"NEEDS_REVIEW", "TIMED_OUT", "QUERY_ERROR"}
                                      for item in progress),
        "cases_total": sum(item["total_cases"] for item in progress),
        "cases_completed": sum(item["completed_cases"] for item in progress),
        "external_calls": 0, "execution_enabled": False,
    }}


@router.get("/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling/events")
def get_case_poll_events(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    from app.modules.recognition.upload_state import UploadBatch
    batch = db.get(UploadBatch, str(batch_id))
    if batch is None or batch.task_id != str(task_id):
        raise HTTPException(404, "Batch not found in task")
    events = list(db.scalars(
        select(CasePollEvent).where(CasePollEvent.batch_id == str(batch_id))
        .order_by(CasePollEvent.attempt)
    ))
    return {"data": {"items": [{
        "attempt": item.attempt, "status": item.status,
        "aggregation_status": item.aggregation_status,
        "case_count": item.case_count,
        "completed_count": item.completed_count,
        "error_code": item.error_code, "created_at": item.created_at,
    } for item in events], "total": len(events)}}



@router.post("/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan", status_code=201)
def prepare_dual_export_slots(task_id: UUID, batch_id: UUID,
                              db: Session = Depends(get_session)):
    """Create PREPROCESSED and VERIFICATION_RESULTS export slots without IDP POST."""
    from app.modules.recognition.upload_state import UploadBatch
    batch = db.get(UploadBatch, str(batch_id))
    if not batch or batch.task_id != str(task_id):
        raise HTTPException(404, "Upload batch not found in task")
    try:
        slots = prepare_export_slots(db, str(batch_id))
    except ExportPlanConflict as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"data": {"task_id": str(task_id), "batch_id": str(batch_id),
                     "total": len(slots), "external_calls": 0,
                     "execution_enabled": False}}


@router.get("/api-tasks/{task_id}/export-slots")
def get_dual_export_slots(task_id: UUID, db: Session = Depends(get_session)):
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == str(task_id)))
    if plan is None:
        raise HTTPException(404, "API task not found")
    slots = list_export_slots(db, str(task_id))
    return {"data": {
        "task_id": str(task_id), "items": slots, "total": len(slots),
        "verified": sum(slot["status"] == "VERIFIED" for slot in slots),
        "unknown": sum(slot["status"] == "REQUEST_UNKNOWN" for slot in slots),
        "external_calls": 0, "execution_enabled": False,
    }}



@router.post("/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified", status_code=200)
def import_verified_exports(task_id: UUID, batch_id: UUID, db: Session = Depends(get_session)):
    """Import paired local verified ZIPs into existing API items, without external calls."""
    from app.modules.recognition.upload_state import UploadBatch
    batch = db.get(UploadBatch, str(batch_id))
    if batch is None or batch.task_id != str(task_id):
        raise HTTPException(404, "Upload batch not found in task")
    try:
        summary = import_verified_batch(db, str(batch_id))
    except (ApiArtifactImportError, ValueError, OSError) as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    return {"data": {**summary, "task_id": str(task_id), "batch_id": str(batch_id),
                     "external_calls": 0}}


@router.get("/api-tasks/{task_id}/import-status")
def read_verified_import_status(task_id: UUID, db: Session = Depends(get_session)):
    plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == str(task_id)))
    if plan is None:
        raise HTTPException(404, "API task not found")
    from app.models.phase2 import RecognitionItem, Bill, RecognitionException
    items = list(db.scalars(select(RecognitionItem).where(RecognitionItem.task_id == str(task_id))))
    counts = {item.id: db.scalar(select(func.count(Bill.id)).where(Bill.item_id == item.id))
              for item in items}
    issues = list(db.scalars(select(RecognitionException).where(
        RecognitionException.task_id == str(task_id),
        RecognitionException.stage == "API_ARTIFACT_IMPORT",
        RecognitionException.status == "OPEN",
    )))
    return {"data": {
        "task_id": str(task_id), "status": plan.status,
        "items_total": len(items),
        "items_imported": sum(item.status == "EXPORTS_IMPORTED" for item in items),
        "bills_total": sum(counts.values()),
        "issues_total": len(issues),
        "external_calls": 0,
    }}



class DefaultSceneInput(BaseModel):
    scene_id: UUID


@router.get("/scene-bindings")
def list_scene_bindings(bill_type_code: str | None = None, environment_code: str | None = None,
                        db: Session = Depends(get_session)):
    return {"data": {"items": bindings(db, bill_type_code, environment_code), "external_calls": 0}}


@router.put("/bill-types/{code}/environments/{environment_code}/default-scene")
def set_bill_default_scene(code: str, environment_code: str, body: DefaultSceneInput,
                           db: Session = Depends(get_session)):
    try:
        assigned=assign_default(db,code.upper(),environment_code.upper(),str(body.scene_id))
    except RoutingConflict as exc:
        db.rollback()
        raise HTTPException(409,str(exc)) from exc
    return {"data": assigned}


class RoutePreviewInput(BaseModel):
    dataset_id: UUID
    environment_code: str
    source_file_ids: list[UUID] | None = None
    file_scene_overrides: dict[str,str] = Field(default_factory=dict)
    file_bill_types: dict[str,str] = Field(default_factory=dict)


@router.post("/routes/preview")
def preview_scene_routes(body: RoutePreviewInput, db: Session = Depends(get_session)):
    dataset=db.get(Dataset,str(body.dataset_id))
    if dataset is None:
        raise HTTPException(404,"Dataset not found")
    if dataset.source_kind == "CUSTOMER_X":
        from app.modules.data_source.customer_guard import customer_access_allowed, CustomerAccessDenied
        try:
            customer_access_allowed()
        except CustomerAccessDenied as exc:
            raise HTTPException(403,str(exc)) from exc
    files=list(db.scalars(select(SourceFile).where(SourceFile.dataset_id==dataset.id)))
    selected=[str(x) for x in body.source_file_ids] if body.source_file_ids is not None else None
    if selected is not None and (not selected or len(set(selected))!=len(selected)
                                 or not set(selected).issubset({x.id for x in files})):
        raise HTTPException(422,"Invalid source file selection")
    chosen=[x for x in files if selected is None or x.id in selected]
    try:
        routes=resolve_file_routes(db, chosen, body.environment_code.upper(),body.file_scene_overrides,body.file_bill_types)
    except RoutingConflict as exc:
        raise HTTPException(409,str(exc)) from exc
    return {"data":{"items":routes,"total":len(routes),"external_calls":0}}
