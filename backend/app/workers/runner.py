from __future__ import annotations

from app.workers.heartbeat import mark

import argparse
import json
import logging
import socket
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.core.logging_config import configure_logging, emit_event
from app.models.worker_job import OperationLog, WorkerJob, utcnow
from app.models.phase2 import RecognitionTask
from app.workers.mock_recognition import run_mock_recognition

logger = logging.getLogger("c-platform.worker")


def recover_expired_local_jobs(engine: Engine, *, now: datetime | None = None) -> int:
    """Recover only local idempotent jobs after lease expiry; never touch LIVE jobs.

    An UNKNOWN upload or export is not a WorkerJob eligible for automatic replay.
    """
    current = now or datetime.now(timezone.utc)
    recovered = 0
    with Session(engine) as session:
        candidates = list(session.scalars(
            select(WorkerJob).where(
                WorkerJob.status == "RUNNING",
                WorkerJob.job_type.in_(("demo_ping", "recognition_mock")),
                WorkerJob.lease_until.is_not(None),
                WorkerJob.lease_until <= current.isoformat(),
            )
        ))
        for job in candidates:
            if job.job_type == "recognition_mock":
                task = session.get(RecognitionTask, job.entity_id or "")
                if task is None or task.mode != "MOCK":
                    job.status = "FAILED"
                    job.result_json = json.dumps({"error": "Invalid local mock task"})
                elif task.status == "MOCK_COMPLETED":
                    job.status = "COMPLETED"
                    job.result_json = json.dumps({"already_completed": True, "external_calls": 0})
                elif task.status != "PENDING" or job.attempt >= 3:
                    job.status = "FAILED"
                    job.result_json = json.dumps({"error": "Unsafe or exhausted local retry"})
                else:
                    job.status = "PENDING"
                    job.result_json = json.dumps({"recovery": "stale local lease reclaimed"})
            elif job.attempt >= 3:
                job.status = "FAILED"
                job.result_json = json.dumps({"error": "Local retry limit reached"})
            else:
                job.status = "PENDING"
                job.result_json = json.dumps({"recovery": "stale local lease reclaimed"})
            job.lease_owner = None
            job.lease_until = None
            job.updated_at = utcnow()
            session.add(OperationLog(
                entity_type="worker_job", entity_id=job.id,
                action="local_lease_recovery", result=job.status,
            ))
            recovered += 1
        session.commit()
    return recovered


def run_once(engine: Engine | None = None) -> bool:
    # Foundation worker processes only demo_ping; no customer drive or network access.
    target = engine or get_engine()
    recover_expired_local_jobs(target)
    now = datetime.now(timezone.utc)
    with Session(target) as session:
        job_id = session.scalar(
            select(WorkerJob.id)
            .where(WorkerJob.status == "PENDING")
            .where((WorkerJob.next_run_at.is_(None)) | (WorkerJob.next_run_at <= now.isoformat()))
            .order_by(WorkerJob.created_at, WorkerJob.id)
            .limit(1)
        )
        if not job_id:
            return False
        worker_id = socket.gethostname()[:64]
        claimed = session.execute(
            update(WorkerJob)
            .where(WorkerJob.id == job_id, WorkerJob.status == "PENDING")
            .values(
                status="RUNNING", lease_owner=worker_id,
                lease_until=(now + timedelta(seconds=60)).isoformat(),
                attempt=WorkerJob.attempt + 1, updated_at=utcnow(),
            )
        ).rowcount
        session.commit()
        if claimed != 1:
            return False

    with Session(target) as session:
        job = session.get(WorkerJob, job_id)
        if job is None:
            return False
        if job.job_type == "demo_ping":
            job.status = "COMPLETED"
            job.result_json = json.dumps({"message": "Worker mock task completed", "external_calls": 0})
        elif job.job_type == "recognition_mock":
            try:
                result = run_mock_recognition(session, job.entity_id or "")
                job.status = "COMPLETED"
                job.result_json = json.dumps(result)
            except ValueError as exc:
                job.status = "FAILED"
                job.result_json = json.dumps({"error": str(exc)})
        else:
            job.status = "FAILED"
            job.result_json = json.dumps({"error": "Unsupported foundation job type"})
        job.lease_until = None
        job.lease_owner = None
        job.updated_at = utcnow()
        session.add(
            OperationLog(entity_type="worker_job", entity_id=job.id, action="execute_demo", result=job.status)
        )
        session.commit()
        emit_event("worker", "local_job_finished",
                   level="ERROR" if job.status == "FAILED" else "INFO",
                   task_id=job_id, status="FAILED" if job.status == "FAILED" else "COMPLETED")
        logger.info("Demo job %s status %s", job_id, job.status)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="C platform foundation mock worker")
    parser.add_argument("--once", action="store_true", help="Process at most one pending demo job")
    args = parser.parse_args()
    configure_logging()
    emit_event("worker", "local_worker_starting", stage="startup", status="STARTED")
    if args.once:
        print("handled=" + str(run_once()))
        return
    logger.info("Starting LOCAL MOCK worker; IDP API is disabled")
    try:
        while True:
            mark("worker", "checking")
            handled = run_once()
            mark("worker", "processed" if handled else "idle")
            if not handled:
                time.sleep(2)
    except KeyboardInterrupt:
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
