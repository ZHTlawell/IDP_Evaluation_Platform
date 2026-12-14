from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from app.modules.evaluation.service import _render_html

summary = {
    "metrics": {"valid_accuracy": .5, "all_accuracy": .5, "counts": {"C": 1, "W": 1, "M": 0, "E": 0, "Z": 0}},
    "row_metrics": {"row_exact_accuracy": 1., "missing_row_rate": 0., "extra_row_rate": 0., "matched_rows": 1, "added_rows": 0, "deleted_rows": 0, "cancelled_rows": 0, "row_detection_rate": 1.},
    "system_review_metrics": {"counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 1}, "system_intervention_rate": 0., "miss_rate": None, "false_positive_rate": 0., "error_detection_rate": None, "alert_precision": None, "coverage": 1., "true_flag_count": 0, "false_flag_count": 1, "valid_samples": 1, "candidate_samples": 1, "missing_flag_count": 0, "null_flag_count": 0, "invalid_flag_count": 0},
    "system_review_marker_distribution": {"overall": {"true_count": 0,"false_count": 1,"missing_count": 0,"null_count": 0,"invalid_count": 0,"coverage": 1.}},
    "system_review_bill_type_metrics": [], "system_review_field_rankings": [], "system_review_coverage_warnings": [], "system_review_field_metrics": [], "system_review_column_metrics": [],
    "system_review_coverage_threshold": .95, "table_column_metrics": [], "evaluated_bills": 1, "fully_correct_bills": 0, "bill_exact_accuracy": 0.,
}
bills = [
    {"bill_type": "HG02-001", "stem": "claim_Z", "evaluation": {"metrics": {"valid_accuracy": 0., "counts": {"C": 0, "W": 1, "M": 0, "E": 0}}, "ordinary_fields": [{"name": "氏名", "result": "W", "actual": "zzz", "expected": "a"}], "tables": []}},
    {"bill_type": "HE02-001", "stem": "claim_A", "evaluation": {"metrics": {"valid_accuracy": 0., "counts": {"C": 0, "W": 0, "M": 1, "E": 0}}, "ordinary_fields": [{"name": "住所", "result": "M", "actual": "", "expected": "b"}], "tables": []}},
]
page_path = Path(__file__).resolve().parents[1] / "workspace" / "recovery" / "phase5_1_browser_fixture.html"
page_path.parent.mkdir(parents=True, exist_ok=True)
page_path.write_text(_render_html("fixture", "2026-12-03", summary, bills, [], {}), encoding="utf-8")
print("OFFLINE_BROWSER_FIXTURE_CREATED", page_path)
