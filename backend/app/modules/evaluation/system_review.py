"""System review-marker metrics based on the confirmed IDP needReview field semantics."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .engine import _field_map, classify_values


def _confidence(node: Mapping[str, Any]) -> float | None:
    try:
        score = float(node.get("confidence"))
    except (ValueError, TypeError, OverflowError):
        return None
    return score if 0 <= score <= 1 else None


def _flag(value: Any) -> bool | None:
    # Do not coerce strings, floats, nulls or arbitrary truthy values.
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    return None


def _row_cells(row: Any) -> dict[str, dict[str, Any]]:
    if isinstance(row, list):
        result: dict[str, dict[str, Any]] = {}
        for cell in row:
            if isinstance(cell, Mapping) and isinstance(cell.get("name"), str):
                result[cell["name"]] = {
                    "value": cell.get("value"),
                    "confidence": cell.get("confidence"),
                    "needReview": cell.get("needReview"),
                    "_has_flag": "needReview" in cell,
                }
        return result
    if isinstance(row, Mapping):
        result = {}
        for name, node in row.items():
            if name == "rowId":
                continue
            if isinstance(node, Mapping) and "value" in node:
                result[str(name)] = {
                    "value": node.get("value"),
                    "confidence": node.get("confidence"),
                    "needReview": node.get("needReview"),
                    "_has_flag": "needReview" in node,
                }
            else:
                result[str(name)] = {"value": node, "_has_flag": False}
        return result
    return {}


def _empty_counts() -> dict[str, int]:
    return {"TP": 0, "FP": 0, "FN": 0, "TN": 0}


def _summary(counts: dict[str, int], missing: int, nulls: int, invalid: int, candidates: int) -> dict[str, Any]:
    tp, fp, fn, tn = (counts[k] for k in ("TP", "FP", "FN", "TN"))
    valid = tp + fp + fn + tn
    return {
        "counts": dict(counts),
        "valid_samples": valid,
        "candidate_samples": candidates,
        "true_flag_count": tp + fp,
        "false_flag_count": fn + tn,
        "missing_flag_count": missing,
        "null_flag_count": nulls,
        "invalid_flag_count": invalid,
        "coverage": valid / candidates if candidates else None,
        "system_intervention_rate": (tp + fp) / valid if valid else None,
        "miss_rate": fn / (tp + fn) if tp + fn else None,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "error_detection_rate": tp / (tp + fn) if tp + fn else None,
        "alert_precision": tp / (tp + fp) if tp + fp else None,
        "flag_source": "needReview",
        "semantic_status": "CONFIRMED",
    }


def _new_marker_bucket() -> dict[str, int]:
    return {"candidate_count": 0, "true_count": 0, "false_count": 0,
            "missing_count": 0, "null_count": 0, "invalid_count": 0}


def _add_marker(bucket: dict[str, int], node: Any, *, present: bool = True) -> None:
    bucket["candidate_count"] += 1
    if not isinstance(node, Mapping):
        bucket["invalid_count"] += 1
        return
    if not present or "needReview" not in node:
        bucket["missing_count"] += 1
        return
    raw = node.get("needReview")
    if raw is None:
        bucket["null_count"] += 1
        return
    flag = _flag(raw)
    if flag is None:
        bucket["invalid_count"] += 1
    elif flag:
        bucket["true_count"] += 1
    else:
        bucket["false_count"] += 1


def _marker_distribution(
    actual: Mapping[str, Any],
    selected_field_keys: set[str] | None = None,
    selected_table_columns: Mapping[str, set[str]] | None = None,
) -> dict[str, Any]:
    ordinary = _new_marker_bucket()
    table_cells = _new_marker_bucket()
    for key, field in _field_map(actual, "RESULT").items():
        if selected_field_keys is None or key in selected_field_keys:
            _add_marker(ordinary, field)
    tables = actual.get("table_list", [])
    if isinstance(tables, list):
        for index, table in enumerate(tables):
            if not isinstance(table, Mapping):
                continue
            table_name = str(table.get("tableName") or f"表格 {index + 1}")
            table_key = f"table:{index}:{table_name[:340]}"
            selected = selected_table_columns.get(table_key, set()) if selected_table_columns is not None else None
            rows = table.get("table_fields", [])
            if not isinstance(rows, list):
                continue
            for row in rows:
                if isinstance(row, list):
                    for cell in row:
                        if isinstance(cell, Mapping):
                            column = cell.get("name")
                            if selected is None or column in selected:
                                _add_marker(table_cells, cell)
                        else:
                            _add_marker(table_cells, cell)
                elif isinstance(row, Mapping):
                    for column, node in row.items():
                        if column == "rowId" or (selected is not None and column not in selected):
                            continue
                        if isinstance(node, Mapping) and "value" in node:
                            _add_marker(table_cells, node)
                        else:
                            _add_marker(table_cells, {}, present=False)
    overall = _new_marker_bucket()
    for key in overall:
        overall[key] = ordinary[key] + table_cells[key]
    def present(bucket: dict[str, int]) -> dict[str, Any]:
        valid = bucket["true_count"] + bucket["false_count"]
        candidates = bucket["candidate_count"]
        return {**bucket, "valid_count": valid,
                "coverage": valid / candidates if candidates else None}
    return {
        "overall": present(overall),
        "ordinary_fields": present(ordinary),
        "table_cells": present(table_cells),
    }


def evaluate_system_review(
    actual: Mapping[str, Any],
    expected: Mapping[str, Any],
    row_relations: Sequence[Mapping[str, Any]],
    *,
    selected_field_keys: set[str] | None = None,
    selected_table_columns: Mapping[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Compare actual needReview markers with field/cell correctness; unknown flags are excluded."""
    counts = _empty_counts()
    missing = nulls = invalid = candidates = 0
    details: list[dict[str, Any]] = []

    actual_fields = _field_map(actual, "RESULT")
    expected_fields = _field_map(expected, "answer")
    for key, actual_node in actual_fields.items():
        if selected_field_keys is not None and key not in selected_field_keys:
            continue
        expected_node = expected_fields[key]
        outcome = classify_values(actual_node.get("value"), expected_node.get("value"))
        candidates += 1
        raw_flag = actual_node.get("needReview")
        flag = _flag(raw_flag)
        if flag is None:
            if "needReview" not in actual_node:
                missing += 1
                flag_status = "MISSING"
            elif raw_flag is None:
                nulls += 1
                flag_status = "NULL"
            else:
                invalid += 1
                flag_status = "INVALID"
            details.append({"dimension": "field", "key": key, "name": str(actual_node.get("name") or key),
                            "outcome": outcome, "confidence": _confidence(actual_node), "flag": None, "flag_status": flag_status})
            continue
        bucket = ("TP" if flag else "FN") if outcome in {"W", "M", "E"} else ("FP" if flag else "TN")
        counts[bucket] += 1
        details.append({"dimension": "field", "key": key, "name": str(actual_node.get("name") or key),
                        "outcome": outcome, "confidence": _confidence(actual_node), "flag": flag, "bucket": bucket})

    actual_tables = actual.get("table_list", [])
    expected_tables = expected.get("table_list", [])
    if not isinstance(actual_tables, list) or not isinstance(expected_tables, list):
        raise ValueError("System review metrics require table_list arrays")
    expected_by_key = {
        f"table:{i}:{str(t.get('tableName') or f'表格 {i + 1}')[:340]}": t
        for i, t in enumerate(expected_tables) if isinstance(t, Mapping)
    }
    actual_by_key = {
        f"table:{i}:{str(t.get('tableName') or f'表格 {i + 1}')[:340]}": t
        for i, t in enumerate(actual_tables) if isinstance(t, Mapping)
    }
    relations_by_table: dict[str, list[Mapping[str, Any]]] = {}
    for relation in row_relations:
        key = relation.get("table_key")
        if isinstance(key, str):
            relations_by_table.setdefault(key, []).append(relation)

    for table_key, actual_table in actual_by_key.items():
        expected_table = expected_by_key.get(table_key)
        if expected_table is None:
            continue
        actual_rows = actual_table.get("table_fields", [])
        expected_rows = expected_table.get("table_fields", [])
        if not isinstance(actual_rows, list) or not isinstance(expected_rows, list):
            continue
        selected = selected_table_columns.get(table_key, set()) if selected_table_columns is not None else None
        for relation in relations_by_table.get(table_key, []):
            if relation.get("row_kind") != "ORIGINAL" or relation.get("status") != "ACTIVE":
                # Structural omissions have no per-cell actual review flag; do not fabricate FN.
                continue
            source_index = relation.get("source_row_index")
            answer_index = relation.get("answer_row_index")
            if not isinstance(source_index, int) or not 0 <= source_index < len(actual_rows):
                continue
            if not isinstance(answer_index, int) or not 0 <= answer_index < len(expected_rows):
                continue
            actual_cells = _row_cells(actual_rows[source_index])
            expected_cells = _row_cells(expected_rows[answer_index])
            for column, actual_cell in actual_cells.items():
                if selected is not None and column not in selected:
                    continue
                if column not in expected_cells:
                    continue
                outcome = classify_values(actual_cell.get("value"), expected_cells[column].get("value"))
                candidates += 1
                raw_flag = actual_cell.get("needReview")
                flag = _flag(raw_flag)
                if flag is None:
                    if not actual_cell.get("_has_flag"):
                        missing += 1
                        flag_status = "MISSING"
                    elif raw_flag is None:
                        nulls += 1
                        flag_status = "NULL"
                    else:
                        invalid += 1
                        flag_status = "INVALID"
                    details.append({"dimension": "table_cell", "table_key": table_key,
                                    "table_name": str(actual_table.get("tableName") or table_key),
                                    "row_id": relation.get("row_key"), "column": column,
                                    "outcome": outcome, "confidence": _confidence(actual_cell), "flag": None, "flag_status": flag_status})
                    continue
                bucket = ("TP" if flag else "FN") if outcome in {"W", "M", "E"} else ("FP" if flag else "TN")
                counts[bucket] += 1
                details.append({"dimension": "table_cell", "table_key": table_key,
                                "table_name": str(actual_table.get("tableName") or table_key),
                                "row_id": relation.get("row_key"), "column": column,
                                "outcome": outcome, "confidence": _confidence(actual_cell), "flag": flag, "bucket": bucket})

    return {**_summary(counts, missing, nulls, invalid, candidates),
            "marker_distribution": _marker_distribution(actual, selected_field_keys, selected_table_columns), "details": details}


def simulate_thresholds(details: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Pool comparable samples across bills independently of actual review flags."""
    total = len(details)
    errors = sum(item["outcome"] in {"W", "M", "E"} for item in details)
    rows = []
    for threshold in (0.7, 0.8, 0.9):
        accepted = missed = 0
        for item in details:
            score = item.get("confidence")
            if score is not None and score >= threshold:
                accepted += 1
                missed += item["outcome"] in {"W", "M", "E"}
        rows.append({
            "threshold": threshold, "samples": total, "accepted": accepted,
            "errors": errors, "missed": missed,
            "accepted_accuracy": (accepted - missed) / accepted if accepted else None,
            "intervention_rate": (total - accepted) / total if total else None,
            "miss_rate": missed / errors if errors else None,
        })
    return rows
