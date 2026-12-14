"""Evidence-based quality findings built only from immutable EvaluationRun snapshots."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.phase2 import (
    EvaluationRun, QualityIssue, QualityIssueObservation,
    QualityIssueBillLink, QualityIssueEvent, QualityIssueFix,
)
from app.modules.evaluation.comparison import comparison_reasons

MIN_SAMPLES = 5
LOW_ACCURACY = 0.85
ACCURACY_DROP = 0.05
HIGH_FIELD_ERROR_RATE = 0.20
HIGH_SYSTEM_MISS_RATE = 0.10
LOW_MARKER_COVERAGE = 0.95
HIGH_ROW_ERROR_RATE = 0.15

POLICY = {
    "minimum_samples": MIN_SAMPLES,
    "low_accuracy_threshold": LOW_ACCURACY,
    "accuracy_regression_threshold_pp": ACCURACY_DROP * 100,
    "high_field_error_rate": HIGH_FIELD_ERROR_RATE,
    "high_system_miss_rate": HIGH_SYSTEM_MISS_RATE,
    "high_system_false_positive_rate": 0.20,
    "low_need_review_coverage": LOW_MARKER_COVERAGE,
    "high_row_error_rate": HIGH_ROW_ERROR_RATE,
    "notes": [
        "阈值是质量排查触发条件，不是产品缺陷判定标准。",
        "跨版本回归只使用 Phase 3.7 严格可比的历史快照。",
        "低于最小样本量的指标不自动生成质量问题。",
        "needReview 标记覆盖率不足归类为数据质量问题，不自动判定系统 Bug。",
    ],
}

VALID_STATUSES = {"OPEN", "CONFIRMED", "IN_PROGRESS", "RESOLVED", "IGNORED"}


class QualityAnalysisError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _payload(run: EvaluationRun) -> dict[str, Any]:
    return {
        "run_id": run.id, "recognition_date": run.recognition_date,
        "rule_version": run.rule_version, "created_at": run.created_at,
        "scope": json.loads(run.scope_json), "summary": json.loads(run.summary_json),
        "result": json.loads(run.result_json),
    }


def _identity_key(dimension_type: str, identity: dict[str, Any]) -> str:
    return _json({"dimension_type": dimension_type, "identity": identity})


def _fingerprint(category: str, code: str, dimension_type: str, identity: dict[str, Any]) -> str:
    raw = _json([category, code, dimension_type, identity]).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _baseline_for(db: Session, target: EvaluationRun) -> EvaluationRun | None:
    target_payload = _payload(target)
    candidates = list(db.scalars(
        select(EvaluationRun)
        .where(
            EvaluationRun.recognition_date == target.recognition_date,
            EvaluationRun.created_at < target.created_at,
            EvaluationRun.status == "SUCCEEDED",
        )
        .order_by(EvaluationRun.created_at.desc(), EvaluationRun.id.desc())
    ))
    for candidate in candidates:
        if not comparison_reasons(_payload(candidate), target_payload):
            return candidate
    return None


def _metric_dimensions(summary: dict[str, Any]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for item in summary.get("ordinary_field_metrics") or []:
        identity = {"bill_type": item.get("bill_type"), "field_key": item.get("field_key")}
        output.append({
            "category": "RECOGNITION_QUALITY", "dimension_type": "FIELD",
            "identity": identity, "bill_type": item.get("bill_type"),
            "field_key": item.get("field_key"), "field_name": item.get("name"),
            "metrics": item, "sample_count": int(item.get("valid_total") or 0),
        })
    for item in summary.get("table_column_metrics") or []:
        identity = {
            "bill_type": item.get("bill_type"), "table": item.get("table") or item.get("table_name"),
            "column": item.get("column"),
        }
        output.append({
            "category": "RECOGNITION_QUALITY", "dimension_type": "TABLE_COLUMN",
            "identity": identity, "bill_type": item.get("bill_type"),
            "table_key": item.get("table_key"), "column_name": item.get("column"),
            "metrics": item, "sample_count": int(item.get("valid_total") or 0),
        })
    for item in summary.get("system_review_field_metrics") or []:
        identity = {"bill_type": item.get("bill_type"), "field_key": item.get("field_key")}
        output.append({
            "category": "SYSTEM_REVIEW", "dimension_type": "SYSTEM_FIELD",
            "identity": identity, "bill_type": item.get("bill_type"),
            "field_key": item.get("field_key"), "field_name": item.get("name"),
            "metrics": item, "sample_count": int(item.get("valid_samples") or 0),
            "candidate_count": int(item.get("candidate_samples") or 0),
        })
    for item in summary.get("system_review_column_metrics") or []:
        identity = {
            "bill_type": item.get("bill_type"), "table": item.get("table") or item.get("table_name"),
            "column": item.get("column"),
        }
        output.append({
            "category": "SYSTEM_REVIEW", "dimension_type": "SYSTEM_COLUMN",
            "identity": identity, "bill_type": item.get("bill_type"),
            "table_key": item.get("table_key"), "column_name": item.get("column"),
            "metrics": item, "sample_count": int(item.get("valid_samples") or 0),
            "candidate_count": int(item.get("candidate_samples") or 0),
        })
    return output


def _dimension_index(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        _identity_key(item["dimension_type"], item["identity"]): item
        for item in items
    }


def _row_dimensions(result: dict[str, Any]) -> list[dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}
    for bill in result.get("bills") or []:
        evaluation = bill.get("evaluation") or {}
        for table in evaluation.get("tables") or []:
            row = table.get("row_metrics") or {}
            identity = {
                "bill_type": bill.get("bill_type"),
                "table": table.get("table_name") or table.get("table_key"),
            }
            key = _identity_key("TABLE", identity)
            bucket = totals.setdefault(key, {
                "category": "RECOGNITION_QUALITY", "dimension_type": "TABLE",
                "identity": identity, "bill_type": bill.get("bill_type"),
                "table_key": table.get("table_key"),
                "metrics": {"source_rows": 0, "answer_rows": 0, "matched_rows": 0,
                            "added_rows": 0, "deleted_rows": 0},
            })
            for name in bucket["metrics"]:
                bucket["metrics"][name] += int(row.get(name) or 0)
    output = []
    for item in totals.values():
        m = item["metrics"]
        answer_rows = m["answer_rows"]
        source_rows = m["source_rows"]
        m["missing_row_rate"] = m["added_rows"] / answer_rows if answer_rows else None
        m["extra_row_rate"] = m["deleted_rows"] / source_rows if source_rows else None
        item["sample_count"] = answer_rows + source_rows
        output.append(item)
    return output


def _finding(
    *, category: str, code: str, dimension_type: str, identity: dict[str, Any],
    title: str, description: str, severity: str, metric: str | None,
    current: float | None, baseline: float | None, evidence: dict[str, Any],
    dimension: dict[str, Any], baseline_run_id: str | None,
) -> dict[str, Any]:
    delta = current - baseline if current is not None and baseline is not None else None
    return {
        "fingerprint": _fingerprint(category, code, dimension_type, identity),
        "category": category, "issue_code": code, "title": title,
        "dimension_type": dimension_type, "dimension_key": _identity_key(dimension_type, identity),
        "bill_type": dimension.get("bill_type"), "field_key": dimension.get("field_key"),
        "field_name": dimension.get("field_name"), "table_key": dimension.get("table_key"),
        "column_name": dimension.get("column_name"), "severity": severity,
        "description": description, "baseline_run_id": baseline_run_id,
        "baseline_value": baseline, "current_value": current, "delta": delta,
        "evidence": {"metric": metric, "severity": severity, **evidence, "identity": identity},
    }


def _detect_findings(target: dict[str, Any], baseline: dict[str, Any] | None) -> tuple[list[dict[str, Any]], int]:
    summary = target["summary"]
    current_dims = _metric_dimensions(summary) + _row_dimensions(target["result"])
    baseline_dims = (
        _metric_dimensions(baseline["summary"]) + _row_dimensions(baseline["result"])
        if baseline else []
    )
    baseline_index = _dimension_index(baseline_dims)
    findings: list[dict[str, Any]] = []
    skipped_small = 0
    baseline_id = baseline.get("run_id") if baseline else None

    for dimension in current_dims:
        metrics = dimension["metrics"]
        category = dimension["category"]
        dim_type = dimension["dimension_type"]
        identity = dimension["identity"]
        prior = baseline_index.get(_identity_key(dim_type, identity))
        samples = dimension.get("sample_count", 0)
        metric_candidates: list[tuple[str, float | None, float | None, int, str, str, str]] = []

        if dim_type in {"FIELD", "TABLE_COLUMN"}:
            metric_candidates.extend([
                ("LOW_ACCURACY", metrics.get("valid_accuracy"), LOW_ACCURACY, samples,
                 "有效字段精度偏低", "当前有效字段精度低于 85%，建议检查识别结果与标准答案。", "valid_accuracy"),
                ("HIGH_MISS_RATE", metrics.get("miss_rate"), 0.20, samples,
                 "漏识别率偏高", "漏识别率达到 20% 或以上，建议核查原始识别是否遗漏业务内容。", "miss_rate"),
                ("HIGH_EXTRA_RATE", metrics.get("extra_rate"), 0.20, samples,
                 "多识别率偏高", "多识别率达到 20% 或以上，建议核查是否存在无效抽取。", "extra_rate"),
            ])
        elif dim_type == "TABLE":
            metric_candidates.extend([
                ("HIGH_MISSING_ROW_RATE", metrics.get("missing_row_rate"), 0.15, samples,
                 "表格漏行率偏高", "表格漏行率达到 15% 或以上，需结合账票原图确认。", "missing_row_rate"),
                ("HIGH_EXTRA_ROW_RATE", metrics.get("extra_row_rate"), 0.15, samples,
                 "表格多行率偏高", "表格多行率达到 15% 或以上，需结合账票原图确认。", "extra_row_rate"),
            ])
        elif dim_type in {"SYSTEM_FIELD", "SYSTEM_COLUMN"}:
            metric_candidates.extend([
                ("HIGH_SYSTEM_MISS_RATE", metrics.get("miss_rate"), HIGH_SYSTEM_MISS_RATE,
                 int(metrics.get("valid_samples") or 0), "系统漏检率偏高",
                 "needReview 有效标记样本中，系统漏检率达到 10% 或以上。", "miss_rate"),
                ("HIGH_SYSTEM_FALSE_POSITIVE_RATE", metrics.get("false_positive_rate"), 0.20,
                 int(metrics.get("valid_samples") or 0), "系统误检率偏高",
                 "系统将正确字段标记为需要人工复核的比例达到 20% 或以上。", "false_positive_rate"),
                ("LOW_MARKER_COVERAGE", metrics.get("coverage"), LOW_MARKER_COVERAGE,
                 int(metrics.get("candidate_samples") or 0), "needReview 标记覆盖率不足",
                 "原始 RESULT 的 needReview 标记覆盖率低于 95%；这是数据完整性提示，不直接判定系统缺陷。", "coverage"),
            ])

        for code, value, threshold, count, title, description, metric_name in metric_candidates:
            minimum = MIN_SAMPLES
            if count < minimum:
                skipped_small += 1
                continue
            if value is None:
                continue
            is_low = (value < threshold) if code in {"LOW_ACCURACY", "LOW_MARKER_COVERAGE"} else (value >= threshold)
            if is_low:
                if code == "LOW_MARKER_COVERAGE":
                    issue_category, severity = "DATA_QUALITY", "LOW"
                else:
                    issue_category = category
                    severity = "HIGH" if (value < 0.70 if code == "LOW_ACCURACY" else value >= max(threshold * 1.5, threshold + 0.10)) else "MEDIUM"
                findings.append(_finding(
                    category=issue_category, code=code, dimension_type=dim_type, identity=identity,
                    title=title, description=description, severity=severity, metric=metric_name,
                    current=float(value), baseline=None, evidence={
                        "threshold": threshold, "sample_count": count,
                        "counts": metrics.get("counts", {}),
                        "valid_samples": metrics.get("valid_samples"),
                        "candidate_samples": metrics.get("candidate_samples"),
                        "automatic_bug_judgement": False,
                    }, dimension=dimension, baseline_run_id=None,
                ))

            if prior is not None and baseline is not None:
                prior_metrics = prior["metrics"]
                prior_value = prior_metrics.get(metric_name)
                prior_count = prior.get("sample_count", 0)
                if metric_name in {"miss_rate", "extra_rate"} and dim_type.startswith("SYSTEM_"):
                    prior_count = int(prior_metrics.get("valid_samples") or 0)
                if metric_name == "coverage":
                    prior_count = int(prior_metrics.get("candidate_samples") or 0)
                if prior_count >= minimum and prior_value is not None:
                    delta = float(value) - float(prior_value)
                    regression = (
                        delta <= -ACCURACY_DROP if metric_name == "valid_accuracy"
                        else delta >= 0.05 if metric_name in {"miss_rate", "extra_rate", "false_positive_rate", "missing_row_rate", "extra_row_rate"}
                        else False
                    )
                    if regression:
                        findings.append(_finding(
                            category=category, code=metric_name.upper() + "_REGRESSION",
                            dimension_type=dim_type, identity=identity,
                            title=title + "（较基线退化）",
                            description="与最近一份严格可比的历史评测相比，该指标出现明显退化；请结合原图、答案版本和字段配置进行归因。",
                            severity="HIGH" if abs(delta) >= 0.10 else "MEDIUM",
                            metric=metric_name, current=float(value), baseline=float(prior_value),
                            evidence={
                                "threshold": -ACCURACY_DROP if metric_name == "valid_accuracy" else 0.05,
                                "sample_count": count, "baseline_sample_count": prior_count,
                                "counts": metrics.get("counts", {}),
                                "automatic_bug_judgement": False,
                            }, dimension=dimension, baseline_run_id=baseline_id,
                        ))

    for reason, count in (summary.get("exclusion_reasons") or {}).items():
        if int(count or 0) <= 0:
            continue
        identity = {"reason": str(reason)}
        dim = {"bill_type": None, "field_key": None, "field_name": None, "table_key": None, "column_name": None}
        findings.append(_finding(
            category="DATA_QUALITY", code="EVALUATION_EXCLUSIONS",
            dimension_type="EXCLUSION_REASON", identity=identity,
            title="评测存在被排除账票", description="本次评测存在未纳入统计的账票；请核查排除原因及覆盖率，不能将排除样本解释为模型缺陷。",
            severity="LOW", metric="excluded_bills", current=float(count), baseline=None,
            evidence={"exclusion_reason": str(reason), "excluded_bills": int(count),
                      "automatic_bug_judgement": False},
            dimension=dim, baseline_run_id=None,
        ))
    return findings, skipped_small


def _issue_dict(issue: QualityIssue) -> dict[str, Any]:
    return {
        "id": issue.id, "category": issue.category, "issue_code": issue.issue_code,
        "title": issue.title, "dimension_type": issue.dimension_type,
        "dimension_key": issue.dimension_key, "bill_type": issue.bill_type,
        "field_key": issue.field_key, "field_name": issue.field_name,
        "table_key": issue.table_key, "column_name": issue.column_name,
        "severity": issue.severity, "status": issue.status,
        "description": issue.description, "baseline_run_id": issue.baseline_run_id,
        "latest_run_id": issue.latest_run_id, "baseline_value": issue.baseline_value,
        "current_value": issue.current_value, "delta": issue.delta,
        "evidence": json.loads(issue.evidence_json), "occurrence_count": issue.occurrence_count,
        "status_note": issue.status_note, "first_seen_at": issue.first_seen_at,
        "last_seen_at": issue.last_seen_at, "resolved_at": issue.resolved_at,
        "root_cause": issue.root_cause, "root_cause_note": issue.root_cause_note,
        "root_cause_updated_at": issue.root_cause_updated_at,
        "created_at": issue.created_at, "updated_at": issue.updated_at,
    }


def analyze_run(db: Session, run_id: str) -> dict[str, Any]:
    run = db.get(EvaluationRun, run_id)
    if run is None:
        raise QualityAnalysisError("评测报告不存在", 404)
    if run.status != "SUCCEEDED":
        raise QualityAnalysisError("仅支持分析已成功的历史评测报告", 409)
    target = _payload(run)
    baseline_run = _baseline_for(db, run)
    baseline = _payload(baseline_run) if baseline_run else None
    findings, skipped_small = _detect_findings(target, baseline)
    now = _now()
    created = 0
    observed = 0

    for finding in findings:
        issue = db.scalar(select(QualityIssue).where(QualityIssue.fingerprint == finding["fingerprint"]))
        if issue is None:
            issue = QualityIssue(
                fingerprint=finding["fingerprint"], category=finding["category"],
                issue_code=finding["issue_code"], title=finding["title"],
                dimension_type=finding["dimension_type"], dimension_key=finding["dimension_key"],
                bill_type=finding["bill_type"], field_key=finding["field_key"],
                field_name=finding["field_name"], table_key=finding["table_key"],
                column_name=finding["column_name"], severity=finding["severity"],
                status="OPEN", description=finding["description"],
                baseline_run_id=finding["baseline_run_id"], latest_run_id=run.id,
                baseline_value=finding["baseline_value"], current_value=finding["current_value"],
                delta=finding["delta"], evidence_json=_json(finding["evidence"]),
                occurrence_count=0, status_note="", first_seen_at=now, last_seen_at=now,
                resolved_at=None, created_at=now, updated_at=now,
            )
            db.add(issue)
            db.flush()
            _record_event(db, issue.id, "ISSUE_CREATED", note="自动质量分析发现问题",
                          payload={"run_id": run.id, "issue_code": finding["issue_code"]})
            created += 1
        existing = db.scalar(select(QualityIssueObservation).where(
            QualityIssueObservation.issue_id == issue.id,
            QualityIssueObservation.run_id == run.id,
        ))
        if existing is None:
            db.add(QualityIssueObservation(
                issue_id=issue.id, run_id=run.id, baseline_run_id=finding["baseline_run_id"],
                observed_value=finding["current_value"], baseline_value=finding["baseline_value"],
                delta=finding["delta"], evidence_json=_json(finding["evidence"]), created_at=now,
            ))
            issue.occurrence_count += 1
            observed += 1
            if issue.status == "RESOLVED":
                issue.status = "OPEN"
                issue.resolved_at = None
                _record_event(db, issue.id, "STATUS_REOPENED", note="新评测版本再次发现该问题",
                              payload={"run_id": run.id, "from": "RESOLVED", "to": "OPEN"})
        # Also backfill links for observations created before the Phase 3.9 migration.
        _store_bill_links(db, issue, run, finding)
        issue.title = finding["title"]
        issue.description = finding["description"]
        issue.severity = finding["severity"]
        issue.latest_run_id = run.id
        issue.baseline_run_id = finding["baseline_run_id"]
        issue.baseline_value = finding["baseline_value"]
        issue.current_value = finding["current_value"]
        issue.delta = finding["delta"]
        issue.evidence_json = _json(finding["evidence"])
        issue.last_seen_at = now
        issue.updated_at = now
    db.commit()
    return {
        "run_id": run.id, "recognition_date": run.recognition_date,
        "baseline_run_id": baseline_run.id if baseline_run else None,
        "baseline_available": baseline_run is not None,
        "created_issues": created, "new_observations": observed,
        "detected_findings": len(findings), "skipped_low_sample_metrics": skipped_small,
        "policy": POLICY,
    }


def list_issues(
    db: Session, *, status: str | None = None, category: str | None = None,
    severity: str | None = None, q: str | None = None,
    page: int = 1, page_size: int = 30,
) -> dict[str, Any]:
    query = select(QualityIssue)
    if q and q.strip():
        term = q.strip()
        if len(term) > 160:
            raise QualityAnalysisError("搜索关键词不能超过 160 个字符")
        # Escape SQL LIKE wildcards so the search is literal and bounded.
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        query = query.where(or_(
            QualityIssue.title.ilike(pattern, escape="\\"),
            QualityIssue.issue_code.ilike(pattern, escape="\\"),
            QualityIssue.bill_type.ilike(pattern, escape="\\"),
            QualityIssue.field_name.ilike(pattern, escape="\\"),
            QualityIssue.column_name.ilike(pattern, escape="\\"),
        ))
    if status:
        if status not in VALID_STATUSES:
            raise QualityAnalysisError("不支持的问题状态")
        query = query.where(QualityIssue.status == status)
    if category:
        query = query.where(QualityIssue.category == category)
    if severity:
        if severity not in {"HIGH", "MEDIUM", "LOW"}:
            raise QualityAnalysisError("不支持的问题严重程度")
        query = query.where(QualityIssue.severity == severity)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    issues = list(db.scalars(query.order_by(
        QualityIssue.last_seen_at.desc(), QualityIssue.severity.asc()
    ).offset((page - 1) * page_size).limit(page_size)))
    return {"items": [_issue_dict(item) for item in issues], "total": total, "page": page, "page_size": page_size}


def get_issue(db: Session, issue_id: str) -> dict[str, Any]:
    issue = db.get(QualityIssue, issue_id)
    if issue is None:
        raise QualityAnalysisError("质量问题不存在", 404)
    observations = list(db.scalars(select(QualityIssueObservation).where(
        QualityIssueObservation.issue_id == issue.id
    ).order_by(QualityIssueObservation.created_at.asc())))
    runs = {row.id: row for row in db.scalars(select(EvaluationRun).where(
        EvaluationRun.id.in_([item.run_id for item in observations])
    ))} if observations else {}
    history = [{
        "run_id": item.run_id, "recognition_date": runs[item.run_id].recognition_date if item.run_id in runs else None,
        "created_at": item.created_at, "baseline_run_id": item.baseline_run_id,
        "observed_value": item.observed_value, "baseline_value": item.baseline_value,
        "delta": item.delta, "evidence": json.loads(item.evidence_json),
    } for item in observations]
    bill_links = list(db.scalars(select(QualityIssueBillLink).where(
        QualityIssueBillLink.issue_id == issue.id
    ).order_by(QualityIssueBillLink.recognition_date, QualityIssueBillLink.stem)))
    fixes = list(db.scalars(select(QualityIssueFix).where(
        QualityIssueFix.issue_id == issue.id
    ).order_by(QualityIssueFix.created_at.asc())))
    events = list(db.scalars(select(QualityIssueEvent).where(
        QualityIssueEvent.issue_id == issue.id
    ).order_by(QualityIssueEvent.created_at.asc())))
    return {
        **_issue_dict(issue), "observations": history,
        "bill_links": [_bill_link_dict(item) for item in bill_links],
        "fixes": [_fix_dict(item) for item in fixes],
        "events": [_event_dict(item) for item in events],
    }


def update_issue(db: Session, issue_id: str, *, status: str, note: str) -> dict[str, Any]:
    if status not in VALID_STATUSES:
        raise QualityAnalysisError("不支持的问题状态")
    if len(note) > 2000:
        raise QualityAnalysisError("处理备注不能超过 2000 个字符")
    issue = db.get(QualityIssue, issue_id)
    if issue is None:
        raise QualityAnalysisError("质量问题不存在", 404)
    now = _now()
    previous_status = issue.status
    issue.status = status
    issue.status_note = note.strip()
    issue.updated_at = now
    issue.resolved_at = now if status == "RESOLVED" else None
    if previous_status != status or note.strip():
        _record_event(db, issue.id, "STATUS_UPDATED", note=note.strip(),
                      payload={"from": previous_status, "to": status})
    db.commit()
    db.refresh(issue)
    return _issue_dict(issue)


def overview(db: Session) -> dict[str, Any]:
    rows = list(db.scalars(select(QualityIssue)))
    by_status: dict[str, int] = defaultdict(int)
    by_category: dict[str, int] = defaultdict(int)
    by_severity: dict[str, int] = defaultdict(int)
    for item in rows:
        by_status[item.status] += 1
        by_category[item.category] += 1
        by_severity[item.severity] += 1
    return {
        "total": len(rows), "open": by_status["OPEN"],
        "confirmed": by_status["CONFIRMED"], "in_progress": by_status["IN_PROGRESS"],
        "resolved": by_status["RESOLVED"], "ignored": by_status["IGNORED"],
        "by_status": dict(by_status), "by_category": dict(by_category),
        "by_severity": dict(by_severity),
    }


def trend(db: Session, *, limit: int = 60) -> dict[str, Any]:
    observations = list(db.scalars(
        select(QualityIssueObservation)
        .order_by(QualityIssueObservation.created_at.desc())
        .limit(limit * 20)
    ))
    issue_ids = {item.issue_id for item in observations}
    run_ids = {item.run_id for item in observations}
    issues = {item.id: item for item in db.scalars(select(QualityIssue).where(QualityIssue.id.in_(issue_ids)))} if issue_ids else {}
    runs = {item.id: item for item in db.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(run_ids)))} if run_ids else {}
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for observation in observations:
        issue = issues.get(observation.issue_id)
        run = runs.get(observation.run_id)
        if issue is None or run is None:
            continue
        key = (run.recognition_date, issue.category)
        bucket = buckets.setdefault(key, {
            "recognition_date": run.recognition_date, "category": issue.category,
            "observations": 0, "unique_issues": set(), "high": 0, "medium": 0, "low": 0,
        })
        bucket["observations"] += 1
        bucket["unique_issues"].add(issue.id)
        observation_evidence = json.loads(observation.evidence_json)
        observed_severity = str(observation_evidence.get("severity") or issue.severity).lower()
        if observed_severity in {"high", "medium", "low"}:
            bucket[observed_severity] += 1
    points = [{
        **item, "unique_issues": len(item["unique_issues"])
    } for item in sorted(buckets.values(), key=lambda row: (row["recognition_date"], row["category"]))]
    return {"points": points, "observation_limit": limit * 20, "returned_observations": len(observations)}


ROOT_CAUSES = {
    "UNCLASSIFIED", "MODEL_RECOGNITION", "PROMPT_RULE", "GROUND_TRUTH",
    "SYSTEM_VALIDATION", "DATA_QUALITY", "SOURCE_DOCUMENT", "DATA_PIPELINE", "OTHER",
}
FIX_TYPES = {
    "MODEL_VERSION", "PROMPT_VERSION", "SYSTEM_RULE", "GROUND_TRUTH_REVISION",
    "DATA_PIPELINE", "SOURCE_REPROCESS", "OTHER",
}
HIGHER_IS_BETTER = {
    "valid_accuracy", "all_accuracy", "row_detection_rate", "row_exact_accuracy",
    "coverage", "error_detection_rate", "alert_precision",
}
LOWER_IS_BETTER = {
    "miss_rate", "extra_rate", "false_positive_rate", "missing_row_rate", "extra_row_rate",
}


def _record_event(
    db: Session, issue_id: str, event_type: str, *, note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(QualityIssueEvent(
        issue_id=issue_id, event_type=event_type, actor="LOCAL_USER",
        note=note, payload_json=_json(payload or {}), created_at=_now(),
    ))


def _bill_link_dict(item: QualityIssueBillLink) -> dict[str, Any]:
    return {
        "id": item.id, "run_id": item.run_id, "snapshot_bill_id": item.snapshot_bill_id,
        "bill_type": item.bill_type, "stem": item.stem,
        "source_relative_path": item.source_relative_path,
        "recognition_date": item.recognition_date, "answer_version": item.answer_version,
        "result_json_sha256": item.result_json_sha256,
        "answer_json_sha256": item.answer_json_sha256, "metric_key": item.metric_key,
        "error_count": item.error_count, "evidence": json.loads(item.evidence_json),
        "created_at": item.created_at,
    }


def _event_dict(item: QualityIssueEvent) -> dict[str, Any]:
    return {
        "id": item.id, "event_type": item.event_type, "actor": item.actor,
        "note": item.note, "payload": json.loads(item.payload_json), "created_at": item.created_at,
    }


def _fix_dict(item: QualityIssueFix) -> dict[str, Any]:
    return {
        "id": item.id, "fix_type": item.fix_type, "description": item.description,
        "version_reference": item.version_reference, "baseline_run_id": item.baseline_run_id,
        "verification_run_id": item.verification_run_id,
        "verification_status": item.verification_status, "metric_key": item.metric_key,
        "before_value": item.before_value, "after_value": item.after_value, "delta": item.delta,
        "comparison": json.loads(item.comparison_json),
        "created_at": item.created_at, "verified_at": item.verified_at,
    }


def _issue_dimension_metrics(issue: QualityIssue, payload: dict[str, Any]) -> dict[str, Any] | None:
    dimensions = _metric_dimensions(payload["summary"]) + _row_dimensions(payload["result"])
    for dimension in dimensions:
        if _identity_key(dimension["dimension_type"], dimension["identity"]) == issue.dimension_key:
            return dimension
    return None


def _detail_error_count(outcomes: list[str]) -> int:
    return sum(1 for value in outcomes if value in {"W", "M", "E"})


def _bill_link_evidence(finding: dict[str, Any], bill: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    identity = finding["evidence"].get("identity") or {}
    metric = finding["evidence"].get("metric")
    code = finding["issue_code"]
    evaluation = bill.get("evaluation") or {}
    dimension_type = finding["dimension_type"]
    outcomes: list[str] = []
    buckets: list[str] = []

    if dimension_type == "FIELD":
        for item in evaluation.get("ordinary_fields") or []:
            if item.get("field_key") == identity.get("field_key"):
                outcomes.append(str(item.get("result") or ""))
        error_count = _detail_error_count(outcomes)
        if not error_count:
            return None
        return error_count, {"outcomes": {key: outcomes.count(key) for key in sorted(set(outcomes)) if key}}

    if dimension_type == "TABLE_COLUMN":
        for table in evaluation.get("tables") or []:
            if finding.get("table_key") and table.get("table_key") != finding.get("table_key"):
                continue
            if not finding.get("table_key") and table.get("table_name") != identity.get("table"):
                continue
            for column in table.get("column_metrics") or []:
                if column.get("column") == identity.get("column"):
                    counts = column.get("counts") or {}
                    error_count = sum(int(counts.get(key) or 0) for key in ("W", "M", "E"))
                    if error_count:
                        return error_count, {"outcome_counts": counts}
        return None

    if dimension_type == "TABLE":
        for table in evaluation.get("tables") or []:
            if finding.get("table_key") and table.get("table_key") != finding.get("table_key"):
                continue
            if not finding.get("table_key") and table.get("table_name") != identity.get("table"):
                continue
            row = table.get("row_metrics") or {}
            error_count = int(row.get("added_rows") or 0) + int(row.get("deleted_rows") or 0)
            if error_count:
                return error_count, {
                    "added_rows": int(row.get("added_rows") or 0),
                    "deleted_rows": int(row.get("deleted_rows") or 0),
                }
        return None

    if dimension_type in {"SYSTEM_FIELD", "SYSTEM_COLUMN"}:
        details = (evaluation.get("system_review") or {}).get("details") or []
        for item in details:
            if dimension_type == "SYSTEM_FIELD":
                matches = item.get("dimension") == "field" and item.get("key") == identity.get("field_key")
            else:
                matches = (
                    item.get("dimension") == "table_cell"
                    and item.get("table_key") == finding.get("table_key")
                    and item.get("column") == identity.get("column")
                )
            if not matches:
                continue
            bucket = item.get("bucket")
            flag_status = item.get("flag_status")
            if code == "HIGH_SYSTEM_MISS_RATE":
                relevant = bucket == "FN"
            elif code == "HIGH_SYSTEM_FALSE_POSITIVE_RATE":
                relevant = bucket == "FP"
            elif code == "LOW_MARKER_COVERAGE":
                relevant = flag_status in {"MISSING", "NULL", "INVALID"}
            else:
                relevant = bucket in {"TP", "FP", "FN"}
            if relevant:
                if bucket:
                    buckets.append(str(bucket))
                elif flag_status:
                    buckets.append(str(flag_status))
        if not buckets:
            return None
        return len(buckets), {"system_review_outcomes": {key: buckets.count(key) for key in sorted(set(buckets))}}

    return None


def _store_bill_links(
    db: Session, issue: QualityIssue, run: EvaluationRun, finding: dict[str, Any],
) -> None:
    payload = _payload(run)
    for bill in payload["result"].get("bills") or []:
        snapshot_bill_id = bill.get("bill_id")
        if snapshot_bill_id is None or not str(snapshot_bill_id).strip():
            continue
        if issue.bill_type and bill.get("bill_type") != issue.bill_type:
            continue
        match = _bill_link_evidence(finding, bill)
        if match is None:
            continue
        existing = db.scalar(select(QualityIssueBillLink.id).where(
            QualityIssueBillLink.issue_id == issue.id,
            QualityIssueBillLink.run_id == run.id,
            QualityIssueBillLink.snapshot_bill_id == str(snapshot_bill_id),
        ))
        if existing:
            continue
        error_count, evidence = match
        db.add(QualityIssueBillLink(
            issue_id=issue.id, run_id=run.id,
            snapshot_bill_id=str(snapshot_bill_id),
            bill_type=bill.get("bill_type"), stem=str(bill.get("stem") or ""),
            source_relative_path=str(bill.get("source_relative_path") or ""),
            recognition_date=str(bill.get("recognition_date") or run.recognition_date),
            answer_version=bill.get("answer_version"),
            result_json_sha256=str(bill.get("result_json_sha256") or ""),
            answer_json_sha256=bill.get("answer_json_sha256"),
            metric_key=finding["evidence"].get("metric"), error_count=error_count,
            evidence_json=_json(evidence), created_at=_now(),
        ))


def update_root_cause(
    db: Session, issue_id: str, *, root_cause: str, note: str,
) -> dict[str, Any]:
    if root_cause not in ROOT_CAUSES:
        raise QualityAnalysisError("不支持的根因分类")
    if len(note) > 2000:
        raise QualityAnalysisError("根因说明不能超过 2000 个字符")
    issue = db.get(QualityIssue, issue_id)
    if issue is None:
        raise QualityAnalysisError("质量问题不存在", 404)
    previous = issue.root_cause
    previous_note = issue.root_cause_note
    now = _now()
    issue.root_cause = root_cause
    issue.root_cause_note = note.strip()
    issue.root_cause_updated_at = now
    issue.updated_at = now
    if previous != root_cause or previous_note != note.strip():
        _record_event(db, issue.id, "ROOT_CAUSE_UPDATED", note=note.strip(), payload={
            "from": previous, "to": root_cause,
            "previous_note": previous_note, "note": note.strip(),
        })
    db.commit()
    db.refresh(issue)
    return _issue_dict(issue)


def create_fix(
    db: Session, issue_id: str, *, fix_type: str, description: str,
    version_reference: str, baseline_run_id: str | None = None,
) -> dict[str, Any]:
    if fix_type not in FIX_TYPES:
        raise QualityAnalysisError("不支持的修复类型")
    if not description.strip() or len(description) > 3000:
        raise QualityAnalysisError("修复说明不能为空且不能超过 3000 个字符")
    if len(version_reference) > 160:
        raise QualityAnalysisError("版本/变更引用不能超过 160 个字符")
    issue = db.get(QualityIssue, issue_id)
    if issue is None:
        raise QualityAnalysisError("质量问题不存在", 404)
    baseline_id = baseline_run_id or issue.latest_run_id
    baseline = db.get(EvaluationRun, baseline_id)
    if baseline is None:
        raise QualityAnalysisError("修复前评测报告不存在", 404)
    if baseline.status != "SUCCEEDED":
        raise QualityAnalysisError("修复前评测报告必须已成功", 409)
    issue_run = db.get(EvaluationRun, issue.latest_run_id)
    if issue_run is None or baseline.recognition_date != issue_run.recognition_date:
        raise QualityAnalysisError("修复前评测报告必须与问题处于同一识别日期", 422)
    metric = json.loads(issue.evidence_json).get("metric")
    before_dimension = _issue_dimension_metrics(issue, _payload(baseline))
    if metric and metric != "excluded_bills" and before_dimension is None:
        raise QualityAnalysisError("修复前评测报告不包含该问题维度，不能作为基线", 409)
    before_value = (
        issue.current_value if metric == "excluded_bills"
        else before_dimension["metrics"].get(metric) if before_dimension and metric else None
    )
    now = _now()
    fix = QualityIssueFix(
        issue_id=issue.id, fix_type=fix_type, description=description.strip(),
        version_reference=version_reference.strip(), baseline_run_id=baseline.id,
        verification_status="PENDING", metric_key=metric, before_value=before_value,
        comparison_json="{}", created_at=now, verified_at=None,
    )
    db.add(fix)
    db.flush()
    _record_event(db, issue.id, "FIX_CREATED", note=description.strip(), payload={
        "fix_id": fix.id, "fix_type": fix_type, "version_reference": version_reference.strip(),
        "baseline_run_id": baseline.id, "before_value": before_value,
    })
    db.commit()
    db.refresh(fix)
    return _fix_dict(fix)


def _threshold_recovered(issue_code: str, metric: str, value: float) -> bool:
    if issue_code == "LOW_ACCURACY":
        return value >= LOW_ACCURACY
    if issue_code in {"HIGH_MISS_RATE", "HIGH_EXTRA_RATE"}:
        return value < HIGH_FIELD_ERROR_RATE
    if issue_code == "HIGH_SYSTEM_MISS_RATE":
        return value < HIGH_SYSTEM_MISS_RATE
    if issue_code == "HIGH_SYSTEM_FALSE_POSITIVE_RATE":
        return value < 0.20
    if issue_code == "LOW_MARKER_COVERAGE":
        return value >= LOW_MARKER_COVERAGE
    if issue_code in {"HIGH_MISSING_ROW_RATE", "HIGH_EXTRA_ROW_RATE"}:
        return value < HIGH_ROW_ERROR_RATE
    if issue_code.endswith("_REGRESSION"):
        return False
    return False


def verify_fix(
    db: Session, issue_id: str, fix_id: str, *, verification_run_id: str,
) -> dict[str, Any]:
    issue = db.get(QualityIssue, issue_id)
    if issue is None:
        raise QualityAnalysisError("质量问题不存在", 404)
    fix = db.get(QualityIssueFix, fix_id)
    if fix is None or fix.issue_id != issue.id:
        raise QualityAnalysisError("修复记录不存在", 404)
    if fix.verification_run_id is not None:
        raise QualityAnalysisError("该修复记录已验证，不能覆盖历史验证结果", 409)
    baseline = db.get(EvaluationRun, fix.baseline_run_id)
    target_run = db.get(EvaluationRun, verification_run_id)
    if target_run is None:
        raise QualityAnalysisError("修复后评测报告不存在", 404)
    if baseline is None or baseline.status != "SUCCEEDED" or target_run.status != "SUCCEEDED":
        raise QualityAnalysisError("修复前后评测报告均必须成功", 409)
    if baseline.id == target_run.id:
        raise QualityAnalysisError("修复前后必须选择不同的评测报告", 422)
    baseline_created = datetime.fromisoformat(baseline.created_at.replace("Z", "+00:00"))
    target_created = datetime.fromisoformat(target_run.created_at.replace("Z", "+00:00"))
    if target_created <= baseline_created:
        raise QualityAnalysisError("修复后评测报告必须晚于修复前基线报告", 422)

    baseline_payload = _payload(baseline)
    target_payload = _payload(target_run)
    reasons = comparison_reasons(baseline_payload, target_payload)
    now = _now()
    result: dict[str, Any] = {
        "comparable": not reasons, "comparison_reasons": reasons,
        "baseline_run_id": baseline.id, "verification_run_id": target_run.id,
        "metric_key": fix.metric_key, "before_value": fix.before_value,
        "after_value": None, "delta": None, "direction": None,
        "regression_findings": [], "decision_note": "",
    }
    status = "INCONCLUSIVE"
    if not reasons:
        before_dimension = _issue_dimension_metrics(issue, baseline_payload)
        after_dimension = _issue_dimension_metrics(issue, target_payload)
        metric = fix.metric_key
        if metric and before_dimension and after_dimension:
            before_count = int(before_dimension.get("sample_count") or 0)
            after_count = int(after_dimension.get("sample_count") or 0)
            if before_dimension["dimension_type"].startswith("SYSTEM_"):
                before_count = int(before_dimension["metrics"].get("valid_samples") or 0)
                after_count = int(after_dimension["metrics"].get("valid_samples") or 0)
            before = before_dimension["metrics"].get(metric)
            after = after_dimension["metrics"].get(metric)
            result["before_value"] = before
            result["after_value"] = after
            result["sample_count"] = after_count
            result["baseline_sample_count"] = before_count
            if before_count >= MIN_SAMPLES and after_count >= MIN_SAMPLES and before is not None and after is not None:
                delta = float(after) - float(before)
                result["delta"] = delta
                direction = "HIGHER_IS_BETTER" if metric in HIGHER_IS_BETTER else (
                    "LOWER_IS_BETTER" if metric in LOWER_IS_BETTER else "NEUTRAL"
                )
                result["direction"] = direction
                if direction == "HIGHER_IS_BETTER":
                    improved = delta >= 0.01
                elif direction == "LOWER_IS_BETTER":
                    improved = delta <= -0.01
                else:
                    improved = False
                if issue.issue_code.endswith("_REGRESSION"):
                    improved = delta >= 0.05 if direction == "HIGHER_IS_BETTER" else (
                        delta <= -0.05 if direction == "LOWER_IS_BETTER" else False
                    )
                    recovered = improved
                else:
                    recovered = _threshold_recovered(issue.issue_code, metric, float(after))
                findings, _ = _detect_findings(target_payload, baseline_payload)
                regressions = [
                    {
                        "issue_code": item["issue_code"], "title": item["title"],
                        "dimension_type": item["dimension_type"], "dimension_key": item["dimension_key"],
                        "metric": item["evidence"].get("metric"),
                        "baseline_value": item["baseline_value"], "current_value": item["current_value"],
                        "delta": item["delta"],
                    }
                    for item in findings
                    if item["issue_code"].endswith("_REGRESSION")
                    and not (
                        item["dimension_key"] == issue.dimension_key
                        and item["evidence"].get("metric") == metric
                    )
                ]
                result["regression_findings"] = regressions
                result["threshold_recovered"] = recovered
                if regressions:
                    status = "FAILED"
                    result["decision_note"] = "目标指标已评估，但修复后出现其他维度回归，不能判定修复通过。"
                elif recovered:
                    status = "VERIFIED"
                    result["decision_note"] = "目标指标已达到问题解除阈值，且未发现其他可比维度回归。"
                elif improved:
                    status = "PARTIAL"
                    result["decision_note"] = "目标指标有所改善，但仍未达到问题解除阈值。"
                else:
                    status = "FAILED"
                    result["decision_note"] = "目标指标未达到改善要求或出现恶化。"
            else:
                result["decision_note"] = "目标维度有效样本不足或指标不可计算，无法验证修复效果。"
        else:
            result["decision_note"] = "目标评测缺少对应维度/指标；排除类问题不能通过当前快照比较验证。"

    fix.verification_run_id = target_run.id
    fix.verification_status = status
    fix.after_value = result.get("after_value")
    fix.before_value = result.get("before_value")
    fix.delta = result.get("delta")
    fix.comparison_json = _json(result)
    fix.verified_at = now
    _record_event(db, issue.id, "FIX_VERIFIED", note=result.get("decision_note", ""), payload={
        "fix_id": fix.id, "verification_run_id": target_run.id,
        "verification_status": status, "metric_key": fix.metric_key,
        "before_value": fix.before_value, "after_value": fix.after_value,
        "delta": fix.delta, "comparison_reasons": reasons,
        "regression_count": len(result.get("regression_findings") or []),
    })
    db.commit()
    db.refresh(fix)
    return _fix_dict(fix)
