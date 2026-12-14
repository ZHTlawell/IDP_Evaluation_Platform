from app.modules.evaluation.engine import evaluate_json
from app.modules.evaluation.service import _render_table_cell_rows


def test_phase5_2_preserves_row_identity_and_cell_values_without_changing_metrics():
    actual = {
        "fields": [], "table_list": [{"tableName": "診療明細", "table_fields": [
            {"rowId": "R1", "項目": "ＡＢＣ 123", "金額": "100"},
            {"rowId": "R2", "項目": "多余", "金額": ""},
            {"rowId": "R3", "項目": "診察", "金額": "250"},
        ]}],
    }
    expected = {
        "fields": [], "table_list": [{"tableName": "診療明細", "table_fields": [
            {"rowId": "R3", "項目": "診察", "金額": "200"},
            {"rowId": "R1", "項目": "ABC123", "金額": "100"},
            {"項目": "<script>alert(1)</script>", "金額": ""},
        ]}],
    }
    mapping = [
        {"table_key": "table:0:診療明細", "row_key": "O1", "row_kind": "ORIGINAL", "source_row_index": 0, "answer_row_index": 1, "status": "ACTIVE"},
        {"table_key": "table:0:診療明細", "row_key": "O2", "row_kind": "ORIGINAL", "source_row_index": 1, "answer_row_index": None, "status": "DELETED"},
        {"table_key": "table:0:診療明細", "row_key": "O3", "row_kind": "ORIGINAL", "source_row_index": 2, "answer_row_index": 0, "status": "ACTIVE"},
        {"table_key": "table:0:診療明細", "row_key": "N1", "row_kind": "ADDED", "source_row_index": None, "answer_row_index": 2, "status": "ACTIVE"},
        {"table_key": "table:0:診療明細", "row_key": "N2", "row_kind": "ADDED", "source_row_index": None, "answer_row_index": None, "status": "CANCELLED"},
    ]
    result = evaluate_json(actual, expected, mapping)
    assert result["metrics"]["counts"] == {"C": 3, "W": 1, "M": 1, "E": 1, "Z": 0}
    assert result["row_metrics"]["matched_rows"] == 2
    assert result["row_metrics"]["added_rows"] == 1
    assert result["row_metrics"]["deleted_rows"] == 1
    assert result["row_metrics"]["cancelled_rows"] == 1
    rows = result["tables"][0]["rows"]
    assert [(x["row_id"], x["row_status"]) for x in rows] == [
        ("O1", "MATCHED"), ("O3", "MATCHED"), ("N1", "ADDED"), ("O2", "DELETED")
    ]
    assert rows[0]["source_row_index"] == 0 and rows[0]["answer_row_index"] == 1
    assert rows[1]["source_row_index"] == 2 and rows[1]["answer_row_index"] == 0
    assert rows[0]["cell_details"]["項目"] == {
        "actual": "ＡＢＣ 123", "expected": "ABC123", "result": "C", "scored": True
    }
    assert rows[1]["cell_details"]["金額"] == {
        "actual": "250", "expected": "200", "result": "W", "scored": True
    }
    assert rows[2]["cell_details"]["項目"]["actual"] is None
    assert rows[2]["cell_details"]["項目"]["expected"] == "<script>alert(1)</script>"
    assert rows[2]["cell_details"]["金額"]["result"] == "Z"
    assert rows[2]["cell_details"]["金額"]["scored"] is False
    assert rows[3]["cell_details"]["項目"]["expected"] is None
    assert rows[3]["cell_details"]["項目"]["result"] == "E"
    assert rows[3]["cell_details"]["金額"]["scored"] is False

    bill = {"bill_type": "HG02-001", "stem": "claim_D1", "evaluation": result}
    rendered = _render_table_cell_rows([bill])
    assert "识别值" not in rendered or "<td>" in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "<script>alert(1)</script>" not in rendered
    assert "ＡＢＣ 123" in rendered and "ABC123" in rendered
    assert 'data-report-filter="W"' in rendered
    assert 'data-report-filter="M"' in rendered
    assert 'data-report-filter="E"' in rendered
    assert 'data-report-filter="C"' in rendered
    assert 'data-report-filter="Z"' in rendered
    assert "不计入字段分母" in rendered


def test_phase5_2_cell_array_schema_and_custom_columns():
    actual = {"fields": [], "table_list": [{"tableName": "明細", "table_fields": [[
        {"name": "項目", "value": "<b>画像</b>", "needReview": 1},
        {"name": "金額", "value": "001"},
    ]]}]}
    expected = {"fields": [], "table_list": [{"tableName": "明細", "table_fields": [[
        {"name": "項目", "value": "画像"},
        {"name": "金額", "value": "001"},
    ]]}]}
    mapping = [{"table_key": "table:0:明細", "row_key": "O1", "row_kind": "ORIGINAL", "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE"}]
    result = evaluate_json(actual, expected, mapping, selected_table_columns={"table:0:明細": {"項目"}})
    assert result["metrics"]["counts"] == {"C": 0, "W": 1, "M": 0, "E": 0, "Z": 0}
    row = result["tables"][0]["rows"][0]
    assert list(row["cell_details"]) == ["項目"]
    assert row["cell_details"]["項目"]["actual"] == "<b>画像</b>"
    assert row["cell_details"]["項目"]["expected"] == "画像"
    rendered = _render_table_cell_rows([{"bill_type": "HE02-001", "stem": "name_D1", "evaluation": result}])
    assert "&lt;b&gt;画像&lt;/b&gt;" in rendered
    assert "<b>画像</b>" not in rendered


def test_phase5_2_old_snapshot_rows_without_values_do_not_invent_actual_expected():
    rendered = _render_table_cell_rows([{
        "bill_type": "HG02-001", "stem": "old_D1",
        "evaluation": {"tables": [{
            "table_name": "明細", "rows": [{"row_id": "O1", "row_status": "MATCHED", "cells": {"金額": "W"}}],
        }]},
    }])
    assert "旧快照未保存单元格原值" in rendered
    assert 'data-report-filter="W"' not in rendered
