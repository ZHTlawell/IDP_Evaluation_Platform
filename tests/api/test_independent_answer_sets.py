from __future__ import annotations
import hashlib
import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.phase2 import Bill, BillArtifactFile, RecognitionException, RecognitionItem, RecognitionTask, SourceFile
from app.modules.evaluation.answer_sets import row_relations
from app.modules.evaluation.engine import EvaluationError
from test_annotation import annotation_env
import pytest


def test_independent_answer_set_cross_date(annotation_env):
    client, workspace, ids, raw, _ = annotation_env
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version":0, "values":{"id:f-001":"correct-name","name:請求番号":"00123"}
    })
    assert saved.status_code == 200, saved.text
    with Session(ids["engine"]) as db:
        old = db.get(RecognitionItem, ids["item"])
        source = db.get(SourceFile, old.source_file_id)
        dataset = source.dataset_id
        for exception in db.scalars(select(RecognitionException)):
            exception.status = "RESOLVED"
        db.commit()
        task = RecognitionTask(dataset_id=dataset,recognition_date="2026-12-04",status="MOCK_COMPLETED",mode="MOCK")
        db.add(task);db.flush()
        new_item=RecognitionItem(task_id=task.id,source_file_id=source.id,recognition_date="2026-12-04",status="MOCK_COMPLETED",source_hash=old.source_hash)
        db.add(new_item);db.flush()
        bill=Bill(item_id=new_item.id,stem="claim_D1",bill_type="HG02-001",classification_state="CLASSIFIED",annotation_state="UNANNOTATED",ready=1,is_mock=1)
        second=Bill(item_id=new_item.id,stem="claim_D2",bill_type=None,classification_state="UNCLASSIFIED",annotation_state="NOT_REQUIRED",ready=0,is_mock=1)
        db.add_all([bill,second]);db.flush()
        data=json.loads(raw)
        data["fields"][0]["confidence"] = .8
        data["fields"][0]["value"]="wrong-name"
        data["table_list"][0]["table_fields"].reverse()
        data["table_list"][0]["table_fields"][0]["金額"]="incorrect"
        new_raw=json.dumps(data,ensure_ascii=False).encode()
        rel="exports/result/new_claim_D1.json"
        (workspace/rel).write_bytes(new_raw)
        db.add(BillArtifactFile(bill_id=bill.id,kind="RESULT_JSON",relative_path=rel,sha256=hashlib.sha256(new_raw).hexdigest(),size=len(new_raw)))
        bid=bill.id
        db.commit()
    result=client.post("/api/v1/answer-sets",json={"name":"baseline V1","dataset_id":dataset,"recognition_date":"2026-12-03","folder_path":"folder"})
    assert result.status_code==201,result.text
    answer=result.json()["data"]
    assert answer["total"]==1 and len(answer["skipped"])==1
    assert (workspace/answer["directory"]/"manifest.json").is_file()
    assert client.get("/api/v1/answer-sets").json()["data"]["items"][0]["id"]==answer["id"]
    dates=client.get("/api/v1/answer-sets/recognition-dates",params={"dataset_id":dataset,"folder_path":"folder"})
    assert dates.status_code==200,dates.text
    assert [x["recognition_date"] for x in dates.json()["data"]["items"]]==["2026-12-04","2026-12-03"]
    scope={"recognition_date":"2026-12-04","dataset_id":dataset,"folder_path":"folder","answer_set_id":answer["id"]}
    preview=client.post("/api/v1/answer-sets/preview",json=scope)
    assert preview.status_code==200,preview.text
    plan=preview.json()["data"]
    assert (plan["matched"],plan["excluded"],plan["unmatched_answers"])==(0,2,0)
    review=plan["row_reviews"][0]
    assert review["bill_id"]==bid and review["tables"][0]["suggested"]==[-1,0]
    mapping={bid:{"source_sha256":review["source_sha256"],"answer_sha256":review["answer_sha256"],
                  "tables":{review["tables"][0]["table_key"]:[1,0]}}}
    wrong_mapping={bid:{**mapping[bid],"source_sha256":"0"*64}}
    wrong=client.post("/api/v1/answer-sets/preview",json={**scope,"manual_mappings":wrong_mapping})
    assert wrong.status_code==200 and wrong.json()["data"]["matched"]==0
    scope["manual_mappings"]=mapping
    checked=client.post("/api/v1/answer-sets/preview",json=scope)
    assert checked.status_code==200,checked.text
    assert checked.json()["data"]["matched"]==1
    assert client.post("/api/v1/evaluation/tasks",json=scope).status_code==409
    assert client.post("/api/v1/evaluation/tasks",json={**scope,"allow_partial":True,"answer_set_manifest_sha256":"0"*64}).status_code==409
    # Existing answer is changed after snapshot; independent evaluation retains V1.
    changed=client.put(f"/api/v1/bills/{ids['bill']}/annotation",json={
        "expected_version":1,"values":{"id:f-001":"wrong-name","name:請求番号":"00123"}
    })
    assert changed.status_code==200,changed.text
    response=client.post("/api/v1/evaluation/tasks",json={**scope,"allow_partial":True})
    assert response.status_code==201,response.text
    result=response.json()["data"]
    assert result["summary"]["evaluated_bills"]==1
    detail=client.get("/api/v1/evaluation/tasks/"+result["run_id"]).json()["data"]
    actual=detail["result"]["bills"][0]
    assert actual["bill_id"]==bid and actual["baseline_bill_id"]==ids["bill"]
    assert result["summary"]["confidence_thresholds"] == detail["result"]["summary"]["confidence_thresholds"]
    assert any(x["confidence"] == .8 for x in actual["evaluation"]["system_review"]["details"])
    assert actual["answer_snapshot"]["fields"][0]["value"]=="correct-name"
    assert detail["scope"]["answer_set_id"]==answer["id"]
    assert actual["evaluation"]["metrics"]["counts"]["W"]==2
    assert actual["evaluation"]["row_metrics"]["matched_rows"]==2
    assert detail["scope"]["manual_mapping_bill_ids"]==[bid]
    assert "baseline V1" in (workspace/result["report_relative_path"]).read_text(encoding="utf-8")
    assert (workspace/rel).read_bytes()==new_raw
    with Session(ids["engine"]) as db:
        assert db.get(Bill,bid).annotation_state=="UNANNOTATED"


