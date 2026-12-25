"""Evaluation orchestration, immutable snapshots and offline HTML reports."""
from __future__ import annotations

from datetime import date, datetime, timezone
from html import escape
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any
from uuid import uuid4
import hashlib
import json
import os
import tempfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import ROOT, WORKSPACE as DEFAULT_WORKSPACE
from app.models.phase2 import (
    Bill, BillAnnotation, BillArtifactFile, BillTableRowRelation,
    EvaluationRun, EvaluationConfig, RecognitionException, RecognitionItem, SourceFile,
)
from app.modules.annotation import service as annotation_service
from app.modules.evaluation.engine import EvaluationError, evaluate_json, _metrics, _counts, _field_map, _table_map
from app.modules.evaluation.system_review import evaluate_system_review, simulate_thresholds
from app.modules.evaluation.excel_export import build_evaluation_workbook
from app.modules.evaluation.comparison import build_comparison, comparison_reasons, build_trend_point
from app.modules.evaluation import split_reports

WORKSPACE = DEFAULT_WORKSPACE
RULE_VERSION = "3.6.0"


class EvaluationServiceError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _workspace_file(relative: str) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise EvaluationServiceError("Artifact path is empty", 409)
    value = relative.replace("\\", "/")
    posix = PurePosixPath(value)
    win = PureWindowsPath(value)
    if posix.is_absolute() or win.is_absolute() or win.drive or any(
        part in {"", ".", ".."} for part in posix.parts
    ):
        raise EvaluationServiceError("Artifact path is unsafe", 403)
    root = annotation_service._io_path(WORKSPACE.resolve())
    current = root
    for part in posix.parts:
        current = current / part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise EvaluationServiceError("Artifact path contains symlink/junction", 403)
    try:
        resolved = annotation_service._io_path(current.resolve(strict=True))
    except OSError as exc:
        raise EvaluationServiceError("Artifact file is missing", 409) from exc
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise EvaluationServiceError("Artifact is outside workspace or not a file", 403)
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(relative: str, expected_hash: str, label: str) -> dict[str, Any]:
    try:
        path = _workspace_file(relative)
    except EvaluationServiceError as exc:
        raise EvaluationServiceError(f"{label}: {exc}", exc.status_code) from exc
    actual_hash = _sha256(path)
    if actual_hash != expected_hash:
        raise EvaluationServiceError(f"{label} hash mismatch; evaluation is blocked", 409)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EvaluationServiceError(f"{label} JSON cannot be parsed", 409) from exc
    if not isinstance(data, dict):
        raise EvaluationServiceError(f"{label} JSON root must be an object", 409)
    return data


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    root = WORKSPACE.resolve()
    if not path.parent.resolve().is_relative_to(root):
        raise EvaluationServiceError("Report path escaped workspace", 403)
    fd, temp_name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _ensure_report_ivs_font() -> None:
    source = ROOT / "frontend" / "public" / "fonts"
    destination = WORKSPACE / "reports" / "fonts"
    for path in (destination.parent, destination):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise EvaluationServiceError("Report font path is unsafe", 403)
    for name in ("NotoSansCJKjp-Regular.otf", "OFL.txt"):
        target = destination / name
        if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
            raise EvaluationServiceError("Report font path is unsafe", 403)
        if not target.exists():
            _atomic_write(target, (source / name).read_bytes())


def _bill_rows(db: Session, recognition_date: str, bill_ids: list[str] | None):
    query = (
        select(Bill, RecognitionItem, SourceFile)
        .join(RecognitionItem, Bill.item_id == RecognitionItem.id)
        .join(SourceFile, RecognitionItem.source_file_id == SourceFile.id)
        .where(RecognitionItem.recognition_date == recognition_date)
    )
    if bill_ids is not None:
        query = query.where(Bill.id.in_(bill_ids))
    return db.execute(query.order_by(SourceFile.relative_path, Bill.stem)).all()


def _validate_row_relations(
    db: Session, bill_id: str, source_data: dict[str, Any], answer_data: dict[str, Any],
) -> list[dict[str, Any]]:
    source_specs = annotation_service._table_specs(source_data)
    answer_specs = annotation_service._table_specs(answer_data)
    if len(source_specs) != len(answer_specs):
        raise EvaluationServiceError("ROW_MAPPING_INVALID: table count changed", 409)
    all_relations: list[dict[str, Any]] = []
    for source_spec, answer_spec in zip(source_specs, answer_specs):
        key = source_spec["table_key"]
        if key != answer_spec["table_key"] or (
            answer_spec["rows"] and source_spec["columns"] != answer_spec["columns"]
        ):
            raise EvaluationServiceError(f"ROW_MAPPING_INVALID: table schema changed for {key}", 409)
        source_rows = source_spec["rows"]
        answer_rows = answer_spec["rows"]
        if not source_rows:
            raise EvaluationServiceError(f"TABLE_ZERO_ROWS: {key}", 409)
        if not source_spec["columns"]:
            raise EvaluationServiceError(f"JSON_SCHEMA_INVALID: {key} has no columns", 409)
        relations = list(db.scalars(select(BillTableRowRelation).where(
            BillTableRowRelation.bill_id == bill_id,
            BillTableRowRelation.table_key == key,
        ).order_by(BillTableRowRelation.created_at, BillTableRowRelation.row_key)))
        if not relations:
            raise EvaluationServiceError(f"ROW_MAPPING_INVALID: no persisted row relations for {key}", 409)
        try:
            annotation_service._validate_persisted_relations(
                key, relations, source_rows, answer_rows
            )
        except annotation_service.AnnotationServiceError as exc:
            raise EvaluationServiceError(str(exc), 409) from exc
        original_indexes = sorted(
            rel.source_row_index for rel in relations if rel.row_kind == "ORIGINAL"
        )
        if original_indexes != list(range(len(source_rows))):
            raise EvaluationServiceError(f"ROW_MAPPING_INVALID: source rows are not fully mapped for {key}", 409)
        for rel in relations:
            all_relations.append({
                "table_key": rel.table_key, "row_key": rel.row_key,
                "row_kind": rel.row_kind, "source_row_index": rel.source_row_index,
                "source_row_id": rel.source_row_id,
                "source_row_sha256": rel.source_row_sha256,
                "answer_row_index": rel.answer_row_index,
                "answer_row_sha256": rel.answer_row_sha256, "status": rel.status,
            })
    return all_relations


def _new_system_bucket() -> dict[str, Any]:
    return {
        "counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 0},
        "candidate_samples": 0, "missing_flag_count": 0,
        "null_flag_count": 0, "invalid_flag_count": 0,
    }


def _add_system_detail(bucket: dict[str, Any], detail: dict[str, Any]) -> None:
    bucket["candidate_samples"] += 1
    category = detail.get("bucket")
    if category in bucket["counts"]:
        bucket["counts"][category] += 1
    elif detail.get("flag_status") == "MISSING":
        bucket["missing_flag_count"] += 1
    elif detail.get("flag_status") == "NULL":
        bucket["null_flag_count"] += 1
    elif detail.get("flag_status") == "INVALID":
        bucket["invalid_flag_count"] += 1


def _new_marker_total() -> dict[str, int]:
    return {"candidate_count": 0, "true_count": 0, "false_count": 0,
            "missing_count": 0, "null_count": 0, "invalid_count": 0}


def _merge_marker_total(target: dict[str, int], source: dict[str, Any]) -> None:
    for key in target:
        target[key] += int(source.get(key, 0))


def _marker_total_summary(bucket: dict[str, int]) -> dict[str, Any]:
    valid = bucket["true_count"] + bucket["false_count"]
    candidates = bucket["candidate_count"]
    return {**bucket, "valid_count": valid,
            "coverage": valid / candidates if candidates else None}


