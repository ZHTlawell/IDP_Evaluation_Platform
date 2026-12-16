"""Bill browsing and standard-answer annotation services (local workspace only)."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Any
import hashlib
import json
import mimetypes
import os
import re
import tempfile
import time

from sqlalchemy import case, distinct, func, select, exists
from sqlalchemy.orm import Session

from app.core.settings import WORKSPACE as DEFAULT_WORKSPACE
from app.models.phase2 import (
    Dataset, Bill, BillAnnotation, BillArtifactFile, BillTableRowRelation, BillTableRowEvent, RecognitionException,
    RecognitionItem, RecognitionTask, SourceFile,
)

WORKSPACE = DEFAULT_WORKSPACE
IMAGE_KIND = "PREPROCESSED_IMAGE"
JSON_KIND = "RESULT_JSON"


class AnnotationServiceError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _normalize_relative(raw: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise AnnotationServiceError("Workspace relative path is empty")
    value = raw.strip().replace("\\", "/")
    win = PureWindowsPath(value)
    path = PurePosixPath(value)
    if (value.startswith("/") or path.is_absolute() or win.is_absolute() or win.drive
            or any(part in {"", ".", ".."} for part in path.parts)
            or any(":" in part for part in path.parts)):
        raise AnnotationServiceError("Path must stay inside C platform workspace", 403)
    return path.as_posix()


def _io_path(path: Path) -> Path:
    """Use extended Windows paths only for absolute, normalized local I/O."""
    if os.name != "nt":
        return path
    value = str(path)
    if value.startswith("\\\\?\\"):
        return path
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected normalized absolute path")
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def _workspace_file(relative_path: str) -> Path:
    normalized = _normalize_relative(relative_path)
    root = _io_path(WORKSPACE.resolve())
    candidate = root.joinpath(*PurePosixPath(normalized).parts)
    current = root
    for part in PurePosixPath(normalized).parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise AnnotationServiceError("Workspace path contains a symlink or junction", 403)
    resolved = _io_path(candidate.resolve(strict=True))
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise AnnotationServiceError("Workspace artifact is missing or outside workspace", 404)
    return resolved


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _load_artifact_json(artifact: BillArtifactFile) -> tuple[dict[str, Any], Path]:
    if artifact.kind != JSON_KIND:
        raise AnnotationServiceError("RESULT JSON artifact is unavailable", 409)
    try:
        path = _workspace_file(artifact.relative_path)
    except (OSError, AnnotationServiceError) as exc:
        if isinstance(exc, AnnotationServiceError):
            raise
        raise AnnotationServiceError("RESULT JSON file is unavailable", 409) from exc
    if _hash_file(path) != artifact.sha256:
        raise AnnotationServiceError("RESULT JSON hash changed after association; annotation is blocked", 409)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AnnotationServiceError("RESULT JSON cannot be parsed", 409) from exc
    if not isinstance(data, dict):
        raise AnnotationServiceError("RESULT JSON root must be an object", 409)
    return data, path


def _field_key(field: Mapping[str, Any]) -> str | None:
    stable_id = field.get("id")
    if isinstance(stable_id, (str, int)) and str(stable_id).strip():
        return "id:" + str(stable_id)
    name = field.get("name")
    if isinstance(name, str) and name.strip():
        return "name:" + name
    return None


def _needs_review(value: Any) -> bool:
    # IDP serializes needReview as 0/1, but also support JSON booleans.
    return value is True or (type(value) is int and value == 1)


def _model_candidates(field: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Keep the original model order, including duplicates and empty values.

    The original RESULT JSON remains the sole candidate source. A user's answer
    selection must never remove, merge, or overwrite any candidate.
    """
    options = field.get("valueList")
    if not isinstance(options, list):
        return []
    return [
        {"model": str(option.get("model") or "未标识模型"), "value": option.get("value")}
        for option in options if isinstance(option, dict)
    ]


def _field_index(data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    raw_fields = data.get("fields", [])
    if not isinstance(raw_fields, list):
        raise AnnotationServiceError("RESULT JSON fields must be an array", 409)
    fields: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for raw in raw_fields:
        if not isinstance(raw, dict):
            raise AnnotationServiceError("RESULT JSON contains an invalid field node", 409)
        name = raw.get("name")
        key = _field_key(raw)
        if key is None:
            # Preserve unrecognized metadata nodes, but do not expose them as editable fields.
            continue
        if key in index:
            raise AnnotationServiceError(
                f"Duplicate field identity '{key}'; safe editing is blocked until the JSON schema is confirmed",
                409,
            )
        index[key] = raw
        fields.append({
            "key": key, "name": str(name), "value": raw.get("value"),
            "needReview": _needs_review(raw.get("needReview")),
            "candidates": _model_candidates(raw),
        })
    return fields, index



def _canonical_row_json(row: Mapping[str, Any]) -> str:
    try:
        return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise AnnotationServiceError("Table row contains a value that is not valid JSON") from exc


def _row_hash(row: Mapping[str, Any]) -> str:
    return hashlib.sha256(_canonical_row_json(row).encode("utf-8")).hexdigest()


def _row_id_value(row: Mapping[str, Any]) -> str | None:
    value = row.get("rowId")
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, (str, int)):
        raise AnnotationServiceError("Table rowId must be a string or integer", 409)
    return str(value)


