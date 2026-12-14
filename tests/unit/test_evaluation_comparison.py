from app.modules.evaluation.comparison import build_comparison, comparison_reasons, build_trend_point


def _run(
    run_id: str,
    *,
    recognition_date: str = "2026-12-05",
    rule_version: str = "3.6.0",
    scope: dict | None = None,
    bill_ids: tuple[str, ...] = ("bill-1", "bill-2"),
    answer_versions: tuple[int, ...] = (1, 1),
    hashes: tuple[str, ...] = ("actual-a", "actual-b"),
    accuracy: float = 0.8,
) -> dict:
    bills = []
    for index, bill_id in enumerate(bill_ids):
        bills.append({
            "bill_id": bill_id,
            "bill_type": "HG02-001",
            "stem": f"claim_D{index + 1}",
            "source_relative_path": f"2026-12/source-{index}.pdf",
            "result_json_sha256": hashes[index],
            "answer_json_sha256": f"answer-{bill_id}-v{answer_versions[index]}",
            "answer_version": answer_versions[index],
            "evaluation": {"metrics": {"counts": {
                "C": int(round(accuracy * 10)), "W": 10 - int(round(accuracy * 10)),
                "M": 0, "E": 0, "Z": 0,
            }}},
        })
    summary = {
        "candidate_bills": len(bill_ids),
        "evaluated_bills": len(bill_ids),
        "excluded_bills": 0,
        "bill_exact_accuracy": accuracy,
        "metrics": {
            "counts": {"C": 8, "W": 1, "M": 1, "E": 0, "Z": 0},
            "valid_accuracy": accuracy,
            "all_accuracy": accuracy,
            "miss_rate": 0.1,
            "extra_rate": 0.0,
        },
        "row_metrics": {
            "row_detection_rate": 1.0, "missing_row_rate": 0.0,
            "extra_row_rate": 0.0, "row_exact_accuracy": 0.9,
        },
        "system_review_metrics": {
            "counts": {"TP": 2, "FP": 1, "FN": 1, "TN": 6},
            "system_intervention_rate": 0.3, "miss_rate": 1 / 3,
            "false_positive_rate": 1 / 7, "error_detection_rate": 2 / 3,
            "alert_precision": 2 / 3, "coverage": 1.0,
        },
        "ordinary_field_metrics": [{
            "bill_type": "HG02-001", "field_key": "id:name", "name": "氏名",
            "counts": {"C": 8, "W": 1, "M": 1, "E": 0, "Z": 0},
            "valid_accuracy": accuracy, "all_accuracy": accuracy,
            "miss_rate": 0.1, "extra_rate": 0.0,
        }],
        "table_column_metrics": [],
    }
    return {
        "run_id": run_id, "recognition_date": recognition_date,
        "rule_version": rule_version, "created_at": f"2026-12-05T10:0{run_id[-1]}:00+00:00",
        "scope": scope or {"recognition_date": recognition_date, "bill_ids": list(bill_ids), "selection": None},
        "summary": summary,
        "result": {"bills": bills, "exclusions": []},
    }


def test_comparison_allows_answer_revision_only_when_actual_samples_match():
    baseline = _run("run-1", accuracy=0.8)
    target = _run("run-2", answer_versions=(2, 1), accuracy=0.9)
    comparison = build_comparison(baseline, target)

    assert comparison["comparable"] is True
    assert abs(comparison["accuracy"]["metrics"][0]["delta"] - 0.1) < 1e-9
    assert comparison["sample_summary"]["answer_changed_bills"] == 1
    assert comparison["bill_type_deltas"][0]["identity"] == ["HG02-001"]
    assert abs(comparison["bill_type_deltas"][0]["metrics"][0]["delta"] - 0.1) < 1e-9
    assert comparison["answer_versions"][0]["baseline_answer_version"] == 1
    assert comparison["answer_versions"][0]["target_answer_version"] == 2


def test_comparison_rejects_cross_date_rule_scope_and_sample_changes():
    baseline = _run("run-1")
    cross_date = _run("run-2", recognition_date="2026-12-04")
    changed_rule = _run("run-3", rule_version="3.7.0")
    changed_scope = _run("run-4", scope={
        "recognition_date": "2026-12-05", "bill_ids": ["bill-1"], "selection": None,
    })
    changed_samples = _run("run-5", bill_ids=("bill-1", "bill-3"), hashes=("actual-a", "actual-c"))

    assert any("日期不同" in item for item in comparison_reasons(baseline, cross_date))
    assert any("规则版本不同" in item for item in comparison_reasons(baseline, changed_rule))
    assert any("评测范围不同" in item for item in comparison_reasons(baseline, changed_scope))
    assert any("账票集合不同" in item for item in comparison_reasons(baseline, changed_samples))


def test_comparison_rejects_actual_hash_change_even_when_scope_and_ids_match():
    baseline = _run("run-1")
    target = _run("run-2", hashes=("changed-actual", "actual-b"))
    reasons = comparison_reasons(baseline, target)
    assert any("RESULT JSON 哈希" in item for item in reasons)
    assert build_comparison(baseline, target)["comparable"] is False


def test_trend_point_uses_snapshot_metrics_without_recalculation():
    run = _run("run-1")
    point = build_trend_point(run)
    assert point["valid_accuracy"] == 0.8
    assert point["evaluated_bills"] == 2
    assert point["system_miss_rate"] == 1 / 3
