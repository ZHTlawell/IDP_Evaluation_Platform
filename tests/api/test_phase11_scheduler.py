"""Phase 11.6 scheduler tests, no network and no customer source reads."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.phase11_schedule import LiveTaskSchedule
from app.modules.recognition import live_scheduler
from app.modules.recognition.upload_state import UploadState
from test_phase2 import setup_phase2
from test_phase10_upload import _prepared


def _setup_task(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    return client, engine, task_id


def test_scheduler_default_off_does_not_start(setup_phase2, monkeypatch):
    client, engine, task_id = _setup_task(setup_phase2, monkeypatch)
    assert client.get(f"/api/v1/phase11/api-tasks/{task_id}/schedule").json()["data"]["status"] == "NOT_STARTED"
    assert client.post(f"/api/v1/phase11/api-tasks/{task_id}/schedule/start").status_code == 409
    with Session(engine) as db:
        assert db.query(LiveTaskSchedule).count() == 0


def test_pause_and_resume_do_not_call_network(setup_phase2, monkeypatch):
    _, engine, task_id = _setup_task(setup_phase2, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {"external_calls": 0})
    with Session(engine) as db:
        started = live_scheduler.change_schedule(db, task_id, run=True)
        assert started["status"] == "RUNNING"
        assert live_scheduler.change_schedule(db, task_id, run=False)["status"] == "PAUSED"
        assert live_scheduler.change_schedule(db, task_id, run=True)["status"] == "RUNNING"


def test_scheduler_step_works_with_synthetic_upload_and_respects_unknown(setup_phase2, monkeypatch):
    # Synthetic upload state machine should not depend on wall-clock source-drive cutoff.
    monkeypatch.setattr(live_scheduler, "_upload_allowed", lambda: True)
    client, engine, task_id = _setup_task(setup_phase2, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {"external_calls": 0})
    calls = []
    def upload(db, task_id, batch_id):
        calls.append(batch_id)
        row = db.get(__import__("app.modules.recognition.upload_state", fromlist=["UploadBatch"]).UploadBatch, batch_id)
        row.status = UploadState.UPLOAD_UNKNOWN
        db.commit()
        return {"status": UploadState.UPLOAD_UNKNOWN}
    monkeypatch.setattr(live_scheduler, "live_upload_one", upload)
    with Session(engine) as db:
        live_scheduler.change_schedule(db, task_id, run=True)
    assert live_scheduler.run_schedule_once(engine) is True  # plan batches
    assert live_scheduler.run_schedule_once(engine) is True  # one synthetic upload
    assert len(calls) == 1
    with Session(engine) as db:
        result = live_scheduler.schedule_status(db, task_id)
        assert result["status"] == "RUNNING"  # bad batch isolated
        assert result["manual_reconciliation"] is True
        assert result["blocked_batches"] == 1
    assert live_scheduler.run_schedule_once(engine) is True  # other batch still runs
    assert len(calls) == 2 and calls[0] != calls[1]
    with Session(engine) as db:
        result = live_scheduler.schedule_status(db, task_id)
        assert result["status"] == "BLOCKED"
        assert result["blocked_batches"] == 2
        with pytest.raises(live_scheduler.ScheduleConflict):
            live_scheduler.change_schedule(db, task_id, run=True)
    assert live_scheduler.run_schedule_once(engine) is False
    assert len(calls) == 2


def test_expired_lease_is_blocked_no_replay(setup_phase2, monkeypatch):
    _, engine, task_id = _setup_task(setup_phase2, monkeypatch)
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {})
    with Session(engine) as db:
        live_scheduler.change_schedule(db, task_id, run=True)
        row = db.query(LiveTaskSchedule).filter_by(task_id=task_id).one()
        row.lease_owner = "dead-worker"
        row.lease_until = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
        db.commit()
    with Session(engine) as db:
        assert live_scheduler.recover_expired_schedules(db) == 1
        state = live_scheduler.schedule_status(db, task_id)
        assert state["status"] == "BLOCKED"
        assert state["last_result"] == "INTERRUPTED_STEP_RECONCILE"

def test_failed_image_export_does_not_block_planned_json_slot(setup_phase2, monkeypatch):
    from test_phase10_exports import _completed
    from app.modules.recognition.export_orchestrator import prepare_export_slots
    from app.modules.recognition.export_state import ExportTask, ExportState
    from app.modules.recognition import live_scheduler
    from sqlalchemy import select
    client, engine, _ = setup_phase2
    task_id, batch_id = _completed(client,engine,monkeypatch)
    with Session(engine) as db:
        prepare_export_slots(db,batch_id)
        image=db.scalar(select(ExportTask).where(
            ExportTask.batch_id==batch_id,ExportTask.content_type=="PREPROCESSED"))
        json_slot=db.scalar(select(ExportTask).where(
            ExportTask.batch_id==batch_id,ExportTask.content_type=="VERIFICATION_RESULTS"))
        image.status=ExportState.FAILED
        db.commit()
        assert live_scheduler._next_action(db,task_id)==("export",json_slot.id)
