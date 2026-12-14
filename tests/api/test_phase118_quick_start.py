"""Phase 11.8 quick start and asynchronous export acceptance, synthetic only."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from sqlalchemy.orm import Session

from app.modules.recognition import api_task_plan, live_scheduler
from app.api.v1 import phase118_routes
from app.integrations.idp.contracts import ExportContent, parse_export
from app.models.phase11_schedule import LiveTaskSchedule
from app.models.phase2 import Dataset
from test_phase2 import setup_phase2
from test_phase10_configuration import _setup


def test_quick_start_creates_single_scheduled_task_without_network(setup_phase2, monkeypatch, tmp_path):
    client, engine, _ = setup_phase2
    scene = _setup(client)
    root = tmp_path / "fixture_pdf_only"
    root.mkdir()
    (root / "one.pdf").write_bytes(b"%PDF-1.4\nsynthetic fixture\n%%EOF\n")
    monkeypatch.setattr(phase118_routes, "_check_upload_window", lambda: None)
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    monkeypatch.setattr(phase118_routes, "build_live_operations", lambda *args: object())
    monkeypatch.setattr(live_scheduler, "_enabled", lambda: None)
    monkeypatch.setattr(live_scheduler, "live_preflight", lambda *args: {})
    payload = {
        "source_root": str(root), "environment_code": "TEST",
        "scene_id": scene["id"], "recognition_date": date.today().isoformat(),
        "batch_size": 1, "case_aggregation": True,
    }
    reply = client.post("/api/v1/phase118/quick-start", json=payload)
    assert reply.status_code == 201, reply.text
    data = reply.json()["data"]
    assert data["source_files"] == 1 and data["batches"] == 1
    assert data["status"] == "RUNNING" and data["external_calls"] == 0
    with Session(engine) as db:
        assert db.query(LiveTaskSchedule).count() == 1
        assert db.query(Dataset).filter_by(source_kind="LOCAL_DIRECTORY").count() == 1
    again = client.post("/api/v1/phase118/quick-start", json=payload)
    assert again.status_code == 409  # same source/date cannot create duplicate
    listing = client.get("/api/v1/phase118/tasks")
    assert listing.status_code == 200
    assert listing.json()["data"]["items"][0]["file_total"] == 1


def test_export_pending_acknowledgement_preserves_task_id_without_signed_url():
    receipt = parse_export(
        {"code": 0, "data": {"exportTaskId": "EXP-pending-123", "status": "PROCESSING"}},
        case_nos=("CLAIM-TEST",), content_type=ExportContent.VERIFICATION_RESULTS)
    assert receipt.export_task_id == "EXP-pending-123"
    assert receipt.status == "PROCESSING"
    assert not receipt.download_url
    assert receipt.successful_cases == ()


def test_export_success_without_signed_url_is_rejected():
    import pytest
    from app.integrations.idp.contracts import ContractError
    with pytest.raises(ContractError, match="downloadUrl"):
        parse_export(
            {"code": 0, "data": {"exportTaskId": "EXP-suc", "status": "SUCCEEDED"}},
            case_nos=("CLAIM-TEST",), content_type=ExportContent.VERIFICATION_RESULTS)
