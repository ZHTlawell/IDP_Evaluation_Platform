from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.core.logging_config import emit_event
from app.modules.annotation import service, exports

router = APIRouter(prefix="/api/v1", tags=["Bills / Annotation"])


class AnnotationSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    values: dict[str, Any]
    table_edits: list[dict[str, Any]] = Field(default_factory=list)


class AnnotationExportScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bill_id: UUID | None = None
    dataset_id: UUID | None = None
    folder_path: str = Field(default="", max_length=1000)

    def scope(self) -> dict:
        return {"bill_id": str(self.bill_id) if self.bill_id else None,
                "dataset_id": str(self.dataset_id) if self.dataset_id else None,
                "folder_path": self.folder_path}


class AnnotationExportRequest(AnnotationExportScope):
    json_format: bool = True
    excel: bool = True
    images: bool = True
    original: bool = True


@router.post("/annotation/exports/preview")
def annotation_export_preview(body: AnnotationExportScope, db: Session = Depends(get_session)):
    try:
        return {"data": exports.preview(db, **body.scope())}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.post("/annotation/exports")
def annotation_export(body: AnnotationExportRequest, db: Session = Depends(get_session)):
    try:
        path, filename, exported, skipped, issues = exports.create_export(
            db, **body.scope(), json_format=body.json_format, excel=body.excel,
            images=body.images, original=body.original,
        )
        emit_event("annotation", "annotation_exported", stage="export",
                   status="PARTIAL" if issues else "SUCCEEDED", exported_count=exported, skipped_count=skipped)
        return FileResponse(path, filename=filename, media_type="application/zip",
                            headers={"X-Exported-Count": str(exported), "X-Skipped-Count": str(skipped),
                                     "X-Export-Has-Issues": "1" if issues else "0", "Cache-Control": "no-store"},
                            background=BackgroundTask(path.unlink, missing_ok=True))
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)
    except OSError as exc:
        raise HTTPException(503, "导出失败，请检查本地存储空间和文件权限") from exc


def _raise_service_error(exc: service.AnnotationServiceError) -> None:
    raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/annotation/demo", status_code=201)
def create_annotation_demo(db: Session = Depends(get_session)):
    try:
        return {"data": service.create_demo_annotation_data(db)}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills/folders")
def bill_folders(
    recognition_date: str | None = None,
    dataset_id: UUID | None = None,
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.bill_folder_tree(
            db, recognition_date=recognition_date,
            dataset_id=str(dataset_id) if dataset_id else None,
        )}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills")
def bills(
    recognition_date: str | None = None,
    dataset_id: UUID | None = None,
    source_prefix: str | None = None,
    folder_path: str | None = None,
    source_file: str | None = None,
    bill_type: str | None = None,
    annotation_state: str | None = None,
    classification_state: str | None = None,
    exception_only: bool = False,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.list_bills(
            db, recognition_date=recognition_date, dataset_id=str(dataset_id) if dataset_id else None, source_prefix=source_prefix,
            folder_path=folder_path, source_file=source_file, bill_type=bill_type,
            annotation_state=annotation_state, classification_state=classification_state,
            exception_only=exception_only, q=q, page=page, page_size=page_size,
        )}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills/summary")
def bills_summary(
    recognition_date: str | None = None,
    dataset_id: UUID | None = None,
    source_prefix: str | None = None,
    folder_path: str | None = None,
    source_file: str | None = None,
    bill_type: str | None = None,
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.bill_summary(
            db, recognition_date=recognition_date, dataset_id=str(dataset_id) if dataset_id else None, source_prefix=source_prefix,
            folder_path=folder_path, source_file=source_file, bill_type=bill_type,
        )}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills/{bill_id}/annotation")
def annotation_detail(bill_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": service.get_annotation_detail(db, str(bill_id))}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.put("/bills/{bill_id}/annotation")
def annotation_save(
    bill_id: UUID, body: AnnotationSave, db: Session = Depends(get_session)
):
    try:
        result = service.save_annotation(
            db, str(bill_id), expected_version=body.expected_version,
            values=body.values, table_edits=body.table_edits,
        )
        emit_event("annotation", "annotation_saved", bill_id=str(bill_id),
                   stage="save", status="SUCCEEDED")
        return {"data": result}
    except OSError as exc:
        db.rollback()
        emit_event("annotation", "annotation_save_failed", level="ERROR",
                   bill_id=str(bill_id), stage="save", status="FAILED",
                   error_code="ANSWER_IO_ERROR", exception=exc)
        raise HTTPException(503, "Standard answer file unavailable; check local path, permissions or file occupation") from exc
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills/{bill_id}/artifacts/{artifact_id}/content")
def artifact_content(bill_id: UUID, artifact_id: UUID, db: Session = Depends(get_session)):
    try:
        path, media_type = service.resolve_image_artifact(
            db, str(bill_id), str(artifact_id)
        )
        return FileResponse(path, media_type=media_type)
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/bills/{bill_id}/table-row-events")
def table_row_events(bill_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": service.list_table_row_events(db, str(bill_id))}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)


@router.get("/exceptions")
def exceptions(
    status: str = "OPEN",
    recognition_date: str | None = None,
    code: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.list_exceptions(
            db, status=status, recognition_date=recognition_date,
            code=code, q=q, page=page, page_size=page_size,
        )}
    except service.AnnotationServiceError as exc:
        _raise_service_error(exc)

from app.modules.recognition import classification_management as classification_service


class ClassificationConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    field_name: str = Field(min_length=1, max_length=120)
    mapping: dict[str, str | None]
    change_note: str = Field(default="", max_length=400)


class ReclassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: int = Field(ge=1)
    bill_ids: list[UUID] | None = None
    recognition_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    dry_run: bool = True


def _raise_classification_error(exc: classification_service.ClassificationManagementError) -> None:
    raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/classification/config")
def classification_config(db: Session = Depends(get_session)):
    try:
        return {"data": classification_service.read_config(db)}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)


@router.put("/classification/config")
def update_classification_config(
    body: ClassificationConfigUpdate, db: Session = Depends(get_session)
):
    try:
        return {"data": classification_service.update_config(
            db, expected_version=body.expected_version, field_name=body.field_name,
            mapping=body.mapping, change_note=body.change_note,
        )}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)


@router.post("/classification/reclassify")
def reclassify(body: ReclassifyRequest, db: Session = Depends(get_session)):
    try:
        return {"data": classification_service.reclassify_bills(
            db, config_version=body.config_version,
            bill_ids=[str(value) for value in body.bill_ids] if body.bill_ids else None,
            recognition_date=body.recognition_date, dry_run=body.dry_run,
        )}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)


@router.get("/bills/{bill_id}/classification-events")
def classification_events(bill_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": {"items": classification_service.list_classification_events(db, str(bill_id))}}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)


@router.get("/classification/config/versions")
def classification_config_versions(limit: int = Query(30, ge=1, le=100), db: Session = Depends(get_session)):
    try:
        return {"data": {"items": classification_service.list_config_versions(db, limit)}}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)



class ManualBillTypeSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bill_type: str = Field(min_length=1, max_length=120)


@router.put("/bills/{bill_id}/classification")
def manual_bill_classification(
    bill_id: UUID, body: ManualBillTypeSelection, db: Session = Depends(get_session)
):
    try:
        return {"data": classification_service.manual_classify_bill(
            db, bill_id=str(bill_id), bill_type=body.bill_type,
        )}
    except classification_service.ClassificationManagementError as exc:
        _raise_classification_error(exc)