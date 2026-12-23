"""Pure-Python adapter bridging ``import_workspace.flow_surface`` with ``import_engine`` and API payloads.

Translates UI action events and step descriptors from the 4-step progressive
disclosure Import Workbench into deterministic ``import_engine`` DAG steps,
4-domain payloads, Drop-to-Sync diffs, portable recipe JSON, campaign workbook
configs, and API submission calls.

Zero Streamlit imports — fully unit-testable in isolation.
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import math
import uuid
from collections.abc import Mapping
from typing import Any, cast

import pandas as pd

from app.components.field_catalogue import Catalogue, catalogue_for
from app.components.import_engine import (
    DagResult,
    PayloadBuildResult,
    StepSpec,
    SyncDiffResult,
    build_payloads_for,
    collect_unresolved_entities,
    diff_against_committed,
    load_raw_grids,
    prepare_live_sheet_append,
    run_dag,
    run_multitab_sweep,
)
from open_dateaubase.import_recipes import (
    PortableRecipePayload,
    WorkbookConfigPayload,
    validate_and_sanitize_portable_recipe,
)

# Maximum preview rows sent to the browser DOM per render (keeps <50ms UI round-trip)
MAX_BROWSER_PREVIEW_ROWS = 250
MAX_RAW_PREVIEW_ROWS = 20
DAG_PREVIEW_LIMIT = 2000

_UI_OP_LABELS: dict[str, str] = {
    "filter": "Filter rows",
    "filter_rows": "Filter rows",
    "fill_down": "Fill down merged cells",
    "unpivot": "Unpivot wide columns",
    "unpivot_groups": "Unpivot wide columns",
    "virtual_column": "Add constant / virtual column",
    "add_virtual": "Add constant / virtual column",
    "split": "Split column",
    "regex_extract": "Extract with regex",
    "clean_text": "Clean text",
    "find_replace": "Find & replace",
    "conditional_map": "Map values",
    "parse_sentinel": "Handle <LOD / ND sentinels",
    "concat": "Combine columns",
    "combine_datetime": "Combine date + time",
    "parse_datetime": "Parse date & timezone",
    "date_diff": "Date difference",
    "midpoint": "Composite midpoint",
    "composite_midpoint": "Composite midpoint",
    "row_delta_t": "Row time interval",
    "parse_number": "Parse number",
    "replicate_agg": "Aggregate replicates",
    "aggregate_columns": "Aggregate replicates",
    "window_lag": "Row lag / diff",
    "window_row": "Row lag / diff",
    "formula": "Formula",
}

_UI_TO_API_SYNC_MODE: dict[str, str] = {
    "drop_sync": "drop_to_sync",
    "drop_to_sync": "drop_to_sync",
    "multitab": "drop_to_sync",
    "live_sheet": "live_sheet",
    "manual": "manual",
}

_API_TO_UI_SYNC_MODE: dict[str, str] = {
    "drop_to_sync": "drop_sync",
    "drop_sync": "drop_sync",
    "multitab": "multitab",
    "live_sheet": "live_sheet",
    "manual": "drop_sync",
}

_LOOKUP_ID_KEYS: dict[str, tuple[str, ...]] = {
    "SamplingPoint": ("sampling_point_id", "id"),
    "Parameter": ("parameter_id", "id"),
    "Unit": ("unit_id", "id"),
    "Laboratory": ("laboratory_id", "id"),
    "SampleKind": ("sample_kind_id", "id"),
    "SampleMaterialKind": ("sample_material_kind_id", "id"),
    "SampleCollectionKind": ("sample_collection_kind_id", "id"),
    "Equipment": ("equipment_id", "id"),
    "Channel": ("channel_id", "stream_id", "id"),
    "Person": ("person_id", "id"),
    "QualityCode": ("quality_code_id", "id"),
    "EventKind": ("event_kind_id", "id"),
    "Site": ("site_id", "id"),
}

_LOOKUP_LABEL_KEYS: dict[str, tuple[str, ...]] = {
    "SamplingPoint": ("name", "sampling_point", "label"),
    "Parameter": ("parameter_name", "name", "parameter", "short_name"),
    "Unit": ("unit_name", "symbol", "name", "unit"),
    "Laboratory": ("name", "laboratory"),
    "SampleKind": ("name", "label"),
    "SampleMaterialKind": ("name", "label"),
    "SampleCollectionKind": ("name", "label"),
    "Equipment": ("identifier", "name"),
    "Channel": ("tag_name", "tag", "name", "display_name"),
    "Person": ("full_name", "name", "email"),
    "QualityCode": ("name", "code", "label"),
    "EventKind": ("name", "label"),
    "Site": ("name", "label"),
}


def initial_workspace_state(
    *,
    mode: str = "drop_sync",
    target_kind: str = "lab",
    workbook_name: str = "Untitled Workbook",
) -> dict[str, Any]:
    """Create a fresh, serializable workspace state dictionary."""
    return {
        "mode": mode,
        "target_kind": target_kind,
        "workbook_name": workbook_name,
        "file_name": "",
        "active_sheet": "",
        "sheet_pattern": "*",
        "active_step": 1,  # 1: Sheet & rows, 2: Clean & reshape, 3: Map fields, 4: Review & import
        "header_row": 1,
        "header_end_row": None,
        "data_start_row": 2,
        "steps": [],
        "mapping": {},  # target_key -> source/computed col name
        "constants": {},  # target_key -> literal string default
        "bindings": {},  # field_key or table -> {raw_label: entity_id}
        "cell_edits": {},  # "{row_idx}::{col}" -> edited value (JSON-safe)
        "live_rows": [],
        "committed_rows": [],
        "committed_ledger": {},  # identity_hash -> content_hash
        "show_history": True,
        "state_rev": 0,
    }


def _csv_list(val: Any) -> list[str]:
    if isinstance(val, (list, tuple)):
        return [str(v).strip() for v in val if str(v).strip()]
    return [part.strip() for part in str(val or "").split(",") if part.strip()]


def ui_step_to_dag_spec(step: Mapping[str, Any]) -> StepSpec:
    """Translate a UI step dict (from ``flow.js`` or saved recipe) into ``StepSpec``."""
    step_id = str(step.get("id") or f"s_{uuid.uuid4().hex[:8]}")
    op = str(step.get("op") or "").strip()
    p = dict(step.get("params") or {})

    if op in ("filter", "filter_rows"):
        operator = str(p.get("operator") or "not_null")
        col = str(p.get("col") or p.get("column") or "").strip()
        dag_p: dict[str, Any] = {
            "drop_blank": operator in ("not_null", "blank"),
            "drop_error_tokens": operator in ("not_error", "error_tokens"),
            "drop_summary_rows": operator == "summary",
        }
        if col:
            dag_p["subset"] = [col]
            if operator == "not_null":
                dag_p["require_non_null"] = [col]
        if operator in ("gt", "gte", "lt", "lte") and col and p.get("value") not in (None, ""):
            wm_ops = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
            dag_p["watermark_column"] = col
            dag_p["watermark_value"] = p["value"]
            dag_p["watermark_op"] = wm_ops[operator]
        for k in (
            "drop_blank",
            "drop_error_tokens",
            "drop_summary_rows",
            "subset",
            "require_non_null",
            "watermark_column",
        ):
            if k in p:
                dag_p[k] = p[k]
        return StepSpec(id=step_id, op="filter_rows", params=dag_p)

    if op == "fill_down":
        cols = _csv_list(p.get("columns") or p.get("col"))
        return StepSpec(id=step_id, op="fill_down", params={"columns": cols})

    if op in ("unpivot", "unpivot_groups"):
        if "groups" in p or "value_vars" in p:
            return StepSpec(id=step_id, op="unpivot_groups", params=p)
        return StepSpec(
            id=step_id,
            op="unpivot_groups",
            params={
                "id_vars": _csv_list(p.get("id_cols") or p.get("id_vars")),
                "value_vars": _csv_list(p.get("value_cols") or p.get("value_vars")),
                "var_name": str(p.get("var_name") or "parameter"),
                "value_name": str(p.get("value_name") or "value"),
            },
        )

    if op in ("virtual_column", "add_virtual"):
        name = str(p.get("name") or p.get("column") or "virtual_col").strip()
        source = str(p.get("source") or p.get("kind") or "constant")
        val = p.get("value", "")
        if source == "constant" and str(val).strip() in ("{{sheet_name}}", "$sheet_name"):
            source = "sheet_name"
        elif source == "constant" and str(val).strip() in ("{{file_name}}", "$file_name"):
            source = "file_name"
        return StepSpec(id=step_id, op="add_virtual", params={"column": name, "source": source, "value": val})

    if op == "split":
        col = str(p.get("col") or p.get("column") or "")
        into = _csv_list(p.get("into") or p.get("output_columns"))
        return StepSpec(
            id=step_id,
            op="split",
            params={
                "column": col,
                "delimiter": str(p.get("delimiter") if p.get("delimiter") is not None else "_"),
                "into": into or [f"{col}_1", f"{col}_2"],
            },
        )

    if op == "regex_extract":
        col = str(p.get("col") or p.get("column") or "")
        pattern = str(p.get("pattern") or "")
        output = str(p.get("output") or "").strip()
        if output and "(?P<" not in pattern and "(" in pattern:
            pattern = pattern.replace("(", f"(?P<{output}>", 1)
        return StepSpec(
            id=step_id,
            op="regex_extract",
            params={"column": col, "pattern": pattern, "on_no_match": p.get("on_no_match", "null")},
        )

    if op == "clean_text":
        cols = _csv_list(p.get("columns") or p.get("col") or p.get("column"))
        case = str(p.get("case") or p.get("normalize_case") or "none")
        return StepSpec(
            id=step_id,
            op="clean_text",
            params={
                "columns": cols,
                "trim": bool(p.get("trim", True)),
                "collapse_whitespace": bool(p.get("collapse_whitespace", True)),
                "case": case,
                "strip_diacritics": bool(p.get("strip_diacritics", p.get("strip_accents", False))),
            },
        )

    if op == "find_replace":
        cols = _csv_list(p.get("columns") or p.get("col") or p.get("column"))
        return StepSpec(
            id=step_id,
            op="find_replace",
            params={
                "columns": cols,
                "find": str(p.get("find") or ""),
                "replace": str(p.get("replace") or ""),
                "regex": bool(p.get("regex", False)),
            },
        )

    if op == "conditional_map":
        col = str(p.get("col") or p.get("column") or "")
        mapping = dict(p.get("mapping") or {})
        if not mapping and p.get("match"):
            mapping = {str(p["match"]): str(p.get("output") or "")}
        return StepSpec(
            id=step_id,
            op="conditional_map",
            params={
                "column": col,
                "target": str(p.get("target") or p.get("output_column") or col),
                "mapping": mapping,
                "default": p.get("default"),
                "unmapped_as_error": bool(p.get("unmapped_as_error", False)),
            },
        )

    if op == "parse_sentinel":
        col = str(p.get("col") or p.get("column") or "")
        mult = str(p.get("multiplier") or "0.5").strip()
        sub = p.get("substitution")
        if not sub:
            sub = "half_lod" if mult == "0.5" else ("zero" if mult == "0" else "lod")
        return StepSpec(
            id=step_id,
            op="parse_sentinel",
            params={
                "column": col,
                "value_col": str(p.get("value_col") or f"{col}_num"),
                "quality_code_col": str(p.get("quality_code_col") or f"{col}_qc"),
                "raw_flag_col": str(p.get("raw_flag_col") or f"{col}_flag"),
                "substitution": sub,
            },
        )

    if op == "combine_datetime":
        return StepSpec(
            id=step_id,
            op="combine_datetime",
            params={
                "date_col": str(p.get("date_col") or p.get("date_column") or ""),
                "time_col": str(p.get("time_col") or p.get("time_column") or ""),
                "target": str(p.get("target") or p.get("output") or "timestamp"),
            },
        )

    if op == "parse_datetime":
        col = str(p.get("col") or p.get("column") or "")
        fmt = p.get("fmt") or p.get("format")
        return StepSpec(
            id=step_id,
            op="parse_datetime",
            params={
                "column": col,
                "target": str(p.get("target") or p.get("output_column") or f"{col}_utc"),
                "tz": str(p.get("tz") or p.get("timezone") or "America/Toronto"),
                "fmt": None if fmt in (None, "", "auto") else str(fmt),
                "dayfirst": p.get("dayfirst"),
                "dst_policy": str(p.get("dst_policy") or "raise"),
            },
        )

    if op == "date_diff":
        return StepSpec(
            id=step_id,
            op="date_diff",
            params={
                "start_col": str(p.get("start_col") or p.get("start_column") or ""),
                "end_col": str(p.get("end_col") or p.get("end_column") or ""),
                "target": str(p.get("target") or p.get("output") or "duration_min"),
                "unit": str(p.get("unit") or "minutes"),
            },
        )

    if op in ("midpoint", "composite_midpoint"):
        return StepSpec(
            id=step_id,
            op="composite_midpoint",
            params={
                "start_col": str(p.get("start_col") or p.get("start_column") or ""),
                "end_col": str(p.get("end_col") or p.get("end_column") or ""),
                "target": str(p.get("target") or p.get("output") or "midpoint_ts"),
            },
        )

    if op == "row_delta_t":
        return StepSpec(
            id=step_id,
            op="row_delta_t",
            params={
                "datetime_col": str(p.get("datetime_col") or p.get("col") or p.get("column") or ""),
                "target": str(p.get("target") or p.get("output") or "delta_t"),
                "unit": str(p.get("unit") or "seconds"),
                "mode": str(p.get("mode") or "prev"),
            },
        )

    if op == "parse_number":
        col = str(p.get("col") or p.get("column") or "")
        return StepSpec(
            id=step_id,
            op="parse_number",
            params={
                "column": col,
                "target": str(p.get("target") or p.get("output_column") or f"{col}_num"),
                "decimal_comma": str(p.get("decimal") or ".") == "," or bool(p.get("decimal_comma", True)),
                "unit_col": p.get("unit_col") or p.get("unit_output_column"),
            },
        )

    if op in ("replicate_agg", "aggregate_columns"):
        cols = _csv_list(p.get("columns") or p.get("value_col"))
        stats = _csv_list(p.get("stats") or p.get("metrics") or "mean,std,cv_pct")
        stats = ["std" if m == "sd" else m for m in stats]
        return StepSpec(
            id=step_id,
            op="aggregate_columns",
            params={
                "columns": cols,
                "stats": stats or ["mean"],
                "prefix": str(p.get("prefix") or "rep"),
                "cv_threshold": float(p["cv_threshold"]) if p.get("cv_threshold") not in (None, "") else None,
            },
        )

    if op in ("window_lag", "window_row"):
        col = str(p.get("col") or p.get("column") or "")
        return StepSpec(
            id=step_id,
            op="window_row",
            params={
                "column": col,
                "target": str(p.get("target") or p.get("output") or f"{col}_delta"),
                "func": str(p.get("func") or p.get("mode") or "diff"),
                "periods": int(p.get("periods") or p.get("lag") or 1),
            },
        )

    if op == "formula":
        return StepSpec(
            id=step_id,
            op="formula",
            params={
                "target": str(p.get("target") or p.get("output_column") or p.get("output") or "calc"),
                "expression": str(p.get("expression") or ""),
            },
        )

    return StepSpec(id=step_id, op=op, params=p)


def parse_cell_edits(raw_edits: Mapping[str, Any]) -> dict[tuple[int, str], Any]:
    """Convert JSON-safe ``'row::col'`` keys into ``(int, str)`` tuples for ``run_dag``."""
    out: dict[tuple[int, str], Any] = {}
    for key, value in raw_edits.items():
        if "::" not in key:
            continue
        r_str, col = key.split("::", 1)
        try:
            out[(int(r_str), col)] = value
        except ValueError:
            continue
    return out


def _auto_match_columns(columns: list[str], cat: Catalogue, existing: dict[str, str]) -> dict[str, str]:
    """Conservatively auto-match obvious column names to unmapped target fields."""
    out = dict(existing)
    used_cols = set(out.values())
    norm_cols = {c: c.strip().lower().replace("_", " ").replace("-", " ") for c in columns}

    hints: dict[str, tuple[str, ...]] = {
        "sample.sample_datetime_start": ("date_utc", "data_utc", "timestamp", "sample date", "sampling date", "datetime", "date"),
        "observation.timestamp": ("timestamp", "date_utc", "datetime", "date"),
        "event.start_datetime": ("date_utc", "start_datetime", "event date", "date", "timestamp"),
        "sample.sampling_point_id": ("sampling point", "sampling location", "station", "location", "site"),
        "measurement.parameter_id": ("parameter", "analyte", "variable"),
        "measurement.unit_id": ("unit", "units"),
        "measurement.value": ("value", "concentration", "result"),
        "observation.value": ("value", "reading", "measurement"),
        "reading.as_found_value": ("before", "as found", "as_found"),
        "reading.as_left_value": ("after", "as left", "as_left"),
        "event.notes": ("notes", "comment", "remarks", "description"),
        "event.event_kind_id": ("event kind", "event type", "activity", "action"),
    }

    for field in cat.fields:
        if field.key in out:
            continue
        candidates = hints.get(field.key, ()) + (field.label.lower(),)
        # Prefer computed *_utc / *_num columns when available
        ordered_cols = sorted(
            columns,
            key=lambda c: (0 if c.endswith(("_utc", "_num")) else 1, columns.index(c)),
        )
        matched: str | None = None
        for col in ordered_cols:
            if col in used_cols:
                continue
            nc = norm_cols[col]
            if any(h == nc or (len(h) >= 4 and h in nc) for h in candidates):
                matched = col
                break
        if matched is not None:
            out[field.key] = matched
            used_cols.add(matched)
    return out


def apply_ui_action(state: dict[str, Any], action: Mapping[str, Any]) -> dict[str, Any]:
    """Pure state reducer applying one ``flow_surface`` action dict to ``state``."""
    nxt = copy.deepcopy(state)
    kind = str(action.get("type") or "")

    if kind == "set_mode":
        mode = str(action.get("mode") or "drop_sync")
        if mode in ("live_sheet", "drop_sync", "multitab"):
            nxt["mode"] = mode
    elif kind == "set_step":
        step = int(action.get("step") or 1)
        nxt["active_step"] = min(4, max(1, step))
    elif kind == "select_sheet":
        sheet = str(action.get("sheet") or "")
        if sheet:
            nxt["active_sheet"] = sheet
    elif kind == "set_rows":
        hr = max(1, int(action.get("header_row") or 1))
        raw_end = action.get("header_end_row")
        he = max(hr, int(raw_end)) if raw_end not in (None, "", 0) else None
        min_data = (he or hr) + 1
        dr = max(min_data, int(action.get("data_start_row") or min_data))
        nxt["header_row"] = hr
        nxt["header_end_row"] = he if he and he > hr else None
        nxt["data_start_row"] = dr
    elif kind == "connect":
        src = str(action.get("source_col") or "")
        tgt = str(action.get("target_key") or "")
        if src and tgt:
            nxt["mapping"][tgt] = src
            nxt["constants"].pop(tgt, None)
    elif kind == "disconnect":
        tgt = str(action.get("target_key") or "")
        nxt["mapping"].pop(tgt, None)
    elif kind == "set_constant":
        tgt = str(action.get("target_key") or "")
        val = str(action.get("value") or "")
        if tgt:
            if val:
                nxt["constants"][tgt] = val
                nxt["mapping"].pop(tgt, None)
            else:
                nxt["constants"].pop(tgt, None)
    elif kind == "auto_map":
        cols = [str(c) for c in (action.get("columns") or [])]
        cat = catalogue_for(str(nxt.get("target_kind") or "lab"))
        nxt["mapping"] = _auto_match_columns(cols, cat, dict(nxt.get("mapping") or {}))
    elif kind == "add_step":
        op = str(action.get("op") or "").strip()
        if op:
            step_id = f"step_{len(nxt['steps']) + 1}_{uuid.uuid4().hex[:5]}"
            nxt["steps"].append(
                {
                    "id": step_id,
                    "op": op,
                    "label": _UI_OP_LABELS.get(op, op),
                    "params": dict(action.get("params") or {}),
                }
            )
    elif kind == "update_step":
        sid = str(action.get("step_id") or "")
        params = dict(action.get("params") or {})
        for s in nxt["steps"]:
            if s.get("id") == sid:
                s["params"] = params
                break
    elif kind == "remove_step":
        sid = str(action.get("step_id") or "")
        nxt["steps"] = [s for s in nxt["steps"] if s.get("id") != sid]
    elif kind == "reorder_step":
        sid = str(action.get("step_id") or "")
        direction = str(action.get("direction") or "")
        idx = next((i for i, s in enumerate(nxt["steps"]) if s.get("id") == sid), None)
        if idx is not None:
            swap = idx - 1 if direction == "up" else idx + 1
            if 0 <= swap < len(nxt["steps"]):
                nxt["steps"][idx], nxt["steps"][swap] = nxt["steps"][swap], nxt["steps"][idx]
    elif kind == "cell_edit":
        row_idx = int(action.get("row_idx", 0))
        col = str(action.get("col") or "")
        if col:
            nxt["cell_edits"][f"{row_idx}::{col}"] = action.get("value")
    elif kind == "live_rows_change":
        rows = action.get("rows")
        if isinstance(rows, list):
            nxt["live_rows"] = rows
    elif kind == "toggle_history":
        nxt["show_history"] = bool(action.get("show", True))
    elif kind == "resolve_entity":
        table = str(action.get("table") or "")
        field_key = str(action.get("field_key") or "")
        raw_val = str(action.get("raw_value") or "")
        target_id = action.get("target_id")
        if raw_val and target_id is not None:
            bind_key = field_key or table
            if bind_key:
                nxt["bindings"].setdefault(bind_key, {})[raw_val] = int(target_id)
            if table and table != bind_key:
                nxt["bindings"].setdefault(table, {})[raw_val] = int(target_id)

    nxt["state_rev"] = int(nxt.get("state_rev", 0)) + 1
    return nxt


def _clean_cell_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return ""
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        if pd.isna(v):
            return ""
        return v.isoformat()
    return str(v)


def _dtype_badge(series: pd.Series) -> str:
    if pd.api.types.is_datetime64_any_dtype(series):
        return "dt"
    if pd.api.types.is_numeric_dtype(series):
        return "num"
    return "text"


def _field_type_badge(value_type: str, fk_table: str | None) -> str:
    if fk_table:
        return "fk"
    if value_type in ("datetime", "dt"):
        return "dt"
    if value_type in ("number", "integer", "float", "int", "num"):
        return "num"
    return "text"


def _lookup_options(table: str, lookups: Mapping[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Return clean ``[{id, label}]`` options for a lookup table."""
    pool = lookups.get(table) or []
    id_keys = _LOOKUP_ID_KEYS.get(table, ("id",))
    label_keys = _LOOKUP_LABEL_KEYS.get(table, ("name", "label"))
    seen: set[int] = set()
    opts: list[dict[str, Any]] = []
    for row in pool:
        rid = None
        for k in id_keys:
            if row.get(k) is not None:
                rid = int(row[k])
                break
        label = ""
        for k in label_keys:
            val = row.get(k)
            if val is not None and str(val).strip():
                label = str(val).strip()
                break
        if rid is not None and label and rid not in seen:
            seen.add(rid)
            opts.append({"id": rid, "label": label})
    opts.sort(key=lambda o: o["label"].casefold())
    return opts


