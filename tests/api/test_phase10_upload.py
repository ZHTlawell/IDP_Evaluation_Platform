"""Phase 10.6: deterministic upload batching and injected transport safety."""
from __future__ import annotations

import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.integrations.idp.contracts import UploadedBatch
from app.modules.recognition import api_task_plan
from app.modules.recognition.upload_orchestrator import (
    UploadPlanError, UploadBatchItem, plan_upload_batches, list_upload_batches,
    run_injected_upload_batch,
)
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.models.worker_job import WorkerJob
from test_phase2 import setup_phase2, demo_and_scan
from test_phase10_configuration import _setup


def _prepared(client, monkeypatch):
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    scene = _setup(client)
    ds, files = demo_and_scan(client)
    r = client.post("/api/v1/phase10/drafts", json={
        "dataset_id": ds["id"], "recognition_date": "2026-12-08",
        "scene_id": scene["id"], "environment_code": "TEST",
        "batch_size": 1, "concurrency": 2,
    })
    assert r.status_code == 201, r.text
    draft_id = r.json()["data"]["id"]
    prepare = client.post(f"/api/v1/phase10/drafts/{draft_id}/prepare")
    assert prepare.status_code == 201, prepare.text
    return prepare.json()["data"]["task_id"], ds, files


def test_batch_plan_idempotent_no_network(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, ds, files = _prepared(client, monkeypatch)
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    assert response.status_code == 201, response.text
    body = response.json()["data"]
    assert body["total"] == 2 and body["external_calls"] == 0
    assert [b["file_count"] for b in body["items"]] == [1, 1]
    assert [b["status"] for b in body["items"]] == ["INTENT", "INTENT"]
    assert len({b["fingerprint"] for b in body["items"]}) == 2
    assert client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan").json()["data"]["items"] == body["items"]
    with Session(engine) as db:
        assert db.scalar(select(func.count(UploadBatch.id))) == 2
        assert db.scalar(select(func.count(UploadBatchItem.id))) == 2
        assert db.scalar(select(func.count(WorkerJob.id))) == 0


def test_injected_upload_success_persists_batch_number(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    batches = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan").json()["data"]["items"]
    class FakeAdapter:
        calls = 0
        def upload(self, **kwargs):
            self.calls += 1
            assert kwargs["scene_id"] == "scene-test-001"
            assert len(kwargs["files"]) == 1
            assert kwargs["files"][0][1][1].read(12)
            return UploadedBatch(batch_no="BATCH-FIXTURE-001")
    from app.modules.recognition import upload_orchestrator
    monkeypatch.setattr(upload_orchestrator, "_check_upload_window", lambda: None)
    adapter = FakeAdapter()
    with Session(engine) as db:
        with pytest.raises(UploadPlanError):
            run_injected_upload_batch(db, batches[0]["id"], adapter=adapter)
        assert adapter.calls == 0
        result = run_injected_upload_batch(
            db, batches[0]["id"], adapter=adapter, allow_injected_execution=True)
        assert result["status"] == UploadState.UPLOADED
        assert result["batch_no"] == "BATCH-FIXTURE-001"
        assert adapter.calls == 1
        with pytest.raises(UploadPlanError):
            run_injected_upload_batch(
                db, batches[0]["id"], adapter=adapter, allow_injected_execution=True)
        assert adapter.calls == 1


def test_unknown_upload_prevents_automatic_resend(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    batch_id = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan").json()["data"]["items"][0]["id"]
    from app.modules.recognition import upload_orchestrator
    monkeypatch.setattr(upload_orchestrator, "_check_upload_window", lambda: None)
    class TimeoutAdapter:
        calls = 0
        def upload(self, **kwargs):
            self.calls += 1
            raise TimeoutError("synthetic timeout")
    adapter = TimeoutAdapter()
    with Session(engine) as db:
        first = run_injected_upload_batch(db, batch_id, adapter=adapter, allow_injected_execution=True)
        assert first["status"] == UploadState.UPLOAD_UNKNOWN
        assert first["batch_no"] is None
        with pytest.raises(UploadPlanError):
            run_injected_upload_batch(db, batch_id, adapter=adapter, allow_injected_execution=True)
        assert adapter.calls == 1
    view = client.get(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches").json()["data"]
    assert view["counts"]["UPLOAD_UNKNOWN"] == 1
    assert view["items"][0]["batch_no"] is None


def test_pre_send_validation_blocks_modified_source(setup_phase2, monkeypatch):
    client, engine, root = setup_phase2
    task_id, _, files = _prepared(client, monkeypatch)
    batch_id = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan").json()["data"]["items"][0]["id"]
    # Batch allocation uses the deterministic snapshot order, not the API's file-list order.
    from app.modules.recognition.upload_orchestrator import list_upload_batches
    with Session(engine) as db:
        batch_relative = list_upload_batches(db, task_id)[0]["files"][0]["relative_path"]
    (root / "demo" / batch_relative).write_bytes(b"synthetic edit")
    class NeverUpload:
        calls = 0
        def upload(self, **kwargs):
            self.calls += 1
    adapter = NeverUpload()
    from app.modules.recognition import upload_orchestrator
    monkeypatch.setattr(upload_orchestrator, "_check_upload_window", lambda: None)
    with Session(engine) as db:
        with pytest.raises(UploadPlanError):
            run_injected_upload_batch(db, batch_id, adapter=adapter, allow_injected_execution=True)
        assert db.get(UploadBatch, batch_id).status == UploadState.FAILED_PRE_SEND
    assert adapter.calls == 0
