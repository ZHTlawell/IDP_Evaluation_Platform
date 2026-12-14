from __future__ import annotations

from test_phase2 import setup_phase2


def test_dataset_overview_tracks_dates_and_actual_bill_counts(setup_phase2):
    client, _, root = setup_phase2
    ds = client.post("/api/v1/datasets/demo").json()["data"]
    assert client.post(f"/api/v1/datasets/{ds['id']}/scan").status_code == 200
    empty = client.get(f"/api/v1/datasets/{ds['id']}/overview")
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"]["source_files"] == 2
    assert empty.json()["data"]["versions"] == []
    task = client.post("/api/v1/recognition/tasks", json={
        "dataset_id": ds["id"], "recognition_date": "2026-12-03", "mode": "MOCK"
    })
    assert task.status_code == 202, task.text
    overview = client.get(f"/api/v1/datasets/{ds['id']}/overview").json()["data"]
    assert overview["task_count"] == 1
    assert overview["versions"][0]["recognition_date"] == "2026-12-03"
    assert overview["versions"][0]["bill_count"] == 0
    assert overview["versions"][0]["report_count"] == 0
    assert client.get("/api/v1/datasets/00000000-0000-0000-0000-000000000000/overview").status_code == 404
