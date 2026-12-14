from __future__ import annotations

import json

from app.modules.recognition.classification import resolve_by_result_field


def _json(tmp_path, name, fields):
    path = tmp_path / name
    path.write_text(json.dumps({"fields": fields, "table_list": []}, ensure_ascii=False), encoding="utf-8")
    return path


def test_result_field_value_is_resolved_only_through_explicit_mapping(tmp_path):
    path = _json(tmp_path, "claim_D1.json", [{"name": "帳票ID", "value": " HG02-001J "}])
    result = resolve_by_result_field(
        [path], field_name="帳票ID", mapping={"hg02-001j": "HG02-001"}
    )
    assert result.classifications == {"claim_d1": "HG02-001"}
    assert result.errors == {}
    assert result.basis["claim_d1"] == {
        "strategy": "RESULT_JSON_FIELD_MAPPING",
        "field_name": "帳票ID",
        "field_value": "HG02-001J",
    }


def test_field_value_is_not_used_as_bill_type_when_mapping_is_missing(tmp_path):
    path = _json(tmp_path, "claim_D1.json", [{"name": "帳票ID", "value": "HG02-001J"}])
    result = resolve_by_result_field([path], field_name="帳票ID", mapping={})
    assert result.classifications == {}
    assert result.errors["claim_d1"][0] == "CLASSIFICATION_VALUE_UNMAPPED"
    assert "HG02-001J" in result.errors["claim_d1"][1]


def test_missing_empty_duplicate_and_explicit_unclassified_values(tmp_path):
    missing = _json(tmp_path, "missing.json", [{"name": "other", "value": "x"}])
    empty = _json(tmp_path, "empty.json", [{"name": "帳票ID", "value": "  "}])
    duplicate = _json(tmp_path, "duplicate.json", [
        {"name": "帳票ID", "value": "A"}, {"name": "帳票ID", "value": "B"}
    ])
    unclassified = _json(tmp_path, "unclassified.json", [{"name": "帳票ID", "value": "NOT_A_BILL"}])
    result = resolve_by_result_field(
        [missing, empty, duplicate, unclassified],
        field_name="帳票ID",
        mapping={"NOT_A_BILL": None},
    )
    assert result.errors["missing"][0] == "CLASSIFICATION_FIELD_MISSING"
    assert result.errors["empty"][0] == "CLASSIFICATION_FIELD_EMPTY"
    assert result.errors["duplicate"][0] == "CLASSIFICATION_FIELD_DUPLICATED"
    assert result.classifications["unclassified"] is None


def test_package_level_standard_fields_is_ignored(tmp_path):
    path = _json(tmp_path, "standard_fields.json", [{"name": "帳票ID", "value": "HG02-001J"}])
    result = resolve_by_result_field([path], field_name="帳票ID", mapping={"HG02-001J": "HG02-001"})
    assert result.classifications == {}
    assert result.errors == {}
