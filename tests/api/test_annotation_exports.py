from __future__ import annotations

import hashlib
import io
import pytest
import zipfile

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.models.phase2 import Bill, BillAnnotation, Dataset, RecognitionItem, RecognitionTask, SourceFile
from app.modules.data_source import service as sources
from test_annotation import annotation_env


def prepare(annotation_env, monkeypatch):
    client, workspace, ids, source_bytes, image_bytes = annotation_env
    original = b"%PDF-1.4 synthetic"
    root = workspace / "staging" / "source_files"
    path = root / "demo" / "folder" / "claim.pdf"
    path.parent.mkdir(parents=True)
    path.write_bytes(original)
    monkeypatch.setattr(sources, "LOCAL_ROOT", root)
    with Session(ids["engine"]) as db:
        item = db.get(RecognitionItem, ids["item"])
        source = db.get(SourceFile, item.source_file_id)
        source.sha256 = item.source_hash = hashlib.sha256(original).hexdigest()
        source.size = len(original)
        dataset_id = source.dataset_id
        db.commit()
    response = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {"id:f-001": "=1+1", "name:請求番号": "00012345678901234567890"},
        "table_edits": [],
    })
    assert response.status_code == 200, response.text
    answer_path = workspace / response.json()["data"]["answer_relative_path"]
    return client, ids, dataset_id, answer_path, original, image_bytes


def test_logical_export_label_does_not_repeat_long_source_filename():
    from app.modules.annotation.exports import _bill_labels

    a = Bill(id="internal-a", stem="00046_00005_20250128-301")
    b = Bill(id="internal-b", stem="long_source_D1")
    assert _bill_labels([a]) == {"internal-a": ""}
    assert _bill_labels([a, b]) == {"internal-a": "_D2", "internal-b": "_D1"}


def test_folder_export_formats_structure_and_skip(annotation_env, monkeypatch):
    client, ids, dataset_id, answer_path, original, image = prepare(annotation_env, monkeypatch)
    scope = {"dataset_id": dataset_id, "folder_path": "folder"}
    preview = client.post("/api/v1/annotation/exports/preview", json=scope)
    assert preview.status_code == 200
    assert preview.json()["data"]["eligible"] == 1
    assert preview.json()["data"]["skipped"] == 1
    response = client.post("/api/v1/annotation/exports", json=scope)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        base = "demo/folder/claim/"
        assert not any("/OCR抽出データ/" in n or "/AI前処理後のファイル/" in n or "/元ファイル/" in n for n in z.namelist())
        assert z.read(base + "OCR抽出データ_D1.json") == answer_path.read_bytes()
        assert z.read(base + "AI前処理後のファイル_D1.png") == image
        assert z.read(base + "元ファイル.pdf") == original
        assert not any("claim_D2" in n for n in z.namelist())
        assert "导出明细.xlsx" in z.namelist()
        wb = load_workbook(io.BytesIO(z.read(base + "OCR抽出データ_D1.xlsx")))
        assert wb.sheetnames == ["テキスト項目", "明細"]
        assert tuple(c.value for c in wb["テキスト項目"][1]) == ("項目名", "正解データ")
        assert wb["テキスト項目"]["B2"].value == "=1+1"
        assert wb["テキスト項目"]["B2"].data_type == "s"
        assert wb["テキスト項目"]["B3"].value == "00012345678901234567890"
        assert list(wb["明細"].values) == [("診療日", "金額"), ("2026-11-01", "100"), ("2026-11-02", "200")]