def _aggregate_results(bill_results: list[dict[str, Any]]) -> dict[str, Any]:
    total = _counts()
    row_totals = {"matched": 0, "added": 0, "deleted": 0, "cancelled": 0, "source_rows": 0, "answer_rows": 0}
    field_totals: dict[str, dict[str, Any]] = {}
    column_totals: dict[str, dict[str, Any]] = {}
    system_counts = {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    system_field_totals: dict[str, dict[str, Any]] = {}
    system_column_totals: dict[str, dict[str, Any]] = {}
    system_bill_type_totals: dict[str, dict[str, Any]] = {}
    system_marker_totals = {key: _new_marker_total() for key in ("overall", "ordinary_fields", "table_cells")}
    system_missing = system_nulls = system_invalid = system_candidates = 0
    fully_correct = 0
    for item in bill_results:
        result = item["evaluation"]
        system = result.get("system_review", {})
        for key, value in system.get("counts", {}).items():
            if key in system_counts:
                system_counts[key] += int(value)
        system_missing += int(system.get("missing_flag_count", 0))
        system_nulls += int(system.get("null_flag_count", 0))
        system_invalid += int(system.get("invalid_flag_count", 0))
        system_candidates += int(system.get("candidate_samples", 0))
        bill_type = item.get("bill_type")
        type_key = str(bill_type or "__UNKNOWN__")
        type_entry = system_bill_type_totals.setdefault(type_key, {
            "bill_type": bill_type, "bill_count": 0, "overall": _new_system_bucket(),
            "ordinary_fields": _new_system_bucket(), "table_cells": _new_system_bucket(),
            "marker_distribution": {key: _new_marker_total() for key in ("overall", "ordinary_fields", "table_cells")},
        })
        type_entry["bill_count"] += 1
        marker_distribution = system.get("marker_distribution", {})
        for dimension in ("overall", "ordinary_fields", "table_cells"):
            distribution = marker_distribution.get(dimension, {})
            _merge_marker_total(type_entry["marker_distribution"][dimension], distribution)
            _merge_marker_total(system_marker_totals[dimension], distribution)
        for detail in system.get("details", []):
            _add_system_detail(type_entry["overall"], detail)
            dimension_bucket = "ordinary_fields" if detail.get("dimension") == "field" else "table_cells"
            _add_system_detail(type_entry[dimension_bucket], detail)
            if detail.get("dimension") == "field":
                dimension_key = (item["bill_type"] or "") + "|" + str(detail.get("key"))
                target = system_field_totals
                metadata = {"bill_type": item["bill_type"], "field_key": detail.get("key"),
                            "name": detail.get("name") or detail.get("key")}
            elif detail.get("dimension") == "table_cell":
                dimension_key = (item["bill_type"] or "") + "|" + str(detail.get("table_key")) + "|" + str(detail.get("column"))
                target = system_column_totals
                metadata = {"bill_type": item["bill_type"], "table": detail.get("table_name") or detail.get("table_key"),
                            "table_key": detail.get("table_key"), "column": detail.get("column")}
            else:
                continue
            entry = target.setdefault(dimension_key, {
                **metadata, "counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 0},
                "candidate_samples": 0, "missing_flag_count": 0, "null_flag_count": 0, "invalid_flag_count": 0,
            })
            _add_system_detail(entry, detail)
        for key, value in result["metrics"]["counts"].items():
            total[key] += value
        rm = result["row_metrics"]
        for key, metric_key in (("matched", "matched_rows"), ("added", "added_rows"),
                                ("deleted", "deleted_rows"), ("cancelled", "cancelled_rows"),
                                ("source_rows", "source_rows"), ("answer_rows", "answer_rows")):
            row_totals[key] += int(rm.get(metric_key, 0))
        if all(result["metrics"]["counts"][k] == 0 for k in ("W", "M", "E")) and rm["added_rows"] == 0 and rm["deleted_rows"] == 0:
            fully_correct += 1
        for field in result["ordinary_fields"]:
            key = (item["bill_type"] or "") + "|" + field["field_key"]
            entry = field_totals.setdefault(key, {
                "bill_type": item["bill_type"], "field_key": field["field_key"],
                "name": field["name"], **_counts(),
            })
            entry[field["result"]] += 1
        for table in result["tables"]:
            for column in table["column_metrics"]:
                key = (item["bill_type"] or "") + "|" + table["table_name"] + "/" + column["column"]
                entry = column_totals.setdefault(key, {
                    "bill_type": item["bill_type"], "table": table["table_name"],
                    "column": column["column"], **_counts(),
                })
                for count_key, count_value in column["counts"].items():
                    entry[count_key] += count_value
    # Coverage warnings are data-completeness signals, not product defect tickets.
    coverage_threshold = 0.95
    coverage_warnings: list[dict[str, Any]] = []
    for item in bill_results:
        distribution = item["evaluation"].get("system_review", {}).get("marker_distribution", {})
        low_dimensions = []
        for dimension in ("overall", "ordinary_fields", "table_cells"):
            metric = distribution.get(dimension, {})
            coverage = metric.get("coverage")
            if coverage is not None and coverage < coverage_threshold:
                low_dimensions.append({
                    "dimension": dimension, "coverage": coverage,
                    "candidate_count": metric.get("candidate_count", 0),
                    "valid_count": metric.get("valid_count", 0),
                    "true_count": metric.get("true_count", 0),
                    "false_count": metric.get("false_count", 0),
                    "missing_count": metric.get("missing_count", 0),
                    "null_count": metric.get("null_count", 0),
                    "invalid_count": metric.get("invalid_count", 0),
                })
        if low_dimensions:
            coverage_warnings.append({
                "warning_type": "DATA_COMPLETENESS",
                "is_product_defect": False,
                "bill_id": item["bill_id"], "bill_type": item["bill_type"],
                "stem": item["stem"], "dimensions": low_dimensions,
            })

    field_rankings = []
    for entry in system_field_totals.values():
        metrics = _system_review_summary(
            entry["counts"], entry["missing_flag_count"], entry["null_flag_count"],
            entry["invalid_flag_count"], entry["candidate_samples"],
        )
        if metrics["valid_samples"] == 0:
            continue
        tp, fp, fn, tn = (entry["counts"][key] for key in ("TP", "FP", "FN", "TN"))
        if tp + fp + fn == 0:
            continue
        field_rankings.append({
            "bill_type": entry["bill_type"], "field_key": entry["field_key"],
            "name": entry["name"], "review_trigger_count": tp + fp,
            "miss_count": fn, "false_alarm_count": fp,
            "system_intervention_rate": metrics["system_intervention_rate"],
            "miss_rate": metrics["miss_rate"], "coverage": metrics["coverage"],
            "candidate_samples": metrics["candidate_samples"],
            "valid_samples": metrics["valid_samples"],
            "counts": dict(entry["counts"]),
        })
    column_rankings = []
    for entry in system_column_totals.values():
        metrics = _system_review_summary(
            entry["counts"], entry["missing_flag_count"], entry["null_flag_count"],
            entry["invalid_flag_count"], entry["candidate_samples"],
        )
        if metrics["valid_samples"] == 0:
            continue
        tp, fp, fn, tn = (entry["counts"][key] for key in ("TP", "FP", "FN", "TN"))
        if tp + fp + fn == 0:
            continue
        column_rankings.append({
            "bill_type": entry["bill_type"], "table": entry["table"],
            "column": entry["column"], "review_trigger_count": tp + fp,
            "miss_count": fn, "false_alarm_count": fp,
            "system_intervention_rate": metrics["system_intervention_rate"],
            "miss_rate": metrics["miss_rate"], "coverage": metrics["coverage"],
            "candidate_samples": metrics["candidate_samples"],
            "valid_samples": metrics["valid_samples"], "counts": dict(entry["counts"]),
        })
    def ranking_key(x: dict[str, Any]) -> tuple:
        return (-x["review_trigger_count"], -x["miss_count"],
                -(x["system_intervention_rate"] or 0), str(x["bill_type"]),
                str(x.get("name") or x.get("column")))
    field_rankings.sort(key=ranking_key)
    column_rankings.sort(key=ranking_key)
    field_rankings = [{"rank": index, **entry} for index, entry in enumerate(field_rankings[:10], 1)]
    column_rankings = [{"rank": index, **entry} for index, entry in enumerate(column_rankings[:10], 1)]

    evaluated = len(bill_results)
    source_rows = row_totals["source_rows"]
    answer_rows = row_totals["answer_rows"]
    row_all = row_totals["matched"] + row_totals["added"] + row_totals["deleted"]
    return {
        "evaluated_bills": evaluated, "fully_correct_bills": fully_correct,
        "bill_exact_accuracy": fully_correct / evaluated if evaluated else None,
        "metrics": _metrics(total), "row_metrics": {
            "matched_rows": row_totals["matched"], "added_rows": row_totals["added"],
            "deleted_rows": row_totals["deleted"], "cancelled_rows": row_totals["cancelled"],
            "source_rows": source_rows, "answer_rows": answer_rows,
            "row_detection_rate": row_totals["matched"] / answer_rows if answer_rows else None,
            "missing_row_rate": row_totals["added"] / answer_rows if answer_rows else None,
            "extra_row_rate": row_totals["deleted"] / source_rows if source_rows else None,
            "row_exact_accuracy": sum(
                1 for item in bill_results for table in item["evaluation"]["tables"]
                for row in table.get("rows", [])
                if row["row_status"] == "MATCHED" and all(v in {"C", "Z"} for v in row["cells"].values())
            ) / row_all if row_all else None,
        },
        "ordinary_field_metrics": [
            {"bill_type": x["bill_type"], "field_key": x["field_key"], "name": x["name"],
             **_metrics({k: x[k] for k in ("C", "W", "M", "E", "Z")})}
            for x in field_totals.values()
        ],
        "table_column_metrics": [
            {"bill_type": x["bill_type"], "table": x["table"], "column": x["column"],
             **_metrics({k: x[k] for k in ("C", "W", "M", "E", "Z")})}
            for x in column_totals.values()
        ],
        "confidence_thresholds": simulate_thresholds([
            detail for bill in bill_results
            for detail in bill["evaluation"].get("system_review", {}).get("details", [])
        ]),
        "system_review_metrics": _system_review_summary(
            system_counts, system_missing, system_nulls, system_invalid, system_candidates,
        ),
        "system_review_marker_distribution": {
            key: _marker_total_summary(value) for key, value in system_marker_totals.items()
        },
        "system_review_coverage_threshold": coverage_threshold,
        "system_review_coverage_warnings": coverage_warnings,
        "system_review_field_rankings": field_rankings,
        "system_review_column_rankings": column_rankings,
        "system_review_bill_type_metrics": [
            {
                "rank": rank, "bill_type": x["bill_type"], "bill_count": x["bill_count"],
                "marker_distribution": {key: _marker_total_summary(value) for key, value in x["marker_distribution"].items()},
                "overall": _system_review_summary(
                    x["overall"]["counts"], x["overall"]["missing_flag_count"],
                    x["overall"]["null_flag_count"], x["overall"]["invalid_flag_count"],
                    x["overall"]["candidate_samples"],
                ),
                "ordinary_fields": _system_review_summary(
                    x["ordinary_fields"]["counts"], x["ordinary_fields"]["missing_flag_count"],
                    x["ordinary_fields"]["null_flag_count"], x["ordinary_fields"]["invalid_flag_count"],
                    x["ordinary_fields"]["candidate_samples"],
                ),
                "table_cells": _system_review_summary(
                    x["table_cells"]["counts"], x["table_cells"]["missing_flag_count"],
                    x["table_cells"]["null_flag_count"], x["table_cells"]["invalid_flag_count"],
                    x["table_cells"]["candidate_samples"],
                ),
            }
            for rank, x in enumerate(sorted(
                system_bill_type_totals.values(),
                key=lambda entry: (
                    -((entry["overall"]["counts"]["TP"] + entry["overall"]["counts"]["FP"]) /
                      max(1, sum(entry["overall"]["counts"].values()))),
                    -entry["bill_count"], str(entry["bill_type"]),
                ),
            ), 1)
        ],
        "system_review_field_metrics": [
            {**{k: v for k, v in x.items() if k not in {"counts", "candidate_samples", "missing_flag_count", "null_flag_count", "invalid_flag_count"}},
             **_system_review_summary(x["counts"], x["missing_flag_count"], x["null_flag_count"], x["invalid_flag_count"], x["candidate_samples"])}
            for x in system_field_totals.values()
        ],
        "system_review_column_metrics": [
            {**{k: v for k, v in x.items() if k not in {"counts", "candidate_samples", "missing_flag_count", "null_flag_count", "invalid_flag_count"}},
             **_system_review_summary(x["counts"], x["missing_flag_count"], x["null_flag_count"], x["invalid_flag_count"], x["candidate_samples"])}
            for x in system_column_totals.values()
        ],
    }


def _system_review_summary(
    counts: dict[str, int], missing: int, nulls: int, invalid: int, candidates: int,
) -> dict[str, Any]:
    tp, fp, fn, tn = (counts[k] for k in ("TP", "FP", "FN", "TN"))
    total = tp + fp + fn + tn
    return {
        "counts": dict(counts), "valid_samples": total, "candidate_samples": candidates,
        "true_flag_count": tp + fp, "false_flag_count": fn + tn,
        "missing_flag_count": missing, "null_flag_count": nulls, "invalid_flag_count": invalid,
        "coverage": total / candidates if candidates else None,
        "system_intervention_rate": (tp + fp) / total if total else None,
        "miss_rate": fn / (tp + fn) if tp + fn else None,
        "false_positive_rate": fp / (fp + tn) if fp + tn else None,
        "error_detection_rate": tp / (tp + fn) if tp + fn else None,
        "alert_precision": tp / (tp + fp) if tp + fp else None,
        "flag_source": "needReview", "semantic_status": "CONFIRMED",
    }


def _render_table_cell_rows(bill_results: list[dict[str, Any]]) -> str:
    """Render table-cell evidence from the immutable evaluation result only.

    New snapshots include cell_details. Older snapshots without them are explicitly
    marked unavailable; never substitute today's answer or invent historic values.
    """
    rendered: list[str] = []

    def shown(value: Any, *, present: bool) -> str:
        if not present:
            return "—（该侧无对应行）"
        return escape(json.dumps(value, ensure_ascii=False, allow_nan=False))

    for bill in bill_results:
        evaluation = bill.get("evaluation") or {}
        for table in evaluation.get("tables", []):
            for row in table.get("rows", []):
                details = row.get("cell_details")
                if not isinstance(details, dict):
                    # An old EvaluationRun snapshot may contain only a result code.
                    # We cannot reconstruct historic actual values from live sources.
                    rendered.append(
                        '<tr data-report-filter="table"><td>' +
                        escape(str(bill.get("bill_type") or "")) + "</td><td>" +
                        escape(str(bill.get("stem") or "")) + "</td><td>" +
                        escape(str(table.get("table_name") or "")) + "</td><td>" +
                        escape(str(row.get("row_id") or "")) + "</td><td>" +
                        escape(str(row.get("row_status") or "")) +
                        '</td><td colspan="6">旧快照未保存单元格原值；不可恢复历史识别值/标准答案</td></tr>'
                    )
                    continue
                source_index = row.get("source_row_index")
                answer_index = row.get("answer_row_index")
                status = str(row.get("row_status") or "")
                for column, cell in details.items():
                    outcome = str(cell["result"])
                    scored = bool(cell["scored"])
                    rendered.append(
                        '<tr data-report-filter="' + escape(outcome) +
                        '" data-report-kind="table-cell"><td>' +
                        escape(str(bill.get("bill_type") or "")) + "</td><td>" +
                        escape(str(bill.get("stem") or "")) + "</td><td>" +
                        escape(str(table.get("table_name") or "")) + "</td><td>" +
                        escape(str(row.get("row_id") or "")) + "</td><td>" +
                        escape(status) + "（源行：" +
                        (str(source_index + 1) if isinstance(source_index, int) else "—") +
                        " / 答案行：" +
                        (str(answer_index + 1) if isinstance(answer_index, int) else "—") +
                        "）</td><td>" + escape(str(column)) + "</td><td>" +
                        shown(cell.get("actual"), present=source_index is not None) +
                        "</td><td>" +
                        shown(cell.get("expected"), present=answer_index is not None) +
                        "</td><td>" + escape(outcome) + "</td><td>" +
                        ("计入字段分母" if scored else "不计入字段分母") +
                        "</td></tr>"
                    )
    return "".join(rendered)


def _render_html(run_id: str, recognition_date: str, summary: dict[str, Any],
                 bill_results: list[dict[str, Any]], exclusions: list[dict[str, Any]],
                 scope: dict[str, Any] | None = None) -> str:
    m = summary["metrics"]
    rm = summary["row_metrics"]
    system = summary["system_review_metrics"]
    system_counts = system["counts"]
    scope = scope or {}
    scope_label = "全部业务字段" if not scope.get("selection") else "自定义字段范围"
    if scope.get("bill_types"):
        scope_label += "；账票类型：" + "、".join(scope["bill_types"])
    if scope.get("bill_ids"):
        scope_label += f"；指定账票 {len(scope['bill_ids'])} 张"
    if scope.get("answer_set"):
        answer_set = scope["answer_set"]
        scope_label += (f"；独立标准答案集：{answer_set['name']}（{answer_set['id']}）"
                        f"；答案来源日期：{answer_set['recognition_date']}"
                        f"；目标目录：{scope.get('folder_path') or '测试集根目录'}"
                        f"；未匹配答案：{summary.get('unmatched_answers', 0)} 份"
                        f"；部分评测：{'是' if scope.get('allow_partial') else '否'}")
    def pct(value: Any) -> str:
        return "N/A" if value is None else f"{value * 100:.2f}%"
    rows = []
    for bill in bill_results:
        metrics = bill["evaluation"]["metrics"]
        counts = metrics["counts"]
        rows.append(
            "<tr><td>" + escape(bill["bill_type"] or "") + "</td><td>" +
            escape(bill["stem"]) + "</td><td>" + pct(metrics["valid_accuracy"]) +
            "</td><td>" + str(counts["C"]) + "</td><td>" + str(counts["W"]) +
            "</td><td>" + str(counts["M"]) + "</td><td>" + str(counts["E"]) + "</td></tr>"
        )
    excluded_rows = "".join(
        '<tr data-report-filter="exclusion"><td>' + escape(x["stem"]) + '</td><td>' +
        escape(x["reason"]) + '</td></tr>'
        for x in exclusions
    )
    if scope.get("answer_set"):
        excluded_rows += "".join(
            '<tr data-report-filter="exclusion"><td>' +
            escape(str(x["source_relative_path"]) + " / " + str(x["stem"])) +
            '</td><td>标准答案无对应识别账票（未参与字段精度）</td></tr>'
            for x in scope.get("unused_answers", [])
        )
    field_error_rows = []
    table_error_rows = []
    for bill in bill_results:
        for field in bill["evaluation"]["ordinary_fields"]:
            if field["result"] in {"W", "M", "E"}:
                field_error_rows.append(
                    '<tr data-report-filter="' + escape(field["result"]) + '"><td>' +
                    escape(bill["bill_type"] or "") + "</td><td>" +
                    escape(bill["stem"]) + "</td><td>" + escape(field["name"]) +
                    "</td><td>" + field["result"] + "</td><td>" +
                    escape(json.dumps(field["actual"], ensure_ascii=False)) + "</td><td>" +
                    escape(json.dumps(field["expected"], ensure_ascii=False)) + "</td></tr>"
                )
        for table in bill["evaluation"]["tables"]:
            for row in table.get("rows", []):
                if row["row_status"] != "MATCHED" or any(v in {"W", "M", "E"} for v in row["cells"].values()):
                    table_error_rows.append(
                        '<tr data-report-filter="table"><td>' + escape(bill["bill_type"] or "") + "</td><td>" +
                        escape(bill["stem"]) + "</td><td>" + escape(table["table_name"]) +
                        "</td><td>" + escape(row["row_id"]) + "</td><td>" +
                        escape(row["row_status"]) + "</td><td>" +
                        escape(", ".join(k + ":" + v for k, v in row["cells"].items())) + "</td></tr>"
                    )
    table_cell_rows = _render_table_cell_rows(bill_results)
    ordinary_results = _counts()
    table_results = _counts()
    for bill in bill_results:
        for field in bill["evaluation"]["ordinary_fields"]:
            ordinary_results[field["result"]] += 1
        for table in bill["evaluation"]["tables"]:
            for column in table.get("column_metrics", []):
                for key, count in column["counts"].items():
                    table_results[key] += count
    ordinary_metrics = _metrics(ordinary_results)
    table_metrics = _metrics(table_results)
    marker_distribution = summary["system_review_marker_distribution"]
    marker_distribution = {key: marker_distribution.get(key, {"coverage": None, "valid_count": 0, "candidate_count": 0}) for key in ("ordinary_fields", "table_cells")}
    candidate_count = summary.get("candidate_bills", len(bill_results))
    excluded_count = summary.get("excluded_bills", len(exclusions))
    distinct_types = {str(bill.get("bill_type")) for bill in bill_results if bill.get("bill_type")}
    classification_note = ("本报告账票类型直接取自评测时数据库快照，不按文件名重新推断。当前所有账票均为同一类型，请先核实识别阶段或人工分类配置。" if len(distinct_types) == 1 and len(bill_results) > 1 else "账票类型基于评测时已确认的分类快照，报表不会按文件名自动更改类型。")
    missing_match_count = sum(1 for item in exclusions if "匹配" in str(item.get("reason", "")) or "标准答案" in str(item.get("reason", "")))
    column_rows = "".join(
        "<tr><td>" + escape(x.get("bill_type") or "") + "</td><td>" +
        escape(x["table"]) + "</td><td>" + escape(x["column"]) + "</td><td>" +
        pct(x["valid_accuracy"]) + "</td><td>" +
        " / ".join(str(x["counts"][k]) for k in ("C", "W", "M", "E", "Z")) + "</td></tr>"
        for x in summary["table_column_metrics"]
    )
    system_type_rows = "".join(
        "<tr><td>" + str(x["rank"]) + "</td><td>" + escape(x.get("bill_type") or "UNKNOWN") + "</td><td>" + str(x["bill_count"]) + "</td><td>" +
        " / ".join(str(x["overall"]["counts"][k]) for k in ("TP", "FP", "FN", "TN")) + "</td><td>" +
        pct(x["overall"]["system_intervention_rate"]) + "</td><td>" + pct(x["overall"]["miss_rate"]) + "</td><td>" +
        pct(x["marker_distribution"]["overall"]["coverage"]) + "</td><td>" +
        pct(x["marker_distribution"]["ordinary_fields"]["coverage"]) + "</td><td>" +
        pct(x["marker_distribution"]["table_cells"]["coverage"]) + "</td><td>" +
        str(x["marker_distribution"]["overall"]["true_count"]) + " / " +
        str(x["marker_distribution"]["overall"]["false_count"]) + "</td><td>" +
        str(x["marker_distribution"]["overall"]["missing_count"]) + " / " +
        str(x["marker_distribution"]["overall"]["null_count"]) + " / " +
        str(x["marker_distribution"]["overall"]["invalid_count"]) + "</td></tr>"
        for x in summary["system_review_bill_type_metrics"]
    )
    system_field_rows = "".join(
        "<tr><td>" + escape(x.get("bill_type") or "") + "</td><td>" + escape(x["name"]) + "</td><td>" +
        " / ".join(str(x["counts"][k]) for k in ("TP", "FP", "FN", "TN")) + "</td><td>" +
        pct(x["system_intervention_rate"]) + "</td><td>" + pct(x["miss_rate"]) + "</td><td>" +
        pct(x["coverage"]) + "</td></tr>" for x in summary["system_review_field_metrics"]
    )
    system_ranking_rows = "".join(
        "<tr><td>" + str(x["rank"]) + "</td><td>" + escape(x.get("bill_type") or "") + "</td><td>" +
        escape(x["name"]) + "</td><td>" + str(x["review_trigger_count"]) + "</td><td>" +
        str(x["miss_count"]) + "</td><td>" + pct(x["system_intervention_rate"]) + "</td><td>" +
        pct(x["miss_rate"]) + "</td><td>" + pct(x["coverage"]) + "</td></tr>"
        for x in summary["system_review_field_rankings"]
    )
    system_column_ranking_rows = "".join(
        "<tr><td>" + str(x["rank"]) + "</td><td>" + escape(x.get("bill_type") or "") + "</td><td>" +
        escape(str(x["table"])) + "</td><td>" + escape(str(x["column"])) + "</td><td>" +
        str(x["review_trigger_count"]) + "</td><td>" + str(x["miss_count"]) + "</td><td>" +
        pct(x["system_intervention_rate"]) + "</td><td>" + pct(x["miss_rate"]) + "</td><td>" +
        pct(x["coverage"]) + "</td></tr>"
        for x in summary.get("system_review_column_rankings", [])
    )
    system_coverage_warning_rows = "".join(
        "<tr><td>" + escape(x.get("bill_type") or "UNKNOWN") + "</td><td>" +
        escape(x["stem"]) + "</td><td>" + escape("、".join(d["dimension"] for d in x["dimensions"])) +
        "</td><td>" + escape("；".join(
            d["dimension"] + " " + pct(d["coverage"]) + " (" + str(d["valid_count"]) +
            "/" + str(d["candidate_count"]) + ")" for d in x["dimensions"]
        )) + "</td></tr>"
        for x in summary["system_review_coverage_warnings"]
    )
    system_column_rows = "".join(
        "<tr><td>" + escape(x.get("bill_type") or "") + "</td><td>" + escape(x["table"]) + "</td><td>" +
        escape(x["column"]) + "</td><td>" + " / ".join(str(x["counts"][k]) for k in ("TP", "FP", "FN", "TN")) +
        "</td><td>" + pct(x["system_intervention_rate"]) + "</td><td>" + pct(x["miss_rate"]) +
        "</td><td>" + pct(x["coverage"]) + "</td></tr>" for x in summary["system_review_column_metrics"]
    )
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>IDP 精度评测报告</title>
<style>
{split_reports.REPORT_IVS_CSS if split_reports.contains_ivs(json.dumps(bill_results, ensure_ascii=False)) else ''}
body{{font-family:'Meiryo UI','Yu Gothic',sans-serif;margin:20px;color:#222;line-height:1.5}}
h1{{font-size:22px}}h2{{font-size:18px;border-bottom:3px solid #1f4e9c;padding-bottom:5px;margin-top:28px}}
h3{{font-size:15px;margin-top:22px}}table{{border-collapse:collapse;font-size:12px;width:100%;margin:10px 0 22px}}
th,td{{border:1px solid #c8d0e0;padding:5px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}}
th{{background:#eef2fa;position:sticky;top:0}}.ng{{background:#fde8e8}}.warn{{background:#fff3cd}}
.ok{{background:#e7f4e4}}.norm{{color:#1b4f9c;background:#f3f7ff}}.mute{{color:#777}}
.small{{font-size:11px;color:#777}}
.value-list{{margin:0;padding-left:18px}}.value-list li{{margin:2px 0}}
.table-wrap{{overflow-x:auto}}.comparison-table{{min-width:1200px;width:max-content}}.comparison-table td{{min-width:70px}}

main{{max-width:1480px;margin:0 auto}}.meta{{font-size:12px;color:#667085}}
h1{{font-size:26px;letter-spacing:-.02em;margin-bottom:8px}}h2{{border-bottom:1px solid #e5e7eb;margin-top:36px;padding-bottom:10px}}h3{{margin-top:28px}}
html{{scroll-behavior:smooth}}body{{background:#f9fafb;color:#17212f;margin:0;padding:24px}}
main{{background:#fff;border:1px solid #e5e7eb;border-radius:14px;padding:26px 32px;box-shadow:0 2px 14px #10182808}}
.cards{{border:none;gap:12px;margin:16px 0 24px}}.card{{background:#f8fafc;border:1px solid #e5e7eb;border-radius:9px;padding:12px 16px;font-size:13px;color:#475467}}.value{{font-size:24px;color:#17212f}}
table{{font-size:12px;line-height:1.55}}th{{background:#f8fafc;color:#344054}}th,td{{border-color:#e4e7ec;padding:8px 10px}}tbody tr:hover{{background:#f8fafc}}
.report-controls{{position:sticky;top:0;background:#fff;border:1px solid #e5e7eb;border-radius:8px;z-index:10;padding:10px 12px;gap:10px}}
.report-nav{{display:flex;gap:8px;flex-wrap:wrap;margin:14px 0 18px}}.report-nav a{{font-size:12px;color:#344054;padding:6px 9px;text-decoration:none;border-radius:7px;border:1px solid #e5e7eb}}.report-nav a:hover{{background:#eef2f7}}
.warn-note{{background:#fff8eb;border-left:3px solid #d97706;padding:10px 14px;color:#92400e}}
.report-section{{scroll-margin-top:95px}}.report-section.collapsed>:not(h2){{display:none}}
.section-toggle{{cursor:pointer;float:right;background:white;border:1px solid #e5e7eb;border-radius:6px;padding:4px 10px;color:#475467;font-size:12px}}
@media(max-width:700px){{body{{padding:8px}}main{{padding:14px}}.cards{{grid-template-columns:repeat(2,minmax(0,1fr))}}.report-controls{{position:static}}}}
@media print{{body{{background:white;padding:0}}main{{border:0;box-shadow:none}}.report-controls,.report-nav,.section-toggle{{display:none}}.report-section.collapsed>:not(h2){{display:block}}}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin:16px 0 24px;border:0}}
.card{{background:#f8fafc;border:1px solid #e5e7eb;border-radius:9px;padding:12px 16px;font-size:13px}}.value{{font-size:24px;font-weight:bold;color:#17212f;margin-top:5px}}
.report-controls{{display:flex;flex-wrap:wrap;gap:10px;padding:10px 12px;align-items:center;font-size:12px}}.report-controls input,.report-controls select{{padding:6px 9px;border:1px solid #d0d5dd;border-radius:6px;background:white;font:inherit}}.report-controls label{{font-size:12px}}tr[hidden]{{display:none}}
tr[data-report-filter="W"],tr[data-report-filter="M"],tr[data-report-filter="E"],tr[data-report-filter="table"]{{background:#fde8e8}}tr[data-report-filter="exclusion"]{{background:#fff3cd}}tr[data-report-filter="C"]{{background:#e7f4e4}}
#table-cell-comparison td:nth-child(7),#table-cell-comparison td:nth-child(8){{color:#1b4f9c}}#table-cell-comparison{{min-width:1000px}}
</style></head><body><main><h1>IDP 精度评测报告</h1>
<div class="report-controls" role="search" aria-label="报告明细筛选">
<label for="report-search">账票/字段/内容搜索</label><input id="report-search" type="search" placeholder="输入关键字">
<label for="report-result-filter">错误类型</label><select id="report-result-filter"><option value="">全部</option><option value="W">内容错误 W</option><option value="M">漏识别 M</option><option value="E">多识别 E</option><option value="table">表格行异常</option><option value="exclusion">排除账票</option></select>
<label for="report-sort">排序</label><select id="report-sort"><option value="original">原始顺序</option><option value="asc">文本升序</option><option value="desc">文本降序</option></select>
<label for="report-bill-type">账票类型</label><select id="report-bill-type"><option value="">全部类型</option></select>
<label for="report-dimension">字段类型</label><select id="report-dimension"><option value="">全部</option><option value="field">普通字段</option><option value="table-cell">表格单元格</option></select>
<button type="button" id="report-reset">重置筛选</button><span id="report-visible-count" aria-live="polite"></span></div>
<nav class="report-nav" id="report-nav" aria-label="报告章节导航"></nav>
<p class="meta">识别日期：{escape(recognition_date)}　评测编号：{escape(run_id)}　规则版本：{RULE_VERSION}</p>
<p class="meta">评测范围：{escape(scope_label)}</p>
<p class="meta">{escape(classification_note)}</p>
<div class="cards">
<div class="card">有效字段精度<div class="value">{pct(m["valid_accuracy"])}</div></div>
<div class="card">全部字段精度<div class="value">{pct(m["all_accuracy"])}</div></div>
<div class="card">账票完全正确率<div class="value">{pct(summary["bill_exact_accuracy"])}</div></div>
<div class="card">行完全正确率<div class="value">{pct(rm["row_exact_accuracy"])}</div></div>
<div class="card">漏行率<div class="value">{pct(rm["missing_row_rate"])}</div></div>
<div class="card">多行率<div class="value">{pct(rm["extra_row_rate"])}</div></div>
</div>
<h2>总体字段统计</h2>
<p class="meta">候选账票 {candidate_count}；纳入评测 {summary["evaluated_bills"]}；排除 {excluded_count}（其中目标识别账票缺失匹配答案 {missing_match_count}）；未被目标识别账票使用的答案 {summary.get("unmatched_answers", 0)}。两种未匹配方向分别计数，不可相互替代。</p>
<p>评测账票 {summary["evaluated_bills"]}　完全正确 {summary["fully_correct_bills"]}</p>
<h3>普通字段与表格单元格分项统计</h3>
<table><thead><tr><th>统计维度</th><th>有效字段精度</th><th>全部字段精度</th><th>C/W/M/E/Z</th></tr></thead><tbody>
<tr><td>普通字段</td><td>{pct(ordinary_metrics["valid_accuracy"])}</td><td>{pct(ordinary_metrics["all_accuracy"])}</td><td>{" / ".join(str(ordinary_results[k]) for k in ("C","W","M","E","Z"))}</td></tr>
<tr><td>表格单元格</td><td>{pct(table_metrics["valid_accuracy"])}</td><td>{pct(table_metrics["all_accuracy"])}</td><td>{" / ".join(str(table_results[k]) for k in ("C","W","M","E","Z"))}</td></tr>
</tbody></table>
<p>C={m["counts"]["C"]}　W={m["counts"]["W"]}　M={m["counts"]["M"]}　E={m["counts"]["E"]}　Z={m["counts"]["Z"]}</p>
<h2>行级统计</h2><p>匹配 {rm["matched_rows"]}　新增答案行/漏行 {rm["added_rows"]}　删除原始行/多行 {rm["deleted_rows"]}　撤销新增 {rm["cancelled_rows"]}</p>
<p>行检出率 {pct(rm["row_detection_rate"])}　漏行率 {pct(rm["missing_row_rate"])}　多行率 {pct(rm["extra_row_rate"])}　行完全正确率 {pct(rm["row_exact_accuracy"])}</p>
<h2>系统介入与漏检指标（needReview）</h2>
<p class="meta">needReview=true/1 表示该字段需要人工复核；false/0 表示不需要人工复核。语义状态：CONFIRMED。缺失/null/非法标记单独统计，不默认视为未触发；结构性漏行/多行不虚构字段级 FN。</p>
<div class="cards">
<div class="card">系统介入率<div class="value">{pct(system["system_intervention_rate"])}</div></div>
<div class="card">系统漏检率<div class="value">{pct(system["miss_rate"])}</div></div>
<div class="card">系统误检率<div class="value">{pct(system["false_positive_rate"])}</div></div>
<div class="card">错误检出率<div class="value">{pct(system["error_detection_rate"])}</div></div>
<div class="card">告警准确率<div class="value">{pct(system["alert_precision"])}</div></div>
<div class="card">标记覆盖率<div class="value">{pct(system["coverage"])}</div></div>
</div>
<p>可比较样本：TP={system_counts["TP"]}　FP={system_counts["FP"]}　FN={system_counts["FN"]}　TN={system_counts["TN"]}　true {system["true_flag_count"]}　false {system["false_flag_count"]}　有效标记 {system["valid_samples"]}/{system["candidate_samples"]}　缺失 {system["missing_flag_count"]}　null {system["null_flag_count"]}　非法 {system["invalid_flag_count"]}</p>
<p>原始 RESULT 标记分布：true {summary["system_review_marker_distribution"]["overall"]["true_count"]}　false {summary["system_review_marker_distribution"]["overall"]["false_count"]}　缺失 {summary["system_review_marker_distribution"]["overall"]["missing_count"]}　null {summary["system_review_marker_distribution"]["overall"]["null_count"]}　非法 {summary["system_review_marker_distribution"]["overall"]["invalid_count"]}　覆盖率 {pct(summary["system_review_marker_distribution"]["overall"]["coverage"])}</p>
<p class="meta">统计分母只包含 needReview 有效的字段/单元格。普通字段覆盖率 {pct(marker_distribution["ordinary_fields"]["coverage"])}（{marker_distribution["ordinary_fields"]["valid_count"]}/{marker_distribution["ordinary_fields"]["candidate_count"]}），表格单元格覆盖率 {pct(marker_distribution["table_cells"]["coverage"])}（{marker_distribution["table_cells"]["valid_count"]}/{marker_distribution["table_cells"]["candidate_count"]}）。覆盖不足时总体系统介入率不可代表全部业务字段；系统漏检率 N/A 不等于没有漏检。</p>
{"<p class=\"warn-note\">数据完整性警告：部分 needReview 标记缺失，系统介入、漏检及告警准确率只适用于可比较样本。</p>" if (system["missing_flag_count"] or system["null_flag_count"] or system["invalid_flag_count"]) else ""}
<h3>按账票类型横向对比</h3><p class="meta">按系统介入率由高到低排序；漏检率按 FN/(TP+FN) 计算。</p><table><thead><tr><th>排名</th><th>账票类型</th><th>账票数</th><th>TP/FP/FN/TN</th><th>介入率</th><th>漏检率</th><th>总体覆盖率</th><th>普通字段覆盖率</th><th>表格单元格覆盖率</th><th>true/false</th><th>缺失/null/非法</th></tr></thead><tbody>{system_type_rows or '<tr><td colspan="11">无可统计账票</td></tr>'}</tbody></table>
<h3>普通字段系统介入 TOP 10</h3><table><thead><tr><th>排名</th><th>账票类型</th><th>字段</th><th>介入次数</th><th>漏检次数</th><th>介入率</th><th>漏检率</th><th>覆盖率</th></tr></thead><tbody>{system_ranking_rows or '<tr><td colspan="8">无具备有效标记且发生介入/漏检的普通字段</td></tr>'}</tbody></table>
<h3>表格列系统介入 TOP 10</h3><table><thead><tr><th>排名</th><th>账票类型</th><th>表格</th><th>列</th><th>介入次数</th><th>漏检次数</th><th>介入率</th><th>漏检率</th><th>覆盖率</th></tr></thead><tbody>{system_column_ranking_rows or '<tr><td colspan="9">无具备有效标记且发生介入/漏检的表格列</td></tr>'}</tbody></table>
<h3>标记覆盖率预警（数据完整性）</h3><p class="meta">预警阈值：{pct(summary["system_review_coverage_threshold"])}。此项属于数据完整性提示，不等同于产品缺陷；缺失标记按已知数据情况统计，不默认视为 false。</p><table><thead><tr><th>账票类型</th><th>账票</th><th>预警维度</th><th>覆盖情况</th></tr></thead><tbody>{system_coverage_warning_rows or '<tr><td colspan="4">无低覆盖率账票</td></tr>'}</tbody></table>
<h3>普通字段系统介入明细</h3><table><thead><tr><th>账票类型</th><th>字段</th><th>TP/FP/FN/TN</th><th>介入率</th><th>漏检率</th><th>标记覆盖率</th></tr></thead><tbody>{system_field_rows or '<tr><td colspan="6">无可统计普通字段标记</td></tr>'}</tbody></table>
<h3>表格列系统介入明细</h3><table><thead><tr><th>账票类型</th><th>表格</th><th>列</th><th>TP/FP/FN/TN</th><th>介入率</th><th>漏检率</th><th>标记覆盖率</th></tr></thead><tbody>{system_column_rows or '<tr><td colspan="7">无可统计表格列标记</td></tr>'}</tbody></table>
<h2>账票明细</h2><table><thead><tr><th>账票类型</th><th>账票</th><th>有效精度</th><th>C</th><th>W</th><th>M</th><th>E</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>表格列级精度</h2><table><thead><tr><th>账票类型</th><th>表格</th><th>列</th><th>有效精度</th><th>C/W/M/E/Z</th></tr></thead><tbody>{column_rows or '<tr><td colspan="5">无表格列</td></tr>'}</tbody></table>
<h2>普通字段错误明细</h2><table><thead><tr><th>账票类型</th><th>账票</th><th>字段</th><th>分类</th><th>识别值</th><th>标准答案</th></tr></thead><tbody>{''.join(field_error_rows) or '<tr><td colspan="6">无普通字段错误</td></tr>'}</tbody></table>
<h2>表格单元格识别值与标准答案对照</h2>
<p class="meta">使用本次评测的表格行关联快照。MATCHED 行对照两侧对应行；ADDED 代表答案新增行（原始侧无行）；DELETED 代表原始多识别行（答案侧无行）。结构性新增/删除行的空单元格不计入字段分母。这里的原值与答案值仅来自该次评测快照，不读取最新标准答案。</p>
<table id="table-cell-comparison"><thead><tr><th>账票类型</th><th>账票</th><th>表格</th><th>关联行 ID</th><th>行状态 / 原始行 / 答案行</th><th>字段列</th><th>识别值</th><th>标准答案</th><th>分类</th><th>计数说明</th></tr></thead><tbody>{table_cell_rows or '<tr><td colspan="10">本次范围无可展示表格单元格明细</td></tr>'}</tbody></table>
<h2>表格行异常明细</h2><table><thead><tr><th>账票类型</th><th>账票</th><th>表格</th><th>行 ID</th><th>行状态</th><th>单元格结果</th></tr></thead><tbody>{''.join(table_error_rows) or '<tr><td colspan="6">无表格行异常</td></tr>'}</tbody></table>
<h2>排除账票</h2><table><thead><tr><th>账票</th><th>排除原因</th></tr></thead><tbody>{excluded_rows or '<tr><td colspan="2">无</td></tr>'}</tbody></table>
<p class="meta">本报告为离线快照。原始 RESULT JSON 与标准答案均未被修改。</p>
<script>
(function () {{
  "use strict";
  const search = document.getElementById("report-search");
  const filter = document.getElementById("report-result-filter");
  const sort = document.getElementById("report-sort");
  const count = document.getElementById("report-visible-count");
  const billType = document.getElementById("report-bill-type");
  const dimension = document.getElementById("report-dimension");
  const reset = document.getElementById("report-reset");
  const rows = Array.from(document.querySelectorAll("tr[data-report-filter]"));
  const allTables = Array.from(document.querySelectorAll("main table"));
  for (const table of allTables) {{
    if (!table.parentElement.classList.contains("table-wrap")) {{
      const wrap = document.createElement("div");
      wrap.className = "table-wrap";
      table.parentElement.insertBefore(wrap, table);
      wrap.appendChild(table);
    }}
  }}
  const headings = Array.from(document.querySelectorAll("main h2"));
  const nav = document.getElementById("report-nav");
  headings.forEach((heading, i) => {{
    const container = document.createElement("section");
    container.className = "report-section";
    container.id = "report-section-" + (i + 1);
    heading.parentNode.insertBefore(container, heading);
    container.appendChild(heading);
    while (container.nextSibling && !(container.nextSibling.nodeType === 1 && container.nextSibling.matches("h2,section.report-section,p.meta:last-of-type,script"))) {{
      container.appendChild(container.nextSibling);
    }}
    const toggle = document.createElement("button");
    toggle.className = "section-toggle"; toggle.type = "button";
    toggle.textContent = "收起";
    toggle.addEventListener("click", () => {{
      container.classList.toggle("collapsed");
      toggle.textContent = container.classList.contains("collapsed") ? "展开" : "收起";
    }});
    heading.appendChild(toggle);
    const link = document.createElement("a");
    link.href = "#" + container.id;
    link.textContent = heading.firstChild.textContent.trim();
    nav.appendChild(link);
  }});
  const types = [...new Set(rows.map(row => row.cells[0]?.textContent.trim()).filter(Boolean))].sort();
  types.forEach(type => {{ const option = document.createElement("option"); option.value = type; option.textContent = type; billType.appendChild(option); }});
  const initial = new Map(rows.map((row, index) => [row, index]));
  function update() {{
    const query = search.value.trim().toLocaleLowerCase();
    const kind = filter.value;
    let visible = 0;
    rows.forEach((row) => {{
      const matchesText = !query || row.textContent.toLocaleLowerCase().includes(query);
      const matchesKind = !kind || row.dataset.reportFilter === kind;
      const matchesType = !billType.value || (row.cells[0]?.textContent.trim() === billType.value);
      const rowDimension = row.dataset.reportKind === "table-cell" || row.dataset.reportFilter === "table" ? "table-cell" : (row.dataset.reportFilter === "exclusion" ? "exclusion" : "field");
      const matchesDimension = !dimension.value || rowDimension === dimension.value;
      row.hidden = !(matchesText && matchesKind && matchesType && matchesDimension);
      if (!row.hidden) visible++;
    }});
    const direction = sort.value;
    const compare = (a, b) => direction === "original"
      ? initial.get(a) - initial.get(b)
      : a.textContent.localeCompare(b.textContent, "zh-Hans") * (direction === "asc" ? 1 : -1);
    const tables = new Set(rows.map((row) => row.closest("tbody")));
    tables.forEach((tbody) => {{
      const subset = rows.filter((row) => row.parentElement === tbody).sort(compare);
      subset.forEach((row) => tbody.appendChild(row));
    }});
    count.textContent = "匹配 " + visible + " / " + rows.length + " 条明细";
  }}
  search.addEventListener("input", update);
  filter.addEventListener("change", update);
  sort.addEventListener("change", update);
  billType.addEventListener("change", update);
  dimension.addEventListener("change", update);
  reset.addEventListener("click", () => {{
    search.value = ""; filter.value = ""; sort.value = "original";
    billType.value = ""; dimension.value = ""; update();
  }});
  update();
}})();
</script></main></body></html>"""


def create_evaluation(db: Session, *, recognition_date: str,
                      bill_ids: list[str] | None = None,
                      bill_types: list[str] | None = None,
                      selection: dict[str, Any] | None = None,
                      dataset_id: str | None = None,
                      folder_path: str = "", answer_set_id: str | None = None,
                      allow_partial: bool = False,
                      manual_mappings: dict[str, Any] | None = None,
                      answer_set_manifest_sha256: str | None = None) -> dict[str, Any]:
    from app.modules.evaluation import answer_sets
    try:
        date.fromisoformat(recognition_date)
        if len(recognition_date) != 10:
            raise ValueError
    except ValueError as exc:
        raise EvaluationServiceError("recognition_date must use YYYY-MM-DD") from exc
    if bill_ids is not None and (not bill_ids or len(set(bill_ids)) != len(bill_ids)):
        raise EvaluationServiceError("bill_ids must be a non-empty unique list")
    if dataset_id is not None and bill_ids is None and answer_set_id is None:
        raise EvaluationServiceError("dataset_id requires explicit bill_ids to prevent cross-dataset evaluation")
    if answer_set_id and not dataset_id:
        raise EvaluationServiceError("Independent answer sets require a target dataset")
    if folder_path and not answer_set_id:
        raise EvaluationServiceError("folder_path requires independent answer-set mode")
    rows = (answer_sets.scoped_rows(db, recognition_date, dataset_id, folder_path, bill_ids)
            if answer_set_id else _bill_rows(db, recognition_date, bill_ids))
    if dataset_id is not None and any(source.dataset_id != dataset_id for _, _, source in rows):
        raise EvaluationServiceError("Selected bill_ids do not belong to dataset_id")
    if bill_ids is not None and len(rows) != len(bill_ids):
        raise EvaluationServiceError("One or more bill_ids do not belong to the selected recognition date", 404)
    if bill_types is not None:
        if not bill_types or len(set(bill_types)) != len(bill_types):
            raise EvaluationServiceError("bill_types must be a non-empty unique list")
        rows = [row for row in rows if row[0].bill_type in set(bill_types)]
    if selection is not None:
        fields_by_type = selection.get("fields_by_type", {})
        tables_by_type = selection.get("table_columns_by_type", {})
        if not isinstance(fields_by_type, dict) or not isinstance(tables_by_type, dict):
            raise EvaluationServiceError("selection must contain fields_by_type and table_columns_by_type objects")
        selected_count = sum(len(v) for v in fields_by_type.values() if isinstance(v, list))
        selected_count += sum(
            len(cols) for tables in tables_by_type.values() if isinstance(tables, dict)
            for cols in tables.values() if isinstance(cols, list)
        )
        if selected_count == 0:
            raise EvaluationServiceError("Custom evaluation selection must include at least one field or table column")
        catalog = get_field_catalog(
            db, recognition_date=recognition_date, bill_types=bill_types,
            bill_ids=[bill.id for bill, _, _ in rows] if answer_set_id else bill_ids,
        )["bill_types"]
        catalog_by_type = {item["bill_type"]: item for item in catalog}
        if set(fields_by_type) - set(catalog_by_type) or set(tables_by_type) - set(catalog_by_type):
            raise EvaluationServiceError("Custom selection contains an unavailable bill type")
        for bill_type, keys in fields_by_type.items():
            valid_keys = {field["field_key"] for field in catalog_by_type[bill_type]["fields"]}
            if not isinstance(keys, list) or not set(keys).issubset(valid_keys):
                raise EvaluationServiceError("Custom selection contains unknown ordinary field keys")
        for bill_type, tables in tables_by_type.items():
            valid_tables = {table["table_key"]: set(table["columns"]) for table in catalog_by_type[bill_type]["tables"]}
            if not isinstance(tables, dict):
                raise EvaluationServiceError("Custom table selection must be an object")
            for table_key, columns in tables.items():
                if table_key not in valid_tables or not isinstance(columns, list) or not set(columns).issubset(valid_tables[table_key]):
                    raise EvaluationServiceError("Custom selection contains unknown table or columns")

    bill_results: list[dict[str, Any]] = []
    exclusions: list[dict[str, Any]] = []
    independent_plan = None
    pairs = {}
    if answer_set_id:
        pairs, independent_plan = answer_sets.prepare(
            db, rows, answer_set_id, dataset_id, recognition_date, folder_path, bill_types, manual_mappings)
        if answer_set_manifest_sha256 and independent_plan["answer_set"]["manifest_sha256"] != answer_set_manifest_sha256:
            raise EvaluationServiceError("答案集清单已变化，请重新检查匹配", 409)
        if not pairs:
            raise EvaluationServiceError("没有可安全匹配的识别结果与标准答案", 409)
        if not allow_partial and (independent_plan["excluded"] or independent_plan["unmatched_answers"]):
            raise EvaluationServiceError("匹配不完整，请检查预匹配或明确确认部分评测", 409)
        exclusions = independent_plan["exclusions"]
    for bill, item, source in rows:
        if independent_plan is not None:
            if bill.id not in pairs:
                continue
            artifact, actual, expected, relations, entry = pairs[bill.id]
            fields = None if selection is None else set(selection.get("fields_by_type", {}).get(bill.bill_type or "", []))
            columns = None if selection is None else {
                k: set(v) for k, v in selection.get("table_columns_by_type", {}).get(bill.bill_type or "", {}).items()
            }
            if fields is not None and not fields.issubset(_field_map(actual, "RESULT")):
                raise EvaluationServiceError("Custom selection contains unknown ordinary fields")
            if columns is not None:
                available = _table_map(actual, "RESULT")
                for key, values in columns.items():
                    if key not in available or not values.issubset({
                        str(k) for row in available[key]["rows"] for k in row if k != "rowId"
                    }):
                        raise EvaluationServiceError("Custom selection contains unknown table columns")
            evaluation = evaluate_json(actual, expected, relations, selected_field_keys=fields,
                                       selected_table_columns=columns)
            evaluation["system_review"] = evaluate_system_review(actual, expected, relations,
                selected_field_keys=fields, selected_table_columns=columns)
            bill_results.append({
                "bill_id": bill.id, "bill_type": bill.bill_type, "stem": bill.stem,
                "source_relative_path": source.relative_path, "recognition_date": item.recognition_date,
                "answer_version": entry["answer_version"], "result_json_path": artifact.relative_path,
                "result_json_sha256": artifact.sha256, "answer_json_path": entry["answer_relative_path"],
                "answer_json_sha256": entry["answer_sha256"], "answer_snapshot": expected,
                "row_relation_snapshot": relations, "evaluation": evaluation,
                "answer_set_id": answer_set_id, "baseline_bill_id": entry["baseline_bill_id"],
            })
            continue
        reason = None
        if db.scalar(select(RecognitionException.id).where(
            RecognitionException.bill_id == bill.id, RecognitionException.status == "OPEN"
        )) is not None:
            reason = "存在未关闭异常"
        elif bill.classification_state == "UNCLASSIFIED":
            reason = "未分类账票"
        elif bill.classification_state != "CLASSIFIED":
            reason = "账票分类状态未知"
        elif not bill.ready:
            reason = "账票产物未就绪"
        annotation = db.scalar(select(BillAnnotation).where(BillAnnotation.bill_id == bill.id))
        if reason is None and annotation is None:
            reason = "尚未生成标准答案"
        if reason:
            exclusions.append({"bill_id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type, "reason": reason})
            continue

        result_artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == "RESULT_JSON"
        ))
        if result_artifact is None:
            message = "CLASSIFIED_JSON_MISSING: 缺少原始 RESULT JSON"
            existing = db.scalar(select(RecognitionException.id).where(
                RecognitionException.bill_id == bill.id,
                RecognitionException.code == "CLASSIFIED_JSON_MISSING",
                RecognitionException.status == "OPEN",
            ))
            if existing is None:
                db.add(RecognitionException(
                    task_id=item.task_id, item_id=item.id, bill_id=bill.id,
                    code="CLASSIFIED_JSON_MISSING", stage="EVALUATION",
                    message=message, status="OPEN",
                ))
            exclusions.append({"bill_id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type, "reason": message})
            continue
        try:
            if annotation.source_sha256 != result_artifact.sha256:
                raise EvaluationServiceError("SOURCE_HASH_MISMATCH: 标准答案关联的 RESULT JSON 哈希已变化", 409)
            source_data = _load_json(result_artifact.relative_path, result_artifact.sha256, "RESULT JSON")
            answer_data = _load_json(annotation.answer_relative_path, annotation.answer_sha256, "标准答案")
            relations = _validate_row_relations(db, bill.id, source_data, answer_data)
            selected_field_keys = None
            selected_table_columns = None
            if selection is not None:
                selected_field_keys = set(selection.get("fields_by_type", {}).get(bill.bill_type or "", []))
                selected_table_columns = {
                    key: set(columns)
                    for key, columns in selection.get("table_columns_by_type", {}).get(bill.bill_type or "", {}).items()
                }
                available_fields = _field_map(source_data, "RESULT")
                available_tables = _table_map(source_data, "RESULT")
                if not selected_field_keys.issubset(set(available_fields)):
                    raise EvaluationServiceError("Custom selection contains unknown ordinary field keys", 422)
                for table_key, columns in selected_table_columns.items():
                    if table_key not in available_tables:
                        raise EvaluationServiceError("Custom selection contains an unknown table", 422)
                    available_columns = {
                        str(column) for row in available_tables[table_key]["rows"]
                        for column in row if column != "rowId"
                    }
                    if not columns.issubset(available_columns):
                        raise EvaluationServiceError("Custom selection contains unknown table columns", 422)
            evaluation = evaluate_json(
                source_data, answer_data, relations,
                selected_field_keys=selected_field_keys,
                selected_table_columns=selected_table_columns,
            )
            evaluation["system_review"] = evaluate_system_review(
                source_data, answer_data, relations,
                selected_field_keys=selected_field_keys,
                selected_table_columns=selected_table_columns,
            )
        except (EvaluationServiceError, EvaluationError, annotation_service.AnnotationServiceError) as exc:
            message = str(exc)
            code = next((candidate for candidate in (
                "ROW_MAPPING_INVALID", "TABLE_ZERO_ROWS", "JSON_SCHEMA_INVALID",
                "SOURCE_HASH_MISMATCH", "CLASSIFIED_JSON_MISSING",
            ) if candidate in message), "EVALUATION_DATA_INVALID")
            existing = db.scalar(select(RecognitionException.id).where(
                RecognitionException.bill_id == bill.id,
                RecognitionException.code == code,
                RecognitionException.status == "OPEN",
            ))
            if existing is None:
                db.add(RecognitionException(
                    task_id=item.task_id, item_id=item.id, bill_id=bill.id,
                    code=code, stage="EVALUATION", message=message[:400], status="OPEN",
                ))
            exclusions.append({"bill_id": bill.id, "stem": bill.stem, "bill_type": bill.bill_type, "reason": message})
            continue

        bill_results.append({
            "bill_id": bill.id, "bill_type": bill.bill_type, "stem": bill.stem,
            "source_relative_path": source.relative_path,
            "recognition_date": item.recognition_date,
            "answer_version": annotation.version,
            "result_json_path": result_artifact.relative_path,
            "result_json_sha256": result_artifact.sha256,
            "answer_json_path": annotation.answer_relative_path,
            "answer_json_sha256": annotation.answer_sha256,
            "answer_snapshot": answer_data,
            "row_relation_snapshot": relations,
            "evaluation": evaluation,
        })

    summary = _aggregate_results(bill_results)
    summary.update({
        "candidate_bills": len(rows), "excluded_bills": len(exclusions),
        "exclusion_reasons": _count_exclusions(exclusions),
    })
    run_id = str(uuid4())
    scope = {
        "recognition_date": recognition_date, "bill_ids": bill_ids,
        "dataset_id": dataset_id,
        "bill_types": bill_types, "selection": selection,
        "mode": "CUSTOM" if selection is not None or bill_types is not None else "ALL_FIELDS",
    }
    if independent_plan is not None:
        scope.update({"folder_path": folder_path, "answer_set_id": answer_set_id,
                      "answer_set": independent_plan["answer_set"], "allow_partial": allow_partial,
                      "manual_mapping_bill_ids": sorted((manual_mappings or {}).keys()),
                      "unused_answers": independent_plan["unused_answers"]})
        summary["unmatched_answers"] = independent_plan["unmatched_answers"]
        summary["answer_set_id"] = answer_set_id
    result_snapshot = {
        "run_id": run_id, "recognition_date": recognition_date,
        "rule_version": RULE_VERSION, "scope": scope,
        "summary": summary, "bills": bill_results, "exclusions": exclusions,
    }
    if independent_plan is not None:
        result_snapshot["answer_matching"] = independent_plan
    report_relative = f"reports/{recognition_date}/evaluation_{run_id}.html"
    report_path = WORKSPACE / report_relative
    html = _render_html(run_id, recognition_date, summary, bill_results, exclusions, scope)
    # Allocate the shared offline font only when the report contains an explicit IVS.
    if split_reports.contains_ivs(json.dumps(result_snapshot, ensure_ascii=False)):
        _ensure_report_ivs_font()
    _atomic_write(report_path, html.encode("utf-8"))
    # Preserve the original immutable artifact for compatibility; expose only
    # the three focused report views to users.
    independent_paths = []
    try:
        for view in ("overview", "fields", "tables"):
            destination = WORKSPACE / f"reports/{recognition_date}/evaluation_{run_id}_{view}.html"
            _atomic_write(destination, split_reports.render(result_snapshot, view, offline=True).encode("utf-8"))
            independent_paths.append(destination)
    except Exception:
        for destination in independent_paths:
            destination.unlink(missing_ok=True)
        report_path.unlink(missing_ok=True)
        raise
    run = EvaluationRun(
        id=run_id, recognition_date=recognition_date, status="SUCCEEDED",
        rule_version=RULE_VERSION, scope_json=json.dumps(scope, ensure_ascii=False),
        summary_json=json.dumps(summary, ensure_ascii=False),
        result_json=json.dumps(result_snapshot, ensure_ascii=False),
        report_relative_path=report_relative,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    try:
        db.add(run)
        db.commit()
    except Exception:
        db.rollback()
        report_path.unlink(missing_ok=True)
        for destination in independent_paths:
            destination.unlink(missing_ok=True)
        raise
    return {"run_id": run_id, "status": run.status, "recognition_date": recognition_date,
            "summary": summary, "report_relative_path": report_relative}


def _count_exclusions(exclusions: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in exclusions:
        counts[row["reason"]] = counts.get(row["reason"], 0) + 1
    return counts


def get_evaluation(db: Session, run_id: str) -> dict[str, Any]:
    run = db.get(EvaluationRun, run_id)
    if run is None:
        raise EvaluationServiceError("Evaluation run not found", 404)
    return {
        "run_id": run.id, "status": run.status, "recognition_date": run.recognition_date,
        "rule_version": run.rule_version, "scope": json.loads(run.scope_json),
        "summary": json.loads(run.summary_json), "result": json.loads(run.result_json),
        "created_at": run.created_at, "report_relative_path": run.report_relative_path,
    }


def list_reports(db: Session, *, recognition_date: str | None = None,
                 page: int = 1, page_size: int = 30) -> dict[str, Any]:
    query = select(EvaluationRun).where(EvaluationRun.deleted_at.is_(None))
    if recognition_date:
        query = query.where(EvaluationRun.recognition_date == recognition_date)
    total = len(list(db.scalars(query)))
    runs = list(db.scalars(query.order_by(EvaluationRun.created_at.desc())
                           .offset((page - 1) * page_size).limit(page_size)))
    return {"items": [{
        "run_id": run.id, "recognition_date": run.recognition_date,
        "status": run.status, "rule_version": run.rule_version,
        "scope": json.loads(run.scope_json),
        "summary": json.loads(run.summary_json), "created_at": run.created_at,
    } for run in runs], "total": total, "page": page, "page_size": page_size}


def delete_reports(db: Session, run_ids: list[str]) -> dict[str, Any]:
    """Hide reports in the archive; preserve snapshots and quality references."""
    unique = list(dict.fromkeys(run_ids))
    if not unique or len(unique) > 200:
        raise EvaluationServiceError("Select between 1 and 200 reports")
    runs = list(db.scalars(select(EvaluationRun).where(EvaluationRun.id.in_(unique))))
    if len(runs) != len(unique) or any(run.deleted_at is not None for run in runs):
        raise EvaluationServiceError("One or more reports do not exist in the active archive", 404)
    deleted_at = datetime.now(timezone.utc).isoformat()
    for run in runs:
        run.deleted_at = deleted_at
    db.commit()
    return {"deleted": len(runs), "run_ids": unique, "files_preserved": True}


def _active_run(db: Session, run_id: str) -> EvaluationRun:
    run = db.get(EvaluationRun, run_id)
    if run is None or run.deleted_at is not None:
        raise EvaluationServiceError("Report not found", 404)
    return run


def _run_comparison_payload(run: EvaluationRun) -> dict[str, Any]:
    return {
        "run_id": run.id,
        "recognition_date": run.recognition_date,
        "rule_version": run.rule_version,
        "created_at": run.created_at,
        "scope": json.loads(run.scope_json),
        "summary": json.loads(run.summary_json),
        "result": json.loads(run.result_json),
    }


def compare_evaluation_runs(db: Session, baseline_run_id: str, target_run_id: str) -> dict[str, Any]:
    baseline = _active_run(db, baseline_run_id)
    target = _active_run(db, target_run_id)
    if baseline.id == target.id:
        raise EvaluationServiceError("请选择两个不同的评测版本")
    return build_comparison(_run_comparison_payload(baseline), _run_comparison_payload(target))


def get_evaluation_trend(db: Session, run_id: str) -> dict[str, Any]:
    baseline = _active_run(db, run_id)
    baseline_payload = _run_comparison_payload(baseline)
    runs = list(db.scalars(select(EvaluationRun).where(EvaluationRun.deleted_at.is_(None))
                           .order_by(EvaluationRun.created_at.asc(), EvaluationRun.id.asc())))
    points: list[dict[str, Any]] = []
    excluded = 0
    for run in runs:
        candidate = _run_comparison_payload(run)
        if comparison_reasons(baseline_payload, candidate):
            excluded += 1
            continue
        point = build_trend_point(candidate)
        comparison = build_comparison(baseline_payload, candidate)
        point["answer_changed_bills_vs_baseline"] = comparison["sample_summary"]["answer_changed_bills"]
        points.append(point)
    return {
        "baseline_run_id": baseline.id,
        "recognition_date": baseline.recognition_date,
        "rule_version": baseline.rule_version,
        "comparable_runs": len(points),
        "excluded_runs": excluded,
        "points": points,
        "comparison_policy": "same_date_rule_scope_candidate_and_evaluated_bills_and_actual_hashes",
    }


def resolve_report_html(db: Session, run_id: str) -> Path:
    """Return original immutable HTML artifact for backwards compatibility."""
    run = _active_run(db, run_id)
    return _workspace_file(run.report_relative_path)


def render_report_view(db: Session, run_id: str, view: str) -> str:
    """Render independent B-style reports from the saved result snapshot only.

    Historical reports are not overwritten; changing a standard answer later
    has no effect on the previously captured values or metrics.
    """
    if view not in {"overview", "fields", "tables"}:
        raise EvaluationServiceError("Unknown report view", 422)
    run = _active_run(db, run_id)
    try:
        snapshot = json.loads(run.result_json)
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("bills"), list):
            raise ValueError("invalid snapshot")
        snapshot.setdefault("run_id", run.id)
        snapshot.setdefault("recognition_date", run.recognition_date)
        snapshot.setdefault("rule_version", run.rule_version)
        return split_reports.render(snapshot, view)
    except (ValueError, TypeError, KeyError) as exc:
        raise EvaluationServiceError("Historical report snapshot is invalid", 409) from exc


def export_evaluation_excel(db: Session, run_id: str) -> tuple[bytes, str]:
    """Export only the immutable EvaluationRun snapshot; never reload source RESULT files."""
    run = _active_run(db, run_id)
    snapshot = {
        "run_id": run.id,
        "recognition_date": run.recognition_date,
        "rule_version": run.rule_version,
        "summary": json.loads(run.summary_json),
        "result": json.loads(run.result_json),
    }
    payload = build_evaluation_workbook(snapshot)
    filename = f"IDP_system_review_{run.recognition_date}_{run.id[:8]}.xlsx"
    return payload, filename


def get_field_catalog(
    db: Session, *, recognition_date: str, bill_types: list[str] | None = None,
    bill_ids: list[str] | None = None,
) -> dict[str, Any]:
    try:
        date.fromisoformat(recognition_date)
        if len(recognition_date) != 10:
            raise ValueError
    except ValueError as exc:
        raise EvaluationServiceError("recognition_date must use YYYY-MM-DD") from exc
    rows = _bill_rows(db, recognition_date, bill_ids)
    if bill_ids is not None and len(rows) != len(bill_ids):
        raise EvaluationServiceError("One or more bill_ids do not belong to the selected recognition date", 404)
    if bill_types is not None:
        allowed = set(bill_types)
        rows = [row for row in rows if row[0].bill_type in allowed]
    catalog: dict[str, dict[str, Any]] = {}
    for bill, _, _ in rows:
        if bill.classification_state != "CLASSIFIED" or not bill.ready or not bill.bill_type:
            continue
        artifact = db.scalar(select(BillArtifactFile).where(
            BillArtifactFile.bill_id == bill.id, BillArtifactFile.kind == "RESULT_JSON"
        ))
        if artifact is None:
            continue
        try:
            data = _load_json(artifact.relative_path, artifact.sha256, "RESULT JSON")
            fields = _field_map(data, "RESULT")
            tables = _table_map(data, "RESULT")
        except (EvaluationServiceError, EvaluationError):
            continue
        entry = catalog.setdefault(bill.bill_type, {
            "bill_type": bill.bill_type, "bill_count": 0, "fields": {}, "tables": {},
        })
        entry["bill_count"] += 1
        for key, node in fields.items():
            entry["fields"][key] = {"field_key": key, "name": str(node.get("name") or key)}
        for key, table in tables.items():
            table_entry = entry["tables"].setdefault(key, {
                "table_key": key, "table_name": table["name"], "columns": set(),
            })
            for row in table["rows"]:
                table_entry["columns"].update(str(column) for column in row if column != "rowId")
    items = []
    for entry in catalog.values():
        items.append({
            "bill_type": entry["bill_type"], "bill_count": entry["bill_count"],
            "fields": sorted(entry["fields"].values(), key=lambda x: x["name"]),
            "tables": [{
                "table_key": table["table_key"], "table_name": table["table_name"],
                "columns": sorted(table["columns"]),
            } for table in entry["tables"].values()],
        })
    return {"recognition_date": recognition_date, "bill_types": items}


def list_evaluation_configs(db: Session) -> dict[str, Any]:
    rows = list(db.scalars(select(EvaluationConfig).order_by(EvaluationConfig.updated_at.desc())))
    return {"items": [{
        "id": row.id, "name": row.name, "scope": json.loads(row.scope_json),
        "created_at": row.created_at, "updated_at": row.updated_at,
    } for row in rows], "total": len(rows)}


def save_evaluation_config(
    db: Session, *, name: str, scope: dict[str, Any], config_id: str | None = None,
) -> dict[str, Any]:
    normalized = name.strip()
    if not normalized or len(normalized) > 160:
        raise EvaluationServiceError("配置名称不能为空且不能超过160个字符")
    if not isinstance(scope, dict):
        raise EvaluationServiceError("配置范围必须为对象")
    allowed = {"recognition_date", "bill_ids", "bill_types", "selection"}
    if set(scope) - allowed:
        raise EvaluationServiceError("配置包含不支持的范围字段")
    if "recognition_date" in scope:
        try:
            date.fromisoformat(scope["recognition_date"])
        except (TypeError, ValueError) as exc:
            raise EvaluationServiceError("recognition_date must use YYYY-MM-DD") from exc
    now = datetime.now(timezone.utc).isoformat()
    row = db.get(EvaluationConfig, config_id) if config_id else None
    if config_id and row is None:
        raise EvaluationServiceError("Evaluation config not found", 404)
    duplicate = db.scalar(select(EvaluationConfig).where(EvaluationConfig.name == normalized))
    if duplicate is not None and (row is None or duplicate.id != row.id):
        raise EvaluationServiceError("配置名称已存在", 409)
    if row is None:
        row = EvaluationConfig(name=normalized, scope_json=json.dumps(scope, ensure_ascii=False),
                               created_at=now, updated_at=now)
        db.add(row)
    else:
        row.name = normalized
        row.scope_json = json.dumps(scope, ensure_ascii=False)
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return {"id": row.id, "name": row.name, "scope": json.loads(row.scope_json),
            "created_at": row.created_at, "updated_at": row.updated_at}


def delete_evaluation_config(db: Session, config_id: str) -> None:
    row = db.get(EvaluationConfig, config_id)
    if row is None:
        raise EvaluationServiceError("Evaluation config not found", 404)
    db.delete(row)
    db.commit()
