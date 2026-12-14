"""Phase 11.9 safety and regression tests. Synthetic adapters only."""
from __future__ import annotations

from io import BytesIO
import zipfile

import pytest
from sqlalchemy.orm import Session

from app.modules.recognition.case_polling import (
    _derive_status, CaseRecord, CasePollState, reconcile_terminal_case_state
)
from app.modules.recognition.export_archiver import ExportArchiveError, archive_export
from app.modules.recognition.task_diagnostics import diagnose_task
from app.modules.recognition import live_scheduler
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.integrations.idp.contracts import ExportContent, ExportReceipt, ExportCaseResult
from test_phase2 import setup_phase2
from test_phase10_upload import _prepared


class EmptyZipDownloader:
    def download_to(self, url, output, *, max_bytes):
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w"):
            pass
        data = buffer.getvalue()
        assert len(data) == 22
        output.write(data)
        import hashlib
        return len(data), hashlib.sha256(data).hexdigest()


def test_known_exception_is_terminal():
    assert _derive_status([("CASE1", "EXCEPTION")], "COMPLETED") == "NEEDS_REVIEW"
    assert _derive_status([("CASE1", "WAITING")], "COMPLETED") == "WAITING"
    assert _derive_status([("CASE1", "COMPLETED")], "COMPLETED") == "READY_FOR_EXPORT"


def test_empty_export_zip_cannot_be_verified(tmp_path):
    import time
    receipt = ExportReceipt("EXP-synthetic", "SUCCEEDED", "http://localhost/signed",
                            int(time.time() * 1000) + 60000,
                            (ExportCaseResult("CASE1", "SUCCEEDED", None),),
                            ExportContent.PREPROCESSED)
    with pytest.raises(ExportArchiveError, match="no files"):
        archive_export(receipt=receipt, downloader=EmptyZipDownloader(),
                       workspace=tmp_path)
    assert not list(tmp_path.rglob("EXP-synthetic.zip"))


def test_old_waiting_exception_reconciles_without_http(setup_phase2, monkeypatch):
    client, engine, _ = setup_phase2
    task_id, _, _ = _prepared(client, monkeypatch)
    response = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    batch_id = response.json()["data"]["items"][0]["id"]
    with Session(engine) as db:
        batch = db.get(UploadBatch, batch_id)
        batch.status = UploadState.UPLOADED
        batch.batch_no = "IDP-SYN-RECOVER"
        db.commit()
        state = CasePollState(batch_id=batch_id, status="WAITING",
                              aggregation_status="COMPLETED", attempts=200,
                              next_poll_at="2026-12-09T12:00:00+00:00")
        db.add(state)
        db.add(CaseRecord(batch_id=batch_id, case_no="CASE-SYN",
                          case_status="EXCEPTION"))
        db.commit()
        assert live_scheduler._next_action(db, task_id) == ("reconcile_case", batch_id)
        summary = reconcile_terminal_case_state(db, batch_id)
        assert summary["status"] == "NEEDS_REVIEW"
        assert summary["last_error_code"] == "CASE_TERMINAL_EXCEPTION"
        assert summary["attempts"] == 200
        assert live_scheduler._next_action(db, task_id)[0] != "poll"
        result = diagnose_task(db, task_id)
        assert result["counts"]["EXCEPTION"] == 1
        assert "CASE_EXCEPTION" in result["batches"][0]["problems"]
