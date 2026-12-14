from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_session
from app.main import app
from app.models.base import Base
from app.models.phase2 import (
    EvaluationRun, QualityIssue, QualityIssueBillLink, QualityIssueEvent, QualityIssueFix,
)


def _snapshot(run_id: str, *, created_at: str, accuracy: float, answer_version: int,
              miss_rate: float, marker_coverage: float, row_rate: float,
              extra_field_accuracy: float = 0.9) -> EvaluationRun:
    counts = {"C": int(accuracy * 10), "W": 10 - int(accuracy * 10), "M": 0, "E": 0, "Z": 0}
    if miss_rate:
        counts["M"] = int(miss_rate * 10)
        counts["W"] = 10 - counts["C"] - counts["M"]
    ordinary = {
        "bill_type": "HG02-001", "field_key": "id:name", "name": "氏名",
        "counts": counts, "valid_total": 10, "all_total": 10,
        "valid_accuracy": accuracy, "all_accuracy": accuracy,
        "miss_rate": miss_rate, "extra_rate": 0.0,
    }
    extra_counts = {"C": int(extra_field_accuracy * 10), "W": 10 - int(extra_field_accuracy * 10),
                    "M": 0, "E": 0, "Z": 0}
    extra = {
        "bill_type": "HG02-001", "field_key": "id:address", "name": "住所",
        "counts": extra_counts, "valid_total": 10, "all_total": 10,
        "valid_accuracy": extra_field_accuracy, "all_accuracy": extra_field_accuracy,
        "miss_rate": 0.0, "extra_rate": 0.0,
    }
    system = {
        "bill_type": "HG02-001", "field_key": "id:name", "name": "氏名",
        "counts": {"TP": 2, "FP": 0, "FN": 1 if miss_rate else 0, "TN": 2},
        "valid_samples": 5, "candidate_samples": 10,
        "true_flag_count": 2, "false_flag_count": 2, "missing_flag_count": 5,
        "null_flag_count": 0, "invalid_flag_count": 0,
        "coverage": marker_coverage, "system_intervention_rate": 0.4,
        "miss_rate": 1 / 3 if miss_rate else 0.0, "false_positive_rate": 0.2 if miss_rate else 0.0,
        "error_detection_rate": 2 / 3 if miss_rate else 1.0, "alert_precision": 1.0,
        "flag_source": "needReview", "semantic_status": "CONFIRMED",
    }
    summary = {
        "candidate_bills": 1, "evaluated_bills": 1, "excluded_bills": 0,
        "exclusion_reasons": {}, "bill_exact_accuracy": accuracy,
        "metrics": {"counts": counts, "valid_total": 10, "all_total": 10,
                    "valid_accuracy": accuracy, "all_accuracy": accuracy,
                    "miss_rate": miss_rate, "extra_rate": 0.0},
        "ordinary_field_metrics": [ordinary, extra],
        "table_column_metrics": [{
            "bill_type": "HG02-001", "table": "明細", "table_key": "table:0:明細",
            "column": "金額", "counts": counts, "valid_total": 10,
            "valid_accuracy": accuracy, "miss_rate": miss_rate, "extra_rate": 0.0,
        }],
        "system_review_field_metrics": [system],
        "system_review_column_metrics": [],
        "system_review_metrics": {"counts": system["counts"], "valid_samples": 5,
            "coverage": marker_coverage, "miss_rate": system["miss_rate"]},
        "row_metrics": {"row_detection_rate": 1-row_rate, "missing_row_rate": row_rate,
                        "extra_row_rate": row_rate, "row_exact_accuracy": 1-row_rate},
    }
    bill_id = "bill-fixed"
    result = {
        "scope": {"recognition_date": "2026-12-05"},
        "exclusions": [],
        "bills": [{
            "bill_id": bill_id, "bill_type": "HG02-001", "stem": "claim_D1",
            "source_relative_path": "dataset/claim.pdf", "result_json_sha256": "a" * 64,
            "answer_json_sha256": ("b" if answer_version == 1 else "c") * 64,
            "answer_version": answer_version,
            "evaluation": {
                "metrics": {"counts": counts},
                "ordinary_fields": [
                    {"field_key": "id:name", "name": "氏名", "result": "W" if accuracy < 1 else "C",
                     "actual": "actual-private-value", "expected": "expected-private-value"},
                    {"field_key": "id:address", "name": "住所",
                     "result": "W" if extra_field_accuracy < 1 else "C"},
                ],
                "system_review": {"details": [
                    {"dimension": "field", "key": "id:name", "name": "氏名",
                     "outcome": "W", "flag": False, "bucket": "FN" if miss_rate else "TN"}
                ]},
                "tables": [{
                    "table_key": "table:0:明細", "table_name": "明細",
                    "column_metrics": [{"column": "金額", "counts": counts}],
                    "row_metrics": {
                        "source_rows": 10, "answer_rows": 10, "matched_rows": 8,
                        "added_rows": 2 if row_rate else 0, "deleted_rows": 2 if row_rate else 0,
                    },
                    "rows": [{"row_status": "ADDED", "cells": {"金額": "M"}}] if row_rate else [],
                }],
            },
        }],
    }
    return EvaluationRun(
        id=run_id, recognition_date="2026-12-05", status="SUCCEEDED", rule_version="3.6.0",
        scope_json=json.dumps({
            "recognition_date": "2026-12-05", "bill_ids": [bill_id],
            "bill_types": ["HG02-001"], "selection": None,
        }),
        summary_json=json.dumps(summary), result_json=json.dumps(result),
        report_relative_path=f"reports/{run_id}.html", created_at=created_at,
    )


