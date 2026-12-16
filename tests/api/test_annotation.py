from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_session
from app.main import app
from app.models.base import Base
from app.models.phase2 import (
    Dataset, SourceFile, RecognitionTask, RecognitionItem, Bill,
    BillArtifactFile, BillTableRowRelation, BillTableRowEvent, RecognitionException,
)
import app.modules.annotation.service as annotation_service
import app.modules.evaluation.service as evaluation_service


@pytest.fixture
def annotation_env(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(annotation_service, "WORKSPACE", workspace)
    monkeypatch.setattr(evaluation_service, "WORKSPACE", workspace)
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    image = workspace / "exports" / "preprocessed" / "claim_D1.png"
    result = workspace / "exports" / "result" / "claim_D1.json"
    image.parent.mkdir(parents=True)
    result.parent.mkdir(parents=True)
    image_bytes = b"synthetic-png-bytes"
    source_json = {
        "metadata": {"keep": "unchanged"},
        "fields": [
            {"id": "f-001", "name": "氏名", "value": "山田太郎", "confidence": 0.98},
            {"name": "請求番号", "value": "00123", "custom": {"keep": True}},
        ],
        "table_list": [
            {"tableName": "明細", "table_fields": [
                {"rowId": "R001", "診療日": "2026-11-01", "金額": "100"},
                {"rowId": "R002", "診療日": "2026-11-02", "金額": "200"},
            ]}
        ],
    }
    source_bytes = json.dumps(source_json, ensure_ascii=False, indent=2).encode("utf-8")
    image.write_bytes(image_bytes)
    result.write_bytes(source_bytes)

    with Session(engine) as db:
        ds = Dataset(name="annotation-test", source_root="demo")
        db.add(ds)
        db.flush()
        source = SourceFile(
            dataset_id=ds.id, relative_path="folder/claim.pdf",
            size=100, sha256="a" * 64,
        )
        db.add(source)
        db.flush()
        task = RecognitionTask(
            dataset_id=ds.id, recognition_date="2026-12-03",
            status="MOCK_COMPLETED", mode="MOCK",
        )
        db.add(task)
        db.flush()
        item = RecognitionItem(
            task_id=task.id, source_file_id=source.id,
            recognition_date="2026-12-03", status="MOCK_COMPLETED",
            source_hash="a" * 64,
        )
        db.add(item)
        db.flush()
        bill = Bill(
            item_id=item.id, stem="claim_D1", bill_type="HG02-001",
            classification_state="CLASSIFIED", annotation_state="UNANNOTATED",
            ready=1, is_mock=1,
        )
        unclassified = Bill(
            item_id=item.id, stem="claim_D2", bill_type=None,
            classification_state="UNCLASSIFIED", annotation_state="NOT_REQUIRED",
            ready=0, is_mock=1,
        )
        db.add_all([bill, unclassified])
        db.flush()
        db.add_all([
            BillArtifactFile(
                bill_id=bill.id, kind="PREPROCESSED_IMAGE",
                relative_path="exports/preprocessed/claim_D1.png",
                sha256=hashlib.sha256(image_bytes).hexdigest(), size=len(image_bytes),
            ),
            BillArtifactFile(
                bill_id=bill.id, kind="RESULT_JSON",
                relative_path="exports/result/claim_D1.json",
                sha256=hashlib.sha256(source_bytes).hexdigest(), size=len(source_bytes),
            ),
            RecognitionException(
                task_id=task.id, item_id=item.id, bill_id=bill.id,
                code="EXAMPLE_WARNING", stage="TEST", message="Synthetic exception",
                status="OPEN",
            ),
        ])
        db.commit()
        ids = {"bill": bill.id, "unclassified": unclassified.id, "item": item.id, "engine": engine}

    def override():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        yield TestClient(app), workspace, ids, source_bytes, image_bytes
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_bill_list_filters_and_summary(annotation_env):
    client, _, ids, _, _ = annotation_env
    response = client.get("/api/v1/bills?recognition_date=2026-12-03&annotation_state=UNANNOTATED")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["id"] == ids["bill"]
    assert data["items"][0]["has_exception"] is True
    summary = client.get("/api/v1/bills/summary?recognition_date=2026-12-03").json()["data"]
    assert summary == {
        "total": 2, "annotated": 0, "unannotated": 1,
        "not_required": 1, "exceptions": 1,
    }


def test_bill_list_puts_unclassified_after_classified(annotation_env):
    client, _, ids, _, _ = annotation_env
    items = client.get("/api/v1/bills").json()["data"]["items"]
    assert [row["id"] for row in items] == [ids["bill"], ids["unclassified"]]


def test_annotation_detail_returns_source_fields_tables_and_images(annotation_env):
    client, _, ids, _, _ = annotation_env
    response = client.get(f"/api/v1/bills/{ids['bill']}/annotation")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["annotation_state"] == "UNANNOTATED"
    assert data["source"] == "RESULT_JSON"
    assert data["fields"][0]["name"] == "氏名"
    assert data["fields"][1]["value"] == "00123"
    assert data["tables"][0]["tableName"] == "明細"
    assert data["tables"][0]["table_key"] == "table:0:明細"
    assert data["tables"][0]["columns"] == ["診療日", "金額"]
    assert [row["row_id"] for row in data["tables"][0]["rows"]] == ["R001", "R002"]
    assert data["tables"][0]["editable"] is True
    assert data["images"][0]["url"].endswith("/content")


def test_artifact_content_endpoint_only_serves_registered_workspace_file(annotation_env):
    client, _, ids, _, image_bytes = annotation_env
    artifact_id = client.get(
        f"/api/v1/bills/{ids['bill']}/annotation"
    ).json()["data"]["images"][0]["id"]
    response = client.get(f"/api/v1/bills/{ids['bill']}/artifacts/{artifact_id}/content")
    assert response.status_code == 200
    assert response.content == image_bytes
    assert "image/png" in response.headers["content-type"]


def test_save_annotation_creates_answer_without_modifying_source(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    response = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0,
        "values": {"id:f-001": "佐藤花子", "name:請求番号": "00999"},
    })
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["version"] == 1
    assert data["annotation_state"] == "ANNOTATED"
    source_path = workspace / "exports" / "result" / "claim_D1.json"
    assert source_path.read_bytes() == source_bytes
    answer_path = workspace / data["answer_relative_path"]
    answer = json.loads(answer_path.read_text(encoding="utf-8"))
    assert answer["fields"][0]["value"] == "佐藤花子"
    assert answer["fields"][1]["value"] == "00999"
    assert answer["fields"][0]["confidence"] == 0.98
    assert answer["metadata"] == {"keep": "unchanged"}
    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    assert detail["source"] == "STANDARD_ANSWER"
    assert detail["fields"][0]["value"] == "佐藤花子"


