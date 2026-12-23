"""Regression coverage for independent HTML pages built from immutable snapshots."""
from __future__ import annotations

from app.modules.evaluation.split_reports import render


def _snapshot():
    return {
        "run_id": "test-run",
        "recognition_date": "2026-12-10",
        "rule_version": "3.6.0",
        "summary": {
            "evaluated_bills": 1, "candidate_bills": 2, "fully_correct_bills": 0,
            "metrics": {"valid_accuracy": .5, "all_accuracy": .67,
                        "counts": {"C": 2, "W": 1, "M": 1, "E": 0, "Z": 2}},
            "row_metrics": {"row_exact_accuracy": 0, "matched_rows": 1},
            "system_review_metrics": {
                "system_intervention_rate": .5, "coverage": .5,
                "valid_samples": 2, "candidate_samples": 4,
                "counts": {"TP": 0, "FP": 1, "FN": 0, "TN": 1},
            },
            "system_review_bill_type_metrics": [],
            "table_column_metrics": [{
                "bill_type": "HG02-001", "table": "診療",
                "column": "点数", "valid_accuracy": 0.5,
                "all_accuracy": 0.5,
                "counts": {"C": 1,"W": 1,"M": 0,"E": 0,"Z": 0},
            }],
        },
        "bills": [{
            "bill_id": "bill-1", "bill_type": "HG02-001", "stem": "example",
            "evaluation": {
                "ordinary_fields": [
                    {"name": "患者氏名", "field_key": "name:患者氏名",
                     "actual": "<script>alert(1)</script>", "expected": "正",
                     "result": "W"},
                    {"name": "病院", "field_key": "name:病院",
                     "actual": "正", "expected": "正", "result": "C"},
                ],
                "tables": [{
                    "table_name": "診療", "columns": ["項目", "点数"],
                    "row_metrics": {"matched_rows": 1, "added_rows": 0,
                                    "deleted_rows": 0, "row_exact_accuracy": 0},
                    "metrics": {"counts": {"C": 1, "W": 1, "M": 0, "E": 0, "Z": 0}},
                    "rows": [{
                        "row_id": "r1", "row_status": "MATCHED",
                        "source_row_index": 0, "answer_row_index": 0,
                        "cell_details": {
                            "項目": {"actual": "診察", "expected": "診察", "result": "C"},
                            "点数": {"actual": "150", "expected": "180", "result": "W"},
                        },
                    }],
                }],
            },
        }],
        "exclusions": [{"bill_id":"other","stem":"excluded","reason":"缺少标准答案"}],
    }


def test_three_independent_html_views_preserve_snapshot_and_escape_values():
    snapshot = _snapshot()
    before = repr(snapshot)
    overview = render(snapshot, "overview")
    fields = render(snapshot, "fields")
    table = render(snapshot, "tables")
    assert repr(snapshot) == before
    assert "按账票与单项字段统计" in overview
    assert "表格字段列统计" in overview
    assert "系统标记介入与漏检" in overview
    assert "单值字段异常明细" in fields
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in fields
    assert "<script>alert(1)</script>" not in fields
    assert "表格字段对照明细" in table
    assert "IDP 点数" in table and "标准答案 点数" in table
    assert "150" in table and "180" in table
    assert 'href="?view=overview"' in fields
    assert 'href="?view=tables"' in overview
    assert "example" in table
    offline = render(snapshot, "overview", offline=True)
    assert 'href="evaluation_test-run_tables.html"' in offline
    assert 'href="evaluation_test-run.html"' not in offline
    assert "原版综合报告" not in offline
    assert "账票纳入与排除" not in offline
    assert '<details class="metric-guide">' in offline
    assert "漏检率 = FN/(TP+FN)" in offline


def test_overview_groups_bill_types_and_exposes_offline_search_controls():
    snapshot = _snapshot()
    snapshot["bills"].append({
        "bill_id": "bill-2", "bill_type": "HE02-001", "stem": "second",
        "evaluation": {"ordinary_fields": [
            {"name": "給付金", "field_key": "name:給付金", "result": "C"},
        ], "tables": []},
    })
    html = render(snapshot, "overview", offline=True)
    # Synthetic offline fixture for Playwright; never writes to project source files or customer data.
    from pathlib import Path
    fixture = Path(__file__).resolve().parents[2].joinpath("workspace/recovery/overview-report-fixture.html")
    fixture.parent.mkdir(parents=True, exist_ok=True)
    fixture.write_text(html, encoding="utf-8")
    assert 'id="overview-type"' in html
    assert 'id="overview-search"' in html
    assert 'id="overview-reset"' in html
    assert 'id="overview-visible"' in html
    assert 'data-bill-type="HG02-001"' in html
    assert 'data-bill-type="HE02-001"' in html
    assert 'data-search="' in html
    assert 'id="overview-no-results"' in html
    assert "患者氏名" in html and "給付金" in html
    assert "系统标记介入与漏检" in html
    assert "needReview 覆盖率" in html
    assert "evaluation_test-run_tables.html" in html
    assert "fetch(" not in html
    assert "querySelectorAll" in html


def test_historical_table_without_original_cell_details_shows_unavailable():
    snapshot = _snapshot()
    snapshot["bills"][0]["evaluation"]["tables"][0]["rows"][0].pop("cell_details")
    html = render(snapshot, "tables")
    assert "历史快照未保存单元格原值" in html
    assert "150" not in html and "180" not in html