def test_single_bill_zip_has_no_suffix(annotation_env, monkeypatch):
    client, ids, _, answer, original, image = prepare(annotation_env, monkeypatch)
    with Session(ids["engine"]) as db:
        from app.models.phase2 import BillArtifactFile
        other = db.query(Bill).filter(Bill.item_id == ids["item"], Bill.id != ids["bill"]).all()
        for bill in other:
            db.query(BillArtifactFile).filter_by(bill_id=bill.id).delete()
            db.delete(bill)
        db.get(Bill, ids["bill"]).stem = "00046_00005_20250128-301"
        db.commit()
    result = client.post("/api/v1/annotation/exports", json={"bill_id": ids["bill"]})
    assert result.status_code == 200, result.text
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        base = "demo/folder/claim/"
        assert set(z.namelist()) == {base + n for n in ["OCR抽出データ.json", "OCR抽出データ.xlsx", "AI前処理後のファイル.png", "元ファイル.pdf"]}
        assert z.read(base + "OCR抽出データ.json") == answer.read_bytes()
        assert z.read(base + "AI前処理後のファイル.png") == image


def test_single_options_and_latest_no_historical_fallback(annotation_env, monkeypatch):
    client, ids, dataset_id, _, _, _ = prepare(annotation_env, monkeypatch)
    scope = {"bill_id": ids["bill"]}
    response = client.post("/api/v1/annotation/exports", json={**scope, "excel": False, "images": False, "original": False})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        assert z.namelist() == ["demo/folder/claim/OCR抽出データ_D1.json"]
    assert client.post("/api/v1/annotation/exports", json={**scope, "json_format": False, "excel": False}).status_code == 422
    with Session(ids["engine"]) as db:
        old = db.get(RecognitionItem, ids["item"])
        task = RecognitionTask(dataset_id=dataset_id, recognition_date="2026-12-04", status="PENDING")
        db.add(task); db.flush()
        db.add(RecognitionItem(task_id=task.id, source_file_id=old.source_file_id, recognition_date=task.recognition_date, source_hash=old.source_hash))
        db.commit()
    assert client.post("/api/v1/annotation/exports/preview", json=scope).status_code == 409
    folder = {"dataset_id": dataset_id, "folder_path": "folder"}
    assert client.post("/api/v1/annotation/exports/preview", json=folder).json()["data"]["eligible"] == 0
    assert client.post("/api/v1/annotation/exports", json=folder).status_code == 409


def test_missing_attachment_partial_and_corrupt_answer_blocked(annotation_env, monkeypatch):
    client, ids, dataset_id, answer, _, _ = prepare(annotation_env, monkeypatch)
    (sources.LOCAL_ROOT / "demo" / "folder" / "claim.pdf").unlink()
    response = client.post("/api/v1/annotation/exports", json={"bill_id": ids["bill"]})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as z:
        assert any(n.endswith(".json") for n in z.namelist())
        assert not any(n.endswith("元ファイル.pdf") for n in z.namelist())
        assert "导出明细.xlsx" in z.namelist()
    answer.write_bytes(b"{}")
    assert client.post("/api/v1/annotation/exports", json={"bill_id": ids["bill"]}).status_code == 409


def test_excel_only_saved_rows_and_zero_row_header(annotation_env, monkeypatch):
    client, ids, _, answer, _, _ = prepare(annotation_env, monkeypatch)
    url = f"/api/v1/bills/{ids['bill']}/annotation"
    key = client.get(url).json()["data"]["tables"][0]["table_key"]
    response = client.put(url, json={"expected_version": 1, "values": {}, "table_edits": [{
        "table_key": key, "rows": [
            {"row_id": "R001", "cells": {"金額": "150"}},
            {"client_row_id": "new", "cells": {"診療日": "2026-11-03", "金額": "300"}},
        ]
    }]})
    assert response.status_code == 200, response.text
    scope = {"bill_id": ids["bill"], "json_format": False, "images": False, "original": False}
    result = client.post("/api/v1/annotation/exports", json=scope)
    assert result.status_code == 200
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        assert z.namelist() == ["demo/folder/claim/OCR抽出データ_D1.xlsx"]
        wb = load_workbook(io.BytesIO(z.read(z.namelist()[0])))
        assert list(wb["明細"].values) == [("診療日", "金額"), ("2026-11-01", "150"), ("2026-11-03", "300")]
    response = client.put(url, json={"expected_version": 2, "values": {}, "table_edits": [{"table_key": key, "rows": []}]})
    assert response.status_code == 200, response.text
    before = answer.read_bytes()
    result = client.post("/api/v1/annotation/exports", json=scope)
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        wb = load_workbook(io.BytesIO(z.read(z.namelist()[0])))
        assert list(wb["明細"].values) == [("診療日", "金額")]
    assert answer.read_bytes() == before


