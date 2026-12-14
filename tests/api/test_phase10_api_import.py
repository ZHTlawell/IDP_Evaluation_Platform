"""Phase 10.9: verified archive association with existing API recognition items."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import hashlib
import json
import zipfile

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.phase2 import Bill, RecognitionItem, RecognitionTask, BillAnnotation
from app.modules.recognition.api_artifact_import import (
    ApiArtifactImportError, import_verified_batch,
)
from app.modules.recognition.export_state import ExportTask, ExportState
from app.modules.recognition.upload_state import UploadBatch
from app.modules.recognition.case_polling import CasePollState, CaseRecord
from app.modules.recognition.api_task_plan import ApiTaskPlan
from test_phase10_case_polling import _uploaded
from test_phase2 import setup_phase2


def _zip_bytes(files):
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for filename, raw in files.items():
            z.writestr(filename, raw)
    return buf.getvalue()


def _prepare(client, engine, monkeypatch, root, *, source_name="sample_invoice"):
    task_id, batch_id = _uploaded(client, engine, monkeypatch)
    if source_name == "sample_invoice":
        from app.modules.recognition.upload_orchestrator import list_upload_batches
        with Session(engine) as db:
            batch = next(b for b in list_upload_batches(db, task_id) if b["id"] == batch_id)
            source_name = Path(batch["files"][0]["relative_path"]).stem
    with Session(engine) as db:
        db.add(CasePollState(batch_id=batch_id, status="READY_FOR_EXPORT",
                             aggregation_status="COMPLETED", attempts=1,
                             max_attempts=10, interval_seconds=5))
        db.add(CaseRecord(batch_id=batch_id, case_no="CASE-001", case_status="COMPLETED"))
        db.commit()
    planned = client.post(
        f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan"
    )
    assert planned.status_code == 201, planned.text
    test_data = {
        "PREPROCESSED": {source_name + "_D1.png": b"synthetic image bytes"},
        "VERIFICATION_RESULTS": {source_name + "_D1.json": json.dumps({
            "fields": [{"name": "帳票ID", "value": "HG02-001"}]
        }, ensure_ascii=False).encode()},
    }
    with Session(engine) as db:
        for slot in db.scalars(select(ExportTask).where(ExportTask.batch_id == batch_id)):
            raw = _zip_bytes(test_data[slot.content_type])
            name = "EXP-" + slot.content_type
            directory = root / "exports" / slot.content_type
            expanded = directory / name
            expanded.mkdir(parents=True)
            (directory / (name + ".zip")).write_bytes(raw)
            for filename, content in test_data[slot.content_type].items():
                (expanded / filename).write_bytes(content)
            slot.status = ExportState.VERIFIED
            slot.zip_path = f"exports/{slot.content_type}/{name}.zip"
            slot.sha256 = hashlib.sha256(raw).hexdigest()
            slot.zip_size = len(raw)
        db.commit()
    return task_id, batch_id


def test_import_unique_source_and_idempotent(setup_phase2, monkeypatch, tmp_path):
    client, engine, _ = setup_phase2
    root = tmp_path / "offline-workspace"
    root.mkdir()
    task_id, batch_id = _prepare(client, engine, monkeypatch, root)
    from app.modules.recognition import api_artifact_import
    monkeypatch.setattr(api_artifact_import, "WORKSPACE", root)
    first = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified")
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["bills_created"] == 1
    assert data["artifacts_linked"] == 2
    assert data["external_calls"] == 0
    second = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified")
    assert second.status_code == 200, second.text
    assert second.json()["data"]["bills_created"] == 0
    assert second.json()["data"]["artifacts_linked"] == 0
    with Session(engine) as db:
        assert db.scalar(select(func.count(RecognitionTask.id))) == 1
        assert db.scalar(select(func.count(RecognitionItem.id))) == 2
        assert db.scalar(select(func.count(Bill.id))) == 1
        assert db.scalar(select(func.count(BillAnnotation.id))) == 0


def test_import_missing_verified_zip_is_rejected(setup_phase2, monkeypatch, tmp_path):
    client, engine, _ = setup_phase2
    root = tmp_path / "offline-workspace"
    root.mkdir()
    task_id, batch_id = _prepare(client, engine, monkeypatch, root)
    from app.modules.recognition import api_artifact_import
    monkeypatch.setattr(api_artifact_import, "WORKSPACE", root)
    with Session(engine) as db:
        slot = db.scalar(select(ExportTask).where(ExportTask.content_type == "PREPROCESSED"))
        slot.sha256 = "0" * 64
        db.commit()
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified")
    assert response.status_code == 409
    with Session(engine) as db:
        assert db.scalar(select(func.count(Bill.id))) == 0


def test_import_unmatched_filename_blocks_without_new_bill(setup_phase2, monkeypatch, tmp_path):
    client, engine, _ = setup_phase2
    root = tmp_path / "offline-workspace"
    root.mkdir()
    task_id, batch_id = _prepare(client, engine, monkeypatch, root, source_name="unrelated")
    from app.modules.recognition import api_artifact_import
    monkeypatch.setattr(api_artifact_import, "WORKSPACE", root)
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/import-verified")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["issues"] > 0
    with Session(engine) as db:
        assert db.scalar(select(func.count(Bill.id))) == 0
        plan = db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id == task_id))
        assert plan.status == "BLOCKED"