def test_save_requires_version_and_rejects_new_fields(annotation_env):
    client, _, ids, _, _ = annotation_env
    conflict = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 9, "values": {"id:f-001": "x"},
    })
    assert conflict.status_code == 409
    invalid = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {"name:不存在字段": "x"},
    })
    assert invalid.status_code == 422


def test_unclassified_bill_cannot_be_annotated(annotation_env):
    client, _, ids, _, _ = annotation_env
    response = client.get(f"/api/v1/bills/{ids['unclassified']}/annotation")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["annotation_state"] == "NOT_REQUIRED"
    assert data["fields"] == []
    assert data["tables"] == []
    save = client.put(f"/api/v1/bills/{ids['unclassified']}/annotation", json={
        "expected_version": 0, "values": {},
    })
    assert save.status_code == 409


def test_exception_list_can_filter_and_link_to_bill(annotation_env):
    client, _, ids, _, _ = annotation_env
    response = client.get("/api/v1/exceptions?status=OPEN&recognition_date=2026-12-03")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["bill_id"] == ids["bill"]


def test_changed_result_json_hash_blocks_annotation(annotation_env):
    client, workspace, ids, _, _ = annotation_env
    (workspace / "exports" / "result" / "claim_D1.json").write_text('{"fields":[]}', encoding="utf-8")
    response = client.get(f"/api/v1/bills/{ids['bill']}/annotation")
    assert response.status_code == 409


