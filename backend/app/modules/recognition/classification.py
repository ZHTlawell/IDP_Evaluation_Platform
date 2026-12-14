"""Pluggable bill classification strategies for C platform.

Phase 1 reads RESULT JSON fields[*].name == configured field name and resolves
its value through an explicit mapping. The source value is never bill_type by
itself. Future strategies can implement the same resolver contract.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping
import json


@dataclass(frozen=True)
class ClassificationResolution:
    classifications: dict[str, str | None]
    errors: dict[str, tuple[str, str]]
    basis: dict[str, dict[str, str | None]]


def _field_values(data: Any, field_name: str) -> list[Any]:
    if not isinstance(data, dict):
        return []
    fields = data.get("fields")
    if not isinstance(fields, list):
        return []
    return [
        field.get("value")
        for field in fields
        if isinstance(field, dict) and field.get("name") == field_name
    ]


def resolve_by_result_field(
    json_paths: list[Path],
    *,
    field_name: str,
    mapping: Mapping[str, str | None],
) -> ClassificationResolution:
    """Resolve each JSON filename stem through a configured field-value map.

    A mapping value of None is an explicit UNCLASSIFIED decision. Missing,
    blank, duplicate, malformed or unmapped fields remain UNKNOWN with errors.
    """
    normalized_map: dict[str, str | None] = {}
    for raw_value, bill_type in mapping.items():
        key = str(raw_value).strip().casefold()
        if not key:
            raise ValueError("Classification mapping contains an empty source value")
        if bill_type is not None and (not isinstance(bill_type, str) or not bill_type.strip()):
            raise ValueError(f"Invalid bill_type mapping for {raw_value!r}")
        normalized_map[key] = bill_type.strip() if isinstance(bill_type, str) else None

    classifications: dict[str, str | None] = {}
    errors: dict[str, tuple[str, str]] = {}
    basis: dict[str, dict[str, str | None]] = {}
    for path in json_paths:
        if path.name.casefold() == "standard_fields.json":
            continue
        stem = path.stem.casefold()
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors[stem] = ("CLASSIFICATION_JSON_INVALID",
                            f"Cannot read classification source JSON: {type(exc).__name__}")
            continue
        values = _field_values(data, field_name)
        if len(values) == 0:
            errors[stem] = ("CLASSIFICATION_FIELD_MISSING",
                            f"Classification field '{field_name}' is missing from RESULT JSON")
            continue
        if len(values) > 1:
            errors[stem] = ("CLASSIFICATION_FIELD_DUPLICATED",
                            f"Classification field '{field_name}' appears more than once")
            continue
        raw_value = values[0]
        value = str(raw_value).strip() if raw_value is not None else ""
        basis[stem] = {"strategy": "RESULT_JSON_FIELD_MAPPING",
                       "field_name": field_name, "field_value": value or None}
        if not value:
            errors[stem] = ("CLASSIFICATION_FIELD_EMPTY",
                            f"Classification field '{field_name}' is empty")
            continue
        map_key = value.casefold()
        if map_key not in normalized_map:
            errors[stem] = ("CLASSIFICATION_VALUE_UNMAPPED",
                            f"Classification field '{field_name}' value '{value}' has no configured bill_type mapping")
            continue
        classifications[stem] = normalized_map[map_key]
    return ClassificationResolution(classifications, errors, basis)


def resolve_classifications(json_relative_paths: list[str], workspace: Path,
                            config: Mapping[str, Any]) -> ClassificationResolution:
    """Dispatch through the configured strategy; additional strategies are pluggable."""
    strategy = config.get("strategy", "RESULT_JSON_FIELD_MAPPING")
    if strategy != "RESULT_JSON_FIELD_MAPPING":
        raise ValueError(f"Unsupported classification strategy: {strategy}")
    field_name = config.get("field_name", "帳票ID")
    mapping = config.get("mapping", {})
    if not isinstance(field_name, str) or not field_name.strip():
        raise ValueError("classification.field_name must be a non-empty string")
    if not isinstance(mapping, dict):
        raise ValueError("classification.mapping must be an object")
    paths = [workspace.joinpath(*Path(p).parts) for p in json_relative_paths]
    return resolve_by_result_field(paths, field_name=field_name, mapping=mapping)
