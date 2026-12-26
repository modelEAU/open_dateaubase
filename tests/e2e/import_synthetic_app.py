"""Standalone synthetic Streamlit app for testing ``import_workspace.flow_surface``.

Needs no API and no database. Run with ``streamlit run tests/e2e/import_synthetic_app.py``.
Query parameters:
- ``world``: unique namespace so each browser test begins with clean state.
- ``mode``: ``drop_sync`` (default) | ``live_sheet`` | ``multitab``.
- ``target_kind``: ``lab`` (default) | ``sensor`` | ``event`` | ``calibration``.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

_root = str(Path(__file__).resolve().parents[2])
if _root not in sys.path:
    sys.path.insert(0, _root)

import streamlit as st

from app.components import import_workspace, theme

st.set_page_config(
    page_title="Import Flow (Synthetic)",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def _initial_state(mode: str, target_kind: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "target_kind": target_kind,
        "active_step": 1,
        "workbook_name": "WRRF_Lab_Bench_2026Q1.xlsx",
        "sheets": [
            {"name": "Lab_TSS_COD", "rows_count": 5, "cols_count": 5, "matched": True, "active": True},
            {"name": "Calibration_pH", "rows_count": 12, "cols_count": 4, "matched": True, "active": False},
            {"name": "Analyst_Notes", "rows_count": 3, "cols_count": 2, "matched": False, "active": False},
        ],
        "header_row": 2,
        "data_start_row": 4,
        "raw_preview_rows": [
            ["WRRF Pilot Plant — Winter 2026 Bench Sheet", "", "", "", ""],
            ["Sample Date", "Sampling Point", "TSS_mgL", "COD_mgL", "Analyst Note"],
            ["ISO-8601", "Site Code", "mg/L", "mg/L", "Text"],
            ["2026-03-01 08:30", "Effluent", "14.2", "312", "Grab"],
            ["2026-03-01 12:30", "Influent", "248.5", "610", "Composite"],
            ["2026-03-02 08:30", "Effl-Weir", "16.8", "298", "Grab"],
            ["2026-03-02 12:30", "Effluent", "<0.5", "285", "Below LOD"],
            ["2026-03-03 08:30", "Influent", "231.0", "590", "Grab"],
        ],
        "source_columns": [
            {
                "id": "col_date",
                "name": "Sample Date",
                "kind": "source",
                "dtype": "dt",
                "samples": ["2026-03-01 08:30", "2026-03-01 12:30"],
                "null_pct": 0.0,
            },
            {
                "id": "col_station",
                "name": "Sampling Point",
                "kind": "source",
                "dtype": "text",
                "samples": ["Effluent", "Influent"],
                "null_pct": 0.0,
            },
            {
                "id": "col_tss",
                "name": "TSS_mgL",
                "kind": "source",
                "dtype": "num",
                "samples": ["14.2", "<0.5"],
                "null_pct": 0.0,
                "banner": "Solids Lab",
            },
            {
                "id": "col_cod",
                "name": "COD_mgL",
                "kind": "source",
                "dtype": "num",
                "samples": ["312", "610"],
                "null_pct": 0.0,
                "banner": "Solids Lab",
            },
            {
                "id": "col_notes",
                "name": "Analyst Note",
                "kind": "source",
                "dtype": "text",
                "samples": ["Grab", "Composite"],
                "null_pct": 12.0,
            },
        ],
        "steps": [],
        "target_fields": [
            {
                "key": "timestamp",
                "label": "Sample timestamp",
                "group": "When & where",
                "scope": "observation",
                "value_type": "dt",
                "required": True,
                "help": "UTC or timezone-aware sampling timestamp.",
                "ref": "lab_observation.timestamp",
                "fk_table": None,
                "mapped_from": "col_date",
                "constant_value": "",
            },
            {
                "key": "sampling_point",
                "label": "Sampling point",
                "group": "When & where",
                "scope": "sample",
                "value_type": "fk",
                "required": True,
                "help": "Physical sampling location inside the plant.",
                "ref": "sampling_point.label",
                "fk_table": "sampling_point",
                "mapped_from": "col_station",
                "constant_value": "",
            },
            {
                "key": "value",
                "label": "Measured value",
                "group": "The measurement",
                "scope": "observation",
                "value_type": "num",
                "required": True,
                "help": "Numeric analytical result in the series unit.",
                "ref": "lab_observation.value",
                "fk_table": None,
                "mapped_from": None,
                "constant_value": "",
            },
            {
                "key": "unit",
                "label": "Unit",
                "group": "The measurement",
                "scope": "series",
                "value_type": "fk",
                "required": True,
                "help": "Measurement unit registered in the unit table.",
                "ref": "unit.symbol",
                "fk_table": "unit",
                "mapped_from": None,
                "constant_value": "mg/L",
            },
            {
                "key": "comment",
                "label": "Analyst note",
                "group": "The sample",
                "scope": "sample",
                "value_type": "text",
                "required": False,
                "help": "Optional bench observation or sampling method note.",
                "ref": "lab_sample.comment",
                "fk_table": None,
                "mapped_from": None,
                "constant_value": "",
            },
        ],
        "preview_columns": ["Sample Date", "Sampling Point", "TSS_mgL", "COD_mgL", "Analyst Note"],
        "preview_rows": [
            {
                "row_idx": 1,
                "status": "new",
                "values": {
                    "Sample Date": "2026-03-01 08:30",
                    "Sampling Point": "Effluent",
                    "TSS_mgL": "14.2",
                    "COD_mgL": "312",
                    "Analyst Note": "Grab",
                },
                "errors": {},
            },
            {
                "row_idx": 2,
                "status": "unchanged",
                "values": {
                    "Sample Date": "2026-03-01 12:30",
                    "Sampling Point": "Influent",
                    "TSS_mgL": "248.5",
                    "COD_mgL": "610",
                    "Analyst Note": "Composite",
                },
                "errors": {},
            },
            {
                "row_idx": 3,
                "status": "changed",
                "values": {
                    "Sample Date": "2026-03-02 08:30",
                    "Sampling Point": "Effl-Weir",
                    "TSS_mgL": "16.8",
                    "COD_mgL": "298",
                    "Analyst Note": "Grab",
                },
                "errors": {},
            },
            {
                "row_idx": 4,
                "status": "error",
                "values": {
                    "Sample Date": "2026-03-02 12:30",
                    "Sampling Point": "Effluent",
                    "TSS_mgL": "<0.5",
                    "COD_mgL": "285",
                    "Analyst Note": "Below LOD",
                },
                "errors": {"TSS_mgL": "Below-LOD sentinel requires <LOD Sentinel transform or numeric edit"},
            },
            {
                "row_idx": 5,
                "status": "new",
                "values": {
                    "Sample Date": "2026-03-03 08:30",
                    "Sampling Point": "Influent",
                    "TSS_mgL": "231.0",
                    "COD_mgL": "590",
                    "Analyst Note": "Grab",
                },
                "errors": {},
            },
        ],
        "committed_rows": [
            {
                "row_idx": 1,
                "values": {
                    "timestamp": "2026-02-28 08:00 UTC",
                    "sampling_point": "Effluent",
                    "parameter": "TSS",
                    "value": "12.4",
                    "comment": "Routine morning grab",
                },
            },
            {
                "row_idx": 2,
                "values": {
                    "timestamp": "2026-02-28 14:00 UTC",
                    "sampling_point": "Influent",
                    "parameter": "COD",
                    "value": "580.0",
                    "comment": "24h composite",
                },
            },
        ],
        "live_columns": [
            {"key": "timestamp", "label": "Timestamp", "value_type": "dt", "required": True},
            {
                "key": "sampling_point",
                "label": "Sampling point",
                "value_type": "fk",
                "required": True,
                "options": ["Effluent", "Influent", "Aeration tank 2"],
            },
            {
                "key": "parameter",
                "label": "Parameter",
                "value_type": "fk",
                "required": True,
                "options": ["TSS", "COD", "NH4-N"],
            },
            {"key": "value", "label": "Value", "value_type": "num", "required": True},
            {"key": "comment", "label": "Comment", "value_type": "text", "required": False},
        ],
        "live_rows": [
            {"timestamp": "", "sampling_point": "", "parameter": "", "value": "", "comment": ""},
            {"timestamp": "", "sampling_point": "", "parameter": "", "value": "", "comment": ""},
        ],
        "show_history": True,
        "unresolved_entities": [
            {
                "table": "sampling_point",
                "raw_value": "Effl-Weir",
                "suggestion": "Effluent",
                "suggestion_id": 1,
                "count": 1,
            }
        ],
        "state_rev": 1,
        "cell_edits": [],
        "commits": [],
        "resolved_log": [],
        "last_action": None,
    }


def _recompute_accounting(state: dict[str, Any]) -> dict[str, int]:
    rows = state["preview_rows"]
    input_rows = len(rows)
    filtered_rows = sum(1 for s in state["steps"] if s["op"] == "filter")
    errored_rows = sum(1 for r in rows if r["status"] == "error" or bool(r.get("errors")))
    emitted_rows = max(0, input_rows - filtered_rows - errored_rows)
    new_rows = sum(1 for r in rows if r["status"] == "new" and not r.get("errors"))
    unchanged_rows = sum(1 for r in rows if r["status"] == "unchanged" and not r.get("errors"))
    changed_rows = sum(1 for r in rows if r["status"] == "changed" and not r.get("errors"))
    return {
        "input_rows": input_rows,
        "emitted_rows": emitted_rows,
        "filtered_rows": filtered_rows,
        "errored_rows": errored_rows,
        "new_rows": new_rows,
        "unchanged_rows": unchanged_rows,
        "changed_rows": changed_rows,
    }


def _apply_action(state: dict[str, Any], action: dict[str, Any]) -> None:
    kind = action.get("type")
    state["last_action"] = action
    state["state_rev"] += 1

    if kind == "set_mode":
        state["mode"] = action["mode"]

    elif kind == "set_step":
        state["active_step"] = min(4, max(1, int(action.get("step", 1))))

    elif kind == "select_sheet":
        target = action["sheet"]
        for sh in state["sheets"]:
            sh["active"] = sh["name"] == target

    elif kind == "set_rows":
        state["header_row"] = int(action["header_row"])
        state["data_start_row"] = int(action["data_start_row"])

    elif kind == "connect":
        src = action["source_col"]
        tgt = action["target_key"]
        for field in state["target_fields"]:
            if field["key"] == tgt:
                field["mapped_from"] = src
                field["constant_value"] = ""

    elif kind == "disconnect":
        tgt = action["target_key"]
        for field in state["target_fields"]:
            if field["key"] == tgt:
                field["mapped_from"] = None

    elif kind == "set_constant":
        tgt = action["target_key"]
        val = str(action.get("value", ""))
        for field in state["target_fields"]:
            if field["key"] == tgt:
                field["constant_value"] = val

    elif kind == "add_step":
        op = action["op"]
        params = dict(action.get("params") or {})
        step_id = f"step_{len(state['steps']) + 1}_{op}"
        labels = {
            "formula": f"Formula: {params.get('output', 'calc')}",
            "parse_sentinel": "<LOD Sentinel",
            "virtual_column": f"Virtual: {params.get('name', 'col')}",
            "filter": "Filter Rows",
            "fill_down": "Fill Down",
            "unpivot": "Unpivot",
            "split": "Split Column",
            "regex_extract": "Regex Extract",
            "clean_text": "Clean Text",
            "find_replace": "Find & Replace",
            "conditional_map": "Conditional Map",
            "combine_datetime": "Combine Date+Time",
            "parse_datetime": "Parse Date & TZ",
            "date_diff": "Date Diff",
            "midpoint": "Midpoint",
            "row_delta_t": "Row \u0394t",
            "parse_number": "Parse Number",
            "replicate_agg": "Replicate Aggregate",
            "window_lag": "Window Lag/Diff",
        }
        before_in = len(state["preview_rows"])
        if op == "parse_sentinel":
            mult = float(params.get("multiplier", 0.5) or 0.5)
            for row in state["preview_rows"]:
                val = str(row["values"].get("TSS_mgL", ""))
                if val.startswith("<"):
                    try:
                        num = float(val[1:].strip()) * mult
                        row["values"]["TSS_mgL"] = f"{num:g}"
                        row["errors"].pop("TSS_mgL", None)
                        if not row["errors"]:
                            row["status"] = "new"
                    except ValueError:
                        pass
        elif op == "formula":
            out_col = params.get("output") or "TSS_calc"
            if out_col not in state["preview_columns"]:
                state["preview_columns"].append(out_col)
                state["source_columns"].append(
                    {
                        "id": f"comp_{out_col}",
                        "name": out_col,
                        "kind": "computed",
                        "dtype": "num",
                        "samples": ["14.20", "248.50"],
                        "null_pct": 0.0,
                    }
                )
            for idx, row in enumerate(state["preview_rows"], start=1):
                row["values"][out_col] = f"{10.0 * idx:.2f}"
        elif op == "virtual_column":
            vname = params.get("name") or "virtual_col"
            vval = str(params.get("value", ""))
            if vname not in state["preview_columns"]:
                state["preview_columns"].append(vname)
                state["source_columns"].append(
                    {
                        "id": f"virt_{vname}",
                        "name": vname,
                        "kind": "virtual",
                        "dtype": "text",
                        "samples": [vval] if vval else [""],
                        "null_pct": 0.0,
                    }
                )
            for row in state["preview_rows"]:
                row["values"][vname] = vval

        acc_after = _recompute_accounting(state)
        state["steps"].append(
            {
                "id": step_id,
                "op": op,
                "label": labels.get(op, op),
                "params": params,
                "input_rows": before_in,
                "emitted_rows": acc_after["emitted_rows"],
                "filtered_rows": 1 if op == "filter" else 0,
                "errored_rows": acc_after["errored_rows"],
                "duration_ms": 0.8,
            }
        )

    elif kind == "update_step":
        sid = action["step_id"]
        params = dict(action.get("params") or {})
        for step in state["steps"]:
            if step["id"] == sid:
                step["params"] = params
                if step["op"] == "formula":
                    step["label"] = f"Formula: {params.get('output', 'calc')}"

    elif kind == "remove_step":
        sid = action["step_id"]
        state["steps"] = [s for s in state["steps"] if s["id"] != sid]

    elif kind == "reorder_step":
        sid = action["step_id"]
        direction = action["direction"]
        steps = state["steps"]
        idx = next((i for i, s in enumerate(steps) if s["id"] == sid), -1)
        if idx >= 0:
            swap = idx - 1 if direction == "up" else idx + 1
            if 0 <= swap < len(steps):
                steps[idx], steps[swap] = steps[swap], steps[idx]

    elif kind == "cell_edit":
        row_idx = int(action["row_idx"])
        col = str(action["col"])
        value = str(action["value"])  # Verbatim propagation (F47) — never strip or coerce!
        state["cell_edits"].append({"row_idx": row_idx, "col": col, "value": value})
        for row in state["preview_rows"]:
            if row["row_idx"] == row_idx:
                row["values"][col] = value
                if col in row.get("errors", {}):
                    try:
                        float(value)
                        row["errors"].pop(col, None)
                        if not row["errors"]:
                            row["status"] = "changed"
                    except ValueError:
                        pass

    elif kind == "live_rows_change":
        state["live_rows"] = [dict(r) for r in (action.get("rows") or [])]

    elif kind == "toggle_history":
        state["show_history"] = bool(action.get("show", True))

    elif kind == "resolve_entity":
        tbl = action["table"]
        raw = action["raw_value"]
        state["resolved_log"].append(
            {
                "table": tbl,
                "raw_value": raw,
                "action": action["action"],
                "target_id": action.get("target_id"),
            }
        )
        state["unresolved_entities"] = [
            e for e in state["unresolved_entities"] if not (e["table"] == tbl and e["raw_value"] == raw)
        ]

    elif kind == "commit":
        commit_mode = action.get("mode", state["mode"])
        if commit_mode == "live_sheet":
            incoming_rows = action.get("rows")
            if isinstance(incoming_rows, list):
                state["live_rows"] = [dict(r) for r in incoming_rows]
            filled = [
                r for r in state["live_rows"] if any(str(v).strip() != "" for v in r.values())
            ]
            state["commits"].append({"mode": commit_mode, "rows": filled})
            next_idx = len(state["committed_rows"]) + 1
            for row in filled:
                state["committed_rows"].append({"row_idx": next_idx, "values": dict(row)})
                next_idx += 1
            state["live_rows"] = [
                {c["key"]: "" for c in state["live_columns"]},
            ]
        else:
            state["commits"].append(
                {
                    "mode": commit_mode,
                    "mappings": {f["key"]: f["mapped_from"] for f in state["target_fields"] if f["mapped_from"]},
                    "row_count": len(state["preview_rows"]),
                }
            )


def _get_state() -> dict[str, Any]:
    q = st.query_params
    world = q.get("world", "default")
    mode = q.get("mode", "drop_sync")
    target_kind = q.get("target_kind", "lab")
    if st.session_state.get("_synthetic_world") != world:
        st.session_state["_synthetic_world"] = world
        st.session_state["_synthetic_state"] = _initial_state(mode, target_kind)
    return st.session_state["_synthetic_state"]


def _on_surface_action() -> None:
    comp = st.session_state.get("import_flow")
    action = comp.get("action") if isinstance(comp, dict) else getattr(comp, "action", None)
    if action:
        _apply_action(_get_state(), action)


def main() -> None:
    theme.inject_css()
    import_workspace.page_css()
    state = _get_state()
    accounting = _recompute_accounting(state)

    payload = {
        "mode": state["mode"],
        "target_kind": state["target_kind"],
        "active_step": state["active_step"],
        "workbook_name": state["workbook_name"],
        "sheets": state["sheets"],
        "header_row": state["header_row"],
        "data_start_row": state["data_start_row"],
        "raw_preview_rows": state["raw_preview_rows"],
        "source_columns": state["source_columns"],
        "steps": state["steps"],
        "target_fields": state["target_fields"],
        "preview_columns": state["preview_columns"],
        "preview_rows": state["preview_rows"],
        "committed_rows": state["committed_rows"],
        "live_columns": state["live_columns"],
        "live_rows": state["live_rows"],
        "show_history": state["show_history"],
        "unresolved_entities": state["unresolved_entities"],
        "accounting": accounting,
        "state_rev": state["state_rev"],
    }

    with st.container(key="import_ws"):
        import_workspace.flow_surface(
            payload,
            key="import_flow",
            on_change=_on_surface_action,
        )

    # Zero-footprint state mirror for browser E2E assertions against Python session_state.
    snapshot = {
        "mode": state["mode"],
        "active_step": state["active_step"],
        "state_rev": state["state_rev"],
        "mappings": {f["key"]: f["mapped_from"] for f in state["target_fields"]},
        "constants": {f["key"]: f.get("constant_value", "") for f in state["target_fields"]},
        "steps": [{"id": s["id"], "op": s["op"], "params": s["params"]} for s in state["steps"]],
        "accounting": accounting,
        "cell_edits": state["cell_edits"],
        "preview_row_4_tss": next(
            (r["values"].get("TSS_mgL") for r in state["preview_rows"] if r["row_idx"] == 4),
            None,
        ),
        "live_rows": state["live_rows"],
        "committed_count": len(state["committed_rows"]),
        "show_history": state["show_history"],
        "commits": state["commits"],
        "unresolved_count": len(state["unresolved_entities"]),
        "header_row": state["header_row"],
        "data_start_row": state["data_start_row"],
        "last_action": state["last_action"],
    }
    st.html(
        '<div data-testid="python-state-mirror" '
        'style="position:fixed;left:-9999px;top:0;width:1px;height:1px;overflow:hidden;pointer-events:none;">'
        f"{html.escape(json.dumps(snapshot))}</div>"
    )


main()