def test_cross_run_row_matching_is_conservative():
    def table(rows):
        return {"fields":[],"table_list":[{"tableName":"t","table_fields":rows}]}
    expected=table([{"v":"A"},{"v":"B"}])
    relations=row_relations(table([{"v":"B"}]),expected)
    assert [(r["row_kind"],r["source_row_index"],r["answer_row_index"]) for r in relations]==[("ORIGINAL",0,1),("ADDED",None,0)]
    extra=row_relations(table([{"v":"A"},{"v":"B"},{"v":"C"}]),expected)
    assert extra[-1]["status"]=="DELETED"
    with pytest.raises(EvaluationError,match="ROW_MAPPING_REVIEW_REQUIRED"):
        row_relations(table([{"v":"incorrect"},{"v":"B"}]),expected)
    with pytest.raises(EvaluationError,match="ROW_MAPPING_REVIEW_REQUIRED"):
        row_relations(table([{"v":"A"},{"v":"A"}]),table([{"v":"A"},{"v":"A"}]))


def test_create_answer_set_long_path(annotation_env):
    from app.modules.annotation import service as ann
    client, workspace, ids, _, _ = annotation_env
    with Session(ids["engine"]) as db:
        item = db.get(RecognitionItem, ids["item"])
        source = db.get(SourceFile, item.source_file_id)
        dataset = source.dataset_id
        source.relative_path = "/".join(["a"*90]*3) + "/fixture.pdf"
        for exc in db.scalars(select(RecognitionException)):
            exc.status = "RESOLVED"
        db.commit()
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {"id:f-001": "correct"}
    })
    assert saved.status_code == 200, saved.text
    response = client.post("/api/v1/answer-sets", json={
        "name": "long-path", "dataset_id": dataset, "recognition_date": "2026-12-03"
    })
    assert response.status_code == 201, response.text
    assert response.json()["data"]["total"] == 1
