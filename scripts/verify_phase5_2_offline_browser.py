from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.modules.evaluation.engine import evaluate_json
from app.modules.evaluation.service import _render_html

source = {
    "fields": [],
    "table_list": [{"tableName": "明細", "table_fields": [
        {"rowId": "R1", "項目": "ＢＢＢ", "金額": "100"},
        {"rowId": "R2", "項目": "余剰", "金額": ""},
    ]}],
}
answer = {
    "fields": [],
    "table_list": [{"tableName": "明細", "table_fields": [
        {"rowId": "R1", "項目": "BBB", "金額": "110"},
        {"項目": "<script>panic()</script>", "金額": ""},
    ]}],
}
mapping = [
    {"table_key": "table:0:明細", "row_key": "O1", "row_kind": "ORIGINAL",
     "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE"},
    {"table_key": "table:0:明細", "row_key": "O2", "row_kind": "ORIGINAL",
     "source_row_index": 1, "answer_row_index": None, "status": "DELETED"},
    {"table_key": "table:0:明細", "row_key": "N1", "row_kind": "ADDED",
     "source_row_index": None, "answer_row_index": 1, "status": "ACTIVE"},
]
result = evaluate_json(source, answer, mapping)
bill = {"bill_id": "fixture-bill", "bill_type": "HG02-001", "stem": "demo_D1", "evaluation": result}
summary = {
    "metrics": result["metrics"],
    "row_metrics": result["row_metrics"],
    "evaluated_bills": 1, "fully_correct_bills": 0, "bill_exact_accuracy": 0.,
    "system_review_metrics": {
        "counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 0},
        "system_intervention_rate": None, "miss_rate": None,
        "false_positive_rate": None, "error_detection_rate": None, "alert_precision": None,
        "coverage": None, "true_flag_count": 0, "false_flag_count": 0,
        "valid_samples": 0, "candidate_samples": 0,
        "missing_flag_count": 0, "null_flag_count": 0, "invalid_flag_count": 0,
    },
    "system_review_marker_distribution": {
        "overall": {"true_count": 0, "false_count": 0, "missing_count": 0,
                    "null_count": 0, "invalid_count": 0, "coverage": None}},
    "system_review_bill_type_metrics": [], "system_review_field_rankings": [],
    "system_review_coverage_warnings": [], "system_review_field_metrics": [],
    "system_review_column_metrics": [], "system_review_coverage_threshold": .95,
    "table_column_metrics": [], "ordinary_field_metrics": [],
}
output = Path(__file__).resolve().parents[1] / "workspace" / "recovery" / "phase5_2_browser_fixture.html"
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(_render_html("fixture-phase5.2", "2026-12-03", summary, [bill], [], {}), encoding="utf-8")
print("OFFLINE_PHASE5_2_FIXTURE_CREATED", output)