def _build_live_columns(
    cat: Catalogue, lookups: Mapping[str, list[dict[str, Any]]] | None = None
) -> list[dict[str, Any]]:
    cols: list[dict[str, Any]] = []
    lkp = lookups or {}
    for f in cat.fields:
        if f.scope in ("row", "measurement") or f.required:
            col_spec: dict[str, Any] = {
                "key": f.key,
                "label": f.label,
                "value_type": _field_type_badge(f.value_type, f.fk_table),
                "required": f.required,
            }
            if f.fk_table:
                opts = [o["label"] for o in _lookup_options(f.fk_table, lkp)]
                if opts:
                    col_spec["options"] = opts
            cols.append(col_spec)
    return cols[:10]


def evaluate_workspace(
    state: Mapping[str, Any],
    *,
    grids: Mapping[str, pd.DataFrame] | None = None,
    lookups: Mapping[str, list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], PayloadBuildResult | None, SyncDiffResult | None]:
    """Run ``import_engine`` on ``state`` and produce the exact ``flow_surface`` data dict."""
    mode = str(state.get("mode") or "drop_sync")
    target_kind = str(state.get("target_kind") or "lab")
    cat = catalogue_for(target_kind)
    grids = grids or {}
    lookups = lookups or {}

    sheet_names = list(grids.keys())
    active_sheet = str(state.get("active_sheet") or "")
    if sheet_names and active_sheet not in grids:
        active_sheet = sheet_names[0]

    header_row = max(1, int(state.get("header_row") or 1))
    raw_end = state.get("header_end_row")
    header_end_row = max(header_row, int(raw_end)) if raw_end not in (None, "", 0) else None
    min_data = (header_end_row or header_row) + 1
    data_start_row = max(min_data, int(state.get("data_start_row") or min_data))
    user_steps = [ui_step_to_dag_spec(s) for s in state.get("steps") or []]
    cell_edits = parse_cell_edits(state.get("cell_edits") or {})
    mapping = dict(state.get("mapping") or {})
    constants = dict(state.get("constants") or {})
    bindings = dict(state.get("bindings") or {})
    committed_ledger = dict(state.get("committed_ledger") or {})

    raw_preview_rows: list[list[str]] = []
    sheets_meta: list[dict[str, Any]] = []
    for sname, sdf in grids.items():
        sheets_meta.append(
            {
                "name": sname,
                "rows_count": int(len(sdf)),
                "cols_count": int(len(sdf.columns)),
                "matched": True,
                "active": sname == active_sheet,
            }
        )

    dag_res: DagResult | None = None
    build_res: PayloadBuildResult | None = None
    sync_diff: SyncDiffResult | None = None
    df_out = pd.DataFrame()
    step_accounting_by_id: dict[str, dict[str, Any]] = {}
    row_error_map: dict[int, dict[str, str]] = {}

    if mode == "live_sheet":
        live_cols = _build_live_columns(cat, lookups)
        eff_mapping = {c["key"]: c["key"] for c in live_cols}
        eff_mapping.update(mapping)
        filled_rows = [
            r
            for r in (state.get("live_rows") or [])
            if isinstance(r, Mapping) and any(str(v or "").strip() for v in r.values())
        ]
        if filled_rows:
            live_res = prepare_live_sheet_append(
                filled_rows,
                steps=user_steps,
                target_kind=target_kind,
                mapping=eff_mapping,
                bindings=bindings,
                defaults=constants,
                lookups=lookups,
                cell_edits=cell_edits,
                committed_ledger=committed_ledger,
                context={"sheet_name": "LiveSheet", "file_name": str(state.get("workbook_name") or "LiveSheet")},
            )
            dag_res = live_res.dag_result
            build_res = live_res.build_result
            sync_diff = live_res.sync_diff
            df_out = dag_res.df
        else:
            df_out = pd.DataFrame(columns=[c["key"] for c in live_cols])
        effective_mapping = eff_mapping
    elif grids:
        raw_grid = grids[active_sheet]
        for i in range(min(MAX_RAW_PREVIEW_ROWS, len(raw_grid))):
            raw_preview_rows.append([_clean_cell_str(v) for v in raw_grid.iloc[i].tolist()])

        select_params: dict[str, Any] = {
            "header_row": header_row,
            "data_start_row": data_start_row,
        }
        if header_end_row is not None and header_end_row > header_row:
            select_params["header_end_row"] = header_end_row
        select_step = StepSpec(id="_select_block", op="select_block", params=select_params)
        all_steps = [select_step, *user_steps]
        ctx = {"sheet_name": active_sheet, "file_name": str(state.get("file_name") or "")}

        if mode == "multitab" and len(grids) > 1:
            sweep = run_multitab_sweep(
                grids,
                steps=all_steps,
                target_kind=target_kind,
                mapping=mapping,
                bindings=bindings,
                defaults=constants,
                lookups=lookups,
                committed_ledger=committed_ledger,
                file_name=str(state.get("file_name") or ""),
                context=ctx,
            )
            df_out = sweep.combined_df
            sync_diff = sweep.sync_diff
            build_res = PayloadBuildResult(
                target_kind=target_kind,
                payloads=sweep.payloads,
                row_payloads=sweep.row_payloads,
                unresolved=[],
                errors=sweep.errors,
                warnings=sweep.warnings,
                counts=sweep.counts,
            )
            active_outcome = sweep.per_tab.get(active_sheet)
            if active_outcome is not None:
                dag_res = active_outcome.dag_result
        else:
            dag_res = run_dag(
                raw_grid,
                all_steps,
                context=ctx,
                cell_edits=cell_edits,
                preview_limit=DAG_PREVIEW_LIMIT,
            )
            df_out = dag_res.df
            if mapping or constants:
                build_res = build_payloads_for(
                    target_kind,
                    df_out,
                    mapping,
                    bindings=bindings,
                    defaults=constants,
                    lookups=lookups,
                )
                sync_diff = diff_against_committed(
                    build_res.row_payloads,
                    committed_ledger,
                    target_kind=target_kind,
                )
        effective_mapping = mapping
    else:
        effective_mapping = mapping

    if dag_res is not None:
        for acc in dag_res.accounting:
            step_accounting_by_id[acc.step_id] = {
                "input_rows": acc.input_rows,
                "emitted_rows": acc.emitted_rows,
                "filtered_rows": acc.filtered_rows,
                "errored_rows": acc.errored_rows,
                "duration_ms": round(acc.duration_ms, 2),
            }
        for rerr in dag_res.errors:
            row_error_map.setdefault(int(rerr.row_index), {})[rerr.column or "_row"] = rerr.message

    # Build source/virtual/computed column descriptors
    source_columns: list[dict[str, Any]] = []
    lineage = dag_res.column_lineage if dag_res is not None else {}
    for col in df_out.columns:
        col_str = str(col)
        origin = lineage.get(col_str, "")
        kind = (
            "computed"
            if origin and origin not in ("source", "_select_block")
            else ("virtual" if origin == "add_virtual" or col_str == "sheet_name" else "source")
        )
        raw_col = df_out[col]
        ser: pd.Series = raw_col.iloc[:, 0] if isinstance(raw_col, pd.DataFrame) else cast(pd.Series, raw_col)
        non_null = ser.dropna()
        samples = [_clean_cell_str(v) for v in non_null.head(3).tolist()]
        null_pct = round(float(ser.isna().to_numpy(dtype=bool).mean() * 100.0), 1) if len(ser) else 0.0
        source_columns.append(
            {
                "id": col_str,
                "name": col_str,
                "kind": kind,
                "dtype": _dtype_badge(ser),
                "samples": samples,
                "null_pct": null_pct,
            }
        )

    # Build steps with live per-step accounting
    ui_steps_out: list[dict[str, Any]] = []
    for s in state.get("steps") or []:
        sid = str(s.get("id") or "")
        acc_info = step_accounting_by_id.get(
            sid,
            {
                "input_rows": len(df_out),
                "emitted_rows": len(df_out),
                "filtered_rows": 0,
                "errored_rows": 0,
                "duration_ms": 0.0,
            },
        )
        ui_steps_out.append(
            {
                "id": sid,
                "op": str(s.get("op") or ""),
                "label": str(s.get("label") or _UI_OP_LABELS.get(str(s.get("op") or ""), str(s.get("op") or ""))),
                "params": dict(s.get("params") or {}),
                **acc_info,
            }
        )

    # Build target fields from field_catalogue.py + org lookup suggestions
    lookup_options_cache: dict[str, list[dict[str, Any]]] = {}
    target_fields: list[dict[str, Any]] = []
    for f in cat.fields:
        opts: list[str] = []
        if f.fk_table:
            if f.fk_table not in lookup_options_cache:
                lookup_options_cache[f.fk_table] = _lookup_options(f.fk_table, lookups)
            opts = [o["label"] for o in lookup_options_cache[f.fk_table]]
        target_fields.append(
            {
                "key": f.key,
                "label": f.label,
                "group": f.group,
                "scope": f.scope,
                "value_type": _field_type_badge(f.value_type, f.fk_table),
                "required": f.required,
                "help": f.help,
                "ref": f.ref,
                "fk_table": f.fk_table,
                "mapped_from": effective_mapping.get(f.key),
                "constant_value": constants.get(f.key, ""),
                "options": opts,
            }
        )

    # Collect unresolved entities for inline map/create (#65)
    unresolved_out: list[dict[str, Any]] = []
    if len(df_out) and (effective_mapping or constants):
        unresolved = collect_unresolved_entities(
            df_out,
            effective_mapping,
            lookups=lookups,
            bindings=bindings,
            target_kind=target_kind,
            defaults=constants,
        )
        for item in unresolved:
            top = item.suggestions[0] if item.suggestions else None
            tbl_opts = lookup_options_cache.get(item.fk_table)
            if tbl_opts is None:
                tbl_opts = _lookup_options(item.fk_table, lookups)
                lookup_options_cache[item.fk_table] = tbl_opts
            unresolved_out.append(
                {
                    "field_key": item.field_key,
                    "table": item.fk_table,
                    "raw_value": item.raw_value,
                    "suggestion": top.get("label") if isinstance(top, Mapping) else None,
                    "suggestion_id": top.get("id") if isinstance(top, Mapping) else None,
                    "count": item.row_count,
                    "options": tbl_opts,
                    "can_create": item.fk_table not in ("Parameter", "Unit"),
                }
            )

    # Build preview rows with sync status + cell errors
    row_status_by_idx: dict[int, str] = {}
    if sync_diff is not None:
        for rdiff in (*sync_diff.new_rows, *sync_diff.unchanged_rows, *sync_diff.changed_rows):
            row_status_by_idx[rdiff.row_index] = rdiff.status.lower()

    preview_columns = [str(c) for c in df_out.columns]
    preview_rows: list[dict[str, Any]] = []
    for pos in range(min(MAX_BROWSER_PREVIEW_ROWS, len(df_out))):
        orig_idx = int(df_out.index[pos]) if isinstance(df_out.index[pos], (int,)) else pos
        errs = row_error_map.get(orig_idx, {})
        status = "error" if errs else row_status_by_idx.get(pos, "new")
        vals = {col: _clean_cell_str(df_out.iloc[pos][col]) for col in preview_columns}
        preview_rows.append({"row_idx": orig_idx, "status": status, "values": vals, "errors": errs})

    # Count only user-step filtered rows (never header rows skipped by select_block)
    user_accounting = [a for a in (dag_res.accounting if dag_res else []) if a.op != "select_block"]
    total_filtered = sum(a.filtered_rows for a in user_accounting)
    total_errored = len(row_error_map) + (len(build_res.errors) if build_res else 0)
    input_rows = (
        dag_res.accounting[0].emitted_rows
        if (dag_res and dag_res.accounting and dag_res.accounting[0].op == "select_block")
        else len(df_out)
    )
    accounting = {
        "input_rows": int(input_rows),
        "emitted_rows": int(len(df_out)),
        "filtered_rows": int(total_filtered),
        "errored_rows": int(total_errored),
        "new_rows": int(sync_diff.counts["New"]) if sync_diff else int(len(df_out)),
        "unchanged_rows": int(sync_diff.counts["Unchanged"]) if sync_diff else 0,
        "changed_rows": int(sync_diff.counts["Changed"]) if sync_diff else 0,
    }

    surface_data = {
        "mode": mode,
        "target_kind": target_kind,
        "workbook_name": str(state.get("workbook_name") or "Untitled Workbook"),
        "file_name": str(state.get("file_name") or ""),
        "active_step": int(state.get("active_step") or 1),
        "sheets": sheets_meta,
        "header_row": header_row,
        "header_end_row": header_end_row,
        "data_start_row": data_start_row,
        "raw_preview_rows": raw_preview_rows,
        "source_columns": source_columns,
        "steps": ui_steps_out,
        "target_fields": target_fields,
        "preview_columns": preview_columns,
        "preview_rows": preview_rows,
        "committed_rows": list(state.get("committed_rows") or []),
        "live_columns": _build_live_columns(cat, lookups),
        "live_rows": list(state.get("live_rows") or []),
        "show_history": bool(state.get("show_history", True)),
        "unresolved_entities": unresolved_out,
        "build_errors": list(build_res.errors) if build_res else [],
        "accounting": accounting,
        "state_rev": int(state.get("state_rev", 0)),
    }
    return surface_data, build_res, sync_diff


