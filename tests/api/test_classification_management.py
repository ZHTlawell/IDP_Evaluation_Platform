from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_session
from app.main import app
from app.models.base import Base
from app.models.phase2 import (
    Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill, BillArtifactFile,
    BillAnnotation, BillClassificationEvent, RecognitionException,
)
import app.modules.recognition.classification_management as classification_service


@pytest.fixture
def classification_env(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(classification_service, "WORKSPACE", workspace)
    monkeypatch.setattr(classification_service, "get_platform_config", lambda: {
        "classification": {"strategy": "RESULT_JSON_FIELD_MAPPING", "field_name": "帳票ID", "mapping": {}}
    })
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    image = workspace / "image.png"
    result = workspace / "source_D1.json"
    image_bytes = b"image-data"
    json_bytes = json.dumps({
        "fields": [{"name": "帳票ID", "value": "TYPE_A_ID"}],
        "table_list": [],
    }, ensure_ascii=False).encode("utf-8")
    image.write_bytes(image_bytes)
    result.write_bytes(json_bytes)
    with Session(engine) as db:
        dataset = Dataset(name="classification-test", source_root="test")
        db.add(dataset)
        db.flush()
        source = SourceFile(dataset_id=dataset.id, relative_path="source.pdf",
                            size=1, sha256="a" * 64)
        db.add(source)
        db.flush()
        task = RecognitionTask(dataset_id=dataset.id, recognition_date="2026-12-04",
                               status="EXPORTS_IMPORTED", mode="LOCAL_EXPORT_IMPORT")
        db.add(task)
        db.flush()
        item = RecognitionItem(task_id=task.id, source_file_id=source.id,
                               recognition_date="2026-12-04", status="EXPORTS_IMPORTED",
                               source_hash="a" * 64)
        db.add(item)
        db.flush()
        bill = Bill(item_id=item.id, stem="source_D1", bill_type=None,
                    classification_state="UNKNOWN", annotation_state="UNANNOTATED",
                    ready=0, is_mock=0)
        annotated = Bill(item_id=item.id, stem="source_D2", bill_type="OLD_TYPE",
                         classification_state="CLASSIFIED", annotation_state="ANNOTATED",
                         ready=1, is_mock=0)
        db.add_all([bill, annotated])
        db.flush()
        db.add_all([
            BillArtifactFile(bill_id=bill.id, kind="PREPROCESSED_IMAGE",
                             relative_path="image.png", sha256=hashlib.sha256(image_bytes).hexdigest(),
                             size=len(image_bytes)),
            BillArtifactFile(bill_id=bill.id, kind="RESULT_JSON",
                             relative_path="source_D1.json", sha256=hashlib.sha256(json_bytes).hexdigest(),
                             size=len(json_bytes)),
            BillAnnotation(bill_id=annotated.id, answer_relative_path="answers/keep.json",
                           source_sha256="b" * 64, answer_sha256="c" * 64, version=1),
        ])
        db.commit()
        ids = {"bill": bill.id, "annotated": annotated.id, "engine": engine}

    def override():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        yield TestClient(app), workspace, ids, json_bytes
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_config_is_versioned_and_requires_expected_version(classification_env):
    client, _, _, _ = classification_env
    initial = client.get("/api/v1/classification/config")
    assert initial.status_code == 200
    assert initial.json()["data"]["version"] == 1
    assert initial.json()["data"]["mapping"] == {}
    history = client.get("/api/v1/classification/config/versions")
    assert history.status_code == 200
    assert history.json()["data"]["items"][0]["version"] == 1

    saved = client.put("/api/v1/classification/config", json={
        "expected_version": 1, "field_name": "帳票ID",
        "mapping": {"TYPE_A_ID": "FORM_A", "NO_ANNOTATION": None},
        "change_note": "confirmed mapping",
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["version"] == 2
    conflict = client.put("/api/v1/classification/config", json={
        "expected_version": 1, "field_name": "帳票ID",
        "mapping": {"TYPE_A_ID": "FORM_A"}, "change_note": "",
    })
    assert conflict.status_code == 409


def test_reclassification_preview_then_apply_preserves_source_and_skips_annotated(classification_env):
    client, workspace, ids, source_bytes = classification_env
    saved = client.put("/api/v1/classification/config", json={
        "expected_version": 1, "field_name": "帳票ID",
        "mapping": {"TYPE_A_ID": "FORM_A"},
        "change_note": "mapping for test",
    })
    assert saved.status_code == 200, saved.text
    version = saved.json()["data"]["version"]

    preview = client.post("/api/v1/classification/reclassify", json={
        "config_version": version, "recognition_date": "2026-12-04", "dry_run": True,
    })
    assert preview.status_code == 200, preview.text
    preview_data = preview.json()["data"]
    assert preview_data["counts"]["changed"] == 1
    assert preview_data["counts"]["skipped_annotated"] == 1
    assert preview_data["items"][0]["status"] == "WOULD_UPDATE"

    # Preview is read-only.
    with Session(ids["engine"]) as db:
        bill = db.get(Bill, ids["bill"])
        assert bill.classification_state == "UNKNOWN"
        assert db.scalar(select(BillClassificationEvent)) is None

    applied = client.post("/api/v1/classification/reclassify", json={
        "config_version": version, "recognition_date": "2026-12-04", "dry_run": False,
    })
    assert applied.status_code == 200, applied.text
    assert applied.json()["data"]["counts"]["changed"] == 1

    with Session(ids["engine"]) as db:
        bill = db.get(Bill, ids["bill"])
        annotated = db.get(Bill, ids["annotated"])
        assert bill.classification_state == "CLASSIFIED"
        assert bill.bill_type == "FORM_A"
        assert bill.classification_version == version
        assert bill.ready == 1
        assert annotated.bill_type == "OLD_TYPE"
        assert annotated.classification_state == "CLASSIFIED"
        assert db.scalar(select(BillClassificationEvent).where(
            BillClassificationEvent.bill_id == ids["bill"]
        )) is not None
        skipped_event = db.scalar(select(BillClassificationEvent).where(
            BillClassificationEvent.bill_id == ids["annotated"],
            BillClassificationEvent.action == "SKIPPED_ANNOTATED",
        ))
        assert skipped_event is not None
    event_api = client.get(f"/api/v1/bills/{ids['bill']}/classification-events")
    assert event_api.status_code == 200
    assert event_api.json()["data"]["items"][0]["new_bill_type"] == "FORM_A"
    assert (workspace / "source_D1.json").read_bytes() == source_bytes


def test_unmapped_value_stays_unknown_and_records_exception(classification_env):
    client, _, ids, _ = classification_env
    config = client.get("/api/v1/classification/config").json()["data"]
    response = client.post("/api/v1/classification/reclassify", json={
        "config_version": config["version"], "bill_ids": [ids["bill"]], "dry_run": False,
    })
    assert response.status_code == 200, response.text
    with Session(ids["engine"]) as db:
        bill = db.get(Bill, ids["bill"])
        assert bill.classification_state == "UNKNOWN"
        assert bill.bill_type is None
        error = db.scalar(select(RecognitionException).where(
            RecognitionException.bill_id == ids["bill"],
            RecognitionException.code == "CLASSIFICATION_VALUE_UNMAPPED",
        ))
        assert error is not None


def test_reclassification_requires_explicit_scope(classification_env):
    client, _, _, _ = classification_env
    config = client.get("/api/v1/classification/config").json()["data"]
    response = client.post("/api/v1/classification/reclassify", json={
        "config_version": config["version"], "dry_run": True,
    })
    assert response.status_code == 422
