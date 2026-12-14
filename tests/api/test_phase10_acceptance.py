"""Phase 10.10: multi-batch and cross-case acceptance regression."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.phase2 import Bill, RecognitionItem, RecognitionTask, BillAnnotation, SourceFile
from app.models.worker_job import WorkerJob
from app.modules.recognition.api_task_plan import ApiTaskPlan
from app.modules.recognition.upload_state import UploadBatch, UploadState
from app.modules.recognition.case_polling import CasePollState, CaseRecord
from app.modules.recognition.export_state import ExportTask, ExportState
from app.modules.recognition.upload_orchestrator import list_upload_batches
from app.modules.recognition.api_artifact_import import import_verified_batch
from test_phase10_api_import import _zip_bytes
from test_phase2 import setup_phase2, demo_and_scan
from test_phase10_configuration import _setup


def _prepared_two_batches(client, engine, monkeypatch):
    from app.modules.recognition import api_task_plan
    monkeypatch.setattr(api_task_plan, "_check_upload_window", lambda: None)
    scene = _setup(client)
    dataset, _ = demo_and_scan(client)
    draft = client.post("/api/v1/phase10/drafts", json={
        "dataset_id": dataset["id"], "recognition_date": "2026-12-08",
        "scene_id": scene["id"], "environment_code": "TEST",
        "batch_size": 1,
    })
    assert draft.status_code == 201, draft.text
    prepared = client.post(f"/api/v1/phase10/drafts/{draft.json()['data']['id']}/prepare")
    assert prepared.status_code == 201, prepared.text
    task_id = prepared.json()["data"]["task_id"]
    resp = client.post(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches/plan")
    assert resp.status_code == 201, resp.text
    ids = [b["id"] for b in resp.json()["data"]["items"]]
    assert len(ids) == 2
    return task_id, ids


def _put_zip(root, slot, files):
    raw = _zip_bytes(files)
    name = "FIXTURE_" + slot.case_no + "_" + slot.content_type
    folder = root / "exports" / slot.content_type
    expanded = folder / name
    expanded.mkdir(parents=True)
    (folder / (name + ".zip")).write_bytes(raw)
    for fname, content in files.items():
        (expanded / fname).write_bytes(content)
    slot.status = ExportState.VERIFIED
    slot.zip_path = f"exports/{slot.content_type}/{name}.zip"
    slot.sha256 = hashlib.sha256(raw).hexdigest()
    slot.zip_size = len(raw)


def _fill_verified(db, batch_id, root, *, extra_case=None):
    batch=db.get(UploadBatch,batch_id)
    batch.status=UploadState.UPLOADED
    batch.batch_no="SYN-"+batch_id[:8]
    db.add(CasePollState(batch_id=batch_id,status="READY_FOR_EXPORT",aggregation_status="COMPLETED",
                         attempts=1,max_attempts=3,interval_seconds=1))
    db.add(CaseRecord(batch_id=batch_id,case_no="CASE-"+batch_id[:8],case_status="COMPLETED"))
    db.commit()
    from app.modules.recognition.export_orchestrator import prepare_export_slots
    prepare_export_slots(db,batch_id)
    files = list_upload_batches(db,batch.task_id)
    own = next(x for x in files if x["id"]==batch_id)
    source_stem = Path(own["files"][0]["relative_path"]).stem
    for slot in db.scalars(select(ExportTask).where(ExportTask.batch_id==batch_id)):
        filename=source_stem+"_D1"
        if extra_case and slot.content_type=="PREPROCESSED":
            payload={filename+".png":b"synthetic_image", extra_case+"_D1.png":b"cross-case"}
        elif slot.content_type=="PREPROCESSED":
            payload={filename+".png":b"synthetic_image"}
        else:
            payload={filename+".json":json.dumps({"fields":[{"name":"帳票ID","value":"HG02-001"}]},ensure_ascii=False).encode()}
        _put_zip(root,slot,payload)
    db.commit()


def test_multibatch_first_import_does_not_mark_whole_task_done(setup_phase2, monkeypatch, tmp_path):
    client,engine,_=setup_phase2
    task_id,batches=_prepared_two_batches(client,engine,monkeypatch)
    root=tmp_path/"workspace";root.mkdir(exist_ok=True)
    with Session(engine) as db:
        _fill_verified(db,batches[0],root)
        # second upload remains INTENT
        assert db.get(UploadBatch,batches[1]).status==UploadState.INTENT
        from app.modules.recognition import api_artifact_import
        monkeypatch.setattr(api_artifact_import,"WORKSPACE",root)
        imported=import_verified_batch(db,batches[0])
        assert imported["bills_created"]==1
        plan=db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id==task_id))
        assert plan.status!="EXPORTS_IMPORTED"
        assert db.get(RecognitionTask,task_id).status!="EXPORTS_IMPORTED"


def test_duplicate_case_file_across_case_zip_must_not_associate(setup_phase2, monkeypatch, tmp_path):
    client,engine,_=setup_phase2
    task_id,batches=_prepared_two_batches(client,engine,monkeypatch)
    root=tmp_path/"workspace";root.mkdir(exist_ok=True)
    with Session(engine) as db:
        own=list_upload_batches(db,task_id)[0]["files"][0]["relative_path"]
        other=list_upload_batches(db,task_id)[1]["files"][0]["relative_path"]
        _fill_verified(db,batches[0],root,extra_case=Path(other).stem)
        from app.modules.recognition import api_artifact_import
        monkeypatch.setattr(api_artifact_import,"WORKSPACE",root)
        stats=import_verified_batch(db,batches[0])
        assert stats["issues"]>0
        assert db.scalar(select(func.count(Bill.id)))<=1


def test_only_local_workspace_and_no_worker_jobs(setup_phase2,monkeypatch,tmp_path):
    client,engine,_=setup_phase2
    task_id,batches=_prepared_two_batches(client,engine,monkeypatch)
    listing=client.get(f"/api/v1/phase10/api-tasks/{task_id}/upload-batches")
    assert listing.status_code==200
    assert len(listing.json()["data"]["items"])==2
    with Session(engine) as db:
        assert db.scalar(select(func.count(WorkerJob.id)))==0
        assert db.scalar(select(func.count(RecognitionTask.id)))==1
        assert db.scalar(select(func.count(RecognitionItem.id)))==2


def test_complete_offline_two_batch_pipeline(setup_phase2,monkeypatch,tmp_path):
    """Real module boundaries, fake transport and synthetic ZIPs, no real HTTP."""
    from datetime import datetime,timezone
    from io import BytesIO
    from app.integrations.idp.contracts import (
        UploadedBatch, CaseSnapshot, ExportReceipt, ExportCaseResult,
    )
    from app.modules.recognition import upload_orchestrator, api_artifact_import
    from app.modules.recognition.upload_orchestrator import run_injected_upload_batch
    from app.modules.recognition.case_polling import initialize_case_polling,poll_injected_cases
    from app.modules.recognition.export_orchestrator import (
        prepare_export_slots, run_injected_export, archive_injected_export,
    )
    from app.modules.recognition.upload_state import UploadState
    from app.modules.recognition.export_state import ExportState
    client,engine,_=setup_phase2
    task_id,batches=_prepared_two_batches(client,engine,monkeypatch)
    root=tmp_path/"workspace"
    monkeypatch.setattr(upload_orchestrator,"_check_upload_window",lambda:None)
    monkeypatch.setattr(api_artifact_import,"WORKSPACE",root)

    class FakeUpload:
        calls=0
        def upload(self,*,scene_id,files,post_fields):
            self.calls+=1
            assert scene_id=="scene-test-001" and post_fields["preAggregated"]=="false"
            assert len(files)==1 and files[0][1][1].read(10)
            return UploadedBatch(batch_no=f"SYN-{self.calls}")
    class FakeCases:
        calls=0
        def cases(self,batch_no):
            self.calls+=1
            return CaseSnapshot(batch_no=batch_no,status="COMPLETED",
                                cases=({"caseNo":f"CASE-{batch_no}","caseStatus":"COMPLETED"},))
    class FakeExporter:
        calls=0
        def export(self,*,case_nos,content_type):
            self.calls+=1
            return ExportReceipt(
                export_task_id=f"EXP_{case_nos[0]}_{content_type.value}",
                status="SUCCEEDED",
                download_url="https://synthetic.invalid/zip?signature=not-a-real-secret",
                expire_at_ms=4102444800000,
                cases=(ExportCaseResult(case_no=case_nos[0],status="SUCCEEDED",fail_reason=None),),
                content_type=content_type,
            )
    class FakeDownloader:
        def __init__(self,zip_bytes):
            self.data=zip_bytes
            self.calls=0
        def download_to(self,url,output,*,max_bytes):
            self.calls+=1
            assert url.startswith("https://synthetic.invalid/")
            assert len(self.data)<max_bytes
            output.write(self.data)
            return len(self.data),hashlib.sha256(self.data).hexdigest()

    up,query,exp=FakeUpload(),FakeCases(),FakeExporter()
    with Session(engine) as db:
        for bid in batches:
            outcome=run_injected_upload_batch(
                db,bid,adapter=up,allow_injected_execution=True)
            assert outcome["status"]==UploadState.UPLOADED
        assert up.calls==2
        for bid in batches:
            initialize_case_polling(db,bid,interval_seconds=1,max_attempts=2)
            progress=poll_injected_cases(
                db,bid,adapter=query,allow_injected_execution=True,
                now=datetime(2026,12,8,12,tzinfo=timezone.utc))
            assert progress["status"]=="READY_FOR_EXPORT"
        assert query.calls==2
        assert db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id==task_id)).status=="READY_FOR_EXPORT"
        for index,bid in enumerate(batches):
            members=next(x for x in list_upload_batches(db,task_id) if x["id"]==bid)
            stem=Path(members["files"][0]["relative_path"]).stem
            for slot in prepare_export_slots(db,bid):
                receipt=run_injected_export(
                    db,slot.id,adapter=exp,allow_injected_execution=True)
                assert receipt is not None
                suffix=".png" if slot.content_type=="PREPROCESSED" else ".json"
                data=(b"synthetic image" if suffix==".png" else json.dumps(
                    {"fields":[{"name":"帳票ID","value":"HG02-001"}]},ensure_ascii=False).encode())
                downloader=FakeDownloader(_zip_bytes({stem+"_D1"+suffix:data}))
                archived=archive_injected_export(
                    db,slot.id,receipt=receipt,downloader=downloader,
                    allow_injected_execution=True,workspace=root)
                assert archived["status"]==ExportState.VERIFIED
                assert downloader.calls==1
            imported=import_verified_batch(db,bid)
            assert imported["bills_created"]==1
            plan=db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id==task_id))
            assert plan.status==("POLLING" if index==0 else "EXPORTS_IMPORTED")
        assert exp.calls==4
        assert db.scalar(select(func.count(RecognitionTask.id)))==1
        assert db.scalar(select(func.count(RecognitionItem.id)))==2
        assert db.scalar(select(func.count(Bill.id)))==2
        assert db.scalar(select(func.count(BillAnnotation.id)))==0
        assert db.scalar(select(func.count(WorkerJob.id)))==0
        assert import_verified_batch(db,batches[0])["bills_created"]==0
        assert db.scalar(select(ApiTaskPlan).where(ApiTaskPlan.task_id==task_id)).status=="EXPORTS_IMPORTED"


def test_cross_case_same_stem_is_quarantined(setup_phase2,monkeypatch,tmp_path):
    """Case A image and case B JSON must not be paired into a bill."""
    client,engine,_=setup_phase2
    task_id,batches=_prepared_two_batches(client,engine,monkeypatch)
    root=tmp_path/"workspace"
    with Session(engine) as db:
        bid=batches[0]
        members=next(x for x in list_upload_batches(db,task_id) if x["id"]==bid)
        stem=Path(members["files"][0]["relative_path"]).stem+"_D1"
        batch=db.get(UploadBatch,bid)
        batch.status=UploadState.UPLOADED
        batch.batch_no="SYN-CASE"
        db.add(CasePollState(batch_id=bid,status="READY_FOR_EXPORT",aggregation_status="COMPLETED",
                             attempts=1,max_attempts=3,interval_seconds=1))
        for no in ["CASE-A","CASE-B"]:
            db.add(CaseRecord(batch_id=bid,case_no=no,case_status="COMPLETED"))
        db.commit()
        from app.modules.recognition.export_orchestrator import prepare_export_slots
        for slot in prepare_export_slots(db,bid):
            if (slot.case_no=="CASE-A" and slot.content_type=="PREPROCESSED"):
                payload={stem+".png":b"synthetic"}
            elif (slot.case_no=="CASE-B" and slot.content_type=="VERIFICATION_RESULTS"):
                payload={stem+".json":b'{"fields":[]}'}
            else:
                payload={}
            _put_zip(root,slot,payload)
        db.commit()
        from app.modules.recognition import api_artifact_import
        monkeypatch.setattr(api_artifact_import,"WORKSPACE",root)
        result=import_verified_batch(db,bid)
        assert result["issues"]>0
        assert db.scalar(select(func.count(Bill.id)))==0
        from app.models.phase2 import RecognitionException
        assert db.scalar(select(func.count(RecognitionException.id)).where(
            RecognitionException.code=="CROSS_CASE_ARTIFACT_MISMATCH"))>=1
