from app.modules.evaluation.system_review import evaluate_system_review


def test_phase8_fixed_prd_review_denominators():
    samples = [("bad", "good", 1)] * 6 + [("same", "same", 1)] * 4 + [("bad", "good", 0)] * 2 + [("same", "same", 0)] * 88
    actual = {"fields": [{"id": str(i), "name": str(i), "value": a, "needReview": flag} for i, (a, b, flag) in enumerate(samples)]}
    expected = {"fields": [{"id": str(i), "name": str(i), "value": b} for i, (a, b, flag) in enumerate(samples)]}
    result = evaluate_system_review(actual, expected, [])
    assert result["counts"] == {"TP": 6, "FP": 4, "FN": 2, "TN": 88}
    assert result["system_intervention_rate"] == 0.1
    assert result["miss_rate"] == 0.25
    assert result["false_positive_rate"] == 4 / 92
    assert result["error_detection_rate"] == 0.75
    assert result["alert_precision"] == 0.6


def test_need_review_marker_builds_tp_fp_fn_tn_using_actual_only():
    actual = {"fields": [
        {"id": "tp", "name": "TP", "value": "bad", "needReview": 1},
        {"id": "fp", "name": "FP", "value": "same", "needReview": 1},
        {"id": "fn", "name": "FN", "value": "", "needReview": 0},
        {"id": "tn", "name": "TN", "value": "same", "needReview": 0},
    ], "table_list": []}
    expected = {"fields": [
        {"id": "tp", "name": "TP", "value": "good"},
        {"id": "fp", "name": "FP", "value": "same"},
        {"id": "fn", "name": "FN", "value": "expected"},
        {"id": "tn", "name": "TN", "value": "same"},
    ], "table_list": []}

    result = evaluate_system_review(actual, expected, [])

    assert result["counts"] == {"TP": 1, "FP": 1, "FN": 1, "TN": 1}
    assert result["system_intervention_rate"] == 0.5
    assert result["miss_rate"] == 0.5
    assert result["false_positive_rate"] == 0.5
    assert result["error_detection_rate"] == 0.5
    assert result["alert_precision"] == 0.5
    assert result["semantic_status"] == "CONFIRMED"


