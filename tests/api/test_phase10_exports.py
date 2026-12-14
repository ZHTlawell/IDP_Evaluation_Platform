"""Phase 10.8 offline dual export and secure ZIP test."""
from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session
from app.integrations.idp.contracts import ExportCaseResult, ExportContent, ExportReceipt
from app.modules.recognition.export_orchestrator import (
    prepare_export_slots, run_injected_export, archive_injected_export,
    ExportPlanConflict,
)
from app.modules.recognition.export_state import ExportState, ExportTask
from app.modules.recognition.case_polling import CasePollState, CaseRecord
from app.modules.recognition.upload_state import UploadBatch, UploadState
from test_phase10_case_polling import _uploaded
from test_phase2 import setup_phase2


def _completed(client, engine, monkeypatch):
    task_id, batch_id = _uploaded(client, engine, monkeypatch)
    with Session(engine) as db:
        db.add(CasePollState(batch_id=batch_id, status="READY_FOR_EXPORT",
                             aggregation_status="COMPLETED",attempts=1,
                             max_attempts=10, interval_seconds=5))
        db.add(CaseRecord(batch_id=batch_id,case_no="CASE-DEMO",case_status="COMPLETED"))
        db.commit()
    return task_id,batch_id


def _receipt(kind, *, status="SUCCEEDED"):
    return ExportReceipt(
        export_task_id="EXPORT_FIXTURE_"+kind.value,
        status=status,
        download_url="https://signed.example.test/zip?signature=memory-only",
        expire_at_ms=4102444800000,
        cases=(ExportCaseResult("CASE-DEMO","SUCCEEDED",None),),
        content_type=kind,
    )


class FakeExporter:
    def __init__(self, *, fail=False):
        self.calls=0
        self.fail=fail
    def export(self, *,case_nos,content_type):
        self.calls+=1
        assert case_nos==("CASE-DEMO",)
        if self.fail:
            raise TimeoutError("fake")
        return _receipt(content_type)


class FakeDownloader:
    def __init__(self, zip_bytes, *, fake_hash=False):
        self.data=zip_bytes
        self.fake_hash=fake_hash
        self.calls=0
    def download_to(self, signed_url,output,*,max_bytes):
        assert signed_url.endswith("memory-only")
        assert self.calls==0
        self.calls+=1
        assert len(self.data)<=max_bytes
        output.write(self.data)
        return len(self.data),("0"*64 if self.fake_hash else hashlib.sha256(self.data).hexdigest())


def _zip(name="demo.json",body=b'{"answer":"synthetic"}'):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w") as arc:
        arc.writestr(name,body)
    return stream.getvalue()


def test_two_export_slots_idempotent_and_no_external_request(setup_phase2,monkeypatch):
    client,engine,_=setup_phase2
    task_id,batch_id=_completed(client,engine,monkeypatch)
    url=f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan"
    first=client.post(url)
    assert first.status_code==201,first.text
    assert first.json()["data"]["total"]==2
    assert first.json()["data"]["external_calls"]==0
    assert client.post(url).json()["data"]["total"]==2
    slots=client.get(f"/api/v1/phase10/api-tasks/{task_id}/export-slots").json()["data"]
    assert {s["content_type"] for s in slots["items"]}=={"PREPROCESSED","VERIFICATION_RESULTS"}
    assert slots["total"]==2 and slots["verified"]==0
    assert all(s["status"]=="PLANNED" for s in slots["items"])


def test_injected_export_download_and_hash(setup_phase2,monkeypatch,tmp_path):
    client,engine,_=setup_phase2
    task_id,batch_id=_completed(client,engine,monkeypatch)
    slots=client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan")
    assert slots.status_code==201
    with Session(engine) as db:
        for slot in db.query(ExportTask).order_by(ExportTask.content_type).all():
            fake=FakeExporter()
            try:
                run_injected_export(db,slot.id,adapter=fake)
                assert False,"must reject without explicit permission"
            except ExportPlanConflict:
                pass
            receipt=run_injected_export(db,slot.id,adapter=fake,allow_injected_execution=True)
            assert receipt is not None and fake.calls==1
            assert db.get(ExportTask,slot.id).status==ExportState.ACKNOWLEDGED
            assert "memory-only" not in str(db.get(ExportTask,slot.id).__dict__)
            download=FakeDownloader(_zip(slot.content_type+".txt"))
            out=archive_injected_export(db,slot.id,receipt=receipt,downloader=download,
                                        allow_injected_execution=True,workspace=tmp_path)
            assert out["status"]==ExportState.VERIFIED
            assert (tmp_path/out["zip_path"]).exists()
            assert download.calls==1
            assert db.get(ExportTask,slot.id).sha256==out["sha256"]
    listing=client.get(f"/api/v1/phase10/api-tasks/{task_id}/export-slots").json()["data"]
    assert listing["verified"]==2
    assert all("download_url" not in str(s) for s in listing["items"])


def test_export_timeout_is_unknown_not_retried(setup_phase2,monkeypatch):
    client,engine,_=setup_phase2
    task_id,batch_id=_completed(client,engine,monkeypatch)
    client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan")
    with Session(engine) as db:
        slot=db.query(ExportTask).first()
        fake=FakeExporter(fail=True)
        response=run_injected_export(db,slot.id,adapter=fake,allow_injected_execution=True)
        assert response is None
        assert db.get(ExportTask,slot.id).status==ExportState.REQUEST_UNKNOWN
        try:
            run_injected_export(db,slot.id,adapter=fake,allow_injected_execution=True)
            assert False,"must reject replay"
        except ExportPlanConflict:
            pass
        assert fake.calls==1


def test_unsafe_zip_fails_without_replay(setup_phase2,monkeypatch,tmp_path):
    client,engine,_=setup_phase2
    task_id,batch_id=_completed(client,engine,monkeypatch)
    client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/{batch_id}/export-slots/plan")
    with Session(engine) as db:
        slot=db.query(ExportTask).first()
        receipt=run_injected_export(db,slot.id,adapter=FakeExporter(),allow_injected_execution=True)
        assert receipt is not None
        try:
            archive_injected_export(db,slot.id,receipt=receipt,
                                    downloader=FakeDownloader(_zip("../escape.txt")),
                                    allow_injected_execution=True,workspace=tmp_path)
            assert False,"ZIP traversal must fail"
        except ExportPlanConflict:
            pass
        assert db.get(ExportTask,slot.id).status==ExportState.FAILED
        assert not (tmp_path/"escape.txt").exists()
