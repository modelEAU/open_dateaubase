"""Unit tests for portable import recipe & workbook config validation and tenant isolation."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from open_dateaubase.import_recipes import (
    FORBIDDEN_PORTABLE_KEYS,
    PORTABLE_RECIPE_SCHEMA_VERSION,
    PortableRecipePayload,
    WorkbookConfigPayload,
    validate_and_sanitize_portable_recipe,
    validate_workbook_config,
)


def _sample_recipe(target_kind: str = "lab") -> dict:
    return {
        "schema_version": PORTABLE_RECIPE_SCHEMA_VERSION,
        "target_kind": target_kind,
        "header_row": 1,
        "data_start_row": 2,
        "sheet_pattern": "Lab_*",
        "virtual_columns": [
            {"name": "iso_ts", "expr": "concat(Date, 'T', Time)"},
        ],
        "steps": [
            {"id": "s1", "op": "trim_whitespace", "columns": ["Station", "Parameter"]},
            {"id": "s2", "op": "parse_datetime", "source": "iso_ts", "timezone": "America/Toronto"},
        ],
        "target_mappings": {
            "iso_ts": "sample_datetime_start",
            "Station": "sampling_point_label",
            "Value": {"field": "value", "parameter": "COD", "unit": "mg/L"},
        },
        "default_values_by_name": {
            "parameter": "COD",
            "unit": "mg/L",
            "sample_kind": "Field",
            "sample_collection_kind": "Grab",
            "event_kind": "Maintenance",
        },
        "column_signatures": ["Date", "Time", "Station", "Parameter", "Value"],
        "validation_rules": [
            {"column": "Value", "rule": "non_negative"},
        ],
    }


@pytest.mark.parametrize("target_kind", ["lab", "sensor", "event", "calibration"])
def test_all_four_target_kinds_round_trip(target_kind: str) -> None:
    raw = _sample_recipe(target_kind)
    sanitized = validate_and_sanitize_portable_recipe(raw)
    assert sanitized["target_kind"] == target_kind
    assert sanitized["schema_version"] == PORTABLE_RECIPE_SCHEMA_VERSION
    assert sanitized["steps"] == raw["steps"]
    assert sanitized["default_values_by_name"]["parameter"] == "COD"

    # JSON string round-trip produces the exact same structure
    from_str = validate_and_sanitize_portable_recipe(json.dumps(sanitized))
    assert from_str == sanitized


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "rows",
        "data_rows",
        "committed_hashes",
        "entity_bindings",
        "org_id",
        "OrgId",
        "owner_account_id",
        "OwnerAccount_ID",
        "campaign_id",
        "Campaign_ID",
        "sampling_point_id",
        "SamplingPoint_ID",
        "equipment_id",
        "channel_id",
        "laboratory_id",
        "person_id",
        "site_id",
        "process_unit_id",
        "signal_interface_id",
        "data_acquisition_system_id",
        "dataRows",
        "entityBindings",
        "committedHashes",
    ],
)
def test_forbidden_keys_rejected_at_top_level_and_nested(forbidden_key: str) -> None:
    # Top-level injection
    top = {**_sample_recipe("lab"), forbidden_key: 123}
    with pytest.raises(ValueError, match="forbidden"):
        validate_and_sanitize_portable_recipe(top)

    # Nested inside steps
    nested_step = _sample_recipe("sensor")
    nested_step["steps"].append({"op": "bind", "params": {forbidden_key: 42}})
    with pytest.raises(ValueError, match="forbidden"):
        validate_and_sanitize_portable_recipe(nested_step)

    # Nested inside target_mappings
    nested_map = _sample_recipe("event")
    nested_map["target_mappings"]["ColX"] = {"field": "value", forbidden_key: [1, 2]}
    with pytest.raises(ValueError, match="forbidden"):
        validate_and_sanitize_portable_recipe(nested_map)

    # Nested inside validation_rules
    nested_rule = _sample_recipe("calibration")
    nested_rule["validation_rules"].append({"rule": "ref", "meta": [{forbidden_key: "x"}]})
    with pytest.raises(ValueError, match="forbidden"):
        validate_and_sanitize_portable_recipe(nested_rule)


def test_default_values_by_name_rejects_numeric_and_id_keys() -> None:
    bad_num = _sample_recipe("lab")
    bad_num["default_values_by_name"]["parameter"] = 17
    with pytest.raises(ValidationError, match="string name"):
        PortableRecipePayload.model_validate(bad_num)

    bad_id_key = _sample_recipe("lab")
    bad_id_key["default_values_by_name"]["parameter_id"] = "17"
    with pytest.raises(ValidationError, match="never ID key"):
        PortableRecipePayload.model_validate(bad_id_key)


def test_strip_forbidden_mode_defensively_cleans_nested_payload() -> None:
    dirty = {
        **_sample_recipe("lab"),
        "rows": [{"Station": "S1", "Value": 12.3}],
        "org_id": 99,
        "entity_bindings": {"S1": 501},
        "unknown_extra_field": "drop me",
    }
    dirty["steps"] = [
        {"op": "rename", "from": "A", "to": "B", "channel_id": 77, "nested": {"site_id": 3}},
    ]
    dirty["default_values_by_name"]["laboratory_id"] = 4
    dirty["default_values_by_name"]["unit_id"] = "9"
    dirty["default_values_by_name"]["numeric_param"] = 42

    cleaned = validate_and_sanitize_portable_recipe(dirty, strip_forbidden=True)
    serialized = json.dumps(cleaned)
    for key in ("rows", "org_id", "entity_bindings", "channel_id", "site_id", "laboratory_id", "unit_id"):
        assert key not in serialized
    assert "unknown_extra_field" not in cleaned
    assert cleaned["steps"] == [{"op": "rename", "from": "A", "to": "B", "nested": {}}]
    assert cleaned["default_values_by_name"]["parameter"] == "COD"
    assert "numeric_param" not in cleaned["default_values_by_name"]


def test_invalid_structure_and_row_bounds_rejected() -> None:
    bad_rows = _sample_recipe("sensor")
    bad_rows["header_row"] = 5
    bad_rows["data_start_row"] = 2
    with pytest.raises(ValueError, match="data_start_row"):
        validate_and_sanitize_portable_recipe(bad_rows)

    with pytest.raises(ValueError, match="valid JSON"):
        validate_and_sanitize_portable_recipe("{not json")

    with pytest.raises(ValueError, match="JSON object"):
        validate_and_sanitize_portable_recipe("[1, 2, 3]")

    with pytest.raises(ValidationError):
        validate_and_sanitize_portable_recipe({**_sample_recipe("lab"), "target_kind": "unknown"})


def test_forbidden_key_set_covers_all_required_org_local_ids() -> None:
    required = {
        "rows",
        "data_rows",
        "committed_hashes",
        "entity_bindings",
        "org_id",
        "owner_account_id",
        "campaign_id",
        "sampling_point_id",
        "equipment_id",
        "channel_id",
        "laboratory_id",
        "person_id",
        "site_id",
        "process_unit_id",
        "signal_interface_id",
        "data_acquisition_system_id",
    }
    assert required <= FORBIDDEN_PORTABLE_KEYS


def test_workbook_config_payload_allows_local_bindings_and_defaults() -> None:
    cfg = validate_workbook_config(
        {
            "recipe_overrides": {"header_row": 3},
            "entity_bindings": {
                "sampling_points": {"Influent": 12, "Effluent": 13},
                "channels": {"DO_1": 45},
            },
            "default_campaign_id": 7,
            "default_site_id": 2,
            "default_laboratory_id": 4,
            "default_equipment_id": 9,
            "default_channel_id": 45,
            "sync_mode": "drop_to_sync",
            "last_synced_at": "2026-12-23T12:00:00Z",
        }
    )
    assert cfg["entity_bindings"]["sampling_points"]["Influent"] == 12
    assert cfg["default_campaign_id"] == 7
    assert cfg["sync_mode"] == "drop_to_sync"

    empty = validate_workbook_config(None)
    assert empty == WorkbookConfigPayload().model_dump(mode="json")
    assert empty["entity_bindings"] == {}
    assert empty["sync_mode"] == "manual"
