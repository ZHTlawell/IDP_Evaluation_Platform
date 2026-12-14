from __future__ import annotations
import pytest
from sqlalchemy.orm import Session
from app.models.phase2 import Dataset, SourceFile, RecognitionItem, Bill

from test_annotation import annotation_env

def test_directory_tree_and_server_side_filtered_summary(annotation_env):
    client, _workspace, ids, _source_bytes, _image = annotation_env
    engine=ids["engine"]
    with Session(engine) as db:
        current=db.query(Bill).filter(Bill.id==ids["bill"]).one()
        item=db.query(RecognitionItem).filter(RecognitionItem.id==current.item_id).one()
        source=db.query(SourceFile).filter(SourceFile.id==item.source_file_id).one()
        original_ds=source.dataset_id
        source.relative_path="诊疗明细书/第一批/claim.pdf"
        other_dataset=Dataset(name="Other folder source",source_root="synthetic")
        db.add(other_dataset);db.flush()
        other_file=SourceFile(dataset_id=other_dataset.id,relative_path=r"诊疗明细书\第二批\test.pdf",size=1,sha256="1"*64)
        sibling=SourceFile(dataset_id=original_ds,relative_path="诊疗明细书副本/different.pdf",size=1,sha256="2"*64)
        db.add_all([other_file,sibling]);db.flush()
        db.add_all([
            RecognitionItem(task_id=item.task_id,source_file_id=other_file.id,
                recognition_date=item.recognition_date,status=item.status,source_hash="1"*64),
            RecognitionItem(task_id=item.task_id,source_file_id=sibling.id,
                recognition_date=item.recognition_date,status=item.status,source_hash="2"*64),
        ])
        db.flush()
        from sqlalchemy import select
        added=db.scalars(select(RecognitionItem).where(RecognitionItem.source_file_id.in_([other_file.id,sibling.id]))).all()
        db.add_all([Bill(item_id=new_item.id,stem="bill_D1",
            bill_type="HG02-001",classification_state="CLASSIFIED",
            annotation_state="UNANNOTATED",ready=1,is_mock=1) for new_item in added])
        db.commit()
    r=client.get("/api/v1/bills/folders")
    assert r.status_code==200,r.text
    root=r.json()["data"]["items"]
    assert len(root)==2
    first=next(group for group in root if group["dataset_id"]==original_ds)
    assert first["total"]==3
    folder=next(f for f in first["folders"] if f["path"]=="诊疗明细书")
    assert folder["total"]==2 and folder["children"][0]["path"]=="诊疗明细书/第一批"
    assert folder["children"][0]["total"]==2
    other=next(group for group in root if group["dataset_id"]!=original_ds)
    assert other["folders"][0]["children"][0]["path"]=="诊疗明细书/第二批"
    selected={"dataset_id":original_ds,"folder_path":"诊疗明细书"}
    l=client.get("/api/v1/bills",params=selected)
    assert l.status_code==200,l.text
    assert l.json()["data"]["total"]==2
    assert all(row["source_relative_path"].startswith("诊疗明细书/") for row in l.json()["data"]["items"])
    sm=client.get("/api/v1/bills/summary",params=selected)
    assert sm.status_code==200
    assert sm.json()["data"]["total"]==2
    narrowed=client.get("/api/v1/bills",params={**selected,"folder_path":"诊疗明细书/第一批","page_size":1,"page":2})
    assert narrowed.status_code==200
    assert narrowed.json()["data"]["total"]==2
    assert len(narrowed.json()["data"]["items"])==1
    same_name_other=client.get("/api/v1/bills",params={"dataset_id":other["dataset_id"],"folder_path":"诊疗明细书"})
    assert same_name_other.json()["data"]["total"]==1
    sibling_only=client.get("/api/v1/bills",params={"dataset_id":original_ds,"folder_path":"诊疗明细书副本"})
    assert sibling_only.json()["data"]["total"]==1
    missing=client.get("/api/v1/bills",params={"dataset_id":original_ds,"folder_path":"诊疗明细书/不存在"})
    assert missing.json()["data"]["total"]==0
    invalid=client.get("/api/v1/bills",params={"folder_path":"../invalid"})
    assert invalid.status_code==403

def test_tree_does_not_show_sources_without_bills(annotation_env):
    client, _workspace, ids, _source_bytes, _image = annotation_env
    with Session(ids["engine"]) as db:
        original=db.query(Bill).filter(Bill.id==ids["bill"]).one()
        item=db.query(RecognitionItem).filter(RecognitionItem.id==original.item_id).one()
        source=db.query(SourceFile).filter(SourceFile.id==item.source_file_id).one()
        source.relative_path="docs/inner/file.pdf"
        db.add(SourceFile(dataset_id=source.dataset_id,relative_path="never/imported/no-bills.pdf",
                          size=1,sha256="3"*64))
        db.commit()
    folders=client.get("/api/v1/bills/folders").json()["data"]["items"]
    assert len(folders)==1
    assert [f["path"] for f in folders[0]["folders"]]==["docs"]
    assert folders[0]["folders"][0]["children"][0]["path"]=="docs/inner"
