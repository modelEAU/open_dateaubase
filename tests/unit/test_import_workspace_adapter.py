"""Unit tests for the Flow Import UI <-> DAG adapter and workbook/recipe serialization."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from app.components.import_workspace.adapter import (
    apply_ui_action,
    create_inline_entity,
    evaluate_workspace,
    initial_workspace_state,
    load_workbook_into_state,
    state_to_portable_recipe,
    state_to_workbook_config,
    submit_built_payloads,
    ui_step_to_dag_spec,
)


def _lookups() -> dict[str, list[dict]]:
    return {
        "SamplingPoint": [{"sampling_point_id": 10, "name": "Effluent", "label": "Effluent"}],
        "Parameter": [{"parameter_id": 20, "name": "TSS", "short_name": "TSS"}],
        "Unit": [{"unit_id": 30, "name": "mg/L", "symbol": "mg/L"}],
        "SampleKind": [{"sample_kind_id": 1, "name": "Field"}],
        "EventKind": [{"event_kind_id": 5, "name": "Calibration"}],
        "Channel": [{"channel_id": 7, "tag": "Solitax_R240", "name": "Solitax_R240"}],
        "Equipment": [{"equipment_id": 8, "identifier": "R240"}],
    }


def test_ui_step_translation_covers_all_flow_js_ops():
    assert ui_step_to_dag_spec({"op": "filter", "params": {"col": "A", "operator": "not_null"}}).op == "filter_rows"
    assert ui_step_to_dag_spec({"op": "virtual_column", "params": {"name": "s", "value": "{{sheet_name}}"}}).params["source"] == "sheet_name"
    assert ui_step_to_dag_spec({"op": "midpoint", "params": {"start_col": "a", "end_col": "b"}}).op == "composite_midpoint"
    assert ui_step_to_dag_spec({"op": "replicate_agg", "params": {"value_col": "c1,c2", "metrics": "mean,sd"}}).params["stats"] == ["mean", "std"]
    assert ui_step_to_dag_spec({"op": "window_lag", "params": {"col": "v", "lag": "1", "mode": "diff"}}).op == "window_row"
    assert ui_step_to_dag_spec({"op": "formula", "params": {"output": "tss", "expression": "a + b"}}).params["target"] == "tss"


def test_action_reducer_and_drop_sync_evaluation_with_cell_edit_f47():
    raw = pd.DataFrame(
        [
            ["Date", "Point", "TSS"],
            ["2026-03-01 08:30", "Effluent", "12.5"],
            ["2026-03-02 08:30", "Effluent", "14.0"],
        ]
    )
    state = initial_workspace_state(mode="drop_sync", target_kind="lab", workbook_name="Weekly TSS")
    state = apply_ui_action(state, {"type": "set_rows", "header_row": 1, "data_start_row": 2})
    state = apply_ui_action(state, {"type": "add_step", "op": "parse_datetime", "params": {"col": "Date", "timezone": "UTC"}})
    state = apply_ui_action(state, {"type": "connect", "source_col": "Date_utc", "target_key": "sample.sample_datetime_start"})
    state = apply_ui_action(state, {"type": "connect", "source_col": "Point", "target_key": "sample.sampling_point_id"})
    state = apply_ui_action(state, {"type": "connect", "source_col": "TSS", "target_key": "measurement.value"})
    state = apply_ui_action(state, {"type": "set_constant", "target_key": "measurement.parameter_id", "value": "TSS"})
    state = apply_ui_action(state, {"type": "set_constant", "target_key": "measurement.unit_id", "value": "mg/L"})
    state = apply_ui_action(state, {"type": "set_constant", "target_key": "batch.name", "value": "Batch 1"})
    state = apply_ui_action(state, {"type": "set_constant", "target_key": "batch.experiment_datetime", "value": "2026-03-02T10:00:00Z"})
    # F47 verbatim cell edit
    state = apply_ui_action(state, {"type": "cell_edit", "row_idx": 1, "col": "TSS", "value": "99.5"})

    surface, build_res, sync_diff = evaluate_workspace(state, grids={"Sheet1": raw}, lookups=_lookups())
    assert surface["accounting"]["emitted_rows"] == 2
    assert surface["accounting"]["new_rows"] == 2
    assert build_res is not None
    assert len(build_res.payloads) == 1
    values = [m["value"] for m in build_res.payloads[0]["measurements"]]
    assert 99.5 in values

    # Record commits and re-evaluate -> 0 New, 2 Unchanged (idempotent re-drop)
    assert sync_diff is not None
    state["committed_ledger"].update(sync_diff.ledger_updates)
    surface2, _, sync_diff2 = evaluate_workspace(state, grids={"Sheet1": raw}, lookups=_lookups())
    assert surface2["accounting"]["new_rows"] == 0
    assert surface2["accounting"]["unchanged_rows"] == 2
    assert sync_diff2 is not None and sync_diff2.counts["New"] == 0


def test_portable_recipe_strips_bindings_and_workbook_round_trips():
    state = initial_workspace_state(mode="live_sheet", target_kind="calibration", workbook_name="Solitax Log")
    state = apply_ui_action(state, {"type": "connect", "source_col": "Before", "target_key": "reading.as_found_value"})
    state = apply_ui_action(state, {"type": "resolve_entity", "table": "Channel", "raw_value": "Solitax R240", "target_id": 7})

    portable = state_to_portable_recipe(state)
    assert "entity_bindings" not in portable
    assert portable["target_kind"] == "calibration"
    assert portable["target_mappings"] == {"reading.as_found_value": "Before"}

    cfg = state_to_workbook_config(state, campaign_id=42)
    assert cfg["default_campaign_id"] == 42
    assert cfg["entity_bindings"] == {"Channel": {"Solitax R240": 7}}

    hydrated = load_workbook_into_state(
        {
            "name": "Solitax Log",
            "target_kind": "calibration",
            "recipe_json": portable,
            "config_json": cfg,
            "committed_hashes": {"abc": "def"},
        }
    )
    assert hydrated["mapping"] == {"reading.as_found_value": "Before"}
    assert hydrated["bindings"] == {"Channel": {"Solitax R240": 7}}
    assert hydrated["committed_ledger"] == {"abc": "def"}


def test_submit_and_inline_entity_creation():
    sent: list[dict] = []
    fake_api = SimpleNamespace(
        ingest_lab=lambda p: sent.append(p),
        create_laboratory=lambda d: {"laboratory_id": 55, **d},
    )
    new_id = create_inline_entity("Laboratory", "Ulaval Lab", api=fake_api)
    assert new_id == 55

    build = SimpleNamespace(payloads=[{"samples": [], "measurements": []}])
    diff_new = SimpleNamespace(counts={"New": 1, "Changed": 0, "Unchanged": 0})
    assert submit_built_payloads("lab", build, diff_new, api=fake_api) == {"submitted": 1, "skipped": 0}
    assert len(sent) == 1

    diff_unchanged = SimpleNamespace(counts={"New": 0, "Changed": 0, "Unchanged": 1})
    assert submit_built_payloads("lab", build, diff_unchanged, api=fake_api) == {"submitted": 0, "skipped": 1}
    assert len(sent) == 1
