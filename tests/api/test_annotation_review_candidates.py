from __future__ import annotations
import json, hashlib
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.models.phase2 import BillArtifactFile
from test_annotation import annotation_env


def test_review_and_model_candidates_survive_answer_save(annotation_env):
    client, workspace, ids, _raw, _img = annotation_env
    path = workspace / "exports" / "result" / "claim_D1.json"
    source = json.loads(path.read_text(encoding="utf-8"))
    source["fields"][0]["needReview"] = 1
    source["fields"][0]["valueList"] = [
        {"model": "gemini-3.6-flash", "value": "原值", "orgValue": "原值",
         "confidence": 0.88, "isMainModel": True},
        {"model": "gemini-3.7-flash", "value": "", "orgValue": None,
         "confidence": 0, "isMainModel": False},
        {"model": "gemini-3.7-flash", "value": None, "orgValue": None,
         "confidence": 0, "isMainModel": False},
    ]
    source["fields"][1]["needReview"] = 0
    source["fields"][1]["valueList"] = [
        {"model": "gemini-3.6-flash", "value": "00123"}
    ]
    source["table_list"] = [{
        "tableName": "明細",
        "table_fields": [
            [
                {"name": "診療日", "value": "2026-11-01", "needReview": 1,
                 "confidence": 0.3, "valueList": [
                     {"model": "model-A", "value": "2026-11-01"},
                     {"model": "model-B", "value": ""},
                 ]},
                {"name": "金額", "value": "100", "needReview": 0, "valueList": []},
            ],
            [
                {"name": "診療日", "value": "2026-11-02", "needReview": 0, "valueList": []},
                {"name": "金額", "value": "200", "needReview": 1,
                 "valueList": [{"model": "model-A", "value": "200"}]},
            ],
        ],
    }]
    raw = json.dumps(source, ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    with Session(ids["engine"]) as db:
        artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == ids["bill"], BillArtifactFile.kind == "RESULT_JSON"))
        artifact.sha256 = hashlib.sha256(raw).hexdigest()
        artifact.size = len(raw)
        db.commit()

    url = f"/api/v1/bills/{ids['bill']}/annotation"
    before_response = client.get(url)
    assert before_response.status_code == 200, before_response.text
    before = before_response.json()["data"]
    assert before["fields"][0]["needReview"] is True
    assert [c["model"] for c in before["fields"][0]["candidates"]] == [
        "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.7-flash"]
    assert [c["value"] for c in before["fields"][0]["candidates"]] == ["原值", "", None]
    assert before["fields"][1]["needReview"] is False
    assert len(before["fields"][1]["candidates"]) == 1
    assert before["tables"][0]["rows"][0]["review_columns"] == ["診療日"]
    assert before["tables"][0]["rows"][1]["review_columns"] == ["金額"]
    assert [c["value"] for c in before["tables"][0]["rows"][0]["candidates"]["診療日"]] == [
        "2026-11-01", ""]

    rows = []
    for r in before["tables"][0]["rows"]:
        cells = dict(r["cells"])
        if r["row_id"] == before["tables"][0]["rows"][0]["row_id"]:
            cells["診療日"] = ""
        rows.append({"row_id": r["row_id"], "cells": cells})
    saved = client.put(url, json={
        "expected_version": 0,
        "values": {"id:f-001": ""},
        "table_edits": [{"table_key": before["tables"][0]["table_key"], "rows": rows}],
    })
    assert saved.status_code == 200, saved.text
    after_response = client.get(url)
    assert after_response.status_code == 200, after_response.text
    after = after_response.json()["data"]
    assert after["source"] == "STANDARD_ANSWER"
    assert after["fields"][0]["value"] == ""
    assert after["fields"][0]["needReview"] is True
    assert after["fields"][0]["candidates"] == before["fields"][0]["candidates"]
    assert after["tables"][0]["rows"][0]["cells"]["診療日"] == ""
    assert after["tables"][0]["rows"][0]["review_columns"] == ["診療日"]
    assert after["tables"][0]["rows"][0]["candidates"] == before["tables"][0]["rows"][0]["candidates"]
    assert path.read_bytes() == raw
    assert json.loads(path.read_text(encoding="utf-8")) == source


def test_missing_model_metadata_is_never_synthesized(annotation_env):
    client, _workspace, ids, _raw, _img = annotation_env
    result = client.get(f"/api/v1/bills/{ids['bill']}/annotation")
    assert result.status_code == 200
    data = result.json()["data"]
    assert all(field["needReview"] is False and field["candidates"] == [] for field in data["fields"])
    assert all(row["review_columns"] == [] for table in data["tables"] for row in table["rows"])
