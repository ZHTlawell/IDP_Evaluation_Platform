"""Phase 10.5 API task preparation: deterministic and strictly offline."""
from __future__ import annotations
import pytest
from sqlalchemy import select, func
from app.models.phase2 import RecognitionItem, RecognitionTask
from app.models.worker_job import WorkerJob
from app.modules.recognition import api_task_plan
from test_phase2 import setup_phase2, demo_and_scan
from test_phase10_configuration import _setup


def create_draft(client, ds, file_ids, scene, when="2026-12-05"):
    response = client.post("/api/v1/phase10/drafts", json={
        "dataset_id":ds["id"],"recognition_date":when,"scene_id":scene["id"],
        "environment_code":"TEST","source_file_ids":file_ids})
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def test_prepare_reserves_source_date_and_is_not_enqueued(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    scene = _setup(client)
    ds, files = demo_and_scan(client)
    draft_id = create_draft(client, ds, [files[0]["id"]], scene)
    ready = client.post(f"/api/v1/phase10/drafts/{draft_id}/prepare")
    assert ready.status_code == 201, ready.text
    data = ready.json()["data"]
    assert data["mode"] == "API" and data["status"] == "PREPARED"
    assert data["external_calls"] == 0 and data["upload_enabled"] is False
    assert client.post(f"/api/v1/phase10/drafts/{draft_id}/prepare").status_code == 409
    assert client.get(f"/api/v1/phase10/api-tasks/{data['task_id']}").json()["data"]["items"][0]["scene_id"] == "scene-test-001"
    assert client.post("/api/v1/recognition/tasks",json={
        "dataset_id": ds["id"],"recognition_date":"2026-12-05","mode":"MOCK",
        "source_file_ids":[files[0]["id"]]}).status_code == 409
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        assert db.scalar(select(func.count(RecognitionItem.id))) == 1
        assert db.scalar(select(func.count(WorkerJob.id))) == 0
        assert db.scalar(select(func.count(RecognitionTask.id))) == 1


def test_prepare_rechecks_hash_and_blocks_changed_file(setup_phase2, monkeypatch):
    client, engine, root = setup_phase2
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    scene = _setup(client)
    ds, files = demo_and_scan(client)
    draft_id = create_draft(client, ds, [files[0]["id"]], scene)
    (root / "demo" / files[0]["relative_path"]).write_bytes(b"tampered")
    response = client.post(f"/api/v1/phase10/drafts/{draft_id}/prepare")
    assert response.status_code == 409
    assert client.get("/api/v1/phase10/api-tasks").json()["data"]["total"] == 0


def test_prepare_customer_cutoff_fail_closed(setup_phase2, monkeypatch):
    client, _, _ = setup_phase2
    scene = _setup(client)
    ds, files = demo_and_scan(client)
    draft_id = create_draft(client, ds, [files[0]["id"]], scene)
    def denied(): raise api_task_plan.PlanConflict("21:00 cutoff")
    monkeypatch.setattr(api_task_plan,"_check_upload_window",denied)
    response=client.post(f"/api/v1/phase10/drafts/{draft_id}/prepare")
    assert response.status_code==409
    assert client.get("/api/v1/phase10/api-tasks").json()["data"]["total"]==0