@pytest.fixture
def quality_env():
    engine = create_engine("sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    baseline_id, target_id = str(uuid4()), str(uuid4())
    with Session(engine) as db:
        db.add_all([
            _snapshot(baseline_id, created_at="2026-12-05T10:00:00+00:00",
                      accuracy=0.9, answer_version=1, miss_rate=0.0,
                      marker_coverage=1.0, row_rate=0.0),
            _snapshot(target_id, created_at="2026-12-05T11:00:00+00:00",
                      accuracy=0.7, answer_version=2, miss_rate=0.2,
                      marker_coverage=0.5, row_rate=0.2),
        ])
        db.commit()

    def override():
        with Session(engine) as db:
            yield db
    app.dependency_overrides[get_session] = override
    try:
        yield TestClient(app), engine, target_id
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def _create_low_accuracy_issue(client: TestClient, target_id: str) -> str:
    response = client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    assert response.status_code == 201, response.text
    listed = client.get("/api/v1/quality/issues?category=RECOGNITION_QUALITY&page=1&page_size=100")
    assert listed.status_code == 200
    issue = next(item for item in listed.json()["data"]["items"] if item["issue_code"] == "LOW_ACCURACY")
    return issue["id"]


def test_quality_analysis_detects_and_tracks_evidence_idempotently(quality_env):
    client, engine, target_id = quality_env
    response = client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert result["baseline_available"] is True
    assert result["detected_findings"] >= 5
    assert result["created_issues"] >= 5
    assert result["new_observations"] == result["detected_findings"]

    with Session(engine) as db:
        issues = list(db.scalars(select(QualityIssue)))
        assert any(item.issue_code == "LOW_ACCURACY" for item in issues)
        assert any(item.issue_code == "VALID_ACCURACY_REGRESSION" for item in issues)
        assert any(item.issue_code == "HIGH_SYSTEM_MISS_RATE" for item in issues)
        assert any(item.issue_code == "HIGH_SYSTEM_FALSE_POSITIVE_RATE" for item in issues)
        assert any(item.issue_code == "LOW_MARKER_COVERAGE" and item.category == "DATA_QUALITY" for item in issues)
        assert all(item.occurrence_count == 1 for item in issues)

    with Session(engine) as db:
        links_before = len(list(db.scalars(select(QualityIssueBillLink))))
    again = client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    assert again.status_code == 201
    assert again.json()["data"]["created_issues"] == 0
    assert again.json()["data"]["new_observations"] == 0
    with Session(engine) as db:
        assert all(item.occurrence_count == 1 for item in db.scalars(select(QualityIssue)))
        assert len(list(db.scalars(select(QualityIssueBillLink)))) == links_before
        low_accuracy = db.scalar(select(QualityIssue).where(QualityIssue.issue_code == "LOW_ACCURACY"))
        issue_id = low_accuracy.id

    resolved = client.put(f"/api/v1/quality/issues/{issue_id}", json={
        "status": "RESOLVED", "note": "已完成核查",
    })
    assert resolved.status_code == 200
    client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    with Session(engine) as db:
        low_accuracy = db.get(QualityIssue, issue_id)
        assert low_accuracy.status == "RESOLVED"
        assert low_accuracy.occurrence_count == 1

    third_id = str(uuid4())
    with Session(engine) as db:
        db.add(_snapshot(third_id, created_at="2026-12-05T12:00:00+00:00",
                         accuracy=0.6, answer_version=3, miss_rate=0.3,
                         marker_coverage=0.5, row_rate=0.3))
        db.commit()
    third = client.post("/api/v1/quality/analyze", json={"run_id": third_id})
    assert third.status_code == 201
    with Session(engine) as db:
        low_accuracy = db.get(QualityIssue, issue_id)
        assert low_accuracy.status == "OPEN"
        assert low_accuracy.occurrence_count == 2
        reopened = list(db.scalars(select(QualityIssueEvent).where(
            QualityIssueEvent.issue_id == issue_id,
            QualityIssueEvent.event_type == "STATUS_REOPENED",
        )))
        assert len(reopened) == 1


def test_quality_bill_link_skips_snapshot_without_bill_id(quality_env):
    client, engine, target_id = quality_env
    with Session(engine) as db:
        run = db.get(EvaluationRun, target_id)
        payload = json.loads(run.result_json)
        payload["bills"][0].pop("bill_id")
        run.result_json = json.dumps(payload)
        db.commit()

    response = client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    assert response.status_code == 201, response.text
    with Session(engine) as db:
        assert len(list(db.scalars(select(QualityIssue)))) > 0
        assert list(db.scalars(select(QualityIssueBillLink))) == []


def test_quality_issue_filter_detail_update_and_trend(quality_env):
    client, engine, target_id = quality_env
    client.post("/api/v1/quality/analyze", json={"run_id": target_id})
    listed = client.get("/api/v1/quality/issues?status=OPEN&category=RECOGNITION_QUALITY")
    assert listed.status_code == 200
    items = listed.json()["data"]["items"]
    assert items
    issue_id = items[0]["id"]

    detail = client.get(f"/api/v1/quality/issues/{issue_id}")
    assert detail.status_code == 200
    assert len(detail.json()["data"]["observations"]) == 1

    updated = client.put(f"/api/v1/quality/issues/{issue_id}", json={
        "status": "CONFIRMED", "note": "已核对评测证据，待研发分析",
    })
    assert updated.status_code == 200
    assert updated.json()["data"]["status"] == "CONFIRMED"
    assert updated.json()["data"]["status_note"] == "已核对评测证据，待研发分析"

    overview = client.get("/api/v1/quality/overview").json()["data"]
    assert overview["total"] >= 5
    assert overview["confirmed"] == 1
    trend = client.get("/api/v1/quality/trend")
    assert trend.status_code == 200
    assert trend.json()["data"]["points"]
    assert client.get("/api/v1/quality/issues?status=NOT_A_STATUS").status_code == 422


def test_quality_issue_root_cause_and_fix_verification(quality_env):
    client, engine, target_id = quality_env
    issue_id = _create_low_accuracy_issue(client, target_id)
    detail = client.get(f"/api/v1/quality/issues/{issue_id}").json()["data"]
    assert detail["bill_links"]
    assert detail["bill_links"][0]["snapshot_bill_id"] == "bill-fixed"
    assert detail["bill_links"][0]["result_json_sha256"] == "a" * 64
    assert "actual-private-value" not in json.dumps(detail["bill_links"], ensure_ascii=False)
    assert detail["root_cause"] == "UNCLASSIFIED"

    root_cause = client.put(f"/api/v1/quality/issues/{issue_id}/root-cause", json={
        "root_cause": "MODEL_RECOGNITION", "note": "模型对低清扫描件的字段抽取不稳定",
    })
    assert root_cause.status_code == 200, root_cause.text
    assert root_cause.json()["data"]["root_cause"] == "MODEL_RECOGNITION"

    fix = client.post(f"/api/v1/quality/issues/{issue_id}/fixes", json={
        "fix_type": "MODEL_VERSION", "description": "升级识别模型并完成回归验证",
        "version_reference": "model-v2.1", "baseline_run_id": target_id,
    })
    assert fix.status_code == 201, fix.text
    fix_data = fix.json()["data"]
    assert fix_data["verification_status"] == "PENDING"
    assert fix_data["baseline_run_id"] == target_id

    verification_id = str(uuid4())
    with Session(engine) as db:
        db.add(_snapshot(verification_id, created_at="2026-12-05T12:00:00+00:00",
                         accuracy=0.9, answer_version=3, miss_rate=0.0,
                         marker_coverage=0.98, row_rate=0.0,
                         extra_field_accuracy=0.9))
        db.commit()
    verified = client.post(
        f"/api/v1/quality/issues/{issue_id}/fixes/{fix_data['id']}/verify",
        json={"verification_run_id": verification_id},
    )
    assert verified.status_code == 200, verified.text
    data = verified.json()["data"]
    assert data["verification_status"] == "VERIFIED"
    assert data["before_value"] == 0.7
    assert data["after_value"] == 0.9
    assert data["comparison"]["regression_findings"] == []

    detail = client.get(f"/api/v1/quality/issues/{issue_id}").json()["data"]
    assert detail["root_cause"] == "MODEL_RECOGNITION"
    assert detail["fixes"][0]["verification_status"] == "VERIFIED"
    assert detail["status"] == "OPEN"
    assert len(detail["events"]) >= 3


def test_fix_verification_fails_when_another_dimension_regresses(quality_env):
    client, engine, target_id = quality_env
    issue_id = _create_low_accuracy_issue(client, target_id)
    fix = client.post(f"/api/v1/quality/issues/{issue_id}/fixes", json={
        "fix_type": "MODEL_VERSION", "description": "提升氏名字段识别精度",
    })
    assert fix.status_code == 201, fix.text
    fix_id = fix.json()["data"]["id"]
    verification_id = str(uuid4())
    with Session(engine) as db:
        db.add(_snapshot(verification_id, created_at="2026-12-05T12:00:00+00:00",
                         accuracy=0.9, answer_version=3, miss_rate=0.0,
                         marker_coverage=0.98, row_rate=0.0,
                         extra_field_accuracy=0.6))
        db.commit()
    response = client.post(
        f"/api/v1/quality/issues/{issue_id}/fixes/{fix_id}/verify",
        json={"verification_run_id": verification_id},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["verification_status"] == "FAILED"
    regressions = data["comparison"]["regression_findings"]
    assert any(item["dimension_key"].find("id:address") >= 0 for item in regressions)


def test_fix_verification_is_inconclusive_when_runs_are_not_comparable(quality_env):
    client, engine, target_id = quality_env
    issue_id = _create_low_accuracy_issue(client, target_id)
    fix = client.post(f"/api/v1/quality/issues/{issue_id}/fixes", json={
        "fix_type": "GROUND_TRUTH_REVISION", "description": "修订标准答案",
    })
    assert fix.status_code == 201, fix.text
    fix_id = fix.json()["data"]["id"]
    verification_id = str(uuid4())
    with Session(engine) as db:
        run = _snapshot(verification_id, created_at="2026-12-06T10:00:00+00:00",
                        accuracy=0.95, answer_version=3, miss_rate=0.0,
                        marker_coverage=1.0, row_rate=0.0)
        run.recognition_date = "2026-12-06"
        scope = json.loads(run.scope_json)
        scope["recognition_date"] = "2026-12-06"
        run.scope_json = json.dumps(scope)
        result = json.loads(run.result_json)
        result["recognition_date"] = "2026-12-06"
        result["scope"]["recognition_date"] = "2026-12-06"
        run.result_json = json.dumps(result)
        db.add(run)
        db.commit()
    response = client.post(
        f"/api/v1/quality/issues/{issue_id}/fixes/{fix_id}/verify",
        json={"verification_run_id": verification_id},
    )
    assert response.status_code == 200
    assert response.json()["data"]["verification_status"] == "INCONCLUSIVE"
    assert any("日期不同" in item for item in response.json()["data"]["comparison"]["comparison_reasons"])


def test_quality_analysis_rejects_missing_run_and_invalid_root_cause(quality_env):
    client, _, _ = quality_env
    response = client.post("/api/v1/quality/analyze", json={"run_id": str(uuid4())})
    assert response.status_code == 404
    assert client.put("/api/v1/quality/issues/" + str(uuid4()) + "/root-cause", json={
        "root_cause": "AUTOMATIC_GUESS", "note": "",
    }).status_code == 422

def test_quality_issue_search_uses_server_side_filters_and_literal_wildcards(quality_env):
    client, _engine, target_id = quality_env
    issue_id = _create_low_accuracy_issue(client, target_id)
    issues = client.get("/api/v1/quality/issues", params={"q": "low_accuracy", "page_size": 1})
    assert issues.status_code == 200
    assert issues.json()["data"]["total"] >= 1
    assert any(item["id"] == issue_id for item in issues.json()["data"]["items"])

    by_field = client.get("/api/v1/quality/issues", params={"q": "氏名", "page_size": 100})
    assert by_field.status_code == 200
    assert any(item["id"] == issue_id for item in by_field.json()["data"]["items"])

    source = next(item for item in by_field.json()["data"]["items"] if item["id"] == issue_id)
    combined = client.get("/api/v1/quality/issues", params={
        "q": "low_accuracy", "severity": source["severity"], "category": source["category"]
    })
    assert combined.status_code == 200
    assert any(item["id"] == issue_id for item in combined.json()["data"]["items"])

    for term in ["%", "_missing_literal_test", "nonexistent-issue-name"]:
        result = client.get("/api/v1/quality/issues", params={"q": term})
        assert result.status_code == 200
        assert result.json()["data"]["total"] == 0

    long_query = client.get("/api/v1/quality/issues", params={"q": "x" * 161})
    assert long_query.status_code == 422
