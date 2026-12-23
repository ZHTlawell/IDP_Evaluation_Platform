from __future__ import annotations

from uuid import UUID
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.core.logging_config import emit_event
from app.modules.evaluation import service
from app.modules.evaluation import quality_analysis, answer_sets
from app.modules.evaluation.engine import EvaluationError

router = APIRouter(prefix="/api/v1", tags=["Evaluation / Reports"])


class EvaluationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recognition_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    dataset_id: UUID | None = None
    bill_ids: list[str] | None = None
    bill_types: list[str] | None = None
    selection: dict[str, Any] | None = None
    folder_path: str = ""
    answer_set_id: UUID | None = None
    allow_partial: bool = False
    manual_mappings: dict[str, Any] | None = None
    answer_set_manifest_sha256: str | None = None


class AnswerSetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    dataset_id: UUID
    recognition_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    folder_path: str = ""


class ReportDeleteBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_ids: list[UUID] = Field(min_length=1, max_length=200)


class AnswerSetPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: UUID
    recognition_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    folder_path: str = ""
    answer_set_id: UUID
    bill_ids: list[str] | None = None
    bill_types: list[str] | None = None
    manual_mappings: dict[str, Any] | None = None


@router.get("/answer-sets/recognition-dates")
def answer_set_recognition_dates(dataset_id: UUID, folder_path: str = "",
                                 db: Session = Depends(get_session)):
    try:
        return {"data": answer_sets.recognition_dates(db, str(dataset_id), folder_path)}
    except service.EvaluationServiceError as exc:
        _raise(exc)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/answer-sets")
def list_answer_sets(include_detached: bool = False):
    try:
        return {"data": answer_sets.list_sets(include_detached=include_detached)}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.delete("/answer-sets/{set_id}")
def detach_answer_set(set_id: UUID):
    try:
        result = answer_sets.detach_set(str(set_id))
        emit_event("evaluation", "answer_set_detached", status="SUCCEEDED", answer_set_id=str(set_id))
        return {"data": result}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.post("/answer-sets/{set_id}/restore")
def restore_answer_set(set_id: UUID):
    try:
        result = answer_sets.restore_set(str(set_id))
        emit_event("evaluation", "answer_set_restored", status="SUCCEEDED", answer_set_id=str(set_id))
        return {"data": result}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.post("/answer-sets", status_code=201)
def create_answer_set(body: AnswerSetCreate, db: Session = Depends(get_session)):
    try:
        return {"data": answer_sets.create_set(db, name=body.name, dataset_id=str(body.dataset_id),
                 recognition_date=body.recognition_date, folder_path=body.folder_path)}
    except service.EvaluationServiceError as exc:
        _raise(exc)
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/answer-sets/preview")
def preview_answer_set(body: AnswerSetPreview, db: Session = Depends(get_session)):
    try:
        rows = answer_sets.scoped_rows(db, body.recognition_date, str(body.dataset_id),
                                       body.folder_path, body.bill_ids, body.bill_types)
        if body.bill_ids is not None and not set(body.bill_ids).issubset({
            bill.id for bill, _, _ in answer_sets.scoped_rows(
                db, body.recognition_date, str(body.dataset_id), body.folder_path)
        }):
            raise service.EvaluationServiceError("账票不属于所选目录或日期")
        _, plan = answer_sets.prepare(db, rows, str(body.answer_set_id), str(body.dataset_id),
                                     body.recognition_date, body.folder_path, body.bill_types, body.manual_mappings)
        return {"data": plan}
    except service.EvaluationServiceError as exc:
        _raise(exc)
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc


class EvaluationConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=160)
    scope: dict[str, Any]


def _raise(exc: service.EvaluationServiceError) -> None:
    raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/evaluation/tasks", status_code=201)
