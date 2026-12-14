from app.modules.evaluation.engine import classify_values, evaluate_json, normalize_value


def test_phase8_fixed_prd_field_denominators():
    pairs = [("x", "x")] * 7 + [("x", "y"), ("", "y"), ("x", "")] + [("", "")] * 2
    actual = {"fields": [{"id": str(i), "name": str(i), "value": a} for i, (a, b) in enumerate(pairs)]}
    expected = {"fields": [{"id": str(i), "name": str(i), "value": b} for i, (a, b) in enumerate(pairs)]}
    metrics = evaluate_json(actual, expected, [])["metrics"]
    assert metrics["counts"] == {"C": 7, "W": 1, "M": 1, "E": 1, "Z": 2}
    assert metrics["valid_accuracy"] == 0.7
    assert metrics["all_accuracy"] == 0.75
    assert metrics["miss_rate"] == metrics["extra_rate"] == 1 / 9
    empty = {"fields": [{"id": str(i), "name": str(i), "value": ""} for i in range(3)]}
    metrics = evaluate_json(empty, empty, [])["metrics"]
    assert metrics["valid_accuracy"] is None
    assert metrics["all_accuracy"] == 1
    assert metrics["miss_rate"] is None and metrics["extra_rate"] is None


def test_prd_normalization_is_narrow_and_preserves_meaningful_differences():
    assert classify_values("山田　太郎", "山田太郎") == "C"
    assert classify_values("ＡＢＣ１２３", "ABC123") == "C"
    assert classify_values(None, "") == "Z"
    assert classify_values("2026/12/01", "2026-12-01") == "W"
    assert classify_values("1,000", "1000") == "W"
    assert classify_values("00123", "123") == "W"
    assert classify_values("高橋", "髙橋") == "W"


def test_table_row_metrics_use_persisted_relations_not_array_positions():
    actual = {
        "fields": [
            {"id": "f1", "name": "名称", "value": "ＡＢＣ 123"},
            {"id": "f2", "name": "空值", "value": None},
            {"id": "f3", "name": "编号", "value": "00123"},
        ],
        "table_list": [{
            "tableName": "明細",
            "table_fields": [
                {"rowId": "R001", "日付": "2026-11-01", "金額": "100"},
                {"rowId": "R002", "日付": "2026-11-02", "金額": ""},
                {"rowId": "R003", "日付": "2026-11-03", "金額": "300"},
            ],
        }],
    }
    expected = {
        "fields": [
            {"id": "f1", "name": "名称", "value": "ABC123"},
            {"id": "f2", "name": "空值", "value": ""},
            {"id": "f3", "name": "编号", "value": "123"},
        ],
        "table_list": [{
            "tableName": "明細",
            "table_fields": [
                {"rowId": "R003", "日付": "2026-11-03", "金額": "301"},
                {"rowId": "R001", "日付": "2026-11-01", "金額": "100"},
                {"日付": "2026-11-04", "金額": ""},
            ],
        }],
    }
    relations = [
        {"table_key": "table:0:明細", "row_key": "R001", "row_kind": "ORIGINAL",
         "source_row_index": 0, "answer_row_index": 1, "status": "ACTIVE"},
        {"table_key": "table:0:明細", "row_key": "R002", "row_kind": "ORIGINAL",
         "source_row_index": 1, "answer_row_index": None, "status": "DELETED"},
        {"table_key": "table:0:明細", "row_key": "R003", "row_kind": "ORIGINAL",
         "source_row_index": 2, "answer_row_index": 0, "status": "ACTIVE"},
        {"table_key": "table:0:明細", "row_key": "N001", "row_kind": "ADDED",
         "source_row_index": None, "answer_row_index": 2, "status": "ACTIVE"},
    ]
    result = evaluate_json(actual, expected, relations)
    assert result["metrics"]["counts"] == {"C": 4, "W": 2, "M": 1, "E": 1, "Z": 1}
    assert result["metrics"]["valid_accuracy"] == 0.5
    assert result["metrics"]["all_accuracy"] == 5 / 9
    rows = result["row_metrics"]
    assert (rows["matched_rows"], rows["added_rows"], rows["deleted_rows"]) == (2, 1, 1)
    assert rows["row_detection_rate"] == 2 / 3
    assert rows["missing_row_rate"] == 1 / 3
    assert rows["extra_row_rate"] == 1 / 3
    assert rows["row_exact_accuracy"] == 1 / 4
    assert [(row["row_id"], row["row_status"]) for row in result["tables"][0]["rows"]] == [("R001", "MATCHED"), ("R003", "MATCHED"), ("N001", "ADDED"), ("R002", "DELETED")]