def test_annotation_demo_seed_is_local_and_idempotent(annotation_env):
    client, workspace, _, _, _ = annotation_env
    first = client.post("/api/v1/annotation/demo")
    assert first.status_code == 201, first.text
    result = first.json()["data"]
    assert result["external_calls"] == 0
    assert result["customer_data_access"] is False
    assert result["bill_count"] == 2
    second = client.post("/api/v1/annotation/demo")
    assert second.status_code == 201, second.text
    assert second.json()["data"]["bill_ids"] == result["bill_ids"]
    sample_date = result["recognition_date"]
    assert (workspace / f"staging/annotation_demo/{sample_date}/claim_D1.png").is_file()
    assert (workspace / f"exports/annotation_demo/{sample_date}/claim_D1.json").is_file()
    rows = client.get("/api/v1/bills").json()["data"]["items"]
    demo_rows = [row for row in rows if row["source_relative_path"] == f"annotation_demo/{sample_date}/claim.pdf"]
    assert len(demo_rows) == 2


def test_second_save_overwrites_same_answer_path_and_increments_version(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    first = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {"id:f-001": "第一次复核"},
    })
    assert first.status_code == 200, first.text
    first_path = first.json()["data"]["answer_relative_path"]
    second = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 1, "values": {"id:f-001": "第二次复核"},
    })
    assert second.status_code == 200, second.text
    result = second.json()["data"]
    assert result["version"] == 2
    assert result["answer_relative_path"] == first_path
    answer = json.loads((workspace / first_path).read_text(encoding="utf-8"))
    assert answer["fields"][0]["value"] == "第二次复核"
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes


def test_table_edit_updates_inserts_deletes_and_keeps_source_immutable(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table_key = detail["tables"][0]["table_key"]

    response = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0,
        "values": {},
        "table_edits": [{
            "table_key": table_key,
            "rows": [
                {"row_id": "R001", "cells": {"金額": "150"}},
                {"client_row_id": "draft-row-1", "cells": {
                    "診療日": "2026-11-03", "金額": "300",
                }},
            ],
        }],
    })
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["version"] == 1
    assert result["row_id_map"] == {"draft-row-1": "N001"}

    answer_path = workspace / result["answer_relative_path"]
    answer = json.loads(answer_path.read_text(encoding="utf-8"))
    rows = answer["table_list"][0]["table_fields"]
    assert rows == [
        {"rowId": "R001", "診療日": "2026-11-01", "金額": "150"},
        {"診療日": "2026-11-03", "金額": "300"},
    ]
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes

    refreshed = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table = refreshed["tables"][0]
    assert [row["row_id"] for row in table["rows"]] == ["R001", "N001"]
    assert [row["row_id"] for row in table["deleted_rows"]] == ["R002"]
    events = client.get(
        f"/api/v1/bills/{ids['bill']}/table-row-events"
    ).json()["data"]
    assert [(event["row_id"], event["action"]) for event in events] == [
        ("R001", "UPDATED"), ("N001", "INSERTED"), ("R002", "DELETED"),
    ]


def test_table_row_relations_survive_repeated_edits_and_cancel_added_row(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table_key = detail["tables"][0]["table_key"]
    first = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {},
        "table_edits": [{
            "table_key": table_key,
            "rows": [
                {"row_id": "R001", "cells": {"金額": "101"}},
                {"client_row_id": "draft-1", "cells": {"診療日": "2026-11-03", "金額": "300"}},
            ],
        }],
    })
    assert first.status_code == 200, first.text
    assert first.json()["data"]["row_id_map"]["draft-1"] == "N001"

    second = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 1, "values": {},
        "table_edits": [{
            "table_key": table_key,
            "rows": [
                {"row_id": "R001", "cells": {"金額": "111"}},
                {"client_row_id": "draft-2", "cells": {"診療日": "2026-11-04", "金額": "400"}},
            ],
        }],
    })
    assert second.status_code == 200, second.text
    assert second.json()["data"]["version"] == 2
    assert second.json()["data"]["row_id_map"]["draft-2"] == "N002"

    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table = detail["tables"][0]
    assert [row["row_id"] for row in table["rows"]] == ["R001", "N002"]
    assert [row["row_id"] for row in table["deleted_rows"]] == ["R002"]
    answer_path = workspace / second.json()["data"]["answer_relative_path"]
    answer_rows = json.loads(answer_path.read_text(encoding="utf-8"))["table_list"][0]["table_fields"]
    assert answer_rows[0]["rowId"] == "R001"
    assert answer_rows[0]["金額"] == "111"
    assert "rowId" not in answer_rows[1]
    assert answer_rows[1]["金額"] == "400"
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes

    events = client.get(
        f"/api/v1/bills/{ids['bill']}/table-row-events"
    ).json()["data"]
    assert [(event["row_id"], event["action"], event["annotation_version"]) for event in events] == [
        ("R001", "UPDATED", 1), ("N001", "INSERTED", 1), ("R002", "DELETED", 1),
        ("R001", "UPDATED", 2), ("N002", "INSERTED", 2), ("N001", "CANCELLED", 2),
    ]


