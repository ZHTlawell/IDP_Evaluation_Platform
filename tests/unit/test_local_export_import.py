from __future__ import annotations

import json
import zipfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.models.base import Base
from app.models.phase2 import Bill, BillArtifactFile, RecognitionException
from app.modules.recognition import local_export_import as importer
from app.modules.recognition import classification_management as classification_service


@pytest.fixture
def import_env(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(importer, "WORKSPACE", workspace)
    source = workspace / "source" / "source.png"
    source.parent.mkdir()
    source.write_bytes(b"source image")
    pre_zip = workspace / "pre.zip"
    with zipfile.ZipFile(pre_zip, "w") as zf:
        zf.writestr("source.pdf", b"%PDF-1.4 fake fixture")
    result_zip = workspace / "result.zip"
    with zipfile.ZipFile(result_zip, "w") as zf:
        zf.writestr("source.json", json.dumps({"fields": [{"name": "Name", "value": "Alice"}], "table_list": []}))
        zf.writestr("standard_fields.json", json.dumps({"fields": []}))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db, workspace, source, pre_zip, result_zip
    Base.metadata.drop_all(engine)
    engine.dispose()


def _run(db, source, pre_zip, result_zip):
    return importer.import_local_exports(
        db, dataset_name="local-import-test", recognition_date=date(2026, 12, 2),
        source_file_path=source.relative_to(importer.WORKSPACE).as_posix(),
        source_relative_path="2026-11/source.png",
        preprocessed_zip_path=pre_zip.relative_to(importer.WORKSPACE).as_posix(),
        result_zip_path=result_zip.relative_to(importer.WORKSPACE).as_posix(),
        classifications={},
    )


def test_import_persists_unknown_bill_and_both_immutable_artifacts(import_env):
    db, workspace, source, pre_zip, result_zip = import_env
    result = _run(db, source, pre_zip, result_zip)
    bill = db.scalar(select(Bill))
    artifacts = list(db.scalars(select(BillArtifactFile)))
    errors = list(db.scalars(select(RecognitionException)))
    assert result["association"]["bill_count"] == 1
    assert bill.classification_state == "UNKNOWN"
    assert bill.ready == 0
    assert bill.is_mock == 0
    assert {a.kind for a in artifacts} == {"PREPROCESSED_IMAGE", "RESULT_JSON"}
    assert len(artifacts) == 2
    assert "CLASSIFICATION_FIELD_MISSING" in {e.code for e in errors}
    assert not (workspace / "imports" / "2026-12-02").is_symlink()


def test_import_classifies_from_result_field_using_explicit_mapping(import_env, monkeypatch):
    db, _workspace, source, pre_zip, result_zip = import_env
    with zipfile.ZipFile(result_zip, "w") as zf:
        zf.writestr("source.json", json.dumps({
            "fields": [{"name": "帳票ID", "value": "HG02-001J"}],
            "table_list": [],
        }, ensure_ascii=False))
    monkeypatch.setattr(classification_service, "get_platform_config", lambda: {
        "classification": {
            "strategy": "RESULT_JSON_FIELD_MAPPING",
            "field_name": "帳票ID",
            "mapping": {"HG02-001J": "HG02-001"},
        }
    })
    result = _run(db, source, pre_zip, result_zip)
    bill = result["bills"][0]
    assert bill["classification_state"] == "CLASSIFIED"
    assert bill["bill_type"] == "HG02-001"
    assert bill["classification_basis"]["field_value"] == "HG02-001J"
    stored_bill = db.scalar(select(Bill))
    assert stored_bill.classification_version == 1
    assert json.loads(stored_bill.classification_basis_json)["field_value"] == "HG02-001J"
    assert stored_bill.classified_at


def test_import_does_not_use_field_value_directly_when_mapping_missing(import_env):
    db, _workspace, source, pre_zip, result_zip = import_env
    with zipfile.ZipFile(result_zip, "w") as zf:
        zf.writestr("source.json", json.dumps({
            "fields": [{"name": "帳票ID", "value": "HG02-001J"}],
            "table_list": [],
        }, ensure_ascii=False))
    result = _run(db, source, pre_zip, result_zip)
    assert result["bills"][0]["classification_state"] == "UNKNOWN"
    assert result["bills"][0]["bill_type"] is None
    assert result["bills"][0]["exception_codes"] == ["CLASSIFICATION_VALUE_UNMAPPED"]
    assert "HG02-001J" in result["bills"][0]["classification_basis"]["field_value"]
    exception = db.scalar(select(RecognitionException).where(
        RecognitionException.code == "CLASSIFICATION_VALUE_UNMAPPED"
    ))
    assert exception is not None and "HG02-001J" in exception.message


def test_import_rejects_request_supplied_classification_override(import_env):
    db, _workspace, source, pre_zip, result_zip = import_env
    with pytest.raises(importer.LocalExportImportError, match="Request-supplied classifications are disabled"):
        importer.import_local_exports(
            db, dataset_name="local-import-test", recognition_date=date(2026, 12, 2),
            source_file_path=source.relative_to(importer.WORKSPACE).as_posix(),
            source_relative_path="2026-11/source.png",
            preprocessed_zip_path=pre_zip.relative_to(importer.WORKSPACE).as_posix(),
            result_zip_path=result_zip.relative_to(importer.WORKSPACE).as_posix(),
            classifications={"source": "HG02-001"},
        )


def test_import_rejects_same_source_twice_on_same_date(import_env):
    db, _workspace, source, pre_zip, result_zip = import_env
    _run(db, source, pre_zip, result_zip)
    with pytest.raises(importer.LocalExportImportError, match="DUPLICATE_RECOGNITION"):
        _run(db, source, pre_zip, result_zip)


def test_phase8_import_annotation_evaluation_chain(import_env, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.database import get_session
    from app.modules.annotation import service as annotation
    from app.modules.evaluation import service as evaluation

    db, workspace, source, pre_zip, result_zip = import_env
    monkeypatch.setattr(annotation, "WORKSPACE", workspace)
    monkeypatch.setattr(evaluation, "WORKSPACE", workspace)
    monkeypatch.setattr(classification_service, "get_platform_config", lambda: {
        "classification": {"strategy": "RESULT_JSON_FIELD_MAPPING",
                           "field_name": "帳票ID", "mapping": {"HG02-001J": "HG02-001"}}
    })
    with zipfile.ZipFile(result_zip, "w") as zf:
        zf.writestr("source.json", json.dumps({
            "fields": [{"name": "帳票ID", "value": "HG02-001J"},
                       {"name": "Name", "value": "Alice", "needReview": 1}],
            "table_list": [],
        }, ensure_ascii=False))
    originals = [p.read_bytes() for p in (source, pre_zip, result_zip)]
    _run(db, source, pre_zip, result_zip)
    db.commit()
    bill = db.scalar(select(Bill))
    assert bill.ready == 1
    bill_id = bill.id
    engine = db.get_bind()
    def override():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app) as client:
            detail = client.get(f"/api/v1/bills/{bill_id}/annotation")
            assert detail.status_code == 200, detail.text
            saved = client.put(f"/api/v1/bills/{bill_id}/annotation", json={
                "expected_version": 0, "values": {"name:Name": "Bob"}})
            assert saved.status_code == 200, saved.text
            run = client.post("/api/v1/evaluation/tasks", json={
                "recognition_date": "2026-12-02", "bill_ids": [bill_id]})
            assert run.status_code == 201, run.text
            data = run.json()["data"]
            assert data["summary"]["metrics"]["counts"] == {"C": 1, "W": 1, "M": 0, "E": 0, "Z": 0}
            report = client.get(f"/api/v1/reports/{data['run_id']}/html")
            assert report.status_code == 200
            assert "精度与介入统计总览" in report.text
            details = client.get(f"/api/v1/reports/{data['run_id']}/html?view=fields")
            assert details.status_code == 200
            assert "Alice" in details.text and "Bob" in details.text
        assert [p.read_bytes() for p in (source, pre_zip, result_zip)] == originals
    finally:
        app.dependency_overrides.clear()


def test_import_rejects_paths_outside_workspace(import_env):
    db, _workspace, source, pre_zip, result_zip = import_env
    with pytest.raises(importer.LocalExportImportError, match="workspace-relative"):
        importer.import_local_exports(
            db, dataset_name="bad", recognition_date=date(2026, 12, 2),
            source_file_path="../outside.png", source_relative_path="2026-11/source.png",
            preprocessed_zip_path=pre_zip.relative_to(importer.WORKSPACE).as_posix(),
            result_zip_path=result_zip.relative_to(importer.WORKSPACE).as_posix(),
            classifications={},
        )
