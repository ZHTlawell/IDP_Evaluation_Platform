"""Phase 13 privacy, isolation, lookup and read-only diagnostic tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path

import pytest

from app.core import audit_reader
from app.core import logging_config
from app.core.logging_config import configure_logging, emit_event, bind_task, reset_task, set_trace, reset_trace
from app.core.audit_reader import read_events
from test_phase2 import setup_phase2


@pytest.fixture
def isolated_events(monkeypatch, tmp_path):
    folder = tmp_path / "events"
    monkeypatch.setattr(audit_reader, "_directory", lambda: folder)
    configure_logging(folder=folder)
    yield folder
    # Close audit file handles before pytest removes temporary fixtures.
    configure_logging(folder=folder)


def test_audit_does_not_persist_secret_or_raw_message(isolated_events):
    secret = "SK-SYNTHETIC-DO-NOT-LOG"
    emit_event("idp_api", "request_failed", level="ERROR",
               task_id="task-test-123", batch_id="batch-test-123",
               error_code="SSL_ERROR", stage="upload", status="UNKNOWN",
               duration_ms=1200, http_status=502,
               message=secret, authorization=f"Bearer {secret}",
               signed_url="https://example.invalid/download?token=private",
               file_path="X:\\customer\\private.pdf")
    files = list(isolated_events.glob("events-*.jsonl"))
    assert len(files) == 1
    raw = files[0].read_text(encoding="utf-8")
    assert secret not in raw and "example.invalid" not in raw
    assert "private.pdf" not in raw and "authorization" not in raw
    item = json.loads(raw.strip())
    assert item["module"] == "idp_api" and item["error_code"] == "SSL_ERROR"
    assert item["status"] == "UNKNOWN" and item["duration_ms"] == 1200
    assert "message" not in item


def test_context_isolation_and_safe_identifiers(isolated_events):
    token = set_trace("trace-test123")
    task = bind_task("task-abc123", "batch-xyz789")
    emit_event("task", "schedule_step_started", stage="upload", status="STARTED")
    reset_task(task)
    reset_trace(token)
    emit_event("task", "schedule_step_finished", stage="poll", status="COMPLETED",
               task_id="SECRET?token=999", error_code="LEAK:SECRET")
    rows = read_events(module="task")["items"]
    first = next(r for r in rows if r["event"] == "schedule_step_started")
    second = next(r for r in rows if r["event"] == "schedule_step_finished")
    assert first["trace_id"] == "trace-test123"
    assert first["task_id"] == "task-abc123"
    assert first["batch_id"] == "batch-xyz789"
    assert "task_id" not in second and "error_code" not in second


def test_invalid_module_event_are_dropped(isolated_events):
    emit_event("not_a_module", "request_started")
    emit_event("api", "bad event with PII")
    assert read_events()["total"] == 0


def test_filter_pagination_and_datetime(isolated_events):
    emit_event("task", "upload_attempt_started", task_id="task01", status="STARTED")
    emit_event("idp_api", "upload_unknown", task_id="task01", batch_id="batch01",
               level="ERROR", error_code="SSL_ERROR", status="UPLOAD_UNKNOWN")
    emit_event("api", "http_request_finished", status="SUCCEEDED", http_status=200)
    assert read_events(task_id="task01")["total"] == 2
    assert read_events(level="ERROR", module="idp_api")["total"] == 1
    assert read_events(page_size=1, page=2)["items"]
    assert read_events(batch_id="batch01")["items"][0]["error_code"] == "SSL_ERROR"
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert read_events(since=future)["total"] == 0
    with pytest.raises(ValueError):
        read_events(module="unknown")
    with pytest.raises(ValueError):
        read_events(task_id="secret?token=bad")
    with pytest.raises(ValueError):
        read_events(since="2026-12-15T09:00:00")
    with pytest.raises(ValueError):
        read_events(page_size=1001)


def test_rotation_and_local_cleanup(isolated_events):
    handler = logging_config._LOGGER.handlers[0]
    handler.maxBytes = 420
    for i in range(12):
        emit_event("worker", "local_job_finished", task_id=f"task{i:02d}",
                   status="COMPLETED")
    assert list(isolated_events.glob("events-*.jsonl.1"))
    old = isolated_events / "events-123-abcdef123456.jsonl"
    old.write_text("{}\n")
    stamp = (datetime.now(timezone.utc) - timedelta(days=35)).timestamp()
    os.utime(old, (stamp, stamp))
    logging_config._purge_old(isolated_events)
    assert not old.exists()


def test_log_read_only_api_and_export(isolated_events, setup_phase2):
    client, _, _ = setup_phase2
    emit_event("error", "upload_unknown", level="ERROR", task_id="task-synthetic",
               error_code="SSL_ERROR")
    response = client.get("/api/v1/system/logs", params={"module": "error", "task_id": "task-synthetic"})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["error_code"] == "SSL_ERROR"
    assert "status" not in data["items"][0]
    bad = client.get("/api/v1/system/logs", headers={"Origin": "https://outside.example"})
    assert bad.status_code == 403
    invalid = client.get("/api/v1/system/logs", params={"trace_id": "../etc/passwd"})
    assert invalid.status_code == 422
    exported = client.get("/api/v1/system/logs/export", params={"task_id": "task-synthetic"})
    assert exported.status_code == 200
    assert "SSL_ERROR" in exported.text
    assert "Authorization" not in exported.text


def test_http_middleware_creates_audit_without_query_string(isolated_events, setup_phase2):
    client, _, _ = setup_phase2
    response = client.get("/api/v1/overview?fake_token=NEVER_PERSIST")
    assert response.status_code == 200
    rows = read_events(event="http_request_finished")["items"]
    assert rows and rows[0]["module"] == "api"
    assert rows[0]["trace_id"] == response.headers["x-request-id"]
    assert rows[0]["operation"] == "get_overview"
    for path in isolated_events.glob("events-*.jsonl"):
        assert "NEVER_PERSIST" not in path.read_text(encoding="utf-8")


def test_transport_failure_records_only_safe_application_stack(isolated_events):
    from unittest.mock import MagicMock
    import requests
    from app.integrations.idp.transport import RequestsTransport

    secret = "Bearer PRIVATE-SYNTHETIC-KEY-DO-NOT-LOG"
    fake = MagicMock()
    fake.request.side_effect = requests.exceptions.SSLError(
        f"bad certificate, {secret}, https://example.invalid/?token=private"
    )
    transport = RequestsTransport(session=fake)
    with pytest.raises(requests.exceptions.SSLError):
        transport.request("POST", "https://example.invalid/ai/open/v1/idp/files/upload")
    found = read_events(event="request_failed", module="idp_api")["items"]
    assert len(found) == 1
    row = found[0]
    assert row["error_code"] == "SSL_ERROR"
    assert row["status"] == "UNKNOWN"
    assert row["exception_type"] == "SSLError"
    assert row["source"].endswith("transport.py")
    assert row["stack"]
    assert all("C:\\" not in item["source"] and ".." not in item["source"]
               for item in row["stack"])
    for file in isolated_events.glob("events-*.jsonl"):
        content = file.read_text(encoding="utf-8")
        assert secret not in content
        assert "token=private" not in content


def test_export_more_than_one_page_is_bounded_but_not_first_page_only(isolated_events, setup_phase2):
    client, _, _ = setup_phase2
    for i in range(65):
        emit_event("worker", "local_job_finished", task_id=f"task-export-{i:03d}",
                   status="COMPLETED")
    response = client.get("/api/v1/system/logs/export", params={"module": "worker"})
    assert response.status_code == 200
    assert response.headers["x-log-export-truncated"] == "false"
    assert "task-export-064" in response.text
    assert response.text.count("task-export-") == 65


def test_bounded_reader_discloses_truncation(isolated_events):
    for i in range(325):
        emit_event("task", "upload_attempt_started", task_id=f"task-tail-{i:03d}")
    response = read_events(module="task")
    assert response["total"] <= 300
    assert response["truncated"] is True
    assert response["items"]


def test_json_logs_never_follow_symlinked_parents(isolated_events, tmp_path):
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(isolated_events, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("This Windows account cannot create symlinks")
    with pytest.raises(ValueError, match="symlink or junction"):
        configure_logging(folder=linked / "sub")