def test_table_edit_rejects_new_columns_without_writing_answer(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table_key = detail["tables"][0]["table_key"]
    response = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {},
        "table_edits": [{
            "table_key": table_key,
            "rows": [
                {"row_id": "R001", "cells": {"診療日": "2026-11-01", "金額": "100", "新列": "禁止"}},
                {"row_id": "R002", "cells": {"診療日": "2026-11-02", "金額": "200"}},
            ],
        }],
    })
    assert response.status_code == 422, response.text
    assert not list((workspace / "standard_answers").rglob("*.json")) if (workspace / "standard_answers").exists() else True
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes


def test_table_row_id_fallback_is_stable_without_source_rowid():
    source_rows = [
        {"診療日": "2026-11-01", "金額": "100"},
        {"診療日": "2026-11-02", "金額": "200"},
    ]
    relations = annotation_service._initial_row_relations(
        "table:0:明細", source_rows, list(reversed(source_rows))
    )
    assert [(row["row_key"], row["answer_row_index"]) for row in relations] == [
        ("O000001", 1), ("O000002", 0),
    ]


def test_zero_row_table_is_reported_and_columns_are_not_invented(annotation_env):
    from sqlalchemy import select

    client, workspace, ids, _, _ = annotation_env
    result_path = workspace / "exports/result/claim_D1.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["table_list"][0]["table_fields"] = []
    payload = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
    result_path.write_bytes(payload)
    with Session(ids["engine"]) as db:
        artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == ids["bill"],
            BillArtifactFile.kind == "RESULT_JSON",
        ))
        artifact.sha256 = hashlib.sha256(payload).hexdigest()
        artifact.size = len(payload)
        db.commit()

    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation")
    assert detail.status_code == 200, detail.text
    table = detail.json()["data"]["tables"][0]
    assert table["rows"] == []
    assert table["columns"] == []
    assert table["editable"] is False
    assert table["blocked_reason"] == "TABLE_ZERO_ROWS"
    exceptions = client.get("/api/v1/exceptions?status=OPEN&code=TABLE_ZERO_ROWS").json()["data"]
    assert exceptions["total"] == 1


