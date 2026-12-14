import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_session
from app.main import app
from app.models.base import Base
from app.models.worker_job import WorkerJob
from app.workers.runner import run_once


@pytest.fixture
def client_and_engine():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    try:
        yield TestClient(app), engine
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_health_and_overview(client_and_engine):
    client, _ = client_and_engine
    assert client.get("/api/v1/health").json()["data"]["database"] == "ok"
    summary = client.get("/api/v1/overview").json()["data"]
    assert summary["idp_api_connected"] is False
    assert summary["bills"] == 0


def test_demo_job_and_worker(client_and_engine):
    client, engine = client_and_engine
    response = client.post("/api/v1/demo/jobs")
    assert response.status_code == 202
    task_id = response.json()["data"]["task_id"]
    assert client.get(f"/api/v1/demo/jobs/{task_id}").json()["data"]["status"] == "PENDING"
    assert run_once(engine) is True
    done = client.get(f"/api/v1/demo/jobs/{task_id}").json()["data"]
    assert done["status"] == "COMPLETED"
    assert json.loads(done["result"])["external_calls"] == 0
    assert run_once(engine) is False


def test_not_found_has_request_id(client_and_engine):
    client, _ = client_and_engine
    response = client.get("/api/v1/demo/jobs/missing")
    assert response.status_code == 404
    assert response.json()["error"]["request_id"]

def test_production_spa_direct_route():
    from app.core.settings import ROOT
    if not (ROOT / "frontend" / "dist").is_dir():
        pytest.skip("Frontend production bundle not built")
    response = TestClient(app).get("/evaluation")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert b"id=\"app\"" in response.content
