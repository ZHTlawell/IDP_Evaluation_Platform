from __future__ import annotations

from sqlalchemy.orm import Session
from app.models.phase2 import RecognitionTask
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.export_state import ExportTask, ExportState
from test_phase2 import setup_phase2


def test_recovery_status_never_resubmits_upload_or_export(setup_phase2):
    client, engine, _ = setup_phase2
    ds = client.post("/api/v1/datasets/demo").json()["data"]
    with Session(engine) as db:
        task = RecognitionTask(dataset_id=ds["id"], recognition_date="2026-12-03", mode="LIVE", status="PENDING")
        db.add(task)
        db.flush()
        uploaded = UploadBatch(task_id=task.id, scene_id="SCENE1", status=UploadState.UPLOADED,
                               batch_no="batch-safe-1", fingerprint="a" * 64)
        unknown = UploadBatch(task_id=task.id, scene_id="SCENE2", status=UploadState.UPLOAD_UNKNOWN,
                              fingerprint="b" * 64)
        db.add_all([uploaded, unknown])
        db.flush()
        safe_export = ExportTask(batch_id=uploaded.id, case_no="case1", content_type="RESULT",
                                 status=ExportState.VERIFIED, zip_path="imports/test.zip", sha256="a"*64)
        unresolved = ExportTask(batch_id=uploaded.id, case_no="case1", content_type="PREPROCESSED",
                                status=ExportState.REQUEST_UNKNOWN)
        db.add_all([safe_export, unresolved])
        db.commit()
        task_id = task.id
    response = client.get(f"/api/v1/recognition/tasks/{task_id}/recovery")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["task_id"] == task_id
    assert data["read_only"] is True
    assert data["external_calls"] == 0
    assert data["automatic_retry_enabled"] is False
    assert data["manual_reconciliation_required"] is True
    assert data["upload_summary"]["UPLOAD_UNKNOWN"] == 1
    assert data["export_summary"]["REQUEST_UNKNOWN"] == 1
    assert data["export_summary"]["VERIFIED"] == 1
    assert data["uploads"][0]["can_resume_upload"] is False
    assert not any("token" in str(k).lower() or "download_url" in str(k).lower()
                   for row in data["exports"] for k in row)
    assert client.get("/api/v1/recognition/tasks/00000000-0000-4000-8000-000000000000/recovery").status_code == 404
