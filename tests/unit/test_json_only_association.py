from __future__ import annotations

import json
from pathlib import Path
from sqlalchemy import select
from app.models.phase2 import Bill, BillArtifactFile
from test_artifact_association import db
from app.modules.recognition.artifact_association import match_artifacts, persist_associations

def test_result_json_without_image_can_create_classified_ready_bill(db, tmp_path):
    session, item = db
    result_file = tmp_path / "claim_D1.json"
    result_file.write_text(json.dumps({"fields":[{"name":"帳票ID","value":"A"}],"table_list":[]}),encoding="utf-8")
    result=match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=[],json_files=["claim_D1.json"],classifications={"claim_d1":"HG02-001"},
    )
    assert not result.issues
    assert len(result.bills)==1
    assert result.bills[0].image_paths==()
    persist_associations(session,item_id=item.id,workspace=str(tmp_path),result=result)
    bill=session.scalar(select(Bill).where(Bill.item_id==item.id))
    assert bill is not None and bill.ready == 1 and bill.classification_state=="CLASSIFIED"
    refs=list(session.scalars(select(BillArtifactFile).where(BillArtifactFile.bill_id==bill.id)))
    assert len(refs)==1 and refs[0].kind=="RESULT_JSON"
    persist_associations(session,item_id=item.id,workspace=str(tmp_path),result=result)
    assert len(list(session.scalars(select(BillArtifactFile))))==1

def test_json_only_unmapped_or_malformed_is_not_annotation_ready(db,tmp_path):
    session,item=db
    path=tmp_path/"claim_D1.json"
    path.write_text("{broken json",encoding="utf-8")
    result=match_artifacts(
        recognition_date=item.recognition_date,
        source_relative_path="batchA/claim.pdf",
        images=[],json_files=["claim_D1.json"],classifications={},
    )
    persist_associations(session,item_id=item.id,workspace=str(tmp_path),result=result)
    bill=session.scalar(select(Bill).where(Bill.item_id==item.id))
    assert bill is not None and bill.ready==0 and bill.classification_state=="UNKNOWN"
    assert len(list(session.scalars(select(BillArtifactFile))))==0