def state_to_portable_recipe(state: Mapping[str, Any]) -> dict[str, Any]:
    """Serialize workspace state into a strictly sanitized ``PortableRecipePayload`` dict."""
    raw = {
        "schema_version": "1.0",
        "target_kind": str(state.get("target_kind") or "lab"),
        "header_row": max(1, int(state.get("header_row") or 1)),
        "data_start_row": max(2, int(state.get("data_start_row") or 2)),
        "sheet_pattern": state.get("sheet_pattern"),
        "steps": [
            {"id": s.get("id"), "op": s.get("op"), "params": dict(s.get("params") or {})}
            for s in (state.get("steps") or [])
        ],
        "target_mappings": dict(state.get("mapping") or {}),
        "default_values_by_name": {
            (k[:-3] if k.endswith("_id") else k): str(v)
            for k, v in (state.get("constants") or {}).items()
            if v is not None
        },
    }
    return validate_and_sanitize_portable_recipe(raw, strip_forbidden=True)


def state_to_workbook_config(
    state: Mapping[str, Any], *, campaign_id: int
) -> dict[str, Any]:
    """Serialize campaign-local entity bindings & sync mode into ``WorkbookConfigPayload``."""
    raw_mode = str(state.get("mode") or "drop_sync")
    api_sync_mode = _UI_TO_API_SYNC_MODE.get(raw_mode, "drop_to_sync")
    payload = WorkbookConfigPayload(
        sync_mode=api_sync_mode,  # type: ignore[arg-type]
        default_campaign_id=campaign_id,
        entity_bindings={
            str(tbl): {str(k): int(v) for k, v in m.items()}
            for tbl, m in (state.get("bindings") or {}).items()
            if isinstance(m, Mapping)
        },
    )
    return payload.model_dump(mode="json")


