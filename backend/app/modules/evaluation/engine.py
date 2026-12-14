"""Pure JSON-to-JSON evaluation engine for C platform Phase 3.6."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


class EvaluationError(ValueError):
    pass


def normalize_value(value: Any) -> tuple[str, Any]:
    """PRD normalization: null/empty => blank; remove whitespace; fold fullwidth alnum only."""
    if value is None or value == "":
        return ("blank", "")
    if isinstance(value, str):
        output: list[str] = []
        for char in value:
            if char.isspace():
                continue
            code = ord(char)
            if 0xFF21 <= code <= 0xFF3A or 0xFF41 <= code <= 0xFF5A or 0xFF10 <= code <= 0xFF19:
                char = chr(code - 0xFEE0)
            output.append(char)
        normalized = "".join(output)
        return ("blank", "") if normalized == "" else ("string", normalized)
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return (type(value).__name__, value)
    raise EvaluationError(f"Unsupported business value type: {type(value).__name__}")


def classify_values(actual: Any, expected: Any) -> str:
    a_kind, a_value = normalize_value(actual)
    e_kind, e_value = normalize_value(expected)
    if a_kind == "blank" and e_kind == "blank":
        return "Z"
    if a_kind == "blank":
        return "M"
    if e_kind == "blank":
        return "E"
    return "C" if a_kind == e_kind and a_value == e_value else "W"


def _field_identity(field: Mapping[str, Any]) -> str | None:
    stable_id = field.get("id")
    if isinstance(stable_id, (str, int)) and str(stable_id).strip():
        return "id:" + str(stable_id)
    name = field.get("name")
    if isinstance(name, str) and name.strip():
        return "name:" + name
    return None


def _field_map(data: Mapping[str, Any], side: str) -> dict[str, Mapping[str, Any]]:
    fields = data.get("fields", [])
    if not isinstance(fields, list):
        raise EvaluationError(f"{side} JSON fields must be an array")
    result: dict[str, Mapping[str, Any]] = {}
    for field in fields:
        if not isinstance(field, Mapping):
            raise EvaluationError(f"{side} JSON contains an invalid field node")
        key = _field_identity(field)
        if key is None:
            continue
        if key in result:
            raise EvaluationError(f"Duplicate {side} field identity: {key}")
        result[key] = field
    return result


def _table_map(data: Mapping[str, Any], side: str) -> dict[str, dict[str, Any]]:
    tables = data.get("table_list", [])
    if not isinstance(tables, list):
        raise EvaluationError(f"{side} JSON table_list must be an array")
    result: dict[str, dict[str, Any]] = {}
    for index, table in enumerate(tables):
        if not isinstance(table, Mapping):
            raise EvaluationError(f"{side} table {index} is invalid")
        name = str(table.get("tableName") or f"表格 {index + 1}")
        key = f"table:{index}:{name[:340]}"
        raw_rows = table.get("table_fields")
        if not isinstance(raw_rows, list):
            raise EvaluationError(f"{side} table {name} has invalid table_fields")
        rows: list[Mapping[str, Any]] = []
        for row_index, raw_row in enumerate(raw_rows):
            if isinstance(raw_row, Mapping):
                rows.append(raw_row)
                continue
            if isinstance(raw_row, list):
                normalized: dict[str, Any] = {}
                for cell_index, cell in enumerate(raw_row):
                    if not isinstance(cell, Mapping):
                        raise EvaluationError(
                            f"{side} table {name} row {row_index + 1} cell {cell_index + 1} is invalid"
                        )
                    column = cell.get("name")
                    if not isinstance(column, str) or not column.strip() or column in normalized:
                        raise EvaluationError(
                            f"{side} table {name} row {row_index + 1} has an invalid/duplicate column"
                        )
                    normalized[column] = cell.get("value")
                rows.append(normalized)
                continue
            raise EvaluationError(f"{side} table {name} row {row_index + 1} is invalid")
        if key in result:
            raise EvaluationError(f"Duplicate {side} table identity: {key}")
        result[key] = {"name": name, "rows": rows}
    return result


def _counts() -> dict[str, int]:
    return {"C": 0, "W": 0, "M": 0, "E": 0, "Z": 0}


def _metrics(counts: Mapping[str, int]) -> dict[str, Any]:
    c, w, m, e, z = (int(counts.get(k, 0)) for k in ("C", "W", "M", "E", "Z"))
    valid = c + w + m + e
    all_count = valid + z
    expected_nonblank = c + w + m
    actual_nonblank = c + w + e
    return {
        "counts": {"C": c, "W": w, "M": m, "E": e, "Z": z},
        "valid_total": valid,
        "all_total": all_count,
        "valid_accuracy": c / valid if valid else None,
        "all_accuracy": (c + z) / all_count if all_count else None,
        "miss_rate": m / expected_nonblank if expected_nonblank else None,
        "extra_rate": e / actual_nonblank if actual_nonblank else None,
    }


def evaluate_json(
    actual: Mapping[str, Any],
    expected: Mapping[str, Any],
    row_relations: Sequence[Mapping[str, Any]],
    *,
    selected_field_keys: set[str] | None = None,
    selected_table_columns: Mapping[str, set[str]] | None = None,
) -> dict[str, Any]:
    """Compare RESULT with reviewed answer, optionally restricting scored business fields."""
    actual_fields = _field_map(actual, "RESULT")
    expected_fields = _field_map(expected, "answer")
    if set(actual_fields) != set(expected_fields):
        missing = sorted(set(expected_fields) - set(actual_fields))
        extra = sorted(set(actual_fields) - set(expected_fields))
        raise EvaluationError(f"Field structure mismatch; missing_actual={missing}, extra_actual={extra}")

    field_details: list[dict[str, Any]] = []
    overall = _counts()
    for key in sorted(actual_fields):
        if selected_field_keys is not None and key not in selected_field_keys:
            continue
        a = actual_fields[key]
        e = expected_fields[key]
        outcome = classify_values(a.get("value"), e.get("value"))
        overall[outcome] += 1
        field_details.append({
            "field_key": key, "name": str(a.get("name") or e.get("name") or key),
            "actual": a.get("value"), "expected": e.get("value"), "result": outcome,
        })

    actual_tables = _table_map(actual, "RESULT")
    expected_tables = _table_map(expected, "answer")
    if set(actual_tables) != set(expected_tables):
        raise EvaluationError("Table structure mismatch between RESULT JSON and standard answer")
    relations_by_table: dict[str, list[Mapping[str, Any]]] = {}
    for relation in row_relations:
        table_key = relation.get("table_key")
        if not isinstance(table_key, str):
            raise EvaluationError("Row relation has no table_key")
        relations_by_table.setdefault(table_key, []).append(relation)

    table_details: list[dict[str, Any]] = []
    total_row_counts = {"matched": 0, "added": 0, "deleted": 0, "cancelled": 0}
    for table_key, actual_table in actual_tables.items():
        expected_table = expected_tables[table_key]
        source_rows = actual_table["rows"]
        answer_rows = expected_table["rows"]
        relations = relations_by_table.get(table_key, [])
        if not relations:
            if source_rows or answer_rows:
                raise EvaluationError(f"ROW_MAPPING_INVALID: missing row relations for {table_key}")
            table_details.append({
                "table_key": table_key, "table_name": actual_table["name"],
                "columns": [], "column_metrics": [], "row_metrics": {
                    "source_rows": 0, "answer_rows": 0, "matched_rows": 0,
                    "added_rows": 0, "deleted_rows": 0, "cancelled_rows": 0,
                    "row_detection_rate": None, "missing_row_rate": None,
                    "extra_row_rate": None, "row_exact_accuracy": None,
                },
                "metrics": _metrics(_counts()),
            })
            continue

        seen_keys: set[str] = set()
        seen_answer_indices: set[int] = set()
        matched: list[tuple[Mapping[str, Any], Mapping[str, Any], Mapping[str, Any]]] = []
        added: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        deleted: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        cancelled = 0
        for relation in relations:
            row_key = relation.get("row_key")
            kind = relation.get("row_kind")
            status = relation.get("status")
            if not isinstance(row_key, str) or row_key in seen_keys:
                raise EvaluationError(f"ROW_MAPPING_INVALID: duplicate/invalid row key in {table_key}")
            seen_keys.add(row_key)
            if status == "CANCELLED" and kind == "ADDED":
                cancelled += 1
                continue
            if status == "DELETED" and kind == "ORIGINAL":
                source_index = relation.get("source_row_index")
                if not isinstance(source_index, int) or not 0 <= source_index < len(source_rows):
                    raise EvaluationError(f"ROW_MAPPING_INVALID: invalid source index for {row_key}")
                deleted.append((relation, source_rows[source_index]))
                continue
            if status != "ACTIVE":
                raise EvaluationError(f"ROW_MAPPING_INVALID: unsupported relation state for {row_key}")
            answer_index = relation.get("answer_row_index")
            if not isinstance(answer_index, int) or not 0 <= answer_index < len(answer_rows):
                raise EvaluationError(f"ROW_MAPPING_INVALID: invalid answer index for {row_key}")
            if answer_index in seen_answer_indices:
                raise EvaluationError(f"ROW_MAPPING_INVALID: duplicate answer index in {table_key}")
            seen_answer_indices.add(answer_index)
            answer_row = answer_rows[answer_index]
            if kind == "ORIGINAL":
                source_index = relation.get("source_row_index")
                if not isinstance(source_index, int) or not 0 <= source_index < len(source_rows):
                    raise EvaluationError(f"ROW_MAPPING_INVALID: invalid source index for {row_key}")
                matched.append((relation, source_rows[source_index], answer_row))
            elif kind == "ADDED":
                added.append((relation, answer_row))
            else:
                raise EvaluationError(f"ROW_MAPPING_INVALID: unsupported row kind for {row_key}")

        if seen_answer_indices != set(range(len(answer_rows))):
            raise EvaluationError(f"ROW_MAPPING_INVALID: answer rows are not fully mapped in {table_key}")
        if len(matched) + len(deleted) != len(source_rows):
            raise EvaluationError(f"ROW_MAPPING_INVALID: source rows are not fully mapped in {table_key}")

        columns: list[str] = []
        for row in source_rows + answer_rows:
            for name in row:
                if name != "rowId" and name not in columns:
                    columns.append(str(name))
        if source_rows and answer_rows:
            source_columns = {k for k in source_rows[0] if k != "rowId"}
            answer_columns = {k for k in answer_rows[0] if k != "rowId"}
            if source_columns != answer_columns:
                raise EvaluationError(f"JSON_SCHEMA_INVALID: columns changed in {table_key}")
            columns = [str(k) for k in source_rows[0] if k != "rowId"]
        elif source_rows:
            columns = [str(k) for k in source_rows[0] if k != "rowId"]
        elif answer_rows:
            columns = [str(k) for k in answer_rows[0] if k != "rowId"]
        if selected_table_columns is not None:
            allowed_columns = selected_table_columns.get(table_key, set())
            columns = [column for column in columns if column in allowed_columns]

        column_counts = {column: _counts() for column in columns}
        table_counts = _counts()
        row_exact = 0
        row_total = len(matched) + len(added) + len(deleted)
        row_details: list[dict[str, Any]] = []
        for relation, source_row, answer_row in matched:
            all_correct = True
            cell_results = {}
            for column in columns:
                outcome = classify_values(source_row.get(column), answer_row.get(column))
                column_counts[column][outcome] += 1
                table_counts[outcome] += 1
                overall[outcome] += 1
                cell_results[column] = outcome
                if outcome not in {"C", "Z"}:
                    all_correct = False
            if all_correct:
                row_exact += 1
            row_details.append({
                "row_id": relation["row_key"], "row_status": "MATCHED",
                "source_row_index": relation["source_row_index"],
                "answer_row_index": relation["answer_row_index"],
                "cells": cell_results,
                "cell_details": {
                    column: {
                        "actual": source_row.get(column), "expected": answer_row.get(column),
                        "result": cell_results[column], "scored": True,
                    }
                    for column in columns
                },
            })
        for relation, answer_row in added:
            cell_results = {}
            for column in columns:
                outcome = classify_values(None, answer_row.get(column))
                if outcome == "M":
                    column_counts[column]["M"] += 1
                    table_counts["M"] += 1
                    overall["M"] += 1
                cell_results[column] = outcome
            row_details.append({
                "row_id": relation["row_key"], "row_status": "ADDED",
                "source_row_index": None,
                "answer_row_index": relation["answer_row_index"],
                "cells": cell_results,
                "cell_details": {
                    column: {
                        "actual": None, "expected": answer_row.get(column),
                        "result": cell_results[column],
                        "scored": cell_results[column] == "M",
                    }
                    for column in columns
                },
            })
        for relation, source_row in deleted:
            cell_results = {}
            for column in columns:
                outcome = classify_values(source_row.get(column), None)
                if outcome == "E":
                    column_counts[column]["E"] += 1
                    table_counts["E"] += 1
                    overall["E"] += 1
                cell_results[column] = outcome
            row_details.append({
                "row_id": relation["row_key"], "row_status": "DELETED",
                "source_row_index": relation["source_row_index"],
                "answer_row_index": None,
                "cells": cell_results,
                "cell_details": {
                    column: {
                        "actual": source_row.get(column), "expected": None,
                        "result": cell_results[column],
                        "scored": cell_results[column] == "E",
                    }
                    for column in columns
                },
            })

        source_total = len(source_rows)
        answer_total = len(answer_rows)
        table_details.append({
            "table_key": table_key, "table_name": actual_table["name"],
            "columns": columns,
            "column_metrics": [
                {"column": column, **_metrics(column_counts[column])}
                for column in columns
            ],
            "metrics": _metrics(table_counts),
            "row_metrics": {
                "source_rows": source_total, "answer_rows": answer_total,
                "matched_rows": len(matched), "added_rows": len(added),
                "deleted_rows": len(deleted), "cancelled_rows": cancelled,
                "row_detection_rate": len(matched) / answer_total if answer_total else None,
                "missing_row_rate": len(added) / answer_total if answer_total else None,
                "extra_row_rate": len(deleted) / source_total if source_total else None,
                "row_exact_accuracy": row_exact / row_total if row_total else None,
            },
            "rows": row_details,
        })
        total_row_counts["matched"] += len(matched)
        total_row_counts["added"] += len(added)
        total_row_counts["deleted"] += len(deleted)
        total_row_counts["cancelled"] += cancelled

    all_rows = total_row_counts["matched"] + total_row_counts["added"] + total_row_counts["deleted"]
    source_total = total_row_counts["matched"] + total_row_counts["deleted"]
    answer_total = total_row_counts["matched"] + total_row_counts["added"]
    row_exact_count = sum(
        1 for table in table_details for row in table.get("rows", [])
        if row["row_status"] == "MATCHED" and all(v in {"C", "Z"} for v in row["cells"].values())
    )
    row_summary = {
        "matched_rows": total_row_counts["matched"],
        "added_rows": total_row_counts["added"],
        "deleted_rows": total_row_counts["deleted"],
        "cancelled_rows": total_row_counts["cancelled"],
        "source_rows": source_total, "answer_rows": answer_total,
        "row_detection_rate": total_row_counts["matched"] / answer_total if answer_total else None,
        "missing_row_rate": total_row_counts["added"] / answer_total if answer_total else None,
        "extra_row_rate": total_row_counts["deleted"] / source_total if source_total else None,
        "row_exact_accuracy": row_exact_count / all_rows if all_rows else None,
    }
    return {
        "metrics": _metrics(overall),
        "ordinary_fields": field_details,
        "tables": table_details,
        "row_metrics": row_summary,
        "rule_version": "3.6.0",
    }