def test_cancelled_added_row_does_not_count_as_missing():
    actual = {"fields": [], "table_list": [{
        "tableName": "T", "table_fields": [{"rowId": "R1", "A": "1"}]
    }]}
    expected = {"fields": [], "table_list": [{
        "tableName": "T", "table_fields": [{"rowId": "R1", "A": "1"}]
    }]}
    relations = [
        {"table_key": "table:0:T", "row_key": "R1", "row_kind": "ORIGINAL",
         "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE"},
        {"table_key": "table:0:T", "row_key": "N001", "row_kind": "ADDED",
         "source_row_index": None, "answer_row_index": None, "status": "CANCELLED"},
    ]
    result = evaluate_json(actual, expected, relations)
    assert result["row_metrics"]["added_rows"] == 0
    assert result["row_metrics"]["cancelled_rows"] == 1
    assert result["row_metrics"]["missing_row_rate"] == 0


def test_missing_or_duplicate_row_mapping_is_rejected():
    actual = {"fields": [], "table_list": [{
        "tableName": "T", "table_fields": [{"rowId": "R1", "A": "1"}]
    }]}
    expected = actual
    with __import__("pytest").raises(ValueError, match="missing row relations"):
        evaluate_json(actual, expected, [])

def test_custom_field_scope_counts_only_selected_business_fields_and_columns():
    actual = {
        "fields": [
            {"id": "f1", "name": "姓名", "value": "Alice"},
            {"id": "f2", "name": "编号", "value": "001"},
        ],
        "table_list": [{
            "tableName": "明細",
            "table_fields": [{"rowId": "R001", "数量": "2", "金额": "100"}],
        }],
    }
    expected = {
        "fields": [
            {"id": "f1", "name": "姓名", "value": "Alice"},
            {"id": "f2", "name": "编号", "value": "002"},
        ],
        "table_list": [{
            "tableName": "明細",
            "table_fields": [{"rowId": "R001", "数量": "2", "金额": "200"}],
        }],
    }
    relations = [{
        "table_key": "table:0:明細", "row_key": "R001", "row_kind": "ORIGINAL",
        "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE",
    }]
    result = evaluate_json(
        actual, expected, relations,
        selected_field_keys={"id:f1"},
        selected_table_columns={"table:0:明細": {"数量"}},
    )
    assert result["metrics"]["counts"] == {"C": 2, "W": 0, "M": 0, "E": 0, "Z": 0}
    assert [x["field_key"] for x in result["ordinary_fields"]] == ["id:f1"]
    assert result["tables"][0]["columns"] == ["数量"]
    assert result["tables"][0]["column_metrics"][0]["counts"]["C"] == 1


def test_evaluation_engine_accepts_idp_cell_array_rows_without_mutating_source():
    actual = {
        "fields": [{"name": "氏名", "value": "山田"}],
        "table_list": [{"tableName": "明細", "table_fields": [[
            {"name": "項目", "value": "診察料", "needReview": 1},
            {"name": "金額", "value": "1200", "needReview": 0},
        ]]}],
    }
    expected = {
        "fields": [{"name": "氏名", "value": "山田"}],
        "table_list": [{"tableName": "明細", "table_fields": [[
            {"name": "項目", "value": "診察料"},
            {"name": "金額", "value": "1200"},
        ]]}],
    }
    relations = [{
        "table_key": "table:0:明細", "row_key": "R1", "row_kind": "ORIGINAL",
        "source_row_index": 0, "answer_row_index": 0, "status": "ACTIVE",
    }]

    result = evaluate_json(actual, expected, relations)

    assert result["metrics"]["counts"] == {"C": 3, "W": 0, "M": 0, "E": 0, "Z": 0}
    assert result["tables"][0]["column_metrics"][0]["counts"]["C"] == 1
    assert isinstance(actual["table_list"][0]["table_fields"][0], list)
    assert actual["table_list"][0]["table_fields"][0][0]["needReview"] == 1
