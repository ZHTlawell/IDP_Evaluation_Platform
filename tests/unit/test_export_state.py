"""Export slots never infer a missing server response or silently combine types."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError

from app.models.base import Base
from app.models.phase2 import Dataset, RecognitionTask
from app.modules.recognition.upload_state import UploadBatch
from app.modules.recognition.export_state import (
    ExportTask, ExportState, ExportStateConflict,
    mark_requesting, mark_acknowledged, mark_request_unknown, mark_downloaded, mark_verified, mark_receipt,
)
from app.integrations.idp.contracts import ExportContent, parse_export


def test_two_exports_distinct_and_duplicate_slot_rejected():
    engine=create_engine("sqlite+pysqlite:///:memory:",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset=Dataset(name="synthetic",source_root="demo")
        db.add(dataset); db.flush()
        rec=RecognitionTask(dataset_id=dataset.id,recognition_date="2026-12-03",mode="MOCK")
        db.add(rec); db.flush()
        batch=UploadBatch(task_id=rec.id,scene_id="scene-demo",fingerprint="0"*64)
        db.add(batch); db.flush()
        result=ExportTask(batch_id=batch.id,case_no="case-1",content_type="RESULT")
        preprocessed=ExportTask(batch_id=batch.id,case_no="case-1",content_type="PREPROCESSED")
        db.add_all([result,preprocessed]); db.commit()
        assert result.id != preprocessed.id
        mark_requesting(db,result)
        receipt = parse_export({
            "code": 0, "data": {
                "exportTaskId": "EXP-test",
                "status": "SUCCEEDED",
                "downloadUrl": "http://192.0.2.20:9000/signed.zip?sig=secret",
                "expireAt": 1796196542507,
                "cases": [{"caseNo": "case-1", "exportStatus": "SUCCEEDED", "failReason": None}]
            }, "msg": ""
        }, case_nos=("case-1",), content_type=ExportContent.RESULT)
        mark_receipt(db,result,receipt)
        assert result.status==ExportState.ACKNOWLEDGED
        assert result.expire_at_ms==1796196542507
        assert result.external_task_id=="EXP-test"
        assert "secret" not in str(result.__dict__)
        mark_downloaded(db,result,relative_path="exports/RESULT/EXP-test.zip",sha256="1"*64)
        mark_verified(db,result)
        assert result.status==ExportState.VERIFIED
        mark_requesting(db,preprocessed)
        mark_request_unknown(db,preprocessed)
        with pytest.raises(ExportStateConflict):
            mark_requesting(db,preprocessed)
        with pytest.raises(ExportStateConflict):
            mark_verified(db,preprocessed)
        assert preprocessed.status==ExportState.REQUEST_UNKNOWN
        db.add(ExportTask(batch_id=batch.id,case_no="case-1",content_type="RESULT"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    engine.dispose()


def test_pending_export_acknowledgement_is_not_unknown_or_downloadable():
    engine=create_engine("sqlite+pysqlite:///:memory:",
                         connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset=Dataset(name="pending_fixture",source_root="demo")
        db.add(dataset);db.flush()
        task=RecognitionTask(dataset_id=dataset.id,recognition_date="2026-12-09",mode="API")
        db.add(task);db.flush()
        batch=UploadBatch(task_id=task.id,scene_id="fixture",fingerprint="1"*64)
        db.add(batch);db.flush()
        slot=ExportTask(batch_id=batch.id,case_no="case-queued",
                        content_type="VERIFICATION_RESULTS")
        db.add(slot);db.commit()
        mark_requesting(db,slot)
        receipt=parse_export({"code":0,"data":{
            "exportTaskId":"EXP-queued-1","status":"PENDING",
        }},case_nos=("case-queued",),
           content_type=ExportContent.VERIFICATION_RESULTS)
        mark_receipt(db,slot,receipt)
        assert slot.status==ExportState.ACKNOWLEDGED
        assert slot.case_export_status=="PENDING"
        assert slot.external_task_id=="EXP-queued-1"
        assert not slot.zip_path
        assert "download_url" not in slot.__dict__
        with pytest.raises(ExportStateConflict):
            mark_requesting(db,slot)  # POST cannot be repeated
    engine.dispose()
