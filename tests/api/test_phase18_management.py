"""Phase 18: report archive removal and answer-directory unlink are non-destructive."""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.phase2 import EvaluationRun, RecognitionItem, SourceFile, RecognitionException
from test_annotation import annotation_env
from test_phase2 import setup_phase2


def test_report_single_and_bulk_archive_preserve_snapshots(setup_phase2):
    client, engine, root = setup_phase2
    ids = []
    with Session(engine) as db:
        for index in range(3):
            run = EvaluationRun(
                recognition_date="2026-12-10", status="SUCCEEDED",
                rule_version="3.6.0",
                scope_json=json.dumps({}),
                summary_json=json.dumps({"metrics":{"valid_accuracy":1}, "row_metrics":{}}),
                result_json=json.dumps({"bills":[],"summary":{},"exclusions":[]}),
                report_relative_path=f"reports/phase18-{index}.html",
            )
            db.add(run)
            db.flush()
            ids.append(run.id)
        db.commit()
    assert client.get("/api/v1/reports").json()["data"]["total"] == 3
    assert client.get(f"/api/v1/reports/{ids[0]}/html").status_code == 200
    assert client.get(f"/api/v1/reports/{ids[0]}/html?view=legacy").status_code == 422
    response = client.delete(f"/api/v1/reports/{ids[0]}")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["files_preserved"]
    assert client.get("/api/v1/reports").json()["data"]["total"] == 2
    assert client.get(f"/api/v1/reports/{ids[0]}/html").status_code == 404
    assert client.get(f"/api/v1/reports/{ids[0]}/excel").status_code == 404
    assert client.get(f"/api/v1/reports/{ids[0]}/trend").status_code == 404
    assert client.get("/api/v1/reports/compare", params={
        "baseline_run_id": ids[0], "target_run_id": ids[1],
    }).status_code == 404
    invalid = client.post("/api/v1/reports/delete-batch", json={"run_ids":[ids[1],ids[0]]})
    assert invalid.status_code == 404
    assert client.get("/api/v1/reports").json()["data"]["total"] == 2
    response = client.post("/api/v1/reports/delete-batch", json={"run_ids":[ids[1],ids[2]]})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deleted"] == 2
    assert client.get("/api/v1/reports").json()["data"]["total"] == 0
    with Session(engine) as db:
        assert all(db.get(EvaluationRun, ident).deleted_at for ident in ids)
        assert all(db.get(EvaluationRun, ident).result_json for ident in ids)


def test_answer_directory_detach_restore_preserves_every_json_byte(annotation_env):
    client, workspace, ids, _raw, _ = annotation_env
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version":0, "values":{"id:f-001":"correct-name","name:請求番号":"00123"},
    })
    assert saved.status_code == 200, saved.text
    with Session(ids["engine"]) as db:
        item = db.get(RecognitionItem, ids["item"])
        dataset_id = db.get(SourceFile, item.source_file_id).dataset_id
        for exception in db.scalars(select(RecognitionException)):
            exception.status = "RESOLVED"
        db.commit()
    response = client.post("/api/v1/answer-sets", json={
        "name":"Phase18 baseline", "dataset_id":dataset_id,
        "recognition_date":"2026-12-03", "folder_path":"folder",
    })
    assert response.status_code == 201, response.text
    answer = response.json()["data"]
    directory = workspace / answer["directory"]
    previous = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in directory.glob("*.json")}
    assert previous and "manifest.json" in previous
    assert client.delete(f"/api/v1/answer-sets/{answer['id']}").status_code == 200
    assert client.get("/api/v1/answer-sets").json()["data"]["items"] == []
    detached = client.get("/api/v1/answer-sets?include_detached=true").json()["data"]["items"]
    assert len(detached) == 1 and detached[0]["detached"]
    blocked = client.post("/api/v1/answer-sets/preview", json={
        "dataset_id":dataset_id, "recognition_date":"2026-12-03",
        "folder_path":"folder", "answer_set_id":answer["id"],
    })
    assert blocked.status_code == 404
    assert previous == {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in directory.glob("*.json")}
    restored = client.post(f"/api/v1/answer-sets/{answer['id']}/restore")
    assert restored.status_code == 200, restored.text
    assert client.get("/api/v1/answer-sets").json()["data"]["items"][0]["id"] == answer["id"]
    assert previous == {p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in directory.glob("*.json")}
