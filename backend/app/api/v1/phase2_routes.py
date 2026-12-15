"""Phase 2 APIs, deliberately restricted to local synthetic staging and MOCK tasks."""
from __future__ import annotations
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.core.settings import get_platform_config
from app.core.logging_config import emit_event
from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem
from app.modules.data_source.service import SourceError, scan_dataset, source_directory, browse_source, local_directory
from app.modules.data_source.customer_guard import CustomerAccessDenied, customer_access_allowed, customer_directory
from app.modules.data_source.native_picker import choose_local_folder
from app.modules.data_source.overview import dataset_overview, list_dataset_reports
from app.modules.data_source.demo_fixtures import ensure_demo_source
from app.modules.recognition.service import RecognitionConflict, create_mock_recognition
from app.modules.recognition.recovery import recovery_status
from app.modules.recognition.artifact_matcher import MatchError, match_exported_bills
from app.modules.recognition.local_export_import import (
    LocalExportImportError, import_local_exports,
)
from app.modules.recognition.archive_extractor import UnsafeArchive
from app.modules.recognition.artifact_association import AssociationError

router = APIRouter(prefix="/api/v1", tags=["Phase 2 / Local Simulation"])

class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    source_root: str = Field(min_length=1, max_length=1000)
    source_kind: str = "LOCAL_STAGING"

class RecognitionCreate(BaseModel):
    dataset_id: UUID
    recognition_date: date
    mode: str = "MOCK"
    source_file_ids: list[UUID] | None = None

def dataset_data(ds: Dataset) -> dict:
    return {"id": ds.id, "name": ds.name, "source_root": ds.source_root,
            "source_kind": ds.source_kind, "created_at": ds.created_at}

@router.post("/datasets/demo", status_code=201)
def create_demo_dataset(db: Session = Depends(get_session)):
    # Explicit synthetic demo, writes only C workspace/staging/source_files/demo.
    try:
        relative = ensure_demo_source()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    existing = db.scalar(select(Dataset).where(Dataset.name == "C_PLATFORM_LOCAL_DEMO"))
    if existing is not None:
        return {"data": dataset_data(existing)}
    dataset = Dataset(name="C_PLATFORM_LOCAL_DEMO", source_root=relative)
    db.add(dataset)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        dataset = db.scalar(select(Dataset).where(Dataset.name == "C_PLATFORM_LOCAL_DEMO"))
        if dataset is None:
            raise
    db.refresh(dataset)
    return {"data": dataset_data(dataset)}


@router.get("/datasets/browse")
def browse_local_source(path: str = Query("", max_length=500)):
    try:
        return {"data": browse_source(path)}
    except (SourceError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc

@router.post("/datasets/pick-local-folder")
async def pick_local_folder(request: Request, allow_customer: bool = False):
    """The dialog opens on the same Windows desktop as this loopback server."""
    import os
    from ipaddress import ip_address
    if os.name != "nt" or not request.client:
        raise HTTPException(503, "Native folder selection needs a local Windows desktop")
    try:
        if not ip_address(request.client.host).is_loopback:
            raise HTTPException(403, "Folder selection is local-machine only")
    except ValueError as exc:
        raise HTTPException(403, "Folder selection is local-machine only") from exc
    origin = request.headers.get("origin", "")
    if origin:
        from urllib.parse import urlsplit
        parsed = urlsplit(origin)
        if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}:
            raise HTTPException(403, "Folder selection requires a local origin")
    host = request.headers.get("host", "").split(":")[0].lower()
    if host not in {"localhost", "127.0.0.1", "testserver"}:
        raise HTTPException(403, "Folder selection requires a local host")
    try:
        if allow_customer:
            customer_access_allowed()
        selected = await run_in_threadpool(choose_local_folder, allow_customer=allow_customer)
    except CustomerAccessDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    except (SourceError, OSError, RuntimeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"data": {"path": selected, "cancelled": selected is None,
                      "source_kind": "CUSTOMER_X" if selected and selected.upper().startswith("X:") else "LOCAL_DIRECTORY"}}


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_session)):
    records = list(db.scalars(select(Dataset).order_by(Dataset.created_at.desc())))
    return {"data": {"items": [dataset_data(d) for d in records], "total": len(records)}}

