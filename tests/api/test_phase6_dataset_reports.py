from __future__ import annotations

import json
from sqlalchemy.orm import Session
from app.models.phase2 import Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill, EvaluationRun
from test_phase2 import setup_phase2


def test_dataset_reports_reject_cross_dataset_and_date_wide_snapshots(setup_phase2):
    client, engine, _ = setup_phase2
    with Session(engine) as db:
        ds_a = Dataset(name="report-a", source_root="a")
        ds_b = Dataset(name="report-b", source_root="b")
        db.add_all([ds_a, ds_b])
        db.flush()
        bill_ids = []
        for ds in [ds_a, ds_b]:
            source = SourceFile(dataset_id=ds.id, relative_path="file.pdf", size=3, sha256="a" * 64)
            task = RecognitionTask(dataset_id=ds.id, recognition_date="2026-12-03", status="COMPLETED", mode="MOCK")
            db.add_all([source, task])
            db.flush()
            item = RecognitionItem(task_id=task.id, source_file_id=source.id,
                                   recognition_date="2026-12-03", status="COMPLETED", source_hash="a" * 64)
            db.add(item)
            db.flush()
            bill = Bill(item_id=item.id, stem="bill", classification_state="CLASSIFIED",
                        annotation_state="ANNOTATED", ready=1, is_mock=1)
            db.add(bill)
            db.flush()
            bill_ids.append(bill.id)
        for name, ids in [("same", [bill_ids[0]]),
                          ("cross", bill_ids), ("date-wide", None),
                          ("mismatch", [bill_ids[0]]), ("duplicate", [bill_ids[0], bill_ids[0]])]:
            db.add(EvaluationRun(
                recognition_date="2026-12-03", status="SUCCEEDED", rule_version="3.6.0",
                scope_json=json.dumps({"bill_ids": ids, **({"dataset_id": ds_b.id} if name == "mismatch" else {})} if ids is not None else {}),
                summary_json="{}", result_json="{}", report_relative_path="reports/" + name + ".html",
            ))
        db.commit()
        dataset_id = ds_a.id

    response = client.get(f"/api/v1/datasets/{dataset_id}/reports")
    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["total"] == 1
    assert payload["items"][0]["bill_count"] == 1
    overview = client.get(f"/api/v1/datasets/{dataset_id}/overview").json()["data"]
    assert overview["versions"][0]["report_count"] == 1
    assert overview["versions"][0]["bill_count"] == 1
    list_a = client.get("/api/v1/bills", params={"dataset_id": dataset_id, "recognition_date": "2026-12-03"})
    assert list_a.status_code == 200, list_a.text
    assert list_a.json()["data"]["total"] == 1
    assert list_a.json()["data"]["items"][0]["id"] == bill_ids[0]
    summary = client.get("/api/v1/bills/summary", params={"dataset_id": dataset_id, "recognition_date": "2026-12-03"})
    assert summary.json()["data"]["total"] == 1
    assert summary.json()["data"]["annotated"] == 1
    cross = client.post("/api/v1/evaluation/tasks", json={
        "dataset_id": dataset_id, "recognition_date": "2026-12-03", "bill_ids": [bill_ids[1]]
    })
    assert cross.status_code == 422, cross.text
    assert "dataset_id" in cross.text
    unspecified = client.post("/api/v1/evaluation/tasks", json={
        "dataset_id": dataset_id, "recognition_date": "2026-12-03"
    })
    assert unspecified.status_code == 422, unspecified.text
    assert client.get(f"/api/v1/datasets/{dataset_id}/reports", params={"recognition_date": "2026-12-04"}).json()["data"]["total"] == 0
    assert client.get(f"/api/v1/datasets/{dataset_id}/reports", params={"recognition_date": "not-a-date"}).status_code == 422


def test_dataset_wide_independent_reports_are_counted_without_explicit_bill_ids(setup_phase2):
    client, engine, _ = setup_phase2
    with Session(engine) as db:
        owner = Dataset(name="owner", source_root="owner")
        another = Dataset(name="another", source_root="another")
        db.add_all([owner, another])
        db.flush()
        ids = []
        for dataset in (owner, another):
            source = SourceFile(dataset_id=dataset.id, relative_path="test.pdf", size=1, sha256="f" * 64)
            task = RecognitionTask(dataset_id=dataset.id, recognition_date="2026-12-10", mode="MOCK", status="COMPLETED")
            db.add_all([source, task])
            db.flush()
            item = RecognitionItem(task_id=task.id, source_file_id=source.id,
                                   recognition_date="2026-12-10", status="COMPLETED", source_hash="f" * 64)
            db.add(item)
            db.flush()
            bill = Bill(item_id=item.id, stem="test", classification_state="CLASSIFIED",
                        annotation_state="ANNOTATED", ready=1, is_mock=1)
            db.add(bill)
            db.flush()
            ids.append(bill.id)
        for index in range(2):
            scope = {"dataset_id": owner.id, "recognition_date": "2026-12-10", "bill_ids": None}
            db.add(EvaluationRun(
                recognition_date="2026-12-10", status="SUCCEEDED", rule_version="3.6.0",
                scope_json=json.dumps(scope), summary_json="{}",
                result_json=json.dumps({"bills":[{"bill_id":ids[0]}], "exclusions":[]}),
                report_relative_path=f"reports/owner-{index}.html",
            ))
        # A global date-wide run is not attributable, nor is a foreign-bill snapshot.
        db.add(EvaluationRun(
            recognition_date="2026-12-10", status="SUCCEEDED", rule_version="3.6.0",
            scope_json=json.dumps({"bill_ids":None}), summary_json="{}",
            result_json=json.dumps({"bills":[{"bill_id":ids[0]}], "exclusions":[]}),
            report_relative_path="reports/global.html",
        ))
        db.add(EvaluationRun(
            recognition_date="2026-12-10", status="SUCCEEDED", rule_version="3.6.0",
            scope_json=json.dumps({"dataset_id":owner.id, "bill_ids":None}),
            summary_json="{}",
            result_json=json.dumps({"bills":[{"bill_id":ids[1]}], "exclusions":[]}),
            report_relative_path="reports/foreign.html",
        ))
        db.commit()
        dataset_id = owner.id
    res = client.get(f"/api/v1/datasets/{dataset_id}/reports?recognition_date=2026-12-10")
    assert res.status_code == 200, res.text
    assert res.json()["data"]["total"] == 2
    assert all(item["bill_count"] == 1 for item in res.json()["data"]["items"])
    overview = client.get(f"/api/v1/datasets/{dataset_id}/overview").json()["data"]
    assert overview["versions"][0]["report_count"] == 2
