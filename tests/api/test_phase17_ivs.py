from __future__ import annotations

import io
import json
import zipfile

from openpyxl import load_workbook

from app.modules.evaluation.engine import classify_values, normalize_value
from test_annotation_exports import annotation_env, prepare


ONE = "\u9ad9\u8fbb\U000e0100 \u5178\u5b50"
TWO = "\u9ad9\u8fbb\U000e0101 \u5178\u5b50"


def test_ivs_strict_evaluation_unchanged():
    assert normalize_value(ONE)[1].endswith("\u8fbb\U000e0100\u5178\u5b50")
    assert classify_values(ONE, TWO) == "W"
    assert classify_values(TWO, TWO) == "C"
    assert classify_values(TWO, TWO.replace("\U000e0101", "")) == "W"
    assert classify_values("\u9ad9", "\u9ad8") == "W"


def test_ivs_annotation_roundtrip_and_exports(annotation_env, monkeypatch):
    client, ids, _, answer, _, _ = prepare(annotation_env, monkeypatch)
    url = f"/api/v1/bills/{ids['bill']}/annotation"
    key = client.get(url).json()["data"]["tables"][0]["table_key"]
    response = client.put(url, json={
        "expected_version": 1, "values": {"id:f-001": TWO},
        "table_edits": [{"table_key": key, "rows": [
            {"row_id": "R001", "cells": {"\u91d1\u984d": ONE}},
            {"row_id": "R002", "cells": {"\u91d1\u984d": TWO}},
        ]}],
    })
    assert response.status_code == 200, response.text
    data = client.get(url).json()["data"]
    assert next(f["value"] for f in data["fields"] if f["key"] == "id:f-001") == TWO
    assert data["tables"][0]["rows"][0]["cells"]["\u91d1\u984d"] == ONE
    result = client.post("/api/v1/annotation/exports", json={
        "bill_id": ids["bill"], "images": False, "original": False,
    })
    assert result.status_code == 200, result.text
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        payload = z.read(next(n for n in z.namelist() if n.endswith(".json")))
        assert payload == answer.read_bytes()
        assert TWO in payload.decode("utf-8") and ONE in payload.decode("utf-8")
        json.loads(payload)
        wb = load_workbook(io.BytesIO(z.read(next(n for n in z.namelist() if n.endswith(".xlsx")))))
        assert wb.worksheets[0]["B2"].value == TWO
        assert wb.worksheets[1]["B2"].value == ONE
        assert wb.worksheets[1]["B3"].value == TWO


def test_ivs_report_preserves_text_and_offline_font(annotation_env, monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.models.phase2 import RecognitionException
    client, workspace, ids, _, _ = annotation_env
    client, ids, _, _, _, _ = prepare(annotation_env, monkeypatch)
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 1, "values": {"id:f-001": TWO},
    })
    assert saved.status_code == 200, saved.text
    with Session(ids["engine"]) as db:
        for exception in db.scalars(select(RecognitionException)):
            exception.status = "RESOLVED"
        db.commit()
    response = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03", "bill_ids": [ids["bill"]],
    })
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    report = workspace / result["report_relative_path"]
    assert TWO in report.read_text(encoding="utf-8")
    assert "IDP Japanese IVS" in report.read_text(encoding="utf-8")
    assert (workspace/"reports/fonts/NotoSansCJKjp-Regular.otf").is_file()
    assert (workspace/"reports/fonts/OFL.txt").is_file()
    view = client.get(f"/api/v1/reports/{result['run_id']}/html?view=fields")
    assert view.status_code == 200
    assert TWO in view.text and "IDP Japanese IVS" in view.text