def _table_specs(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize legacy object rows and IDP cell-array rows without mutating source JSON."""
    raw_tables = data.get("table_list", [])
    if not isinstance(raw_tables, list):
        raise AnnotationServiceError("RESULT JSON table_list must be an array", 409)
    specs: list[dict[str, Any]] = []
    for index, table in enumerate(raw_tables):
        if not isinstance(table, dict):
            raise AnnotationServiceError(f"Table at position {index} is not an object", 409)
        name_value = table.get("tableName")
        name = str(name_value) if name_value not in (None, "") else f"表格 {index + 1}"
        raw_rows = table.get("table_fields")
        if not isinstance(raw_rows, list):
            raise AnnotationServiceError(f"Table '{name}' table_fields must be an array", 409)
        row_format: str | None = None
        columns: list[str] = []
        rows: list[dict[str, Any]] = []
        for row_index, raw_row in enumerate(raw_rows):
            if isinstance(raw_row, dict):
                current_format = "OBJECT"
                row_columns = [str(key) for key in raw_row if key != "rowId"]
                normalized = deepcopy(raw_row)
            elif isinstance(raw_row, list):
                current_format = "CELL_ARRAY"
                row_columns = []
                normalized = {}
                for cell_index, cell in enumerate(raw_row):
                    if not isinstance(cell, dict):
                        raise AnnotationServiceError(
                            f"Table '{name}' row {row_index + 1} cell {cell_index + 1} must be an object", 409
                        )
                    column_name = cell.get("name")
                    if not isinstance(column_name, str) or not column_name.strip():
                        raise AnnotationServiceError(
                            f"Table '{name}' row {row_index + 1} contains a cell without a valid name", 409
                        )
                    if column_name in normalized:
                        raise AnnotationServiceError(
                            f"Table '{name}' row {row_index + 1} contains duplicate column '{column_name}'", 409
                        )
                    row_columns.append(column_name)
                    normalized[column_name] = deepcopy(cell.get("value"))
            else:
                raise AnnotationServiceError(
                    f"Table '{name}' row {row_index + 1} must be an object or cell array", 409
                )
            if row_format is None:
                row_format = current_format
                columns = row_columns
            elif current_format != row_format or row_columns != columns:
                raise AnnotationServiceError(
                    f"Table '{name}' has inconsistent row schema; safe editing is blocked", 409
                )
            rows.append(normalized)
        specs.append({
            "table_key": f"table:{index}:{name[:340]}",
            "table_index": index,
            "tableName": name,
            "columns": columns,
            "rows": rows,
            "raw_rows": raw_rows,
            "row_format": row_format or "CELL_ARRAY",
            "table": table,
        })
    return specs


def _serialize_table_row(
    row_format: str, columns: Sequence[str], values: Mapping[str, Any],
    template: Any = None, *, preserve_metadata: bool = True,
) -> Any:
    """Write edited values back in the original row shape, retaining source metadata."""
    if row_format == "CELL_ARRAY":
        template_cells = {
            cell.get("name"): cell for cell in template
            if isinstance(template, list) and isinstance(cell, dict) and isinstance(cell.get("name"), str)
        }
        output = []
        for column in columns:
            prior = template_cells.get(column)
            if prior is None:
                cell = {"name": column, "value": deepcopy(values.get(column))}
            else:
                cell = deepcopy(prior)
                cell["value"] = deepcopy(values.get(column))
                if not preserve_metadata:
                    for key, default in (
                        ("confidence", None), ("llmConfidence", None), ("needReview", 0),
                        ("valueList", None), ("dictMatchInfo", None),
                    ):
                        if key in cell:
                            cell[key] = default
            output.append(cell)
        return output
    output = deepcopy(template) if isinstance(template, dict) else {}
    for column in columns:
        output[column] = deepcopy(values.get(column))
    return output


def _record_table_exception(
    db: Session, bill: Bill, item: RecognitionItem, task: RecognitionTask,
    code: str, message: str,
) -> None:
    existing = db.scalar(select(RecognitionException).where(
        RecognitionException.bill_id == bill.id,
        RecognitionException.code == code,
        RecognitionException.message == message,
    ))
    if existing is None:
        db.add(RecognitionException(
            task_id=task.id, item_id=item.id, bill_id=bill.id,
            code=code, stage="ANNOTATION", message=message[:400], status="OPEN",
        ))
        db.commit()


def _initial_row_relations(
    table_key: str, source_rows: list[dict[str, Any]], answer_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if len(source_rows) != len(answer_rows):
        raise AnnotationServiceError(
            f"ROW_MAPPING_INVALID: table '{table_key}' row count differs before row metadata exists",
            409,
        )

    answer_by_id: dict[str, int] = {}
    answer_by_hash: dict[str, list[int]] = {}
    for answer_index, answer_row in enumerate(answer_rows):
        if not isinstance(answer_row, dict):
            raise AnnotationServiceError("ROW_MAPPING_INVALID: answer table row is not an object", 409)
        answer_id = _row_id_value(answer_row)
        if answer_id is not None:
            if answer_id in answer_by_id:
                raise AnnotationServiceError(
                    f"ROW_MAPPING_INVALID: duplicate answer rowId '{answer_id}'", 409
                )
            answer_by_id[answer_id] = answer_index
        else:
            answer_by_hash.setdefault(_row_hash(answer_row), []).append(answer_index)

    used_indices: set[int] = set()
    seen_keys: set[str] = set()
    relations: list[dict[str, Any]] = []
    for source_index, source_row in enumerate(source_rows):
        source_id = _row_id_value(source_row)
        row_key = source_id if source_id is not None else f"O{source_index + 1:06d}"
        if row_key in seen_keys:
            raise AnnotationServiceError(
                f"ROW_MAPPING_INVALID: duplicate source row identity '{row_key}'", 409
            )
        seen_keys.add(row_key)
        if source_id is not None:
            answer_index = answer_by_id.get(source_id)
            if answer_index is None:
                raise AnnotationServiceError(
                    f"ROW_MAPPING_INVALID: original row '{source_id}' is missing from the answer", 409
                )
        else:
            matches = answer_by_hash.get(_row_hash(source_row), [])
            answer_index = next((idx for idx in matches if idx not in used_indices), None)
            if answer_index is None:
                raise AnnotationServiceError(
                    f"ROW_MAPPING_INVALID: cannot uniquely match original row '{row_key}'", 409
                )
        if answer_index in used_indices:
            raise AnnotationServiceError("ROW_MAPPING_INVALID: multiple source rows map to one answer row", 409)
        used_indices.add(answer_index)
        answer_row = answer_rows[answer_index]
        relations.append({
            "table_key": table_key, "row_key": row_key, "row_kind": "ORIGINAL",
            "source_row_index": source_index, "source_row_id": source_id,
            "source_row_sha256": _row_hash(source_row),
            "answer_row_index": answer_index, "answer_row_sha256": _row_hash(answer_row),
            "status": "ACTIVE",
        })
    if len(used_indices) != len(answer_rows):
        raise AnnotationServiceError(
            f"ROW_MAPPING_INVALID: table '{table_key}' contains unmatched answer rows", 409
        )
    return relations


def _validate_persisted_relations(
    table_key: str, relations: list[BillTableRowRelation],
    source_rows: list[dict[str, Any]], answer_rows: list[dict[str, Any]],
) -> None:
    seen_keys: set[str] = set()
    seen_answer_indices: set[int] = set()
    for relation in relations:
        if relation.row_key in seen_keys:
            raise AnnotationServiceError("ROW_MAPPING_INVALID: duplicate internal row key", 409)
        seen_keys.add(relation.row_key)
        if relation.row_kind == "ORIGINAL":
            idx = relation.source_row_index
            if idx is None or idx < 0 or idx >= len(source_rows):
                raise AnnotationServiceError("ROW_MAPPING_INVALID: original source row index is invalid", 409)
            source_row = source_rows[idx]
            if _row_hash(source_row) != relation.source_row_sha256:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: original source row hash changed", 409)
            if _row_id_value(source_row) != relation.source_row_id:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: original source row identity changed", 409)
        elif relation.row_kind == "ADDED":
            if relation.source_row_index is not None or relation.source_row_sha256 is not None:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: added row cannot point to a source row", 409)
        else:
            raise AnnotationServiceError("ROW_MAPPING_INVALID: unsupported row kind", 409)

        if relation.status == "ACTIVE":
            idx = relation.answer_row_index
            if idx is None or idx < 0 or idx >= len(answer_rows):
                raise AnnotationServiceError("ROW_MAPPING_INVALID: active answer row index is invalid", 409)
            if idx in seen_answer_indices:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: duplicate answer row index", 409)
            seen_answer_indices.add(idx)
            answer_row = answer_rows[idx]
            if not isinstance(answer_row, dict) or _row_hash(answer_row) != relation.answer_row_sha256:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: answer row no longer matches its relation", 409)
        elif relation.status in {"DELETED", "CANCELLED"}:
            if relation.answer_row_index is not None or relation.answer_row_sha256 is not None:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: deleted row still points to an answer row", 409)
            if relation.status == "DELETED" and relation.row_kind != "ORIGINAL":
                raise AnnotationServiceError("ROW_MAPPING_INVALID: only original rows can be deleted", 409)
            if relation.status == "CANCELLED" and relation.row_kind != "ADDED":
                raise AnnotationServiceError("ROW_MAPPING_INVALID: only added rows can be cancelled", 409)
        else:
            raise AnnotationServiceError("ROW_MAPPING_INVALID: unsupported row relation status", 409)
    if seen_answer_indices != set(range(len(answer_rows))):
        raise AnnotationServiceError(
            f"ROW_MAPPING_INVALID: answer rows are not fully covered by relations for '{table_key}'",
            409,
        )


def _build_table_contexts(
    db: Session, bill: Bill, item: RecognitionItem, task: RecognitionTask,
    source_data: dict[str, Any], active_data: dict[str, Any],
) -> list[dict[str, Any]]:
    try:
        source_specs = _table_specs(source_data)
        answer_specs = _table_specs(active_data)
        if len(source_specs) != len(answer_specs):
            raise AnnotationServiceError("ROW_MAPPING_INVALID: table count differs from RESULT JSON", 409)
        contexts: list[dict[str, Any]] = []
        for source_spec, answer_spec in zip(source_specs, answer_specs):
            if (source_spec["table_key"] != answer_spec["table_key"]
                    or (answer_spec["rows"] and (
                        source_spec["columns"] != answer_spec["columns"]
                        or source_spec["row_format"] != answer_spec["row_format"]))):
                raise AnnotationServiceError(
                    f"ROW_MAPPING_INVALID: table schema changed for '{source_spec['table_key']}'", 409
                )
            source_rows = source_spec["rows"]
            answer_rows = answer_spec["rows"]
            relations = list(db.scalars(select(BillTableRowRelation).where(
                BillTableRowRelation.bill_id == bill.id,
                BillTableRowRelation.table_key == source_spec["table_key"],
            ).order_by(BillTableRowRelation.created_at, BillTableRowRelation.row_key)))
            if relations:
                _validate_persisted_relations(
                    source_spec["table_key"], relations, source_rows, answer_rows
                )
            else:
                virtual = _initial_row_relations(
                    source_spec["table_key"], source_rows, answer_rows
                )
                relations = virtual
            if not source_rows:
                _record_table_exception(
                    db, bill, item, task, "TABLE_ZERO_ROWS",
                    f"Table '{source_spec['tableName']}' has zero source rows; columns cannot be inferred",
                )
            elif not source_spec["columns"]:
                _record_table_exception(
                    db, bill, item, task, "JSON_SCHEMA_INVALID",
                    f"Table '{source_spec['tableName']}' has rows but no business columns",
                )
            contexts.append({
                "table_key": source_spec["table_key"],
                "tableName": source_spec["tableName"],
                "columns": source_spec["columns"],
                "source_rows": source_rows,
                "answer_rows": answer_rows,
                "source_raw_rows": source_spec["raw_rows"],
                "answer_raw_rows": answer_spec["raw_rows"],
                "row_format": source_spec["row_format"],
                "source_table": source_spec["table"],
                "answer_table": answer_spec["table"],
                "answer_spec": answer_spec,
                "relations": relations,
            })
        return contexts
    except AnnotationServiceError as exc:
        message = str(exc)
        code = "ROW_MAPPING_INVALID" if "ROW_MAPPING_INVALID" in message else "JSON_SCHEMA_INVALID"
        _record_table_exception(db, bill, item, task, code, message)
        raise


def _relation_dict(relation: BillTableRowRelation | dict[str, Any]) -> dict[str, Any]:
    if isinstance(relation, dict):
        return relation
    return {
        "table_key": relation.table_key, "row_key": relation.row_key,
        "row_kind": relation.row_kind, "source_row_index": relation.source_row_index,
        "source_row_id": relation.source_row_id,
        "source_row_sha256": relation.source_row_sha256,
        "answer_row_index": relation.answer_row_index,
        "answer_row_sha256": relation.answer_row_sha256, "status": relation.status,
    }


def _table_views(
    db: Session, bill: Bill, item: RecognitionItem, task: RecognitionTask,
    source_data: dict[str, Any], active_data: dict[str, Any],
) -> list[dict[str, Any]]:
    views: list[dict[str, Any]] = []
    for context in _build_table_contexts(db, bill, item, task, source_data, active_data):
        active_relations = sorted(
            (_relation_dict(r) for r in context["relations"] if _relation_dict(r)["status"] == "ACTIVE"),
            key=lambda r: r["answer_row_index"],
        )
        rows = []
        for relation in active_relations:
            answer_row = context["answer_rows"][relation["answer_row_index"]]
            # Candidate metadata always originates from immutable recognition JSON,
            # not the editable answer. ADDED rows have no source candidates.
            source_index = relation["source_row_index"]
            source_raw = (
                context["source_raw_rows"][source_index]
                if source_index is not None and 0 <= source_index < len(context["source_raw_rows"])
                else None
            )
            source_cells = {
                raw.get("name"): raw for raw in source_raw
                if isinstance(raw, dict) and isinstance(raw.get("name"), str)
            } if isinstance(source_raw, list) else {}
            rows.append({
                "row_id": relation["row_key"], "row_kind": relation["row_kind"],
                "cells": {column: answer_row.get(column) for column in context["columns"]},
                "review_columns": [
                    col for col in context["columns"]
                    if _needs_review(source_cells.get(col, {}).get("needReview"))
                ],
                "candidates": {
                    col: _model_candidates(source_cells.get(col, {}))
                    for col in context["columns"]
                },
            })
        deleted_rows = []
        for relation in context["relations"]:
            rel = _relation_dict(relation)
            if rel["status"] == "DELETED" and rel["row_kind"] == "ORIGINAL":
                source_row = context["source_rows"][rel["source_row_index"]]
                deleted_rows.append({
                    "row_id": rel["row_key"], "row_kind": "ORIGINAL",
                    "cells": {column: source_row.get(column) for column in context["columns"]},
                })
        views.append({
            "table_key": context["table_key"], "tableName": context["tableName"],
            "columns": context["columns"], "rows": rows, "deleted_rows": deleted_rows,
            "editable": bool(context["columns"] and context["source_rows"]),
            "blocked_reason": (
                None if context["columns"] and context["source_rows"]
                else "TABLE_ZERO_ROWS" if not context["source_rows"]
                else "TABLE_SCHEMA_INVALID"
            ),
        })
    return views


def _event_json(value: Mapping[str, Any] | None) -> str | None:
    return None if value is None else _canonical_row_json(value)


def _next_added_row_key(relations: Sequence[BillTableRowRelation | dict[str, Any]]) -> str:
    used = {_relation_dict(r)["row_key"] for r in relations}
    sequence = 1
    while f"N{sequence:03d}" in used:
        sequence += 1
    return f"N{sequence:03d}"


def _ensure_persisted_relations(
    db: Session, bill_id: str, contexts: list[dict[str, Any]],
) -> None:
    for context in contexts:
        if context["relations"] and isinstance(context["relations"][0], BillTableRowRelation):
            continue
        for rel in context["relations"]:
            db.add(BillTableRowRelation(bill_id=bill_id, **rel))
    db.flush()
    for context in contexts:
        context["relations"] = list(db.scalars(select(BillTableRowRelation).where(
            BillTableRowRelation.bill_id == bill_id,
            BillTableRowRelation.table_key == context["table_key"],
        ).order_by(BillTableRowRelation.created_at, BillTableRowRelation.row_key)))


def _apply_table_edits(
    db: Session, bill: Bill, item: RecognitionItem, task: RecognitionTask,
    source_data: dict[str, Any], active_data: dict[str, Any],
    table_edits: Sequence[Mapping[str, Any]], annotation_version: int,
) -> dict[str, str]:
    contexts = _build_table_contexts(db, bill, item, task, source_data, active_data)
    _ensure_persisted_relations(db, bill.id, contexts)
    if not table_edits:
        return {}
    if not isinstance(table_edits, Sequence) or isinstance(table_edits, (str, bytes)):
        raise AnnotationServiceError("table_edits must be an array")
    by_key = {context["table_key"]: context for context in contexts}
    seen_tables: set[str] = set()
    client_id_map: dict[str, str] = {}
    now = datetime.now(timezone.utc).isoformat()
    event_order = 0

    for edit in table_edits:
        if not isinstance(edit, Mapping) or set(edit) != {"table_key", "rows"}:
            raise AnnotationServiceError("Each table edit must contain only table_key and rows")
        table_key = edit.get("table_key")
        if not isinstance(table_key, str) or table_key not in by_key:
            raise AnnotationServiceError("Unknown table_key in table edit")
        if table_key in seen_tables:
            raise AnnotationServiceError("A table may be edited only once per save")
        seen_tables.add(table_key)
        context = by_key[table_key]
        if not (context["columns"] and context["source_rows"]):
            raise AnnotationServiceError(
                f"Table '{context['tableName']}' has no source row schema; adding rows is blocked",
                409,
            )
        desired_rows = edit.get("rows")
        if not isinstance(desired_rows, list):
            raise AnnotationServiceError("table edit rows must be an array")

        relations: list[BillTableRowRelation] = context["relations"]
        relation_by_key = {relation.row_key: relation for relation in relations}
        current_answer_rows = context["answer_rows"]
        desired_keys: set[str] = set()
        final_rows: list[dict[str, Any]] = []
        final_raw_rows: list[Any] = []
        columns = context["columns"]

        for position, draft in enumerate(desired_rows):
            if not isinstance(draft, Mapping) or set(draft) - {"row_id", "client_row_id", "cells"}:
                raise AnnotationServiceError("Table row draft has unsupported properties")
            cells = draft.get("cells", {})
            if not isinstance(cells, Mapping):
                raise AnnotationServiceError("Table row cells must be an object")
            unknown_columns = set(cells) - set(columns)
            if unknown_columns:
                raise AnnotationServiceError(
                    "Cannot add or edit table columns: " + ", ".join(sorted(map(str, unknown_columns)))
                )
            for column_value in cells.values():
                try:
                    json.dumps(column_value, ensure_ascii=False, allow_nan=False)
                except (TypeError, ValueError) as exc:
                    raise AnnotationServiceError("Table cell value is not valid JSON data") from exc

            row_id = draft.get("row_id")
            client_row_id = draft.get("client_row_id")
            if row_id is not None:
                if not isinstance(row_id, str) or not row_id:
                    raise AnnotationServiceError("row_id must be a non-empty string")
                if client_row_id is not None:
                    raise AnnotationServiceError("A row draft cannot contain both row_id and client_row_id")
                relation = relation_by_key.get(row_id)
                if relation is None or relation.status != "ACTIVE":
                    raise AnnotationServiceError(f"Unknown or inactive table row '{row_id}'", 409)
                if row_id in desired_keys:
                    raise AnnotationServiceError(f"Duplicate table row '{row_id}' in save request")
                if relation.answer_row_index is None:
                    raise AnnotationServiceError("ROW_MAPPING_INVALID: active row has no answer index", 409)
                before = current_answer_rows[relation.answer_row_index]
                updated = deepcopy(before)
                for column, value in cells.items():
                    updated[column] = deepcopy(value)
                if updated != before:
                    db.add(BillTableRowEvent(
                        bill_id=bill.id, table_key=table_key, row_key=row_id,
                        action="UPDATED", annotation_version=annotation_version,
                        event_order=event_order,
                        before_json=_event_json(before), after_json=_event_json(updated),
                        created_at=now,
                    ))
                    event_order += 1
                relation.answer_row_sha256 = _row_hash(updated)
                final_rows.append(updated)
                raw_template = context["answer_raw_rows"][relation.answer_row_index]
                final_raw_rows.append(_serialize_table_row(
                    context["row_format"], columns, updated, raw_template
                ))
                desired_keys.add(row_id)
            else:
                if not isinstance(client_row_id, str) or not client_row_id.strip():
                    raise AnnotationServiceError("New table rows require a client_row_id")
                client_row_id = client_row_id.strip()
                if client_row_id in client_id_map:
                    raise AnnotationServiceError("Duplicate client_row_id in table edit")
                row_key = _next_added_row_key(relations)
                while row_key in relation_by_key:
                    row_key = f"N{int(row_key[1:]) + 1:03d}"
                if row_key in desired_keys:
                    raise AnnotationServiceError("Duplicate generated table row identity")
                new_row = {
                    column: deepcopy(cells.get(column, ""))
                    for column in columns
                }
                relation = BillTableRowRelation(
                    bill_id=bill.id, table_key=table_key, row_key=row_key,
                    row_kind="ADDED", source_row_index=None, source_row_id=None,
                    source_row_sha256=None, answer_row_index=position,
                    answer_row_sha256=_row_hash(new_row), status="ACTIVE",
                    created_at=now, updated_at=now,
                )
                db.add(relation)
                db.add(BillTableRowEvent(
                    bill_id=bill.id, table_key=table_key, row_key=row_key,
                    action="INSERTED", annotation_version=annotation_version,
                    event_order=event_order,
                    before_json=None, after_json=_event_json(new_row), created_at=now,
                ))
                event_order += 1
                relations.append(relation)
                relation_by_key[row_key] = relation
                client_id_map[client_row_id] = row_key
                final_rows.append(new_row)
                raw_template = (context["answer_raw_rows"][0]
                                if context["row_format"] == "CELL_ARRAY" and context["answer_raw_rows"]
                                else None)
                final_raw_rows.append(_serialize_table_row(
                    context["row_format"], columns, new_row, raw_template,
                    preserve_metadata=False,
                ))
                desired_keys.add(row_key)

        for relation in relations:
            if relation.status != "ACTIVE" or relation.row_key in desired_keys:
                continue
            if relation.answer_row_index is None:
                raise AnnotationServiceError("ROW_MAPPING_INVALID: active row has no answer index", 409)
            before = current_answer_rows[relation.answer_row_index]
            relation.status = "DELETED" if relation.row_kind == "ORIGINAL" else "CANCELLED"
            relation.answer_row_index = None
            relation.answer_row_sha256 = None
            relation.updated_at = now
            db.add(BillTableRowEvent(
                bill_id=bill.id, table_key=table_key, row_key=relation.row_key,
                action="DELETED" if relation.row_kind == "ORIGINAL" else "CANCELLED",
                annotation_version=annotation_version,
                event_order=event_order,
                before_json=_event_json(before), after_json=None, created_at=now,
            ))
            event_order += 1

        context["answer_table"]["table_fields"] = final_raw_rows
        for position, draft_row in enumerate(final_rows):
            # desired_keys is unique; resolve the relation through the client map or the submitted row id.
            draft = desired_rows[position]
            row_key = draft.get("row_id") or client_id_map[draft["client_row_id"].strip()]
            relation = relation_by_key[row_key]
            relation.answer_row_index = position
            relation.answer_row_sha256 = _row_hash(draft_row)
            relation.status = "ACTIVE"
            relation.updated_at = now

    return client_id_map


def list_table_row_events(db: Session, bill_id: str) -> list[dict[str, Any]]:
    if db.scalar(select(Bill.id).where(Bill.id == bill_id)) is None:
        raise AnnotationServiceError("Bill not found", 404)
    events = list(db.scalars(select(BillTableRowEvent).where(
        BillTableRowEvent.bill_id == bill_id,
    ).order_by(BillTableRowEvent.annotation_version, BillTableRowEvent.event_order)))
    return [{
        "id": event.id, "table_key": event.table_key, "row_id": event.row_key,
        "action": event.action, "annotation_version": event.annotation_version,
        "event_order": event.event_order,
        "before": json.loads(event.before_json) if event.before_json else None,
        "after": json.loads(event.after_json) if event.after_json else None,
        "created_at": event.created_at,
    } for event in events]


def _bill_query():
    return (
        select(Bill, RecognitionItem, SourceFile, RecognitionTask)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .join(RecognitionTask, RecognitionItem.task_id == RecognitionTask.id)
    )


def _bill_conditions(*, recognition_date: str | None = None,
                     dataset_id: str | None = None,
                     source_prefix: str | None = None,
                     folder_path: str | None = None,
                     source_file: str | None = None,
                     bill_type: str | None = None,
                     annotation_state: str | None = None,
                     classification_state: str | None = None,
                     exception_only: bool = False,
                     q: str | None = None):
    conditions = []
    if dataset_id:
        conditions.append(SourceFile.dataset_id == dataset_id)
    if recognition_date:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", recognition_date):
                raise ValueError
            date.fromisoformat(recognition_date)
        except ValueError as exc:
            raise AnnotationServiceError("recognition_date must use YYYY-MM-DD") from exc
        conditions.append(RecognitionItem.recognition_date == recognition_date)
    if source_prefix:
        prefix = _normalize_relative(source_prefix).rstrip("/")
        conditions.append(SourceFile.relative_path.like(
            prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "/%",
            escape="!",
        ))
    if folder_path:
        folder = _normalize_relative(folder_path)
        # Match descendants, never siblings with a shared prefix.
        # Treat '%' and '_' literally rather than as SQL wildcards.
        safe_folder = folder.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        conditions.append(
            func.replace(SourceFile.relative_path, "\\", "/").like(
                safe_folder + "/%", escape="!",
            )
        )
    if source_file:
        conditions.append(SourceFile.relative_path == _normalize_relative(source_file))
    if bill_type:
        conditions.append(Bill.bill_type == bill_type)
    if annotation_state:
        if annotation_state not in {"UNANNOTATED", "ANNOTATED", "NOT_REQUIRED"}:
            raise AnnotationServiceError("Unsupported annotation_state")
        conditions.append(Bill.annotation_state == annotation_state)
    if classification_state:
        if classification_state not in {"CLASSIFIED", "UNCLASSIFIED", "UNKNOWN"}:
            raise AnnotationServiceError("Unsupported classification_state")
        conditions.append(Bill.classification_state == classification_state)
    if exception_only:
        conditions.append(exists(select(RecognitionException.id).where(
            RecognitionException.bill_id == Bill.id,
            RecognitionException.status == "OPEN",
        )))
    if q:
        token = "%" + q.strip() + "%"
        conditions.append((Bill.stem.ilike(token)) | (SourceFile.relative_path.ilike(token))
                          | (func.coalesce(Bill.bill_type, "").ilike(token)))
    return conditions


def bill_folder_tree(
    db: Session, *, dataset_id: str | None = None,
    recognition_date: str | None = None,
) -> dict[str, Any]:
    """Build a source-folder tree from indexed bill paths, never from disk.

    The relative directory is scoped to its dataset to avoid merging unrelated
    datasets with identically named folders.
    """
    conditions = _bill_conditions(dataset_id=dataset_id, recognition_date=recognition_date)
    rows = db.execute(
        select(SourceFile.dataset_id, RecognitionItem.recognition_date, SourceFile.relative_path, func.count(Bill.id))
        .select_from(Bill)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(*conditions)
        .group_by(SourceFile.dataset_id, RecognitionItem.recognition_date, SourceFile.relative_path)
        .order_by(SourceFile.dataset_id, SourceFile.relative_path)
    ).all()
    dataset_names = {row.id: (row.name, row.source_root) for row in db.execute(select(Dataset.id, Dataset.name, Dataset.source_root))}
    datasets: dict[tuple[str, str], dict[str, Any]] = {}
    for ds_id, date, relative_path, count in rows:
        ds_key = str(ds_id)
        name, source_root = dataset_names.get(ds_id, (ds_key, ""))
        original = PureWindowsPath(source_root).name or name
        group = datasets.setdefault((ds_key, date), {
            "dataset_id": ds_key, "recognition_date": date,
            "dataset_name": f"{original}_{date.replace('-', '')}",
            "total": 0, "folders": {},
        })
        group["total"] += count
        normalized = relative_path.replace("\\\\", "/").replace("\\", "/")
        parts = PurePosixPath(normalized).parts[:-1]
        nodes = group["folders"]
        prefix: list[str] = []
        for part in parts:
            prefix.append(part)
            path = "/".join(prefix)
            node = nodes.setdefault(path, {
                "label": part, "path": path, "total": 0, "children": {}
            })
            node["total"] += count
            nodes = node["children"]

    def to_nodes(nodes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"label": node["label"], "path": node["path"],
             "total": node["total"], "children": to_nodes(node["children"])}
            for _, node in sorted(nodes.items(), key=lambda pair: pair[0].casefold())
        ]

    return {"items": [
        {"dataset_id": value["dataset_id"], "recognition_date": value["recognition_date"], "dataset_name": value["dataset_name"],
         "total": value["total"], "folders": to_nodes(value["folders"])}
        for key, value in sorted(datasets.items())
    ]}


def list_bills(db: Session, *, recognition_date: str | None = None,
               dataset_id: str | None = None,
               source_prefix: str | None = None, folder_path: str | None = None,
               source_file: str | None = None,
               bill_type: str | None = None, annotation_state: str | None = None,
               classification_state: str | None = None, exception_only: bool = False,
               q: str | None = None, page: int = 1, page_size: int = 30) -> dict:
    conditions = _bill_conditions(
        recognition_date=recognition_date, dataset_id=dataset_id, source_prefix=source_prefix,
        folder_path=folder_path, source_file=source_file, bill_type=bill_type,
        annotation_state=annotation_state, classification_state=classification_state,
        exception_only=exception_only, q=q,
    )
    total = db.scalar(
        select(func.count()).select_from(Bill)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(*conditions)
    ) or 0
    rows = db.execute(
        _bill_query().where(*conditions).order_by(
            case((Bill.classification_state == "UNCLASSIFIED", 1), else_=0),
            RecognitionItem.recognition_date.desc(),
            SourceFile.relative_path,
            Bill.stem,
        ).offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = []
    for bill, item, source, task in rows:
        has_exception = db.scalar(select(exists().where(
            RecognitionException.bill_id == bill.id,
            RecognitionException.status == "OPEN",
        ))) or False
        annotation = db.scalar(select(BillAnnotation).where(BillAnnotation.bill_id == bill.id))
        items.append({
            "id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type,
            "classification_state": bill.classification_state,
            "annotation_state": bill.annotation_state, "ready": bool(bill.ready),
            "has_exception": bool(has_exception), "recognition_date": item.recognition_date,
            "source_file_id": source.id, "source_relative_path": source.relative_path,
            "task_id": task.id, "task_status": task.status,
            "version": annotation.version if annotation else 0, "is_mock": bool(bill.is_mock),
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def bill_summary(db: Session, *, recognition_date: str | None = None,
                 dataset_id: str | None = None,
                 source_prefix: str | None = None, folder_path: str | None = None,
                 source_file: str | None = None,
                 bill_type: str | None = None) -> dict:
    conditions = _bill_conditions(
        recognition_date=recognition_date, dataset_id=dataset_id, source_prefix=source_prefix,
        folder_path=folder_path, source_file=source_file, bill_type=bill_type,
    )
    rows = db.execute(
        select(Bill.annotation_state, func.count())
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(*conditions).group_by(Bill.annotation_state)
    ).all()
    counts = {state: count for state, count in rows}
    exception_query = (
        select(func.count(distinct(RecognitionException.bill_id)))
        .join(Bill, RecognitionException.bill_id == Bill.id)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(RecognitionException.status == "OPEN", *conditions)
    )
    return {
        "total": sum(counts.values()),
        "annotated": counts.get("ANNOTATED", 0),
        "unannotated": counts.get("UNANNOTATED", 0),
        "not_required": counts.get("NOT_REQUIRED", 0),
        "exceptions": db.scalar(exception_query) or 0,
    }


def list_exceptions(db: Session, *, status: str = "OPEN",
                    recognition_date: str | None = None,
                    code: str | None = None, q: str | None = None,
                    page: int = 1, page_size: int = 30) -> dict:
    if status not in {"OPEN", "RESOLVED", "ALL"}:
        raise AnnotationServiceError("Unsupported exception status")
    query = (
        select(RecognitionException, RecognitionItem, SourceFile, Bill)
        .outerjoin(RecognitionItem, RecognitionException.item_id == RecognitionItem.id)
        .outerjoin(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .outerjoin(Bill, RecognitionException.bill_id == Bill.id)
    )
    conditions = []
    if status != "ALL":
        conditions.append(RecognitionException.status == status)
    if recognition_date:
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", recognition_date):
                raise ValueError
            date.fromisoformat(recognition_date)
        except ValueError as exc:
            raise AnnotationServiceError("recognition_date must use YYYY-MM-DD") from exc
        conditions.append(RecognitionItem.recognition_date == recognition_date)
    if code:
        conditions.append(RecognitionException.code == code)
    if q:
        token = "%" + q.strip() + "%"
        conditions.append((RecognitionException.message.ilike(token))
                          | (RecognitionException.code.ilike(token))
                          | (SourceFile.relative_path.ilike(token))
                          | (Bill.stem.ilike(token)))
    total = db.scalar(
        select(func.count()).select_from(RecognitionException)
        .outerjoin(RecognitionItem, RecognitionException.item_id == RecognitionItem.id)
        .outerjoin(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .outerjoin(Bill, RecognitionException.bill_id == Bill.id)
        .where(*conditions)
    ) or 0
    rows = db.execute(query.where(*conditions).order_by(
        RecognitionException.created_at.desc()
    ).offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [{
            "id": exc.id, "code": exc.code, "stage": exc.stage,
            "message": exc.message, "status": exc.status, "created_at": exc.created_at,
            "recognition_date": item.recognition_date if item else None,
            "source_relative_path": source.relative_path if source else None,
            "bill_id": bill.id if bill else None, "bill_stem": bill.stem if bill else None,
        } for exc, item, source, bill in rows],
        "total": total, "page": page, "page_size": page_size,
    }


def _get_bill_context(db: Session, bill_id: str):
    row = db.execute(_bill_query().where(Bill.id == bill_id)).first()
    if row is None:
        raise AnnotationServiceError("Bill not found", 404)
    return row


def get_annotation_detail(db: Session, bill_id: str) -> dict:
    bill, item, source, task = _get_bill_context(db, bill_id)
    artifacts = list(db.scalars(select(BillArtifactFile).where(
        BillArtifactFile.bill_id == bill.id,
    ).order_by(BillArtifactFile.relative_path)))
    images = [{
        "id": a.id, "name": PurePosixPath(a.relative_path).name,
        "url": f"/api/v1/bills/{bill.id}/artifacts/{a.id}/content",
        "size": a.size, "sha256": a.sha256,
    } for a in artifacts if a.kind == IMAGE_KIND]
    result_artifact = db.scalar(select(BillArtifactFile).where(
        BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == JSON_KIND,
    ))
    if result_artifact is None:
        return {
            "id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type,
            "classification_state": bill.classification_state,
            "annotation_state": bill.annotation_state, "ready": False,
            "recognition_date": item.recognition_date,
            "source_relative_path": source.relative_path, "source": "NONE",
            "version": 0, "images": images, "fields": [], "tables": [],
            "blocked_reason": "RESULT_JSON_MISSING", "is_mock": bool(bill.is_mock),
        }
    source_data, _ = _load_artifact_json(result_artifact)
    annotation = db.scalar(select(BillAnnotation).where(BillAnnotation.bill_id == bill.id))
    active_data = source_data
    active_source = "RESULT_JSON"
    version = 0
    if annotation is not None:
        if annotation.source_sha256 != result_artifact.sha256:
            raise AnnotationServiceError("RESULT JSON changed since standard answer was created", 409)
        try:
            answer_path = _workspace_file(annotation.answer_relative_path)
        except (OSError, AnnotationServiceError) as exc:
            raise AnnotationServiceError("Standard answer JSON is missing or unsafe", 409) from exc
        if _hash_file(answer_path) != annotation.answer_sha256:
            raise AnnotationServiceError("Standard answer JSON hash mismatch", 409)
        try:
            active_data = json.loads(answer_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AnnotationServiceError("Standard answer JSON cannot be parsed", 409) from exc
        if not isinstance(active_data, dict):
            raise AnnotationServiceError("Standard answer JSON root must be an object", 409)
        active_source = "STANDARD_ANSWER"
        version = annotation.version
    fields, _ = _field_index(active_data)
    _, source_index = _field_index(source_data)
    for field in fields:
        origin = source_index.get(field["key"], {})
        field["needReview"] = _needs_review(origin.get("needReview"))
        field["candidates"] = _model_candidates(origin)
    tables = _table_views(db, bill, item, task, source_data, active_data)
    return {
        "id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type,
        "classification_state": bill.classification_state,
        "annotation_state": "ANNOTATED" if annotation is not None else "UNANNOTATED",
        "ready": bool(bill.ready), "recognition_date": item.recognition_date,
        "source_relative_path": source.relative_path, "source": active_source,
        "version": version, "images": images, "fields": fields, "tables": tables,
        "blocked_reason": (None if bill.ready else (
            "CLASSIFICATION_UNKNOWN" if bill.classification_state == "UNKNOWN"
            else "UNCLASSIFIED" if bill.classification_state == "UNCLASSIFIED"
            else "BILL_NOT_READY")),
        "is_mock": bool(bill.is_mock),
    }


def resolve_image_artifact(db: Session, bill_id: str, artifact_id: str) -> tuple[Path, str]:
    artifact = db.scalar(select(BillArtifactFile).where(
        BillArtifactFile.id == artifact_id,
        BillArtifactFile.bill_id == bill_id,
        BillArtifactFile.kind == IMAGE_KIND,
    ))
    if artifact is None:
        raise AnnotationServiceError("Image artifact not found", 404)
    try:
        path = _workspace_file(artifact.relative_path)
    except (OSError, AnnotationServiceError) as exc:
        if isinstance(exc, AnnotationServiceError):
            raise
        raise AnnotationServiceError("Image artifact is missing or unreadable", 404) from exc
    if _hash_file(path) != artifact.sha256:
        raise AnnotationServiceError("Image artifact hash changed after association", 409)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if not (media_type.startswith("image/") or media_type == "application/pdf"):
        raise AnnotationServiceError("Artifact is not an image", 415)
    return path, media_type


def _answer_relative_path(item: RecognitionItem, source: SourceFile, bill: Bill) -> str:
    try:
        parsed_date = date.fromisoformat(item.recognition_date)
    except ValueError as exc:
        raise AnnotationServiceError("Recognition date is invalid") from exc
    source_path = PurePosixPath(_normalize_relative(source.relative_path))
    if (not bill.stem or bill.stem in {".", ".."} or "/" in bill.stem
            or "\\" in bill.stem or ":" in bill.stem):
        raise AnnotationServiceError("Bill filename is unsafe", 409)
    relative = PurePosixPath(
        "standard_answers", parsed_date.isoformat(), source_path.parent.as_posix(),
        source_path.stem, bill.stem + ".json",
    )
    return _normalize_relative(relative.as_posix())


def _ensure_answer_parent(relative_path: str) -> tuple[Path, Path]:
    root = _io_path(WORKSPACE.resolve())
    normalized = _normalize_relative(relative_path)
    candidate = root.joinpath(*PurePosixPath(normalized).parts)
    parent = candidate.parent
    relative_parent = parent.relative_to(root)
    current = root
    for part in relative_parent.parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise AnnotationServiceError("Standard-answer directory contains a symlink/junction", 403)
        current.mkdir(exist_ok=True)
    if not _io_path(parent.resolve()).is_relative_to(root):
        raise AnnotationServiceError("Standard-answer path escaped workspace", 403)
    return parent, candidate


def _atomic_write(path: Path, payload: bytes) -> None:
    path = _io_path(path.absolute())
    fd, temp_name = tempfile.mkstemp(prefix=".a-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(4):
            try:
                os.replace(temp_name, path)
                break
            except PermissionError as exc:
                if attempt == 3 or getattr(exc, 'winerror', None) not in (5, 32, 33):
                    raise
                time.sleep((0.05, 0.15, 0.3)[attempt])
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def save_annotation(db: Session, bill_id: str, *, expected_version: int,
                    values: Mapping[str, Any],
                    table_edits: Sequence[Mapping[str, Any]] | None = None) -> dict:
    bill, item, source, _task = _get_bill_context(db, bill_id)
    if bill.classification_state == "UNCLASSIFIED":
        raise AnnotationServiceError("Unclassified bills do not support annotation", 409)
    if bill.classification_state != "CLASSIFIED":
        raise AnnotationServiceError("Bill classification is unknown; annotation is blocked", 409)
    if not bill.ready:
        raise AnnotationServiceError("Bill is not ready for annotation", 409)
    if not isinstance(values, Mapping):
        raise AnnotationServiceError("values must be an object")
    result_artifact = db.scalar(select(BillArtifactFile).where(
        BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == JSON_KIND,
    ))
    if result_artifact is None:
        raise AnnotationServiceError("Classified bill has no RESULT JSON", 409)
    source_data, _source_path = _load_artifact_json(result_artifact)
    annotation = db.scalar(select(BillAnnotation).where(BillAnnotation.bill_id == bill.id))
    current_version = annotation.version if annotation else 0
    if expected_version != current_version:
        raise AnnotationServiceError(
            f"Version conflict: expected {expected_version}, current {current_version}", 409
        )
    if annotation is not None and annotation.source_sha256 != result_artifact.sha256:
        raise AnnotationServiceError("RESULT JSON changed since standard answer was created", 409)

    fields, field_index = _field_index(source_data)
    unknown = set(values) - set(field_index)
    if unknown:
        raise AnnotationServiceError(
            "Cannot add or edit unknown fields: " + ", ".join(sorted(unknown)), 422
        )
    active_data = source_data
    previous_bytes: bytes | None = None
    answer_path: Path | None = None
    relative_path = _answer_relative_path(item, source, bill)
    parent, answer_path = _ensure_answer_parent(relative_path)
    if annotation is not None:
        try:
            existing_answer_path = _workspace_file(annotation.answer_relative_path)
        except (OSError, AnnotationServiceError) as exc:
            raise AnnotationServiceError("Existing standard answer is missing or unsafe", 409) from exc
        if _hash_file(existing_answer_path) != annotation.answer_sha256:
            raise AnnotationServiceError("Existing standard answer hash mismatch", 409)
        try:
            active_data = json.loads(existing_answer_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AnnotationServiceError("Existing standard answer cannot be parsed", 409) from exc
        if not isinstance(active_data, dict):
            raise AnnotationServiceError("Existing standard answer root must be an object", 409)
        previous_bytes = existing_answer_path.read_bytes()
        relative_path = annotation.answer_relative_path
        answer_path = existing_answer_path
    else:
        if answer_path.exists():
            raise AnnotationServiceError(
                "A standard-answer file already exists without a database index; manual reconciliation is required",
                409,
            )

    _current_fields, active_index = _field_index(active_data)
    active_unknown = set(values) - set(active_index)
    if active_unknown:
        raise AnnotationServiceError("Standard answer field identities differ from RESULT JSON", 409)
    for key, value in values.items():
        try:
            json.dumps(value, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise AnnotationServiceError(f"Field '{key}' is not valid JSON data") from exc
        active_index[key]["value"] = value

    next_version = current_version + 1
    row_id_map = _apply_table_edits(
        db, bill, item, _task, source_data, active_data,
        table_edits or (), next_version,
    )
    payload = (json.dumps(active_data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    new_hash = hashlib.sha256(payload).hexdigest()
    _atomic_write(answer_path, payload)
    now = datetime.now(timezone.utc).isoformat()
    try:
        if annotation is None:
            annotation = BillAnnotation(
                bill_id=bill.id, answer_relative_path=relative_path,
                source_sha256=result_artifact.sha256, answer_sha256=new_hash,
                version=next_version, saved_at=now,
            )
            db.add(annotation)
        else:
            annotation.answer_sha256 = new_hash
            annotation.version = next_version
            annotation.saved_at = now
        bill.annotation_state = "ANNOTATED"
        db.commit()
    except Exception:
        db.rollback()
        try:
            if previous_bytes is None:
                answer_path.unlink(missing_ok=True)
            else:
                _atomic_write(answer_path, previous_bytes)
        except OSError:
            # Do not claim success; recovery is manual if both DB and file rollback fail.
            pass
        raise
    return {
        "bill_id": bill.id, "annotation_state": "ANNOTATED",
        "version": next_version, "answer_relative_path": relative_path,
        "answer_sha256": new_hash, "saved_at": now,
        "row_id_map": row_id_map,
    }


def create_demo_annotation_data(db: Session) -> dict:
    """Create an explicit, idempotent synthetic annotation sample in C workspace."""
    from app.modules.data_source.demo_fixtures import PNG
    from app.models.phase2 import Dataset
    demo_png = PNG

    sample_date = date.today().isoformat()
    dataset_name = "C_PLATFORM_ANNOTATION_DEMO"
    dataset = db.scalar(select(Dataset).where(Dataset.name == dataset_name))
    if dataset is None:
        dataset = Dataset(name=dataset_name, source_root="annotation_demo")
        db.add(dataset)
        db.flush()

    source_relative = f"annotation_demo/{sample_date}/claim.pdf"
    source_bytes = b"%PDF-1.4\n% Synthetic C platform annotation fixture only\n%%EOF\n"
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    source = db.scalar(select(SourceFile).where(
        SourceFile.dataset_id == dataset.id,
        SourceFile.relative_path == source_relative,
    ))
    if source is None:
        source = SourceFile(
            dataset_id=dataset.id, relative_path=source_relative,
            size=len(source_bytes), sha256=source_hash,
        )
        db.add(source)
        db.flush()

    _source_parent, source_local = _ensure_answer_parent(
        f"staging/source_files/annotation_demo/{sample_date}/claim.pdf"
    )
    if source_local.exists():
        if not source_local.is_file() or source_local.is_symlink() or source_local.read_bytes() != source_bytes:
            raise AnnotationServiceError("Existing synthetic source fixture differs; refusing to overwrite", 409)
    else:
        with source_local.open("xb") as stream:
            stream.write(source_bytes)

    task = db.scalar(select(RecognitionTask).where(
        RecognitionTask.dataset_id == dataset.id,
        RecognitionTask.recognition_date == sample_date,
        RecognitionTask.mode == "MOCK",
    ).order_by(RecognitionTask.created_at.desc()))
    if task is None:
        task = RecognitionTask(
            dataset_id=dataset.id, recognition_date=sample_date,
            status="MOCK_COMPLETED", mode="MOCK",
        )
        db.add(task)
        db.flush()
    item = db.scalar(select(RecognitionItem).where(
        RecognitionItem.source_file_id == source.id,
        RecognitionItem.recognition_date == sample_date,
    ))
    if item is None:
        item = RecognitionItem(
            task_id=task.id, source_file_id=source.id,
            recognition_date=sample_date, status="MOCK_COMPLETED",
            source_hash=source_hash,
        )
        db.add(item)
        db.flush()

    demo_json = {
        "metadata": {"fixture": "synthetic", "schema_note": "not a customer RESULT JSON"},
        "fields": [
            {"id": "demo-name", "name": "氏名", "value": "山田太郎", "confidence": 0.98},
            {"id": "demo-number", "name": "請求番号", "value": "00123", "confidence": 0.94},
            {"name": "医療機関名", "value": "サンプル病院", "confidence": 0.91},
        ],
        "table_list": [
            {"tableName": "診療明細", "table_fields": [
                {"rowId": "R001", "診療日": "2026-11-01", "金額": "1200"},
                {"rowId": "R002", "診療日": "2026-11-02", "金額": "800"},
            ]},
        ],
    }
    files = [
        (f"staging/annotation_demo/{sample_date}/claim_D1.png", "PREPROCESSED_IMAGE", demo_png),
        (f"exports/annotation_demo/{sample_date}/claim_D1.json", "RESULT_JSON",
         (json.dumps(demo_json, ensure_ascii=False, indent=2) + "\n").encode("utf-8")),
        (f"staging/annotation_demo/{sample_date}/claim_D2.png", "PREPROCESSED_IMAGE", demo_png),
    ]
    for relative_path, _kind, payload in files:
        normalized = _normalize_relative(relative_path)
        root = WORKSPACE.resolve()
        target = root.joinpath(*PurePosixPath(normalized).parts)
        current = root
        for part in PurePosixPath(normalized).parts[:-1]:
            current = current / part
            if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
                raise AnnotationServiceError("Demo workspace path contains a symlink/junction", 403)
            current.mkdir(exist_ok=True)
        if target.exists():
            if not target.is_file() or target.is_symlink() or target.read_bytes() != payload:
                raise AnnotationServiceError(
                    f"Existing demo fixture differs; refusing to overwrite: {normalized}", 409
                )
        else:
            with target.open("xb") as stream:
                stream.write(payload)

    classified = db.scalar(select(Bill).where(
        Bill.item_id == item.id, Bill.stem == "claim_D1"
    ))
    if classified is None:
        classified = Bill(
            item_id=item.id, stem="claim_D1", bill_type="HG02-001",
            classification_state="CLASSIFIED", annotation_state="UNANNOTATED",
            ready=1, is_mock=1,
        )
        db.add(classified)
        db.flush()
    unclassified = db.scalar(select(Bill).where(
        Bill.item_id == item.id, Bill.stem == "claim_D2"
    ))
    if unclassified is None:
        unclassified = Bill(
            item_id=item.id, stem="claim_D2", bill_type=None,
            classification_state="UNCLASSIFIED", annotation_state="NOT_REQUIRED",
            ready=0, is_mock=1,
        )
        db.add(unclassified)
        db.flush()

    artifact_specs = [
        (classified, "PREPROCESSED_IMAGE", files[0][0], files[0][2]),
        (classified, "RESULT_JSON", files[1][0], files[1][2]),
        (unclassified, "PREPROCESSED_IMAGE", files[2][0], files[2][2]),
    ]
    for bill, kind, relative_path, payload in artifact_specs:
        normalized = _normalize_relative(relative_path)
        existing = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == bill.id,
            BillArtifactFile.kind == kind,
            BillArtifactFile.relative_path == normalized,
        ))
        if existing is None:
            digest = hashlib.sha256(payload).hexdigest()
            conflict = db.scalar(select(BillArtifactFile).where(
                BillArtifactFile.kind == kind,
                BillArtifactFile.relative_path == normalized,
            ))
            if conflict is not None:
                raise AnnotationServiceError("Demo artifact path is already linked elsewhere", 409)
            db.add(BillArtifactFile(
                bill_id=bill.id, kind=kind, relative_path=normalized,
                sha256=digest, size=len(payload),
            ))

    db.commit()
    return {
        "dataset_id": dataset.id, "task_id": task.id, "item_id": item.id,
        "bill_ids": [classified.id, unclassified.id], "bill_count": 2,
        "recognition_date": sample_date, "mode": "MOCK",
        "external_calls": 0, "customer_data_access": False,
    }