@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetCreate, db: Session = Depends(get_session)):
    if body.source_kind not in {"LOCAL_STAGING", "LOCAL_DIRECTORY", "CUSTOMER_X"}:
        raise HTTPException(422, "Unsupported dataset source kind")
    try:
        if body.source_kind == "CUSTOMER_X":
            normalized = str(customer_directory(body.source_root))
        elif body.source_kind == "LOCAL_DIRECTORY":
            normalized = str(local_directory(body.source_root))
        else:
            source_directory(body.source_root)
            normalized = body.source_root.replace("\\", "/").rstrip("/")
    except CustomerAccessDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    except (SourceError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc
    existing_path = db.scalar(select(Dataset).where(
        Dataset.source_root == normalized, Dataset.source_kind == body.source_kind
    ))
    if existing_path is not None:
        raise HTTPException(409, "This local folder is already registered")
    ds = Dataset(name=body.name.strip(), source_root=normalized, source_kind=body.source_kind)
    db.add(ds)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Dataset name already exists") from exc
    db.refresh(ds)
    return {"data": dataset_data(ds)}

@router.get("/datasets/{dataset_id}/overview")
def get_dataset_overview(dataset_id: UUID, db: Session = Depends(get_session)):
    data = dataset_overview(db, str(dataset_id))
    if data is None:
        raise HTTPException(404, "Dataset not found")
    return {"data": data}

@router.get("/datasets/{dataset_id}/reports")
def get_dataset_reports(
    dataset_id: UUID,
    recognition_date: date | None = None,
    db: Session = Depends(get_session),
):
    data = list_dataset_reports(
        db, str(dataset_id),
        recognition_date=recognition_date.isoformat() if recognition_date else None,
    )
    if data is None:
        raise HTTPException(404, "Dataset not found")
    return {"data": data}

@router.post("/datasets/{dataset_id}/scan")
def scan_local_dataset(dataset_id: UUID, db: Session = Depends(get_session)):
    ds = db.get(Dataset, str(dataset_id))
    if ds is None:
        raise HTTPException(404, "Dataset not found")
    if ds.source_kind not in {"LOCAL_STAGING", "LOCAL_DIRECTORY", "CUSTOMER_X"}:
        raise HTTPException(503, "External scanning is disabled")
    try:
        if ds.source_kind == "CUSTOMER_X":
            customer_access_allowed()
        data = scan_dataset(db, ds)
    except CustomerAccessDenied as exc:
        db.rollback()
        raise HTTPException(403, str(exc)) from exc
    except (SourceError, OSError) as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc
    # Phase 2 prototype scans synchronously; no background task_id.
    emit_event("data_source", "dataset_scan_completed", dataset_id=ds.id,
               stage="scan", status="SUCCEEDED", file_count=data.get("total"))
    return {"data": {"dataset_id": ds.id, **data, "scan_mode": "synchronous_local_only"}}

@router.get("/datasets/{dataset_id}/files")
def list_local_files(dataset_id: UUID, page: int = Query(1, ge=1),
                     page_size: int = Query(50, ge=1, le=200),
                     db: Session = Depends(get_session)):
    if db.get(Dataset, str(dataset_id)) is None:
        raise HTTPException(404, "Dataset not found")
    condition = SourceFile.dataset_id == str(dataset_id)
    total = db.scalar(select(func.count(SourceFile.id)).where(condition)) or 0
    files = db.scalars(
        select(SourceFile).where(condition).order_by(SourceFile.relative_path, SourceFile.id)
        .offset((page - 1) * page_size).limit(page_size)
    )
    return {"data": {"items": [
        {"id": f.id, "relative_path": f.relative_path, "size": f.size, "sha256": f.sha256, "form": f.form}
        for f in files], "total": total, "page": page, "page_size": page_size}}

def item_data(item: RecognitionItem) -> dict:
    return {"id": item.id, "source_file_id": item.source_file_id,
            "status": item.status, "scene_id": item.scene_id, "error_code": item.error_code}

def task_data(task: RecognitionTask, *, items: list[RecognitionItem] | None = None) -> dict:
    result = {"task_id": task.id, "dataset_id": task.dataset_id,
              "recognition_date": task.recognition_date, "status": task.status,
              "mode": task.mode, "created_at": task.created_at}
    if items is not None:
        result["items"] = [item_data(i) for i in items]
        result["item_count"] = len(items)
    return result

@router.post("/recognition/tasks", status_code=202)
def create_recognition(body: RecognitionCreate, db: Session = Depends(get_session)):
    if body.mode != "MOCK":
        raise HTTPException(503, "Live IDP calls are disabled; only explicit MOCK mode is supported")
    dataset = db.get(Dataset, str(body.dataset_id))
    if dataset is None:
        raise HTTPException(404, "Dataset not found")
    try:
        task, count = create_mock_recognition(
            db, dataset=dataset, recognition_date=body.recognition_date,
            file_ids=[str(i) for i in body.source_file_ids] if body.source_file_ids is not None else None
        )
    except RecognitionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"data": {**task_data(task), "item_count": count, "external_calls": 0}}

