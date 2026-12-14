"""Manual bill type / JSON-only field preview, using isolated in-memory DB."""
from __future__ import annotations
import json
import hashlib
from pathlib import Path
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.models.base import Base
from app.models.phase2 import Dataset,SourceFile,RecognitionTask,RecognitionItem,Bill,BillArtifactFile,BillAnnotation,BillClassificationEvent
from app.models.phase10 import BillTypeDefinition
from app.modules.annotation import service as annotation
from app.modules.recognition import classification_management as classification

def test_unknown_json_preview_manual_type_and_standard_answer(tmp_path,monkeypatch):
    workspace=tmp_path/"workspace"
    workspace.mkdir()
    source=workspace/"exports"/"bill_D1.json"
    source.parent.mkdir()
    source.write_text(json.dumps({"fields":[{"name":"Name","value":"Original"}],"table_list":[]}),encoding="utf-8")
    monkeypatch.setattr(annotation,"WORKSPACE",workspace)
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        dataset=Dataset(name="synthetic-test",source_root="workspace")
        db.add(dataset);db.flush()
        source_record=SourceFile(dataset_id=dataset.id,relative_path="bill.pdf",size=10,sha256="a"*64)
        db.add(source_record);db.flush()
        task=RecognitionTask(dataset_id=dataset.id,recognition_date="2026-12-09",status="POLLING",mode="API")
        db.add(task);db.flush()
        item=RecognitionItem(task_id=task.id,source_file_id=source_record.id,recognition_date=task.recognition_date,status="EXPORTS_IMPORTED",source_hash="a"*64)
        db.add(item);db.flush()
        bill=Bill(item_id=item.id,stem="bill_D1",classification_state="UNKNOWN",annotation_state="UNANNOTATED",ready=0,is_mock=0)
        db.add(bill);db.flush()
        db.add(BillArtifactFile(bill_id=bill.id,kind="RESULT_JSON",relative_path="exports/bill_D1.json",sha256=hashlib.sha256(source.read_bytes()).hexdigest(),size=source.stat().st_size))
        db.add(BillTypeDefinition(code="HG02-001",name="Sample",enabled=True))
        db.commit()
        preview=annotation.get_annotation_detail(db,bill.id)
        assert preview["classification_state"]=="UNKNOWN"
        assert preview["ready"] is False and preview["images"]==[]
        assert preview["fields"][0]["name"]=="Name"
        assert preview["fields"][0]["value"]=="Original"
        assert preview["blocked_reason"]=="CLASSIFICATION_UNKNOWN"
        try:
            annotation.save_annotation(db,bill.id,expected_version=0,values={"name:Name":"Changed"})
            assert False,"Unclassified preview must remain read-only"
        except annotation.AnnotationServiceError:
            pass
        result=classification.manual_classify_bill(db,bill_id=bill.id,bill_type="HG02-001")
        assert result["classification_state"]=="CLASSIFIED" and result["ready"] is True
        detail=annotation.get_annotation_detail(db,bill.id)
        assert detail["ready"] and detail["images"]==[] and len(detail["fields"])==1
        assert db.scalar(select(BillClassificationEvent).where(BillClassificationEvent.bill_id==bill.id)).action=="MANUAL_CLASSIFIED"
        saved=annotation.save_annotation(db,bill.id,expected_version=0,values={"name:Name":"Changed"})
        assert saved["version"]==1
        assert json.loads(source.read_text())["fields"][0]["value"]=="Original"
        try:
            classification.manual_classify_bill(db,bill_id=bill.id,bill_type="HG02-001")
            assert False,"Annotated bill should be protected"
        except classification.ClassificationManagementError as exc:
            assert exc.status_code==409
    engine.dispose()

def test_invalid_manual_type_never_reclassifies(tmp_path,monkeypatch):
    workspace=tmp_path/"workspace";workspace.mkdir()
    monkeypatch.setattr(annotation,"WORKSPACE",workspace)
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(BillTypeDefinition(code="DISABLED",name="Disabled",enabled=False))
        db.commit()
        try:
            classification.manual_classify_bill(db,bill_id="missing",bill_type="DISABLED")
            assert False
        except classification.ClassificationManagementError as exc:
            assert exc.status_code==404
    engine.dispose()