def test_evaluation_api_uses_row_relations_and_keeps_immutable_snapshot(annotation_env):
    from sqlalchemy import select

    client, workspace, ids, source_bytes, _ = annotation_env
    with Session(ids["engine"]) as db:
        warning = db.scalar(select(RecognitionException).where(
            RecognitionException.bill_id == ids["bill"]
        ))
        warning.status = "RESOLVED"
        db.commit()

    detail = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    table_key = detail["tables"][0]["table_key"]
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0,
        "values": {},
        "table_edits": [{
            "table_key": table_key,
            "rows": [
                {"row_id": "R001", "cells": {"診療日": "2026-11-01", "金額": "100"}},
                {"client_row_id": "new-row", "cells": {"診療日": "2026-11-03", "金額": "300"}},
            ],
        }],
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["row_id_map"] == {"new-row": "N001"}

    response = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03",
        "bill_ids": [ids["bill"]],
    })
    assert response.status_code == 201, response.text
    created = response.json()["data"]
    summary = created["summary"]
    assert summary["evaluated_bills"] == 1
    assert summary["excluded_bills"] == 0
    assert summary["metrics"]["counts"] == {"C": 4, "W": 0, "M": 2, "E": 2, "Z": 0}
    assert summary["metrics"]["valid_accuracy"] == 0.5
    assert summary["row_metrics"]["matched_rows"] == 1
    assert summary["row_metrics"]["added_rows"] == 1
    assert summary["row_metrics"]["deleted_rows"] == 1
    assert summary["row_metrics"]["missing_row_rate"] == 0.5
    assert summary["row_metrics"]["extra_row_rate"] == 0.5
    assert summary["row_metrics"]["row_exact_accuracy"] == 1 / 3

    run_id = created["run_id"]
    report = client.get(f"/api/v1/reports/{run_id}/html")
    assert report.status_code == 200
    assert "IDP 精度评测报告" in report.text
    assert "表格列级精度" in report.text
    assert "表格行异常明细" in report.text
    assert "表格单元格识别值与标准答案对照" in report.text
    assert 'id="table-cell-comparison"' in report.text
    assert "N001" in report.text and "DELETED" in report.text
    assert "2026-11-03" in report.text and "2026-11-02" in report.text
    assert "源行：1 / 答案行：1" in report.text
    assert "计入字段分母" in report.text
    frozen_html = report.text
    from io import BytesIO
    from zipfile import ZipFile
    import xml.etree.ElementTree as ET
    excel_before = client.get(f"/api/v1/reports/{run_id}/excel")
    assert excel_before.status_code == 200
    assert excel_before.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert excel_before.content[:2] == b"PK"
    with ZipFile(BytesIO(excel_before.content)) as workbook:
        names = ET.fromstring(workbook.read("xl/workbook.xml"))
        sheet_names = [node.attrib["name"] for node in names.iter() if node.tag.endswith("}sheet")]
        assert sheet_names == ["汇总", "账票类型对比", "字段TOP10", "覆盖率预警", "普通字段明细", "表格列明细"]
        overview_xml = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "系统介入率" in overview_xml
    assert client.get("/api/v1/reports?recognition_date=2026-12-03").json()["data"]["total"] == 1

    changed = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 1, "values": {"id:f-001": "后续修改"},
    })
    assert changed.status_code == 200, changed.text
    historical = client.get(f"/api/v1/evaluation/tasks/{run_id}")
    assert historical.status_code == 200
    snapshot = historical.json()["data"]["result"]["bills"][0]
    assert snapshot["answer_snapshot"]["fields"][0]["value"] == "山田太郎"
    assert snapshot["answer_version"] == 1
    assert historical.json()["data"]["summary"]["metrics"]["valid_accuracy"] == 0.5
    frozen_again = client.get(f"/api/v1/reports/{run_id}/html")
    assert frozen_again.status_code == 200
    assert frozen_again.text == frozen_html
    excel_after = client.get(f"/api/v1/reports/{run_id}/excel")
    assert excel_after.status_code == 200
    with ZipFile(BytesIO(excel_after.content)) as workbook_after, ZipFile(BytesIO(excel_before.content)) as workbook_before:
        assert workbook_after.read("xl/worksheets/sheet1.xml") == workbook_before.read("xl/worksheets/sheet1.xml")
        assert workbook_after.read("xl/worksheets/sheet2.xml") == workbook_before.read("xl/worksheets/sheet2.xml")

    revised_run = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03", "bill_ids": [ids["bill"]],
    })
    assert revised_run.status_code == 201, revised_run.text
    revised_run_id = revised_run.json()["data"]["run_id"]
    compared = client.get("/api/v1/reports/compare", params={
        "baseline_run_id": run_id, "target_run_id": revised_run_id,
    })
    assert compared.status_code == 200, compared.text
    assert compared.json()["data"]["comparable"] is True
    assert compared.json()["data"]["sample_summary"]["answer_changed_bills"] == 1
    assert compared.json()["data"]["accuracy"]["metrics"][0]["delta"] is not None

    trend = client.get(f"/api/v1/reports/{run_id}/trend")
    assert trend.status_code == 200, trend.text
    assert trend.json()["data"]["comparable_runs"] == 2
    assert [point["run_id"] for point in trend.json()["data"]["points"]] == [run_id, revised_run_id]
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes


