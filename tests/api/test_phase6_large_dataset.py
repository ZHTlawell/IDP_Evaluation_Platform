from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.phase2 import Bill, RecognitionItem, SourceFile, RecognitionTask
from test_phase2 import setup_phase2


def test_dataset_bill_scope_paginated_without_silent_truncation(setup_phase2):
    client, engine, _ = setup_phase2
    ds = client.post("/api/v1/datasets/demo").json()["data"]
    assert client.post(f"/api/v1/datasets/{ds['id']}/scan").status_code == 200
    with Session(engine) as db:
        source = db.scalar(select(SourceFile).where(SourceFile.dataset_id == ds["id"]))
        task = RecognitionTask(dataset_id=ds["id"], recognition_date="2026-12-03", mode="MOCK", status="COMPLETED")
        db.add(task)
        db.flush()
        item = RecognitionItem(task_id=task.id, source_file_id=source.id,
                               recognition_date="2026-12-03", status="COMPLETED", source_hash=source.sha256)
        db.add(item)
        db.flush()
        for index in range(211):
            bill = Bill(item_id=item.id, stem=f"bill-{index:04d}",
                        classification_state="CLASSIFIED", annotation_state="UNANNOTATED",
                        ready=True, is_mock=True)
            db.add(bill)
        db.commit()
    first = client.get("/api/v1/bills", params={"dataset_id": ds["id"], "recognition_date": "2026-12-03", "page": 1, "page_size": 200})
    second = client.get("/api/v1/bills", params={"dataset_id": ds["id"], "recognition_date": "2026-12-03", "page": 2, "page_size": 200})
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["total"] == 211
    assert len(first.json()["data"]["items"]) == 200
    assert len(second.json()["data"]["items"]) == 11
    assert len({x["id"] for x in first.json()["data"]["items"] + second.json()["data"]["items"]}) == 211
