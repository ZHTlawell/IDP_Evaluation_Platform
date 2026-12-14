from __future__ import annotations

from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session

from app.models.phase2 import RecognitionTask
from app.models.worker_job import WorkerJob
from app.workers.runner import recover_expired_local_jobs, run_once
from test_phase2 import setup_phase2


def test_stale_local_mock_is_reclaimed_and_completed(setup_phase2):
    client, engine, _ = setup_phase2
    ds = client.post("/api/v1/datasets/demo").json()["data"]
    with Session(engine) as db:
        task = RecognitionTask(dataset_id=ds["id"], recognition_date="2026-12-03",
                               mode="MOCK", status="PENDING")
        db.add(task)
        db.flush()
        job = WorkerJob(job_type="recognition_mock", entity_id=task.id,
                        status="RUNNING", attempt=1, lease_owner="dead",
                        lease_until=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat())
        db.add(job)
        db.commit()
        job_id = job.id
        task_id = task.id
    assert run_once(engine) is True
    with Session(engine) as db:
        job = db.get(WorkerJob, job_id)
        assert job.status == "COMPLETED"
        assert db.get(RecognitionTask, task_id).status == "MOCK_COMPLETED"
        assert job.lease_owner is None
    assert recover_expired_local_jobs(engine) == 0


def test_completed_mock_is_not_replayed_and_live_job_is_never_reclaimed(setup_phase2):
    client, engine, _ = setup_phase2
    ds = client.post("/api/v1/datasets/demo").json()["data"]
    expired = (datetime.now(timezone.utc)-timedelta(hours=1)).isoformat()
    with Session(engine) as db:
        done = RecognitionTask(dataset_id=ds["id"], recognition_date="2026-12-03",
                               mode="MOCK", status="MOCK_COMPLETED")
        live = RecognitionTask(dataset_id=ds["id"], recognition_date="2026-12-03",
                               mode="LIVE", status="PENDING")
        db.add_all([done,live])
        db.flush()
        old = WorkerJob(job_type="recognition_mock", entity_id=done.id, status="RUNNING",
                        attempt=1, lease_until=expired)
        dangerous = WorkerJob(job_type="recognition_live", entity_id=live.id,
                              status="RUNNING", attempt=1, lease_until=expired)
        db.add_all([old,dangerous])
        db.commit()
        old_id,dangerous_id=old.id,dangerous.id
        done_id=done.id
    assert recover_expired_local_jobs(engine)==1
    with Session(engine) as db:
        assert db.get(WorkerJob,old_id).status=="COMPLETED"
        assert db.get(WorkerJob,dangerous_id).status=="RUNNING"
        assert db.get(RecognitionTask,done_id).status=="MOCK_COMPLETED"


def test_local_retry_cap_marks_failed_without_replay(setup_phase2):
    client, engine, _ = setup_phase2
    with Session(engine) as db:
        job=WorkerJob(job_type="demo_ping",status="RUNNING",attempt=3,
                      lease_until=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat())
        db.add(job)
        db.commit()
        job_id=job.id
    assert recover_expired_local_jobs(engine)==1
    with Session(engine) as db:
        assert db.get(WorkerJob,job_id).status=="FAILED"