def load_workbook_into_state(
    workbook: Mapping[str, Any], current_state: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Hydrate workspace state from an API ``CampaignWorkbookOut`` response."""
    cfg = workbook.get("config_json") or {}
    raw_sync_mode = str(cfg.get("sync_mode") or "drop_to_sync")
    ui_mode = _API_TO_UI_SYNC_MODE.get(raw_sync_mode, "drop_sync")
    base = initial_workspace_state(
        mode=ui_mode,
        target_kind=str(workbook.get("target_kind") or "lab"),
        workbook_name=str(workbook.get("name") or "Workbook"),
    )
    recipe = workbook.get("recipe_json") or {}
    base["header_row"] = max(1, int(recipe.get("header_row") or 1))
    base["data_start_row"] = max(base["header_row"] + 1, int(recipe.get("data_start_row") or 2))
    base["sheet_pattern"] = recipe.get("sheet_pattern") or "*"
    base["steps"] = [
        {
            "id": str(s.get("id") or f"step_{i + 1}"),
            "op": str(s.get("op") or ""),
            "label": _UI_OP_LABELS.get(str(s.get("op") or ""), str(s.get("op") or "")),
            "params": dict(s.get("params") or {}),
        }
        for i, s in enumerate(recipe.get("steps") or [])
    ]
    base["mapping"] = dict(recipe.get("target_mappings") or {})
    field_keys = {f.key for f in catalogue_for(base["target_kind"]).fields}
    raw_defaults = recipe.get("default_values_by_name") or {}
    base["constants"] = {
        (k if k in field_keys else (f"{k}_id" if f"{k}_id" in field_keys else k)): str(v)
        for k, v in raw_defaults.items()
        if v is not None
    }
    base["bindings"] = dict(cfg.get("entity_bindings") or {})
    raw_hashes = workbook.get("committed_hashes")
    ledger: dict[str, str] = {}
    if isinstance(raw_hashes, Mapping):
        ledger = {str(k): str(v) for k, v in raw_hashes.items()}
    elif isinstance(raw_hashes, (list, tuple)):
        for item in raw_hashes:
            s = str(item)
            if ":" in s:
                id_h, content_h = s.split(":", 1)
                ledger[id_h] = content_h
            elif s:
                ledger[s] = s
    base["committed_ledger"] = ledger
    if current_state:
        base["active_sheet"] = str(current_state.get("active_sheet") or "")
        base["file_name"] = str(current_state.get("file_name") or "")
        base["state_rev"] = int(current_state.get("state_rev", 0)) + 1
        # Returning user with a loaded file + saved mappings: jump straight to Review & import
        if base["file_name"] and (base["mapping"] or base["constants"]):
            base["active_step"] = 4
    return base


def submit_built_payloads(
    target_kind: str,
    build_res: PayloadBuildResult,
    sync_diff: SyncDiffResult | None,
    *,
    api: Any,
) -> dict[str, int]:
    """Submit only ``New`` / ``Changed`` payloads to the appropriate REST endpoints."""
    if not build_res.payloads:
        return {"submitted": 0, "skipped": 0}
    if sync_diff is not None and sync_diff.counts["New"] == 0 and sync_diff.counts["Changed"] == 0:
        return {"submitted": 0, "skipped": sync_diff.counts["Unchanged"]}

    submitted = 0
    if target_kind == "lab":
        for payload in build_res.payloads:
            api.ingest_lab(payload)
            submitted += 1
    elif target_kind == "sensor":
        for payload in build_res.payloads:
            if "equipment_name" in payload and "das_name" not in payload:
                api.ingest_sensor_tagless(payload)
            else:
                api.ingest_sensor(payload)
            submitted += 1
    elif target_kind == "event":
        for payload in build_res.payloads:
            api.create_event(payload)
            submitted += 1
    elif target_kind == "calibration":
        for payload in build_res.payloads:
            body = {k: v for k, v in payload.items() if k in ("event", "readings", "curves")}
            api.record_event(body)
            submitted += 1
    else:
        raise ValueError(f"Unsupported target_kind: {target_kind!r}")

    skipped = sync_diff.counts["Unchanged"] if sync_diff is not None else 0
    return {"submitted": submitted, "skipped": skipped}


def create_inline_entity(
    table: str, raw_value: str, *, api: Any, site_id: int | None = None
) -> int | None:
    """Create a missing entity inline (#65) and return its new primary key ID."""
    creators: dict[str, tuple[str, dict[str, Any], str]] = {
        "Laboratory": ("create_laboratory", {"name": raw_value}, "laboratory_id"),
        "Person": ("create_person", {"first_name": raw_value, "last_name": ""}, "person_id"),
        "Parameter": ("create_parameter", {"parameter": raw_value}, "parameter_id"),
        "Unit": ("create_unit", {"unit": raw_value}, "unit_id"),
        "QualityCode": ("create_quality_code", {"name": raw_value}, "quality_code_id"),
        "EventKind": ("create_event_kind", {"name": raw_value}, "event_kind_id"),
        "Site": ("create_site", {"name": raw_value}, "site_id"),
        "Equipment": ("create_equipment", {"identifier": raw_value}, "equipment_id"),
    }
    if table == "SamplingPoint" and site_id is not None and hasattr(api, "create_sampling_location"):
        created = api.create_sampling_location(int(site_id), {"name": raw_value})
        val = created.get("sampling_point_id") or created.get("id")
        return int(val) if val is not None else None
    spec = creators.get(table)
    if spec is None:
        return None
    method_name, payload, pk = spec
    fn = getattr(api, method_name, None)
    if fn is None:
        return None
    created = fn(payload)
    val = created.get(pk) or created.get("id")
    return int(val) if val is not None else None


def read_uploaded_grids(raw_bytes: bytes, filename: str) -> dict[str, pd.DataFrame]:
    """Load raw grids from uploaded CSV/Excel bytes using ``import_engine.load_raw_grids``."""
    return load_raw_grids(io.BytesIO(raw_bytes), filename=filename)


__all__ = [
    "PortableRecipePayload",
    "apply_ui_action",
    "create_inline_entity",
    "evaluate_workspace",
    "initial_workspace_state",
    "load_workbook_into_state",
    "read_uploaded_grids",
    "state_to_portable_recipe",
    "state_to_workbook_config",
    "submit_built_payloads",
    "ui_step_to_dag_spec",
]
