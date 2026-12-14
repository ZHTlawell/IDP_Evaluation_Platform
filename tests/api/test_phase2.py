from __future__ import annotations
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_session
from app.main import app
from app.models.base import Base
from app.workers.runner import run_once
import app.modules.data_source.service as data_service
import app.modules.data_source.demo_fixtures as demo_fixtures


@pytest.fixture
def setup_phase2(monkeypatch, tmp_path):
    root = tmp_path / "workspace"
    source_root = root / "staging" / "source_files"
    source_root.mkdir(parents=True)
    monkeypatch.setattr(data_service, "LOCAL_ROOT", source_root)
    monkeypatch.setattr(demo_fixtures, "WORKSPACE", root)
    engine = create_engine("sqlite+pysqlite:///:memory:",
                           connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    def override():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        yield TestClient(app), engine, source_root
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def demo_and_scan(client):
    dataset = client.post("/api/v1/datasets/demo")
    assert dataset.status_code == 201, dataset.text
    ds = dataset.json()["data"]
    scan = client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert scan.status_code == 200, scan.text
    assert scan.json()["data"]["total"] == 2
    files = client.get(f"/api/v1/datasets/{ds['id']}/files").json()["data"]
    assert files["total"] == 2
    return ds, files["items"]


def test_demo_dataset_and_scan_are_idempotent(setup_phase2):
    client, _, source_root = setup_phase2
    ds, files = demo_and_scan(client)
    assert (source_root / "demo" / "sample_receipt.png").exists()
    assert client.post("/api/v1/datasets/demo").json()["data"]["id"] == ds["id"]
    assert client.post(f"/api/v1/datasets/{ds['id']}/scan").json()["data"]["new"] == 0
    assert all(len(f["sha256"]) == 64 for f in files)


def test_mock_recognition_worker_and_no_same_day_repeat(setup_phase2):
    client, engine, _ = setup_phase2
    ds, files = demo_and_scan(client)
    body = {"dataset_id": ds["id"], "recognition_date": "2026-12-03",
            "mode": "MOCK", "source_file_ids": [f["id"] for f in files]}
    created = client.post("/api/v1/recognition/tasks", json=body)
    assert created.status_code == 202, created.text
    task_id = created.json()["data"]["task_id"]
    assert created.json()["data"]["external_calls"] == 0
    assert client.post("/api/v1/recognition/tasks", json=body).status_code == 409
    assert run_once(engine) is True
    detail = client.get("/api/v1/recognition/tasks/" + task_id).json()["data"]
    assert detail["status"] == "MOCK_COMPLETED"
    assert detail["item_count"] == 2
    assert all(x["status"] == "MOCK_COMPLETED" for x in detail["items"])
    assert client.post("/api/v1/recognition/tasks", json={**body,"recognition_date": "2026-12-04"}).status_code == 202


def test_live_and_outside_paths_fail_closed(setup_phase2):
    client, _, _ = setup_phase2
    assert client.post("/api/v1/datasets", json={
        "name":"unsafe","source_root":"X:\\customer\\data"}).status_code == 422
    assert client.post("/api/v1/datasets", json={
        "name":"unsafe2","source_root":"../../outside"}).status_code == 422
    ds, _ = demo_and_scan(client)
    live = client.post("/api/v1/recognition/tasks",json={
        "dataset_id":ds["id"], "recognition_date":"2026-12-03","mode":"LIVE"})
    assert live.status_code == 503
    status = client.get("/api/v1/recognition/integration-status").json()["data"]
    assert status["real_upload_enabled"] is False


def test_file_changed_since_scan_blocks_task(setup_phase2):
    client, _, root = setup_phase2
    ds, _ = demo_and_scan(client)
    (root / "demo" / "sample_receipt.png").write_bytes(b"changed")
    task = client.post("/api/v1/recognition/tasks",json={
        "dataset_id":ds["id"],"recognition_date":"2026-12-03","mode":"MOCK"})
    assert task.status_code == 409
    assert "SOURCE_HASH_MISMATCH" in task.text


def test_scan_does_not_rewrite_local_sample(setup_phase2):
    client, _, root = setup_phase2
    ds, _ = demo_and_scan(client)
    demo_file = root / "demo" / "sample_invoice.png"
    old = demo_file.read_bytes()
    client.post(f"/api/v1/datasets/{ds['id']}/scan")
    assert demo_file.read_bytes() == old


def test_mock_export_file_matching_preview(setup_phase2):
    client, _, _ = setup_phase2
    result = client.post("/api/v1/recognition/mock-artifact-preview", json={
        "images": ["source_D1.png", "source_D2_P1.png"],
        "json_files": ["source_D1.json"],
        "classified": {"source_D1": "HG02-001", "source_D2_P1": None}
    })
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert [x["status"] for x in data["bills"]] == ["READY", "NO_ANNOTATION"]
    assert data["external_calls"] == 0
    classified_missing = client.post("/api/v1/recognition/mock-artifact-preview", json={
        "images": ["source_D1.png"], "json_files": [],
        "classified": {"source_D1": "HG02-001"}
    })
    assert classified_missing.status_code == 200
    assert classified_missing.json()["data"]["exceptions"] == ["CLASSIFIED_JSON_MISSING:source_D1"]
    ambiguous = client.post("/api/v1/recognition/mock-artifact-preview", json={
        "images": ["source_D1.png", "source_D1.jpg"], "json_files": [],
        "classified": {"source_D1": "HG02-001"}
    })
    assert ambiguous.status_code == 422
