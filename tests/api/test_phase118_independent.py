"""Independent-batch scheduler regression: no external API calls."""
from __future__ import annotations
from sqlalchemy.orm import Session

from app.modules.recognition import live_scheduler
from app.modules.recognition.case_polling import CaseRecord, initialize_case_polling
from app.modules.recognition.export_orchestrator import prepare_export_slots
from app.modules.recognition.export_state import ExportState, ExportTask
from app.modules.recognition.upload_state import UploadBatch, UploadState
from test_phase2 import setup_phase2
from test_phase10_upload import _prepared


def test_ready_batch_exports_while_other_batch_has_not_uploaded(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    ids = [b["id"] for b in response.json()["data"]["items"]]
    monkeypatch.setattr(live_scheduler, "_upload_allowed", lambda: True)
    with Session(engine) as db:
        first = db.get(UploadBatch, ids[0])
        first.status = UploadState.UPLOADED
        first.batch_no = "BATCH-SYNTHETIC"
        db.commit()
        poll = initialize_case_polling(db, first.id)
        poll.status = "READY_FOR_EXPORT"
        poll.aggregation_status = "COMPLETED"
        db.add(CaseRecord(batch_id=first.id, case_no="CASE-SYN", case_status="COMPLETED"))
        db.commit()
        assert live_scheduler._next_action(db, task_id) == ("plan_exports", first.id)
        slots = prepare_export_slots(db, first.id)
        action, target = live_scheduler._next_action(db, task_id)
        assert action == "export" and target in [s.id for s in slots]
        db.get(ExportTask, target).status = ExportState.REQUEST_UNKNOWN
        db.commit()
        # The unknown export is never repeated; another batch can still upload.
        assert live_scheduler._next_action(db, task_id) == ("upload", ids[1])
        status = live_scheduler.schedule_status(db, task_id)
        assert status["blocked_batches"] == 1
        assert status["manual_reconciliation"] is True
