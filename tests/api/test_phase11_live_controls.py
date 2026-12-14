"""Phase 11: default-off routes and live state-machine regression; all synthetic."""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.modules.recognition import api_task_plan, upload_orchestrator, live_execution
from app.integrations.idp.contracts import UploadedBatch
from app.modules.recognition.upload_state import UploadState
from test_phase10_upload import _prepared
from test_phase2 import setup_phase2  # pytest fixture reused by this module


def _task(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    batch_id = client.post(
        f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan"
    ).json()["data"]["items"][0]["id"]
    return client, engine, task_id, batch_id


def test_live_routes_fail_closed_without_network(setup_phase2, monkeypatch):
    client, _, task_id, batch_id = _task(setup_phase2, monkeypatch)
    for method, url in [
        ("get", f"/api/v1/phase11/api-tasks/{task_id}/preflight"),
        ("post", f"/api/v1/phase11/api-tasks/{task_id}/batches/{batch_id}/upload"),
        ("post", f"/api/v1/phase11/api-tasks/{task_id}/batches/{batch_id}/poll"),
        ("post", f"/api/v1/phase11/api-tasks/{task_id}/batches/{batch_id}/prepare-exports"),
        ("post", f"/api/v1/phase11/api-tasks/{task_id}/batches/{batch_id}/import"),
    ]:
        response = getattr(client, method)(url)
        assert response.status_code == 409, response.text
    response = client.get(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches")
    assert response.json()["data"]["items"][0]["status"] == "INTENT"


def test_live_upload_explicit_one_shot_and_unknown_no_resend(setup_phase2, monkeypatch):
    client, engine, task_id, batch_id = _task(setup_phase2, monkeypatch)
    monkeypatch.setattr(upload_orchestrator, "_check_upload_window", lambda: None)
    monkeypatch.setattr(upload_orchestrator, "get_platform_config",
                        lambda: {"security": {"idp_api_enabled": True}})
    class DummyAdapter:
        calls = 0
        def upload(self, **kwargs):
            self.calls += 1
            raise TimeoutError("synthetic only")
    dummy = DummyAdapter()
    monkeypatch.setattr(live_execution, "_context", lambda db, tid: (None, {}, dummy))
    with Session(engine) as db:
        first = live_execution.live_upload_one(db, task_id, batch_id)
        assert first["status"] == UploadState.UPLOAD_UNKNOWN
        assert dummy.calls == 1
        with pytest.raises(live_execution.LiveExecutionConflict):
            live_execution.live_upload_one(db, task_id, batch_id)
        assert dummy.calls == 1


def test_live_preflight_rejects_changed_environment(setup_phase2, monkeypatch):
    client, engine, task_id, _ = _task(setup_phase2, monkeypatch)
    monkeypatch.setattr(live_execution, "build_live_operations", lambda *args: None)
    with Session(engine) as db:
        from app.models.phase10 import ApiEnvironment
        env = db.get(ApiEnvironment, "TEST")
        env.base_url = "https://changed.example.invalid/"
        db.commit()
        with pytest.raises(live_execution.LiveExecutionConflict, match="changed"):
            live_execution.live_preflight(db, task_id)