def test_evaluation_excludes_bill_with_open_exception(annotation_env):
    client, _, ids, _, _ = annotation_env
    client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {},
    })
    response = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03", "bill_ids": [ids["bill"]],
    })
    assert response.status_code == 201, response.text
    summary = response.json()["data"]["summary"]
    assert summary["evaluated_bills"] == 0
    assert summary["excluded_bills"] == 1
    assert summary["exclusion_reasons"] == {"存在未关闭异常": 1}
    assert summary["metrics"]["valid_accuracy"] is None


def test_evaluation_excludes_corrupt_row_mapping_and_records_exception(annotation_env):
    from sqlalchemy import select

    client, _, ids, _, _ = annotation_env
    with Session(ids["engine"]) as db:
        warning = db.scalar(select(RecognitionException).where(
            RecognitionException.bill_id == ids["bill"]
        ))
        warning.status = "RESOLVED"
        db.commit()
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {},
    })
    assert saved.status_code == 200, saved.text
    with Session(ids["engine"]) as db:
        relation = db.scalar(select(BillTableRowRelation).where(
            BillTableRowRelation.bill_id == ids["bill"],
            BillTableRowRelation.row_key == "R001",
        ))
        relation.answer_row_sha256 = "0" * 64
        db.commit()

    response = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03", "bill_ids": [ids["bill"]],
    })
    assert response.status_code == 201, response.text
    summary = response.json()["data"]["summary"]
    assert summary["evaluated_bills"] == 0
    assert summary["excluded_bills"] == 1
    assert "ROW_MAPPING_INVALID" in next(iter(summary["exclusion_reasons"]))
    exceptions = client.get("/api/v1/exceptions?status=OPEN&code=ROW_MAPPING_INVALID")
    assert exceptions.status_code == 200
    assert exceptions.json()["data"]["total"] == 1