def test_original_customer_guard_denial_does_not_access_source(annotation_env, monkeypatch):
    from app.modules.annotation import exports
    client, ids, dataset_id, _, _, _ = prepare(annotation_env, monkeypatch)
    with Session(ids["engine"]) as db:
        ds = db.get(Dataset, dataset_id)
        ds.source_kind = "CUSTOMER_X"
        ds.source_root = "X:/synthetic-no-access"
        db.commit()
    def deny():
        raise ValueError("cutoff")
    def must_not_open(*args, **kwargs):
        pytest.fail("customer directory accessed before guard")
    monkeypatch.setattr(exports, "customer_access_allowed", deny)
    monkeypatch.setattr(sources, "dataset_directory", must_not_open)
    result = client.post("/api/v1/annotation/exports", json={"bill_id": ids["bill"]})
    assert result.status_code == 200
    assert result.headers["X-Export-Has-Issues"] == "1"
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        assert "导出明细.xlsx" in z.namelist()
        assert not any(n.endswith("元ファイル.pdf") for n in z.namelist())


def test_folder_exports_all_latest_bills_over_page_size_and_preserves_subfolders(annotation_env, monkeypatch):
    from app.models.phase2 import BillArtifactFile
    client, workspace, ids, _, image = annotation_env
    client, ids, dataset_id, answer, _, _ = prepare(annotation_env, monkeypatch)
    with Session(ids["engine"]) as db:
        saved = db.query(BillAnnotation).filter_by(bill_id=ids["bill"]).one()
        item = db.get(RecognitionItem, ids["item"])
        for i in range(12):
            relative = f"folder/sub/{i}/claim.pdf"
            if i == 0:
                relative = "folder/claim.png"
            source = SourceFile(dataset_id=dataset_id, relative_path=relative, size=1, sha256="b"*64)
            db.add(source); db.flush()
            new_item = RecognitionItem(task_id=item.task_id, source_file_id=source.id,
                                       recognition_date=item.recognition_date, source_hash=source.sha256)
            db.add(new_item); db.flush()
            bill = Bill(item_id=new_item.id, stem="claim_D1", bill_type="HG02-001",
                        classification_state="CLASSIFIED", annotation_state="ANNOTATED", ready=1)
            db.add(bill); db.flush()
            original = workspace / f"export_fixture_{i}.json"
            original.write_bytes((workspace/"exports/result/claim_D1.json").read_bytes())
            copy = workspace / f"answer_fixture_{i}.json"
            copy.write_bytes(answer.read_bytes())
            db.add(BillArtifactFile(bill_id=bill.id, kind="RESULT_JSON", relative_path=original.name,
                                    sha256=saved.source_sha256, size=original.stat().st_size))
            db.add(BillAnnotation(bill_id=bill.id, answer_relative_path=copy.name,
                                  source_sha256=saved.source_sha256, answer_sha256=saved.answer_sha256, version=1))
        db.commit()
    scope = {"dataset_id": dataset_id, "folder_path": "folder"}
    assert client.post("/api/v1/annotation/exports/preview", json=scope).json()["data"]["eligible"] == 13
    result = client.post("/api/v1/annotation/exports", json={**scope, "excel": False, "images": False, "original": False})
    assert result.status_code == 200
    assert result.headers["X-Exported-Count"] == "13"
    with zipfile.ZipFile(io.BytesIO(result.content)) as z:
        names = z.namelist()
        json_names = [n for n in names if n.endswith(".json")]
        assert len(json_names) == len(set(n.casefold() for n in json_names)) == 13
        assert "demo/folder/sub/11/claim/OCR抽出データ.json" in json_names
        assert len([n for n in json_names if n.startswith("demo/folder/claim")]) == 2
