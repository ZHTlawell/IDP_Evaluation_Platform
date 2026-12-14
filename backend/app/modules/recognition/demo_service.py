from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.worker_job import WorkerJob


def enqueue_demo(session: Session) -> WorkerJob:
    job = WorkerJob(job_type="demo_ping", status="PENDING")
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def find_job(session: Session, job_id: str) -> WorkerJob | None:
    return session.get(WorkerJob, job_id)


def overview(session: Session) -> dict:
    rows = session.execute(
        select(WorkerJob.status, func.count()).group_by(WorkerJob.status)
    ).all()
    counts = {str(status): count for status, count in rows}
    return {
        "mode": "foundation_only",
        "idp_api_connected": False,
        "customer_data_connected": False,
        "bills": 0,
        "annotations": 0,
        "evaluations": 0,
        "worker_jobs": counts,
    }