def test_real_idp_cell_array_tables_load_edit_and_roundtrip_without_schema_loss(annotation_env):
    client, workspace, ids, _old_source_bytes, _ = annotation_env

    def cell(name, value, confidence=0.91):
        return {
            "name": name, "value": value, "confidence": confidence,
            "llmConfidence": 0.95, "needReview": 1,
            "valueList": [{"model": "fixture", "value": value, "orgValue": value,
                           "confidence": confidence, "isMainModel": 1}],
            "dictMatchInfo": None,
        }

    ordinary_names = [
        "クレ-ム番号", "請求番号", "帳票ID", "診療種類区分", "請求期間開始日",
        "請求期間終了日", "診療機関名", "患者氏名", "患者番号", "発行日",
        "診療科", "明細書番号", "ベリファイ中止フラグ",
    ]
    data = {
        "fields": [{"name": name, "value": "00123" if name == "患者番号" else ""}
                   for name in ordinary_names],
        "table_list": [
            {"tableName": "診療費明細", "table_fields": [
                [cell("区分", ""), cell("項目名", str(i + 1)), cell("点数", str(10 + i))]
                for i in range(9)
            ]},
            {"tableName": "手術情報", "table_fields": [
                [cell("手術名", ""), cell("手術日", ""), cell("手術コード", "")]
            ]},
            {"tableName": "調剤情報", "table_fields": [
                [cell(name, "") for name in [
                    "商品名（販売名）", "回数", "ATC分類", "薬効分類", "薬価基準コード",
                    "一般名", "国内新規承認日", "薬価収載日", "収載終了日",
                    "商品名（英語）", "一般名（英語）", "一般名（略）",
                ]]
            ]},
        ],
    }
    source_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    source_path = workspace / "exports" / "result" / "claim_D1.json"
    source_path.write_bytes(source_bytes)
    with Session(ids["engine"]) as db:
        artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == ids["bill"], BillArtifactFile.kind == "RESULT_JSON"
        ))
        artifact.sha256 = hashlib.sha256(source_bytes).hexdigest()
        artifact.size = len(source_bytes)
        db.commit()

    detail_response = client.get(f"/api/v1/bills/{ids['bill']}/annotation")
    assert detail_response.status_code == 200, detail_response.text
    detail = detail_response.json()["data"]
    assert len(detail["fields"]) == 13
    assert len(detail["tables"]) == 3
    assert [(table["tableName"], len(table["rows"]), len(table["columns"]))
            for table in detail["tables"]] == [
                ("診療費明細", 9, 3), ("手術情報", 1, 3), ("調剤情報", 1, 12)
            ]
    first_table = detail["tables"][0]
    assert first_table["rows"][0]["row_id"] == "O000001"
    assert first_table["rows"][0]["cells"]["点数"] == "10"

    edited_rows = [
        {"row_id": f"O{index:06d}",
         "cells": {"点数": "777"} if index == 1 else {}}
        for index in range(1, 9)
    ]
    edited_rows.append({
        "client_row_id": "real-schema-added-row",
        "cells": {"区分": "人工", "項目名": "追加項目", "点数": "88"},
    })
    save = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0,
        "values": {"name:クレ-ム番号": "C-2026-001"},
        "table_edits": [{
            "table_key": first_table["table_key"], "rows": edited_rows,
        }],
    })
    assert save.status_code == 200, save.text
    assert save.json()["data"]["row_id_map"] == {"real-schema-added-row": "N001"}

    answer = json.loads((workspace / save.json()["data"]["answer_relative_path"]).read_text(encoding="utf-8"))
    assert len(answer["fields"]) == 13
    assert answer["fields"][0]["value"] == "C-2026-001"
    answer_rows = answer["table_list"][0]["table_fields"]
    assert len(answer_rows) == 9
    assert all(isinstance(row, list) for row in answer_rows)
    first_row = {entry["name"]: entry for entry in answer_rows[0]}
    assert first_row["点数"]["value"] == "777"
    assert first_row["点数"]["confidence"] == 0.91
    assert first_row["点数"]["needReview"] == 1
    added_row = {entry["name"]: entry for entry in answer_rows[-1]}
    assert added_row["項目名"]["value"] == "追加項目"
    assert added_row["項目名"]["confidence"] is None
    assert added_row["項目名"]["needReview"] == 0
    assert source_path.read_bytes() == source_bytes

    refreshed = client.get(f"/api/v1/bills/{ids['bill']}/annotation").json()["data"]
    assert refreshed["source"] == "STANDARD_ANSWER"
    assert len(refreshed["tables"][0]["rows"]) == 9
    assert refreshed["tables"][0]["rows"][0]["cells"]["点数"] == "777"
    assert refreshed["tables"][0]["rows"][-1]["cells"]["項目名"] == "追加項目"

def test_evaluation_field_catalog_and_saved_configs(annotation_env):
    client, _, ids, _, _ = annotation_env
    catalog = client.get("/api/v1/evaluation/fields?recognition_date=2026-12-03")
    assert catalog.status_code == 200, catalog.text
    form = catalog.json()["data"]["bill_types"][0]
    assert form["bill_type"] == "HG02-001"
    assert {field["field_key"] for field in form["fields"]} == {"id:f-001", "name:請求番号"}
    assert form["tables"][0]["table_key"] == "table:0:明細"
    assert set(form["tables"][0]["columns"]) == {"診療日", "金額"}

    scope = {
        "recognition_date": "2026-12-03",
        "bill_types": ["HG02-001"],
        "selection": {
            "fields_by_type": {"HG02-001": ["id:f-001"]},
            "table_columns_by_type": {"HG02-001": {}},
        },
    }
    created = client.post("/api/v1/evaluation/configs", json={"name": "仅姓名字段", "scope": scope})
    assert created.status_code == 201, created.text
    config_id = created.json()["data"]["id"]
    listed = client.get("/api/v1/evaluation/configs")
    assert listed.status_code == 200
    assert listed.json()["data"]["total"] == 1
    assert listed.json()["data"]["items"][0]["scope"] == scope

    duplicate = client.post("/api/v1/evaluation/configs", json={"name": "仅姓名字段", "scope": scope})
    assert duplicate.status_code == 409
    updated = client.put(f"/api/v1/evaluation/configs/{config_id}", json={
        "name": "仅姓名字段-更新", "scope": scope,
    })
    assert updated.status_code == 200
    deleted = client.delete(f"/api/v1/evaluation/configs/{config_id}")
    assert deleted.status_code == 200
    assert client.get("/api/v1/evaluation/configs").json()["data"]["total"] == 0