def create_evaluation(body: EvaluationCreate, db: Session = Depends(get_session)):
    try:
        result = service.create_evaluation(
            db, recognition_date=body.recognition_date, bill_ids=body.bill_ids,
            bill_types=body.bill_types, selection=body.selection,
            dataset_id=str(body.dataset_id) if body.dataset_id else None,
            folder_path=body.folder_path,
            answer_set_id=str(body.answer_set_id) if body.answer_set_id else None,
            allow_partial=body.allow_partial,
            manual_mappings=body.manual_mappings,
            answer_set_manifest_sha256=body.answer_set_manifest_sha256,
        )
        emit_event("evaluation", "evaluation_created", stage="evaluate",
                   status="SUCCEEDED",
                   dataset_id=str(body.dataset_id) if body.dataset_id else None,
                   run_id=result.get("id") if isinstance(result, dict) else None)
        return {"data": result}
    except service.EvaluationServiceError as exc:
        _raise(exc)
    except (EvaluationError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evaluation/tasks/{run_id}")
def evaluation_detail(run_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": service.get_evaluation(db, str(run_id))}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/reports")
def reports(
    recognition_date: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.list_reports(
            db, recognition_date=recognition_date, page=page, page_size=page_size,
        )}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.post("/reports/delete-batch")
def delete_report_batch(body: ReportDeleteBatch, db: Session = Depends(get_session)):
    try:
        result = service.delete_reports(db, [str(run_id) for run_id in body.run_ids])
        emit_event("report", "reports_archived", status="SUCCEEDED", count=result["deleted"])
        return {"data": result}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.delete("/reports/{run_id}")
def delete_report(run_id: UUID, db: Session = Depends(get_session)):
    try:
        result = service.delete_reports(db, [str(run_id)])
        emit_event("report", "report_archived", status="SUCCEEDED", run_id=str(run_id))
        return {"data": result}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/reports/compare")
def report_compare(
    baseline_run_id: UUID,
    target_run_id: UUID,
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.compare_evaluation_runs(
            db, str(baseline_run_id), str(target_run_id),
        )}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/reports/{run_id}/trend")
def report_trend(run_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": service.get_evaluation_trend(db, str(run_id))}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/reports/{run_id}/html")
def report_html(
    run_id: UUID,
    view: Literal["overview", "fields", "tables"] = Query("overview"),
    db: Session = Depends(get_session),
):
    try:
        return Response(
            content=service.render_report_view(db, str(run_id), view),
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/reports/{run_id}/excel")
def report_excel(run_id: UUID, db: Session = Depends(get_session)):
    try:
        payload, filename = service.export_evaluation_excel(db, str(run_id))
        emit_event("report", "excel_exported", run_id=str(run_id),
                   stage="export", status="SUCCEEDED")
        return Response(
            content=payload,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/evaluation/fields")
def evaluation_fields(
    recognition_date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    bill_types: list[str] | None = Query(default=None),
    bill_ids: list[str] | None = Query(default=None),
    db: Session = Depends(get_session),
):
    try:
        return {"data": service.get_field_catalog(
            db, recognition_date=recognition_date, bill_types=bill_types, bill_ids=bill_ids,
        )}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.get("/evaluation/configs")
def evaluation_configs(db: Session = Depends(get_session)):
    try:
        return {"data": service.list_evaluation_configs(db)}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.post("/evaluation/configs", status_code=201)
def create_evaluation_config(body: EvaluationConfigInput, db: Session = Depends(get_session)):
    try:
        return {"data": service.save_evaluation_config(db, name=body.name, scope=body.scope)}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.put("/evaluation/configs/{config_id}")
def update_evaluation_config(config_id: UUID, body: EvaluationConfigInput, db: Session = Depends(get_session)):
    try:
        return {"data": service.save_evaluation_config(
            db, config_id=str(config_id), name=body.name, scope=body.scope,
        )}
    except service.EvaluationServiceError as exc:
        _raise(exc)


@router.delete("/evaluation/configs/{config_id}")
def remove_evaluation_config(config_id: UUID, db: Session = Depends(get_session)):
    try:
        service.delete_evaluation_config(db, str(config_id))
        return {"data": {"deleted": True}}
    except service.EvaluationServiceError as exc:
        _raise(exc)


class QualityAnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID


class QualityIssueUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(min_length=1, max_length=20)
    note: str = Field(default="", max_length=2000)


@router.post("/quality/analyze", status_code=201)
def analyze_quality(body: QualityAnalysisInput, db: Session = Depends(get_session)):
    try:
        result = quality_analysis.analyze_run(db, str(body.run_id))
        emit_event("evaluation", "quality_analysis_created",
                   run_id=str(body.run_id), stage="quality", status="SUCCEEDED")
        return {"data": result}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/quality/overview")
def quality_overview(db: Session = Depends(get_session)):
    return {"data": quality_analysis.overview(db)}


@router.get("/quality/trend")
def quality_trend(limit: int = Query(60, ge=1, le=180), db: Session = Depends(get_session)):
    return {"data": quality_analysis.trend(db, limit=limit)}


@router.get("/quality/issues")
def quality_issues(
    status: str | None = None,
    category: str | None = None,
    severity: str | None = None,
    q: str | None = Query(None, max_length=160),
    page: int = Query(1, ge=1),
    page_size: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_session),
):
    try:
        return {"data": quality_analysis.list_issues(
            db, status=status, category=category, severity=severity,
            q=q, page=page, page_size=page_size,
        )}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.get("/quality/issues/{issue_id}")
def quality_issue_detail(issue_id: UUID, db: Session = Depends(get_session)):
    try:
        return {"data": quality_analysis.get_issue(db, str(issue_id))}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.put("/quality/issues/{issue_id}")
def update_quality_issue(
    issue_id: UUID, body: QualityIssueUpdate, db: Session = Depends(get_session),
):
    try:
        return {"data": quality_analysis.update_issue(
            db, str(issue_id), status=body.status, note=body.note,
        )}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


class QualityRootCauseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root_cause: str = Field(min_length=1, max_length=32)
    note: str = Field(default="", max_length=2000)


class QualityFixCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fix_type: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=3000)
    version_reference: str = Field(default="", max_length=160)
    baseline_run_id: UUID | None = None


class QualityFixVerify(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verification_run_id: UUID


@router.put("/quality/issues/{issue_id}/root-cause")
def update_quality_root_cause(
    issue_id: UUID, body: QualityRootCauseUpdate, db: Session = Depends(get_session),
):
    try:
        return {"data": quality_analysis.update_root_cause(
            db, str(issue_id), root_cause=body.root_cause, note=body.note,
        )}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/quality/issues/{issue_id}/fixes", status_code=201)
def create_quality_fix(
    issue_id: UUID, body: QualityFixCreate, db: Session = Depends(get_session),
):
    try:
        return {"data": quality_analysis.create_fix(
            db, str(issue_id), fix_type=body.fix_type, description=body.description,
            version_reference=body.version_reference,
            baseline_run_id=str(body.baseline_run_id) if body.baseline_run_id else None,
        )}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc


@router.post("/quality/issues/{issue_id}/fixes/{fix_id}/verify")
def verify_quality_fix(
    issue_id: UUID, fix_id: UUID, body: QualityFixVerify, db: Session = Depends(get_session),
):
    try:
        return {"data": quality_analysis.verify_fix(
            db, str(issue_id), str(fix_id), verification_run_id=str(body.verification_run_id),
        )}
    except quality_analysis.QualityAnalysisError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
