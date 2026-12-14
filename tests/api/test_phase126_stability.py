"""Phase 12.6 synthetic schedule acceptance. No IDP network or customer files."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase11_schedule import LiveTaskSchedule
from app.modules.recognition import live_scheduler
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.case_polling import CasePollState, CaseRecord
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.upload_window import CapacityUnavailable, active_count, reserve_upload, effective_limit
from test_phase2 import setup_phase2
from test_phase10_upload import _prepared


def test_hard_cap_five_even_if_old_snapshot_requests_twenty(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task))
        frozen = json.loads(plan.snapshot_json)
        frozen["max_active_batches"] = 20
        plan.snapshot_json = json.dumps(frozen)
        db.add_all([UploadBatch(task_id=task, scene_id="scene-test-001", fingerprint=str(i) * 64)
                    for i in range(7)])
        db.commit()
        batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task)
                                  .order_by(UploadBatch.created_at, UploadBatch.id)))
        assert effective_limit(db, task) == 5
        for batch in batches[:5]:
            reserve_upload(db, batch)
        assert active_count(db, task) == 5
        with pytest.raises(CapacityUnavailable):
            reserve_upload(db, batches[5])
        assert batches[5].status == UploadState.INTENT
        batches[0].status = UploadState.UPLOADED
        batches[0].batch_no = "SYN-DONE"
        db.add(CasePollState(batch_id=batches[0].id, status="READY_FOR_EXPORT",
                             aggregation_status="COMPLETED", last_checked_at="2026-12-14T01:00:00+00:00"))
        db.add(CaseRecord(batch_id=batches[0].id, case_no="DONE", case_status="COMPLETED"))
        db.commit()
        assert active_count(db, task) == 4
        reserve_upload(db, batches[5])
        assert active_count(db, task) == 5


def test_schedule_status_exposes_capacity_and_safe_next_action(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_upload_allowed", lambda: True)
    with Session(engine) as db:
        db.add(LiveTaskSchedule(task_id=task, status="RUNNING"))
        db.add_all([UploadBatch(task_id=task, scene_id="scene-test-001", fingerprint=str(i) * 64)
                    for i in range(6)])
        db.commit()
        batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task)
                                  .order_by(UploadBatch.created_at, UploadBatch.id)))
        for batch in batches[:5]:
            reserve_upload(db, batch)
        result = live_scheduler.schedule_status(db, task)
        assert result["environment_active_batches"] == 5
        assert result["max_active_batches"] == 5
        assert result["queued_batches"] == 1
        assert result["next_safe_action"] == "wait"
        assert result["waiting_for_capacity"] is True


def test_paused_schedule_does_not_claim_and_resume_preserves_unknown(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {"external_calls": 0})
    with Session(engine) as db:
        db.add(LiveTaskSchedule(task_id=task, status="PAUSED"))
        db.add_all([UploadBatch(task_id=task, scene_id="scene-test-001",
                                fingerprint=str(i) * 64,
                                status=(UploadState.UPLOAD_UNKNOWN if i == 0 else UploadState.INTENT))
                    for i in range(2)])
        db.commit()
    assert live_scheduler.run_schedule_once(engine) is False
    with Session(engine) as db:
        before = list(db.scalars(select(UploadBatch.status).where(UploadBatch.task_id == task)))
        assert UploadState.UPLOAD_UNKNOWN in before
        live_scheduler.change_schedule(db, task, run=True)
        assert live_scheduler._next_action(db, task)[0] in {"upload", "wait"}
        assert list(db.scalars(select(UploadBatch.status).where(UploadBatch.task_id == task))) == before
        assert live_scheduler.change_schedule(db, task, run=False)["status"] == "PAUSED"


def test_aggregation_budget_timeout_frees_local_slot_without_remote_claim(setup_phase2, monkeypatch):
    """A timed-out aggregation may still have remote PROCESSING cases; it is only a local slot release."""
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_upload_allowed", lambda: True)
    with Session(engine) as db:
        db.add_all([UploadBatch(task_id=task, scene_id="scene-test-001", fingerprint=str(i) * 64)
                    for i in range(6)])
        db.commit()
        batches = list(db.scalars(select(UploadBatch).where(UploadBatch.task_id == task)
                                  .order_by(UploadBatch.created_at, UploadBatch.id)))
        for row in batches[:5]:
            reserve_upload(db, row)
        first = batches[0]
        first.status = UploadState.UPLOADED
        first.batch_no = "AGG-TIMEOUT-LOCAL"
        db.add(CasePollState(batch_id=first.id, status="TIMED_OUT",
                             aggregation_status="PROCESSING", last_error_code=None,
                             last_checked_at="2026-12-14T01:00:00+00:00"))
        db.add(CaseRecord(batch_id=first.id, case_no="REMOTE-STILL-RUNNING",
                          case_status="PROCESSING"))
        db.commit()
        assert active_count(db, task) == 4
        assert live_scheduler._next_action(db, task) == ("upload", batches[5].id)
        reserve_upload(db, batches[5])
        assert active_count(db, task) == 5
        assert db.scalar(select(CaseRecord.case_status).where(
            CaseRecord.batch_id == first.id)) == "PROCESSING"


def test_unknown_upload_keeps_slot_and_is_not_reused(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        db.add_all([UploadBatch(task_id=task, scene_id="scene-test-001",
                                fingerprint=str(i) * 64,
                                status=UploadState.UPLOAD_UNKNOWN if i < 5 else UploadState.INTENT)
                    for i in range(6)])
        db.commit()
        assert active_count(db, task) == 5
        assert live_scheduler._next_action(db, task) == ("wait", None)
        queued = db.scalar(select(UploadBatch).where(UploadBatch.task_id == task,
                           UploadBatch.status == UploadState.INTENT))
        with pytest.raises(CapacityUnavailable):
            reserve_upload(db, queued)
        assert queued.status == UploadState.INTENT


def test_interrupted_get_can_be_reconciled_to_pause_without_http(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        batch = UploadBatch(task_id=task, scene_id="scene-test-001",
                            fingerprint="a" * 64, status=UploadState.UPLOADED,
                            batch_no="SYN-UPLOADED")
        db.add(batch)
        db.add(LiveTaskSchedule(task_id=task, status="BLOCKED",
                                last_action="poll", last_result="INTERRUPTED_STEP_RECONCILE"))
        db.flush()
        db.add(CasePollState(batch_id=batch.id, status="POLLING", attempts=1))
        db.commit()
        result = live_scheduler.reconcile_interrupted_safe_poll(db, task)
        assert result["status"] == "PAUSED"
        poll = db.scalar(select(CasePollState).where(CasePollState.batch_id == batch.id))
        assert poll.status == "QUERY_ERROR"
        assert poll.last_error_code == "POLL_INTERRUPTED"
        assert db.get(UploadBatch, batch.id).batch_no == "SYN-UPLOADED"
        with pytest.raises(live_scheduler.ScheduleConflict):
            live_scheduler.reconcile_interrupted_safe_poll(db, task)


def test_interrupted_poll_reconcile_refuses_unknown_upload(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        db.add(UploadBatch(task_id=task, scene_id="scene-test-001",
                           fingerprint="b" * 64, status=UploadState.UPLOAD_UNKNOWN))
        db.add(LiveTaskSchedule(task_id=task, status="BLOCKED",
                                last_action="poll", last_result="INTERRUPTED_STEP_RECONCILE"))
        db.commit()
        with pytest.raises(live_scheduler.ScheduleConflict):
            live_scheduler.reconcile_interrupted_safe_poll(db, task)
        assert db.scalar(select(LiveTaskSchedule.status).where(
            LiveTaskSchedule.task_id == task)) == "BLOCKED"


def test_scheduler_action_checkpoint_committed_before_nonidempotent_step(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {})
    monkeypatch.setattr(live_scheduler, "_upload_allowed", lambda: True)
    with Session(engine) as db:
        db.add(LiveTaskSchedule(task_id=task, status="RUNNING"))
        db.add(UploadBatch(task_id=task, scene_id="scene-test-001",
                           fingerprint="c" * 64))
        db.commit()
    observed = []
    def synthetic_upload(db, task_id, batch_id):
        with Session(engine) as independent:
            check = independent.scalar(select(LiveTaskSchedule).where(
                LiveTaskSchedule.task_id == task_id))
            observed.append((check.last_action, bool(check.lease_owner)))
        db.get(UploadBatch, batch_id).status = UploadState.UPLOAD_UNKNOWN
        db.commit()
    monkeypatch.setattr(live_scheduler, "live_upload_one", synthetic_upload)
    assert live_scheduler.run_schedule_once(engine) is True
    assert observed == [("upload", True)]


def test_diagnostics_identifies_wait_budget_and_unverified_export(setup_phase2, monkeypatch):
    from app.models.worker_job import OperationLog
    from app.modules.recognition.export_state import ExportState, ExportTask
    from app.modules.recognition.task_diagnostics import diagnose_task
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        batch = UploadBatch(task_id=task, scene_id="scene-test-001",
                            fingerprint="d" * 64, status=UploadState.UPLOADED,
                            batch_no="SYN-AGG-TIMEOUT")
        db.add(batch)
        db.flush()
        db.add(CasePollState(batch_id=batch.id, status="TIMED_OUT",
                             aggregation_status="PROCESSING", attempts=360,
                             last_checked_at="2026-12-14T00:00:00+00:00"))
        db.add(CaseRecord(batch_id=batch.id, case_no="STILL-PROCESSING",
                          case_status="PROCESSING"))
        db.add(ExportTask(batch_id=batch.id, case_no="STILL-PROCESSING",
                          content_type="VERIFICATION_RESULTS",
                          status=ExportState.REQUESTING))
        db.add(OperationLog(entity_type="phase118_batch", entity_id=batch.id,
                            action="step_failed", result="STEP_ERROR"))
        db.commit()
        result = diagnose_task(db, task)
        problems = result["batches"][0]["problems"]
        assert "AGGREGATION_WAIT_BUDGET_EXHAUSTED" in problems
        assert "EXPORT_REQUEST_IN_FLIGHT" in problems
        assert "SCHEDULER_STEP_FAILED" in problems
        assert db.get(CaseRecord, db.scalar(select(CaseRecord.id))).case_status == "PROCESSING"


def test_recovery_route_requires_safe_checkpoint_and_returns_paused(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task, _, _ = _prepared(client, monkeypatch)
    with Session(engine) as db:
        batch = UploadBatch(task_id=task, scene_id="scene-test-001",
                            fingerprint="e" * 64, status=UploadState.UPLOADED,
                            batch_no="SYN-POLL-RECOVERY")
        db.add(batch)
        db.add(LiveTaskSchedule(task_id=task, status="BLOCKED",
                                last_action="poll", last_result="INTERRUPTED_STEP_RECONCILE"))
        db.flush()
        db.add(CasePollState(batch_id=batch.id, status="POLLING", attempts=1))
        db.commit()
    response = client.post(f"/api/v1/phase11/api-tasks/{task}/schedule/recover-poll")
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "PAUSED"
    assert client.post(f"/api/v1/phase11/api-tasks/{task}/schedule/recover-poll").status_code == 409
