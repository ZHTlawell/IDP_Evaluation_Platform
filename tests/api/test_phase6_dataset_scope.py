from __future__ import annotations
from test_phase2 import setup_phase2


def test_annotation_dataset_filter_isolated(setup_phase2):
    client, _, _ = setup_phase2
    first = client.post("/api/v1/datasets/demo").json()["data"]
    other = client.post("/api/v1/datasets", json={"name": "other", "source_root": "demo"}).status_code
    assert other == 409
    assert client.post("/api/v1/annotation/demo").status_code == 201
    date = client.get("/api/v1/bills").json()["data"]["items"][0]["recognition_date"]
    all_bills = client.get("/api/v1/bills", params={"recognition_date": date})
    assert all_bills.status_code == 200
    matched = client.get("/api/v1/bills", params={"dataset_id": first["id"], "recognition_date": date})
    assert matched.status_code == 200
    assert matched.json()["data"]["total"] <= all_bills.json()["data"]["total"]
    summary = client.get("/api/v1/bills/summary", params={"dataset_id": first["id"], "recognition_date": date})
    assert summary.status_code == 200
    assert summary.json()["data"]["total"] == matched.json()["data"]["total"]
    invalid = client.get("/api/v1/bills", params={"dataset_id": "not-an-id"})
    assert invalid.status_code == 422