def test_custom_evaluation_applies_selected_fields_only(annotation_env):
    from sqlalchemy import select

    client, _, ids, _, _ = annotation_env
    with Session(ids["engine"]) as db:
        warning = db.scalar(select(RecognitionException).where(RecognitionException.bill_id == ids["bill"]))
        warning.status = "RESOLVED"
        db.commit()
    saved = client.put(f"/api/v1/bills/{ids['bill']}/annotation", json={
        "expected_version": 0, "values": {},
    })
    assert saved.status_code == 200, saved.text
    response = client.post("/api/v1/evaluation/tasks", json={
        "recognition_date": "2026-12-03",
        "bill_ids": [ids["bill"]],
        "bill_types": ["HG02-001"],
        "selection": {
            "fields_by_type": {"HG02-001": ["id:f-001"]},
            "table_columns_by_type": {"HG02-001": {}},
        },
    })
    assert response.status_code == 201, response.text
    summary = response.json()["data"]["summary"]
    assert summary["metrics"]["counts"] == {"C": 1, "W": 0, "M": 0, "E": 0, "Z": 0}
    assert summary["ordinary_field_metrics"][0]["field_key"] == "id:f-001"
    assert summary["table_column_metrics"] == []
    system = summary["system_review_metrics"]
    assert system["counts"] == {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    assert system["candidate_samples"] == 1
    assert system["missing_flag_count"] == 1
    assert system["semantic_status"] == "CONFIRMED"
    assert summary["system_review_marker_distribution"]["overall"]["missing_count"] == 1
    assert summary["system_review_marker_distribution"]["overall"]["candidate_count"] == 1
    assert summary["system_review_bill_type_metrics"][0]["bill_type"] == "HG02-001"
    assert summary["system_review_bill_type_metrics"][0]["marker_distribution"]["ordinary_fields"]["coverage"] == 0
    report_html = client.get(f"/api/v1/reports/{response.json()['data']['run_id']}/html").text
    assert "TOP 10" in report_html
    assert "95.00%" in report_html
    assert summary["system_review_field_metrics"][0]["name"] == "氏名"
    assert summary["system_review_column_metrics"] == []
    run_id = response.json()["data"]["run_id"]
    historical = client.get(f"/api/v1/evaluation/tasks/{run_id}").json()["data"]
    assert historical["scope"]["mode"] == "CUSTOM"
    assert historical["scope"]["selection"]["fields_by_type"]["HG02-001"] == ["id:f-001"]
    html = client.get(f"/api/v1/reports/{run_id}/html")
    assert html.status_code == 200
    assert "自定义字段范围" in html.text
    assert "系统介入与漏检指标" in html.text
    assert "TOP 10" in html.text
    assert "95.00%" in html.text
    assert "needReview=true/1" in html.text
    assert "语义状态：CONFIRMED" in html.text
    assert "needReview" in html.text


def test_delete_all_rows_can_reload_and_save_again(annotation_env):
    client, workspace, ids, source_bytes, _ = annotation_env
    url = f"/api/v1/bills/{ids['bill']}/annotation"
    detail = client.get(url).json()["data"]
    key = detail["tables"][0]["table_key"]
    columns = detail["tables"][0]["columns"]
    response = client.put(url, json={"expected_version": 0, "values": {},
        "table_edits": [{"table_key": key, "rows": []}]})
    assert response.status_code == 200, response.text
    refreshed = client.get(url)
    assert refreshed.status_code == 200, refreshed.text
    table = refreshed.json()["data"]["tables"][0]
    assert table["columns"] == columns
    assert table["rows"] == []
    assert len(table["deleted_rows"]) == 2
    response = client.put(url, json={"expected_version": 1, "values": {}, "table_edits": []})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["version"] == 2
    assert (workspace / "exports/result/claim_D1.json").read_bytes() == source_bytes
