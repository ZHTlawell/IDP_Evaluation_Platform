from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_session
from app.modules.recognition.demo_service import enqueue_demo, find_job, overview

router = APIRouter(prefix="/api/v1", tags=["Foundation"])


@router.get("/health")
def health(db: Session = Depends(get_session)):
    db.execute(text("SELECT 1"))
    return {"data": {"status": "ok", "service": "idp-c-platform", "database": "ok", "phase": "phase3_9_local"}}


@router.get("/overview")
def get_overview(db: Session = Depends(get_session)):
    return {"data": overview(db)}


@router.post("/demo/jobs", status_code=202)
def create_demo_job(db: Session = Depends(get_session)):
    job = enqueue_demo(db)
    return {"data": {"task_id": job.id, "status": job.status, "mode": "demo_only"}}


@router.get("/demo/jobs/{job_id}")
def get_demo_job(job_id: str, db: Session = Depends(get_session)):
    job = find_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="演示任务不存在")
    return {
        "data": {
            "task_id": job.id,
            "status": job.status,
            "job_type": job.job_type,
            "result": job.result_json,
            "attempt": job.attempt,
        }
    }
