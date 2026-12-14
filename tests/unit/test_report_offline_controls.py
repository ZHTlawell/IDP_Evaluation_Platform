from __future__ import annotations

from app.modules.evaluation.service import _render_html


def test_offline_report_has_local_filter_sort_and_search_controls():
    summary = {
        "metrics": {"valid_accuracy": .5, "all_accuracy": .5, "counts": {"C": 1,"W": 1,"M": 0,"E": 0,"Z": 0}},
        "row_metrics": {"row_exact_accuracy": 1., "missing_row_rate": 0., "extra_row_rate": 0., "matched_rows": 1, "added_rows": 0, "deleted_rows": 0, "cancelled_rows": 0, "row_detection_rate": 1.},
        "system_review_metrics": {"counts": {"TP": 0,"FP": 0,"FN": 0,"TN": 1}, "system_intervention_rate": 0., "miss_rate": None, "false_positive_rate": 0., "error_detection_rate": None, "alert_precision": None, "coverage": 1., "true_flag_count": 0, "false_flag_count": 1, "valid_samples": 1, "candidate_samples": 1, "missing_flag_count": 0,"null_flag_count": 0,"invalid_flag_count": 0},
        "system_review_marker_distribution": {"overall": {"true_count": 0,"false_count": 1,"missing_count": 0,"null_count": 0,"invalid_count": 0,"coverage": 1.}},
        "system_review_bill_type_metrics": [], "system_review_field_rankings": [], "system_review_coverage_warnings": [], "system_review_field_metrics": [], "system_review_column_metrics": [],
        "system_review_coverage_threshold": .95, "table_column_metrics": [], "evaluated_bills": 1, "fully_correct_bills": 0, "bill_exact_accuracy": 0.,
    }
    bill_results = [{
        "bill_id": "5d46137b-ece2-4568-bf9c-0d4bf0d85fd0",
        "bill_type": "HG02-001", "stem": "sample_D1",
        "evaluation": {"metrics": {"valid_accuracy": .5, "counts": {"C": 1, "W": 1, "M": 0, "E": 0}}, "ordinary_fields": [
            {"name": "氏名", "result": "W", "actual": "<img src=x onerror=alert(1)>", "expected": "正"},
        ], "tables": [{"table_name": "明細", "rows": [{"row_id": "R001", "row_status": "MATCHED", "cells": {"金額": "W"}}]}]},
    }]
    html = _render_html("run-test", "2026-12-03", summary, bill_results, [], {})
    assert 'id="report-search"' in html
    assert 'id="report-result-filter"' in html
    assert 'id="report-sort"' in html
    assert 'id="report-bill-type"' in html
    assert 'id="report-dimension"' in html
    assert 'id="report-reset"' in html
    assert 'id="report-nav"' in html
    assert '普通字段与表格单元格分项统计' in html
    assert '表格列系统介入 TOP 10' in html
    assert '未被目标识别账票使用的答案' in html
    assert 'data-report-filter' in html
    assert 'addEventListener' in html
    assert 'document.querySelectorAll' in html
    assert 'https://' not in html and 'http://' not in html
    assert '&lt;img src=x onerror=alert(1)&gt;' in html
    assert '<img src=x onerror=alert(1)>' not in html
