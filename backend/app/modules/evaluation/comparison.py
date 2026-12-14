from __future__ import annotations

import json
from typing import Any


def _normalized_scope(scope: dict[str, Any]) -> str:
    def normalize(value: Any) -> Any:
        if isinstance(value, dict):
            return {str(key): normalize(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
        if isinstance(value, list):
            normalized = [normalize(item) for item in value]
            return sorted(normalized, key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))
        return value
    return json.dumps(normalize(scope), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _snapshot_parts(run: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    result = run.get("result") or {}
    return run.get("scope") or result.get("scope") or {}, result.get("bills") or [], result.get("exclusions") or []


def _candidate_ids(bills: list[dict[str, Any]], exclusions: list[dict[str, Any]]) -> set[str]:
    return {
        str(item["bill_id"])
        for item in [*bills, *exclusions]
        if item.get("bill_id") is not None
    }


def _evaluated_ids(bills: list[dict[str, Any]]) -> set[str]:
    return {str(item["bill_id"]) for item in bills if item.get("bill_id") is not None}


def _actual_manifest(bills: list[dict[str, Any]]) -> dict[str, tuple[str, str, str]]:
    manifest: dict[str, tuple[str, str, str]] = {}
    for item in bills:
        bill_id = item.get("bill_id")
        if bill_id is None:
            continue
        manifest[str(bill_id)] = (
            str(item.get("source_relative_path") or ""),
            str(item.get("bill_type") or ""),
            str(item.get("result_json_sha256") or ""),
        )
    return manifest


def comparison_reasons(baseline: dict[str, Any], target: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    if baseline.get("recognition_date") != target.get("recognition_date"):
        reasons.append("识别日期不同，日期隔离规则禁止跨日期对比")
    if baseline.get("rule_version") != target.get("rule_version"):
        reasons.append("评测规则版本不同，计算口径可能发生变化")
    base_scope, base_bills, base_exclusions = _snapshot_parts(baseline)
    target_scope, target_bills, target_exclusions = _snapshot_parts(target)
    if _normalized_scope(base_scope) != _normalized_scope(target_scope):
        reasons.append("评测范围不同（账票类型、账票实例或字段/表格列选择不一致）")
    if any(not item.get("bill_id") for item in [*base_bills, *base_exclusions, *target_bills, *target_exclusions]):
        reasons.append("历史快照存在缺失账票标识，无法证明样本集合一致")
    if any(not item.get("result_json_sha256") or not item.get("source_relative_path") for item in [*base_bills, *target_bills]):
        reasons.append("历史快照缺少实际 RESULT JSON 哈希或源路径")
    base_candidates = _candidate_ids(base_bills, base_exclusions)
    target_candidates = _candidate_ids(target_bills, target_exclusions)
    if not base_candidates or not target_candidates:
        reasons.append("历史快照缺少完整候选账票身份，无法证明样本范围一致")
    elif base_candidates != target_candidates:
        reasons.append("候选账票集合不同")
    base_evaluated = _evaluated_ids(base_bills)
    target_evaluated = _evaluated_ids(target_bills)
    if not base_evaluated or not target_evaluated:
        reasons.append("至少一份报告没有有效参与评测的账票")
    elif base_evaluated != target_evaluated:
        reasons.append("实际参与评测的账票集合不同（可能存在标注或异常状态变化）")
    if base_evaluated and target_evaluated and base_evaluated == target_evaluated:
        if _actual_manifest(base_bills) != _actual_manifest(target_bills):
            reasons.append("实际 RESULT JSON 哈希、源路径或账票类型发生变化")
    return reasons


def _delta(label: str, key: str, baseline: Any, target: Any, direction: str = "neutral") -> dict[str, Any]:
    valid = (
        isinstance(baseline, (int, float)) and not isinstance(baseline, bool)
        and isinstance(target, (int, float)) and not isinstance(target, bool)
    )
    difference = float(target) - float(baseline) if valid else None
    return {
        "key": key, "label": label, "baseline": baseline, "target": target,
        "delta": difference, "delta_percentage_points": difference * 100 if difference is not None else None,
        "direction": direction,
    }


def _count_deltas(baseline: dict[str, Any], target: dict[str, Any], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        _delta(key, key, int(baseline.get(key, 0)), int(target.get(key, 0)))
        for key in keys
    ]


def _metric_deltas(baseline: dict[str, Any], target: dict[str, Any], fields: tuple[tuple[str, str, str], ...]) -> list[dict[str, Any]]:
    return [
        _delta(label, key, baseline.get(key), target.get(key), direction)
        for key, label, direction in fields
    ]


_ACCURACY_FIELDS = (
    ("valid_accuracy", "有效字段精度", "higher"),
    ("all_accuracy", "全部字段精度", "higher"),
    ("miss_rate", "漏识别率", "lower"),
    ("extra_rate", "多识别率", "lower"),
)
_ROW_FIELDS = (
    ("row_detection_rate", "行检出率", "higher"),
    ("missing_row_rate", "漏行率", "lower"),
    ("extra_row_rate", "多行率", "lower"),
    ("row_exact_accuracy", "行完全正确率", "higher"),
)
_SYSTEM_FIELDS = (
    ("system_intervention_rate", "系统介入率", "neutral"),
    ("miss_rate", "系统漏检率", "lower"),
    ("false_positive_rate", "系统误检率", "lower"),
    ("error_detection_rate", "错误检出率", "higher"),
    ("alert_precision", "告警准确率", "higher"),
    ("coverage", "needReview 标记覆盖率", "neutral"),
)


def _indexed(items: list[dict[str, Any]], keys: tuple[str, ...]) -> dict[tuple[str, ...], dict[str, Any]]:
    result: dict[tuple[str, ...], dict[str, Any]] = {}
    for item in items:
        key = tuple(str(item.get(name) or "") for name in keys)
        result[key] = item
    return result


def _bill_type_rollup(bills: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    totals: dict[str, dict[str, int]] = {}
    for bill in bills:
        bill_type = str(bill.get("bill_type") or "__UNKNOWN__")
        counts = ((bill.get("evaluation") or {}).get("metrics") or {}).get("counts") or {}
        bucket = totals.setdefault(bill_type, {key: 0 for key in ("C", "W", "M", "E", "Z")})
        for key in bucket:
            bucket[key] += int(counts.get(key, 0))
    output: dict[str, dict[str, Any]] = {}
    for bill_type, counts in totals.items():
        c, w, m, e, z = (counts[key] for key in ("C", "W", "M", "E", "Z"))
        valid = c + w + m + e
        all_count = valid + z
        expected_nonblank = c + w + m
        actual_nonblank = c + w + e
        output[bill_type] = {
            "counts": counts, "valid_accuracy": c / valid if valid else None,
            "all_accuracy": (c + z) / all_count if all_count else None,
            "miss_rate": m / expected_nonblank if expected_nonblank else None,
            "extra_rate": e / actual_nonblank if actual_nonblank else None,
        }
    return output


def _bill_type_deltas(baseline: list[dict[str, Any]], target: list[dict[str, Any]]) -> list[dict[str, Any]]:
    left, right = _bill_type_rollup(baseline), _bill_type_rollup(target)
    output: list[dict[str, Any]] = []
    for bill_type in sorted(set(left) | set(right)):
        a, b = left.get(bill_type), right.get(bill_type)
        if a is None or b is None:
            output.append({
                "identity": [bill_type], "present_in_baseline": a is not None,
                "present_in_target": b is not None,
                "reason": "该账票类型只存在于其中一份快照",
            })
            continue
        output.append({
            "identity": [bill_type],
            "counts": _count_deltas(a["counts"], b["counts"], ("C", "W", "M", "E", "Z")),
            "metrics": _metric_deltas(a, b, _ACCURACY_FIELDS),
        })
    return output


def _dimension_deltas(
    baseline: list[dict[str, Any]], target: list[dict[str, Any]], keys: tuple[str, ...],
) -> list[dict[str, Any]]:
    left, right = _indexed(baseline, keys), _indexed(target, keys)
    output: list[dict[str, Any]] = []
    for identity in sorted(set(left) | set(right)):
        a, b = left.get(identity), right.get(identity)
        if a is None or b is None:
            output.append({
                "identity": list(identity), "present_in_baseline": a is not None,
                "present_in_target": b is not None,
                "reason": "该维度只存在于其中一份快照，不能计算变化量",
            })
            continue
        counts_a, counts_b = a.get("counts", {}), b.get("counts", {})
        output.append({
            "identity": list(identity),
            "label": a.get("name") or a.get("column") or a.get("field_key") or a.get("table"),
            "counts": _count_deltas(counts_a, counts_b, ("C", "W", "M", "E", "Z")),
            "metrics": _metric_deltas(a, b, _ACCURACY_FIELDS),
        })
    return output


def build_comparison(baseline: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    reasons = comparison_reasons(baseline, target)
    base_scope, base_bills, _ = _snapshot_parts(baseline)
    target_scope, target_bills, _ = _snapshot_parts(target)
    base_summary, target_summary = baseline.get("summary") or {}, target.get("summary") or {}
    result: dict[str, Any] = {
        "comparable": not reasons,
        "baseline": {
            "run_id": baseline.get("run_id"), "recognition_date": baseline.get("recognition_date"),
            "rule_version": baseline.get("rule_version"), "created_at": baseline.get("created_at"),
        },
        "target": {
            "run_id": target.get("run_id"), "recognition_date": target.get("recognition_date"),
            "rule_version": target.get("rule_version"), "created_at": target.get("created_at"),
        },
        "reasons": reasons,
    }
    if reasons:
        return result

    base_metric, target_metric = base_summary.get("metrics", {}), target_summary.get("metrics", {})
    base_rows, target_rows = base_summary.get("row_metrics", {}), target_summary.get("row_metrics", {})
    base_system = base_summary.get("system_review_metrics", {})
    target_system = target_summary.get("system_review_metrics", {})
    base_result = baseline.get("result") or {}
    target_result = target.get("result") or {}
    versions: list[dict[str, Any]] = []
    base_by_id = {str(item["bill_id"]): item for item in base_bills}
    target_by_id = {str(item["bill_id"]): item for item in target_bills}
    for bill_id in sorted(base_by_id):
        left, right = base_by_id[bill_id], target_by_id[bill_id]
        versions.append({
            "bill_id": bill_id, "stem": right.get("stem") or left.get("stem"),
            "bill_type": right.get("bill_type") or left.get("bill_type"),
            "baseline_answer_version": left.get("answer_version"),
            "target_answer_version": right.get("answer_version"),
            "answer_changed": left.get("answer_json_sha256") != right.get("answer_json_sha256")
                or left.get("answer_version") != right.get("answer_version"),
        })
    result["scope"] = target_scope
    result["sample_summary"] = {
        "candidate_bills": len(_candidate_ids(base_bills, _snapshot_parts(baseline)[2])),
        "evaluated_bills": len(base_bills),
        "excluded_bills": int(target_summary.get("excluded_bills", 0)),
        "answer_changed_bills": sum(1 for item in versions if item["answer_changed"]),
    }
    result["accuracy"] = {
        "metrics": _metric_deltas(base_metric, target_metric, _ACCURACY_FIELDS),
        "counts": _count_deltas(base_metric.get("counts", {}), target_metric.get("counts", {}), ("C", "W", "M", "E", "Z")),
        "bill_exact_accuracy": _delta(
            "账票完全正确率", "bill_exact_accuracy",
            base_summary.get("bill_exact_accuracy"), target_summary.get("bill_exact_accuracy"), "higher",
        ),
    }
    result["rows"] = {
        "metrics": _metric_deltas(base_rows, target_rows, _ROW_FIELDS),
        "counts": _count_deltas(base_rows, target_rows, ("matched_rows", "added_rows", "deleted_rows", "source_rows", "answer_rows")),
    }
    result["system_review"] = {
        "metrics": _metric_deltas(base_system, target_system, _SYSTEM_FIELDS),
        "counts": _count_deltas(
            base_system.get("counts", {}), target_system.get("counts", {}),
            ("TP", "FP", "FN", "TN"),
        ),
    }
    result["bill_type_deltas"] = _bill_type_deltas(base_bills, target_bills)
    result["ordinary_field_deltas"] = _dimension_deltas(
        base_summary.get("ordinary_field_metrics", []),
        target_summary.get("ordinary_field_metrics", []), ("bill_type", "field_key"),
    )
    result["table_column_deltas"] = _dimension_deltas(
        base_summary.get("table_column_metrics", []),
        target_summary.get("table_column_metrics", []), ("bill_type", "table", "column"),
    )
    result["answer_versions"] = versions
    result["notes"] = [
        "仅比较相同识别日期、规则版本、评测范围、候选/实际参与账票集合及相同 RESULT JSON 哈希。",
        "标准答案版本允许不同；答案修订是本次质量变化的比较对象。",
        "百分比变化以百分点展示；系统介入率与标记覆盖率为观察指标，不自动判定升降优劣。",
        "字段或表格列只在单侧出现时仅展示，不计算变化量。",
    ]
    return result


def build_trend_point(run: dict[str, Any]) -> dict[str, Any]:
    summary = run.get("summary") or {}
    metrics = summary.get("metrics") or {}
    rows = summary.get("row_metrics") or {}
    system = summary.get("system_review_metrics") or {}
    result = run.get("result") or {}
    bills = result.get("bills") or []
    return {
        "run_id": run.get("run_id"),
        "created_at": run.get("created_at"),
        "evaluated_bills": summary.get("evaluated_bills", len(bills)),
        "valid_accuracy": metrics.get("valid_accuracy"),
        "all_accuracy": metrics.get("all_accuracy"),
        "bill_exact_accuracy": summary.get("bill_exact_accuracy"),
        "row_exact_accuracy": rows.get("row_exact_accuracy"),
        "system_intervention_rate": system.get("system_intervention_rate"),
        "system_miss_rate": system.get("miss_rate"),
        "need_review_coverage": system.get("coverage"),
        "answer_revision_count": sum(
            1 for item in bills if int(item.get("answer_version") or 0) > 1
        ),
    }