@router.get("/recognition/tasks")
def list_recognition_tasks(db: Session = Depends(get_session)):
    tasks = list(db.scalars(select(RecognitionTask).order_by(RecognitionTask.created_at.desc())))
    return {"data": {"items": [task_data(t) for t in tasks], "total": len(tasks)}}

@router.get("/recognition/tasks/{task_id}/recovery")
def recognition_recovery(task_id: UUID, db: Session = Depends(get_session)):
    state = recovery_status(db, str(task_id))
    if state is None:
        raise HTTPException(404, "Recognition task not found")
    return {"data": state}

@router.get("/recognition/tasks/{task_id}")
def recognition_detail(task_id: UUID, db: Session = Depends(get_session)):
    task = db.get(RecognitionTask, str(task_id))
    if task is None:
        raise HTTPException(404, "Recognition task not found")
    items = list(db.scalars(select(RecognitionItem).where(RecognitionItem.task_id == task.id)))
    return {"data": task_data(task, items=items)}

@router.get("/recognition/integration-status")
def integration_status():
    config = get_platform_config()
    return {"data": {"idp_connected": False, "real_upload_enabled": False,
            "customer_source_enabled": False,
            "result_export_verified": False,
            "preprocessed_export_verified": False,
            "note": "Phase 2 runs only on local staging. No IDP API calls are implemented.",
            "configured_flags": {"idp_api_enabled": config["security"]["idp_api_enabled"],
                                 "customer_source_enabled": config["security"]["customer_source_enabled"]}}}


class LocalExportImportRequest(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=160)
    recognition_date: date
    source_file_path: str = Field(min_length=1, max_length=1000)
    source_relative_path: str = Field(min_length=1, max_length=1000)
    preprocessed_zip_path: str = Field(min_length=1, max_length=1000)
    result_zip_path: str = Field(min_length=1, max_length=1000)
    classifications: dict[str, str | None] = Field(default_factory=dict)


@router.post("/recognition/import-local-exports", status_code=201)
def import_local_export_archives(body: LocalExportImportRequest, db: Session = Depends(get_session)):
    """Import an already-downloaded ZIP pair from the C workspace; no remote calls."""
    try:
        data = import_local_exports(
            db, dataset_name=body.dataset_name, recognition_date=body.recognition_date,
            source_file_path=body.source_file_path,
            source_relative_path=body.source_relative_path,
            preprocessed_zip_path=body.preprocessed_zip_path,
            result_zip_path=body.result_zip_path,
            classifications=body.classifications,
        )
        return {"data": data}
    except (LocalExportImportError, AssociationError, UnsafeArchive, OSError, IntegrityError) as exc:
        db.rollback()
        message = str(exc)
        status = 409 if "DUPLICATE_RECOGNITION" in message or "already exists" in message else 422
        raise HTTPException(status, message) from exc


class MockArtifactsPreview(BaseModel):
    images: list[str] = Field(max_length=200)
    json_files: list[str] = Field(max_length=200)
    classified: dict[str, str | None]


@router.post("/recognition/mock-artifact-preview")
def mock_artifact_preview(body: MockArtifactsPreview):
    """Metadata-only file-stem matching; never reads files or writes gold JSON."""
    try:
        bills, exceptions = match_exported_bills(
            body.images, body.json_files, body.classified
        )
    except MatchError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"data": {
        "mode": "MOCK_METADATA_ONLY",
        "bills": [
            {"stem": b.stem, "image": b.image, "json_file": b.json_file,
             "classification_state": b.classification_state,
             "status": b.status, "annotation_state": b.annotation_state}
            for b in bills
        ],
        "exceptions": exceptions,
        "read_files": 0,
        "external_calls": 0
    }}