def test_missing_null_and_invalid_need_review_are_excluded_not_treated_as_no_trigger():
    actual = {"fields": [
        {"id": "missing", "name": "missing", "value": "bad"},
        {"id": "null", "name": "null", "value": "bad", "needReview": None},
        {"id": "invalid", "name": "invalid", "value": "bad", "needReview": "1"},
    ], "table_list": []}
    expected = {"fields": [
        {"id": "missing", "name": "missing", "value": "good"},
        {"id": "null", "name": "null", "value": "good"},
        {"id": "invalid", "name": "invalid", "value": "good"},
    ], "table_list": []}

    result = evaluate_system_review(actual, expected, [])

    assert result["counts"] == {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    assert result["missing_flag_count"] == 1
    assert result["null_flag_count"] == 1
    assert result["invalid_flag_count"] == 1
    assert result["true_flag_count"] == 0
    assert result["false_flag_count"] == 0
    assert result["miss_rate"] is None
    assert result["system_intervention_rate"] is None


def test_cell_array_review_flags_respect_persisted_row_relation_and_column_scope():
    actual = {"fields": [], "table_list": [{"tableName": "T", "table_fields": [[
        {"name": "A", "value": "wrong", "needReview": 1},
        {"name": "B", "value": "same", "needReview": 0},
    ], [
        {"name": "A", "value": "wrong", "needReview": 0},
        {"name": "B", "value": "same", "needReview": 1},
    ]]}]}
    expected = {"fields": [], "table_list": [{"tableName": "T", "table_fields": [[
        {"name": "A", "value": "right"}, {"name": "B", "value": "same"},
    ], [
        {"name": "A", "value": "right"}, {"name": "B", "value": "same"},
    ]]}]}
    relations = [
        {"table_key": "table:0:T", "row_key": "R1", "row_kind": "ORIGINAL",
         "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE"},
        {"table_key": "table:0:T", "row_key": "R2", "row_kind": "ORIGINAL",
         "source_row_index": 1, "answer_row_index": 1, "status": "ACTIVE"},
        {"table_key": "table:0:T", "row_key": "R3", "row_kind": "ORIGINAL",
         "source_row_index": 2, "answer_row_index": None, "status": "DELETED"},
    ]

    result = evaluate_system_review(
        actual, expected, relations,
        selected_table_columns={"table:0:T": {"A"}},
    )

    assert result["counts"] == {"TP": 1, "FP": 0, "FN": 1, "TN": 0}
    assert result["candidate_samples"] == 2
    assert result["missing_flag_count"] == 0


def test_unmatched_structural_rows_do_not_create_system_fn():
    actual = {"fields": [], "table_list": [{"tableName": "T", "table_fields": [
        {"rowId": "R1", "A": "1"}
    ]}]}
    expected = {"fields": [], "table_list": [{"tableName": "T", "table_fields": [
        {"rowId": "R1", "A": "1"}, {"A": "missing"}
    ]}]}
    relations = [
        {"table_key": "table:0:T", "row_key": "R1", "row_kind": "ORIGINAL",
         "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE"},
        {"table_key": "table:0:T", "row_key": "N1", "row_kind": "ADDED",
         "source_row_index": None, "answer_row_index": 1, "status": "ACTIVE"},
    ]

    result = evaluate_system_review(actual, expected, relations)

    assert result["counts"] == {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    assert result["candidate_samples"] == 1
    assert result["missing_flag_count"] == 1

def test_system_review_aggregates_by_ordinary_field_and_table_column():
    from copy import deepcopy
    from app.modules.evaluation.service import _aggregate_results

    evaluation = {
        "system_review": {
            "counts": {"TP": 1, "FP": 0, "FN": 1, "TN": 0},
            "candidate_samples": 3, "missing_flag_count": 1, "null_flag_count": 0, "invalid_flag_count": 0,
            "marker_distribution": {
                "overall": {"candidate_count": 4, "true_count": 1, "false_count": 2, "missing_count": 1, "null_count": 0, "invalid_count": 0, "valid_count": 3, "coverage": 0.75},
                "ordinary_fields": {"candidate_count": 1, "true_count": 1, "false_count": 0, "missing_count": 0, "null_count": 0, "invalid_count": 0, "valid_count": 1, "coverage": 1.0},
                "table_cells": {"candidate_count": 3, "true_count": 0, "false_count": 2, "missing_count": 1, "null_count": 0, "invalid_count": 0, "valid_count": 2, "coverage": 2 / 3},
            },
            "details": [
                {"dimension": "field", "key": "id:name", "name": "氏名",
                 "outcome": "W", "flag": True, "bucket": "TP"},
                {"dimension": "table_cell", "table_key": "table:0:明細", "table_name": "明細",
                 "column": "金額", "outcome": "M", "flag": False, "bucket": "FN"},
                {"dimension": "table_cell", "table_key": "table:0:明細", "table_name": "明細",
                 "column": "金額", "outcome": "C", "flag": None, "flag_status": "MISSING"},
            ],
        },
        "metrics": {"counts": {"C": 0, "W": 1, "M": 1, "E": 0, "Z": 0}},
        "row_metrics": {
            "matched_rows": 1, "added_rows": 0, "deleted_rows": 0, "cancelled_rows": 0,
            "source_rows": 1, "answer_rows": 1, "row_exact_accuracy": 0,
        },
        "ordinary_fields": [], "tables": [],
    }
    evaluation_b = deepcopy(evaluation)
    evaluation_b["system_review"] = {
        **evaluation["system_review"],
        "counts": {"TP": 0, "FP": 0, "FN": 0, "TN": 1},
        "candidate_samples": 1, "missing_flag_count": 0,
        "marker_distribution": {
            "overall": {"candidate_count": 1, "true_count": 0, "false_count": 1, "missing_count": 0, "null_count": 0, "invalid_count": 0, "valid_count": 1, "coverage": 1.0},
            "ordinary_fields": {"candidate_count": 1, "true_count": 0, "false_count": 1, "missing_count": 0, "null_count": 0, "invalid_count": 0, "valid_count": 1, "coverage": 1.0},
            "table_cells": {"candidate_count": 0, "true_count": 0, "false_count": 0, "missing_count": 0, "null_count": 0, "invalid_count": 0, "valid_count": 0, "coverage": None},
        },
        "details": [
            {"dimension": "field", "key": "id:name", "name": "氏名", "outcome": "C", "flag": False, "bucket": "TN"},
        ],
    }
    summary = _aggregate_results([
        {"bill_id": "BILL-1", "stem": "sample_D1", "bill_type": "FORM-A", "evaluation": evaluation},
        {"bill_id": "BILL-2", "stem": "sample_D2", "bill_type": "FORM-B", "evaluation": evaluation_b},
    ])

    assert [x["bill_type"] for x in summary["system_review_bill_type_metrics"]] == ["FORM-A", "FORM-B"]
    assert [x["rank"] for x in summary["system_review_bill_type_metrics"]] == [1, 2]
    assert summary["system_review_metrics"]["counts"] == {"TP": 1, "FP": 0, "FN": 1, "TN": 1}
    assert summary["system_review_field_metrics"][0]["name"] == "氏名"
    assert summary["system_review_field_metrics"][0]["system_intervention_rate"] == 1
    by_type = summary["system_review_bill_type_metrics"][0]
    assert by_type["bill_type"] == "FORM-A"
    assert by_type["overall"]["candidate_samples"] == 3
    assert by_type["ordinary_fields"]["coverage"] == 1
    assert by_type["table_cells"]["coverage"] == 0.5
    assert by_type["table_cells"]["missing_flag_count"] == 1
    assert by_type["marker_distribution"]["ordinary_fields"]["coverage"] == 1
    assert by_type["marker_distribution"]["table_cells"]["coverage"] == 2 / 3
    assert summary["system_review_marker_distribution"]["overall"]["candidate_count"] == 5
    assert summary["system_review_field_rankings"][0]["rank"] == 1
    assert summary["system_review_field_rankings"][0]["name"] == "氏名"
    assert summary["system_review_field_rankings"][0]["review_trigger_count"] == 1
    assert summary["system_review_coverage_threshold"] == 0.95
    assert len(summary["system_review_coverage_warnings"]) == 1
    warning = summary["system_review_coverage_warnings"][0]
    assert warning["warning_type"] == "DATA_COMPLETENESS"
    assert warning["is_product_defect"] is False
    assert {x["dimension"] for x in warning["dimensions"]} == {"overall", "table_cells"}
    column = summary["system_review_column_metrics"][0]
    assert column["column"] == "金額"
    assert column["counts"] == {"TP": 0, "FP": 0, "FN": 1, "TN": 0}
    assert column["missing_flag_count"] == 1
    assert column["coverage"] == 1 / 2

def test_raw_marker_distribution_counts_true_false_missing_null_and_invalid_separately():
    from app.modules.evaluation.system_review import _marker_distribution

    actual = {
        "fields": [
            {"name": "A", "value": "1"},
            {"name": "B", "value": "2", "needReview": None},
            {"name": "C", "value": "3", "needReview": "1"},
        ],
        "table_list": [{"tableName": "T", "table_fields": [[
            {"name": "X", "value": "a", "needReview": 1},
            {"name": "Y", "value": "b", "needReview": 0},
        ]]}],
    }

    result = _marker_distribution(actual)

    assert result["ordinary_fields"] == {
        "candidate_count": 3, "true_count": 0, "false_count": 0,
        "missing_count": 1, "null_count": 1, "invalid_count": 1,
        "valid_count": 0, "coverage": 0,
    }
    assert result["table_cells"] == {
        "candidate_count": 2, "true_count": 1, "false_count": 1,
        "missing_count": 0, "null_count": 0, "invalid_count": 0,
        "valid_count": 2, "coverage": 1,
    }
    assert result["overall"]["candidate_count"] == 5
    assert result["overall"]["coverage"] == 0.4
