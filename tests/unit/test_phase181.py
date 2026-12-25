from app.modules.evaluation.system_review import evaluate_system_review
from app.modules.evaluation.split_reports import overview


def test_confidence_source_and_thresholds():
    from app.modules.evaluation.system_review import simulate_thresholds

    actual = {"fields": [
        {"id": str(i), "name": str(i), "value": v, "confidence": score, "llmConfidence": 1}
        for i, (v, score) in enumerate([("ok", "0.7"), ("bad", .8), ("", .9), ("bad", 99)])]}
    expected = {"fields": [dict(f, value=v, confidence=1)
                           for f, v in zip(actual["fields"], ["ok", "ok", "", ""])]}
    review = evaluate_system_review(actual, expected, [])
    assert review["valid_samples"] == 0
    assert [x["confidence"] for x in review["details"]] == [.7, .8, .9, None]
    rows = simulate_thresholds(review["details"])
    assert [r["threshold"] for r in rows] == [.7, .8, .9]
    assert [r["accepted_accuracy"] for r in rows] == [2/3, .5, 1]
    assert [r["intervention_rate"] for r in rows] == [.25, .5, .75]
    assert [r["miss_rate"] for r in rows] == [.5, .5, 0]
    assert simulate_thresholds([])[0]["intervention_rate"] is None
    missing = simulate_thresholds([{"outcome": "C", "confidence": None}])[0]
    assert missing["accepted_accuracy"] is missing["miss_rate"] is None
    assert missing["intervention_rate"] == 1


def test_overview_compatibility():
    from app.modules.evaluation.system_review import simulate_thresholds

    for offline in (True, False):
        snapshot = {"run_id": "test", "summary": {"system_review_metrics": {"miss_rate": .123}}}
        assert "请重新评测" in overview(snapshot, offline=offline)
        snapshot["summary"]["confidence_thresholds"] = simulate_thresholds([])
        html = overview(snapshot, offline=offline)
        assert html.count('class="stat"') == 3
        assert "12.30%" in html and "自动通过精度" in html and "请重新评测" not in html


def test_active_cells_only():
    actual = {"fields": [], "table_list": [{"tableName": "T", "table_fields": [
        [{"name": "A", "value": "x", "confidence": .8, "needReview": True}],
        {"A": {"value": "y", "confidence": .7}}]}]}
    relations = [{"table_key": "table:0:T", "row_kind": kind, "status": status,
                  "source_row_index": i, "answer_row_index": i}
                 for i, kind, status in [(0, "ORIGINAL", "ACTIVE"), (1, "ORIGINAL", "ACTIVE"),
                                         (0, "ADDED", "ACTIVE"), (1, "ORIGINAL", "DELETED")]]
    review = evaluate_system_review(actual, actual, relations)
    assert [x["confidence"] for x in review["details"]] == [.8, .7]
    assert review["valid_samples"] == 1
