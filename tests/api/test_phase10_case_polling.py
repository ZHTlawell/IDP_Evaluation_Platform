"""Phase 10.7: case polling contract, progress and recovery regression tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.integrations.idp.contracts import CaseSnapshot
from app.modules.recognition import api_task_plan
from app.modules.recognition.case_polling import (
    CasePollConflict, CasePollEvent, CasePollState, CaseRecord,
    initialize_case_polling, poll_injected_cases, recover_interrupted_poll,
)
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.models.phase2 import RecognitionTask
from app.modules.recognition.api_task_plan import ApiTaskPlan
from test_phase2 import setup_phase2, demo_and_scan
from test_phase10_configuration import _setup


def _uploaded(client, engine, monkeypatch):
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    scene = _setup(client)
    ds, files = demo_and_scan(client)
    draft = client.post("/api/v1/phase10/drafts",json={
        "dataset_id": ds["id"], "recognition_date": "2026-12-08",
        "scene_id": scene["id"], "environment_code": "TEST", "batch_size": 1,
    })
    assert draft.status_code == 201, draft.text
    task = client.post(f"/api/v1/phase10/drafts/{draft.json()['data']['id']}/prepare")
    assert task.status_code == 201, task.text
    task_id = task.json()["data"]["task_id"]
    batches = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    assert batches.status_code == 201, batches.text
    batch_id = batches.json()["data"]["items"][0]["id"]
    with Session(engine) as db:
        batch = db.get(UploadBatch, batch_id)
        batch.status = UploadState.UPLOADED
        batch.batch_no = "IDP-SYNTH-00001"
        db.commit()
    return task_id, batch_id


class SequenceCases:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
    def cases(self, batch_no):
        assert batch_no == "IDP-SYNTH-00001"
        self.calls += 1
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return CaseSnapshot(batch_no, tuple(result["cases"]), result["aggregation"])


def _case(no="CASE01", status="COMPLETED"):
    return {"caseNo": no, "caseStatus": status}


def test_poll_progress_completes_only_with_both_indicators(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, batch_id = _uploaded(client, engine, monkeypatch)
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling",
                           json={"interval_seconds":2,"max_attempts":5})
    assert response.status_code == 201, response.text
    assert response.json()["data"]["external_calls"] == 0
    assert client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling",
                       json={"interval_seconds":3,"max_attempts":7}).json()["data"]["max_attempts"] == 5
    adapter = SequenceCases([
        {"cases":[_case("C1","PROCESSING"),_case("C2","COMPLETED")],"aggregation":"PROCESSING"},
        {"cases":[_case("C1","COMPLETED"),_case("C2","COMPLETED")],"aggregation":"PROCESSING"},
        {"cases":[_case("C1","COMPLETED"),_case("C2","COMPLETED")],"aggregation":"COMPLETED"},
    ])
    begin = datetime(2026,12,8,12,tzinfo=timezone.utc)
    with Session(engine) as db:
        with pytest.raises(CasePollConflict):
            poll_injected_cases(db,batch_id,adapter=adapter)
        first = poll_injected_cases(db,batch_id,adapter=adapter,
                                    allow_injected_execution=True,now=begin)
        assert first["status"] == "WAITING" and first["completed_cases"] == 1
        with pytest.raises(CasePollConflict):
            poll_injected_cases(db,batch_id,adapter=adapter,
                                allow_injected_execution=True,now=begin+timedelta(seconds=1))
        second = poll_injected_cases(db,batch_id,adapter=adapter,
                                     allow_injected_execution=True,now=begin+timedelta(seconds=3))
        assert second["status"] == "WAITING" and second["completed_cases"] == 2
        third = poll_injected_cases(db,batch_id,adapter=adapter,
                                    allow_injected_execution=True,now=begin+timedelta(seconds=6))
        assert third["status"] == "READY_FOR_EXPORT"
        assert third["total_cases"] == third["completed_cases"] == 2
        assert db.scalar(select(func.count(CaseRecord.id))) == 2
        assert db.scalar(select(func.count(CasePollEvent.id))) == 3
        assert db.get(RecognitionTask,task_id).status == "POLLING"  # a second batch is still unpolled
    assert adapter.calls == 3
    progress = client.get(f"/api/v1/phase10/api-tasks/{task_id}/case-polling").json()["data"]
    assert progress["batches_ready"] == 1
    events = client.get(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling/events").json()["data"]
    assert events["total"] == 3
    assert client.get(f"/api/v1/phase10/api-tasks/{task_id}/case-polling").status_code == 200


def test_error_keeps_last_cases_and_times_out_without_upload(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, batch_id = _uploaded(client,engine,monkeypatch)
    with Session(engine) as db:
        initialize_case_polling(db,batch_id,interval_seconds=1,max_attempts=2)
        adapter = SequenceCases([
            {"cases":[_case("C1","PROCESSING")],"aggregation":"PROCESSING"},
            TimeoutError("synthetic read timeout"),
        ])
        begin=datetime(2026,12,8,12,tzinfo=timezone.utc)
        poll_injected_cases(db,batch_id,adapter=adapter,allow_injected_execution=True,now=begin)
        result=poll_injected_cases(db,batch_id,adapter=adapter,allow_injected_execution=True,
                                   now=begin+timedelta(seconds=2))
        assert result["status"]=="TIMED_OUT"
        assert result["total_cases"]==1
        assert result["cases"][0]["case_status"]=="PROCESSING"
        assert result["last_error_code"]=="CASE_POLL_RESPONSE_ERROR"
        with pytest.raises(CasePollConflict):
            poll_injected_cases(db,batch_id,adapter=adapter,allow_injected_execution=True,
                                now=begin+timedelta(seconds=5))
        assert db.get(UploadBatch,batch_id).status==UploadState.UPLOADED
        assert adapter.calls==2


def test_recovery_for_interrupted_get_does_not_reupload(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    _, batch_id = _uploaded(client,engine,monkeypatch)
    with Session(engine) as db:
        state=initialize_case_polling(db,batch_id)
        state.status="POLLING"
        state.attempts=1
        db.commit()
    with Session(engine) as db:
        recovered=recover_interrupted_poll(db,batch_id)
        assert recovered["status"]=="QUERY_ERROR"
        assert recovered["last_error_code"]=="POLL_INTERRUPTED"
        assert db.get(UploadBatch,batch_id).status==UploadState.UPLOADED
        assert recover_interrupted_poll(db,batch_id)["status"]=="QUERY_ERROR"


def test_reject_not_uploaded_and_invalid_response(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, batch_id = _uploaded(client,engine,monkeypatch)
    with Session(engine) as db:
        batch=db.get(UploadBatch,batch_id)
        batch.status=UploadState.UPLOAD_UNKNOWN
        batch.batch_no=None
        db.commit()
        with pytest.raises(CasePollConflict):
            initialize_case_polling(db,batch_id)
    assert client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/case-polling",
                       json={}).status_code==409
    with Session(engine) as db:
        batch=db.get(UploadBatch,batch_id)
        batch.status=UploadState.UPLOADED
        batch.batch_no="IDP-SYNTH-00001"
        db.commit()
        initialize_case_polling(db,batch_id,interval_seconds=1,max_attempts=2)
        duplicate=SequenceCases([
            {"cases":[_case("C1"),_case("C1")],"aggregation":"COMPLETED"},
        ])
        result=poll_injected_cases(db,batch_id,adapter=duplicate,
                                   allow_injected_execution=True,now=datetime(2026,12,8,12,tzinfo=timezone.utc))
        assert result["status"]=="QUERY_ERROR"
        assert result["last_error_code"]=="CASE_POLL_RESPONSE_ERROR"
        assert result["total_cases"]==0
