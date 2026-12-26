"""Pure-Python adapter bridging ``import_workspace.flow_surface`` with ``import_engine`` and API payloads.

Translates UI action events and step descriptors from the 4-step progressive
disclosure Import Workbench into deterministic ``import_engine`` DAG steps,
4-domain payloads, Drop-to-Sync diffs, portable recipe JSON, campaign workbook
configs, and API submission calls.

Zero Streamlit imports — fully unit-testable in isolation.
"""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import io
import math
import re
import uuid
import zoneinfo
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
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
    fingerprint_payload_row,
    load_raw_grids,
    missing_mapped_columns,
    numbered_label,
    prepare_live_sheet_append,
    run_dag,
    run_multitab_sweep,
    strip_label_number,
)
from app.components.import_engine.builders import EVENT_ARC_FIELDS
from open_dateaubase.client import APIError
from open_dateaubase.import_recipes import (
    PortableRecipePayload,
    WorkbookConfigPayload,
    validate_and_sanitize_portable_recipe,
)

# Maximum preview rows sent to the browser DOM per render (keeps <50ms UI round-trip)
MAX_BROWSER_PREVIEW_ROWS = 250
MAX_RAW_PREVIEW_ROWS = 20
DAG_PREVIEW_LIMIT = 2000
#: Targets always evaluated to their last row; the others are cut to
#: ``DAG_PREVIEW_LIMIT`` rows until they are imported.
_LOGBOOK_KINDS = ("event", "calibration")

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
    "ProcessUnit": ("process_unit_id", "id"),
    "DataAcquisitionSystem": ("das_id", "id"),
    "SignalInterface": ("signal_interface_id", "id"),
    "Campaign": ("campaign_id", "id"),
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
    "Person": ("label", "full_name", "name", "email"),
    "QualityCode": ("name", "code", "label"),
    "EventKind": ("name", "label"),
    "Site": ("name", "label"),
    "ProcessUnit": ("name", "label"),
    "DataAcquisitionSystem": ("name", "label"),
    "SignalInterface": ("name", "label"),
    "Campaign": ("name", "label"),
}

DEFAULT_TIMEZONE = "America/Toronto"

#: What describes the layout of one sheet.
_SHEET_SETTINGS = ("header_row", "header_end_row", "data_start_row", "steps", "mapping", "constants")

#: Tables whose entries can be created from their name alone.
_CREATABLE_TABLES = frozenset({"Laboratory", "Person", "QualityCode", "EventKind", "Site", "Equipment"})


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
        "timezone": DEFAULT_TIMEZONE,  # zone of the times in the file, unless a value states its own
        "dayfirst": True,  # whether 03/04/2025 is 3 April
        "sheet_settings": {},  # sheet -> its _SHEET_SETTINGS, for the sheets left behind
        "steps": [],
        "mapping": {},  # target_key -> source/computed col name
        "constants": {},  # target_key -> literal string default
        "bindings": {},  # field_key or table -> {raw_label: entity_id}
        "cell_edits": {},  # sheet -> {"{sheet_row}::{part}::{col}": edited value} (JSON-safe)
        "last_import": None,  # outcome of the last import: {"text", "failures"}
        "live_rows": [],
        "committed_rows": [],
        "committed_ledger": {},  # identity_hash -> content_hash
        "show_history": True,
        "state_rev": 0,
    }


_ZONED_PREFIX = "\x00zoned:"
_TIME_HEADER_RE = re.compile(r"(time|hour|heure|hrs?)( of day)?", re.IGNORECASE)
_ABSENT_COLUMN_RE = re.compile(r"\w+: column (.+) not found\.")


def _is_full_name(text: str) -> bool:
    """Whether ``text`` gives one person's first and last names, not initials or several people."""
    words = text.split()
    return len(words) > 1 and all(len(w) > 1 and re.fullmatch(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", w) for w in words)


def _csv_list(val: Any) -> list[str]:
    if isinstance(val, (list, tuple)):
        return [str(v).strip() for v in val if str(v).strip()]
    return [part.strip() for part in str(val or "").split(",") if part.strip()]


def ui_step_to_dag_spec(
    step: Mapping[str, Any], *, timezone: str = DEFAULT_TIMEZONE, dayfirst: bool = True
) -> StepSpec:
    """Translate a UI step dict (from ``flow.js`` or saved recipe) into ``StepSpec``.

    ``timezone`` and ``dayfirst`` are the file's, for a step that does not say.
    """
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
                "dayfirst": dayfirst if p.get("dayfirst") in (None, "") else p["dayfirst"] in (True, "true"),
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
                "tz": str(p.get("tz") or p.get("timezone") or timezone),
                "fmt": None if fmt in (None, "", "auto") else str(fmt),
                "dayfirst": dayfirst if p.get("dayfirst") in (None, "") else p["dayfirst"] in (True, "true"),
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


def parse_cell_edits(raw_edits: Mapping[str, Any]) -> dict[tuple[int, int, str], Any]:
    """Convert one sheet's ``'row::part::col'`` keys into the tuples ``run_dag`` takes."""
    out: dict[tuple[int, int, str], Any] = {}
    for key, value in raw_edits.items():
        row, part, col = key.split("::", 2)
        out[int(row), int(part), col] = value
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
        if sheet and sheet != nxt.get("active_sheet"):
            if nxt.get("active_sheet") and nxt.get("mode") != "multitab":
                kept = nxt.setdefault("sheet_settings", {})
                kept[nxt["active_sheet"]] = {k: copy.deepcopy(nxt[k]) for k in _SHEET_SETTINGS}
                nxt.update(copy.deepcopy(kept.get(sheet) or {}))
            nxt["active_sheet"] = sheet
    elif kind == "reset_sheet":
        fresh = initial_workspace_state()
        nxt.update({k: fresh[k] for k in _SHEET_SETTINGS})
        nxt["active_step"] = 1
    elif kind == "set_dates":
        zone = str(action.get("timezone") or nxt["timezone"]).strip()
        if zone in zoneinfo.available_timezones():
            nxt["timezone"] = zone
        if action.get("dayfirst") is not None:
            nxt["dayfirst"] = action["dayfirst"] in (True, "true")
    elif kind == "join_time":
        date_col, time_col = str(action.get("date_col") or ""), str(action.get("time_col") or "")
        tgt = str(action.get("target_key") or "")
        if date_col and time_col and tgt:
            joined = f"{date_col} + {time_col}"
            nxt["steps"].append(
                {
                    "id": f"step_{len(nxt['steps']) + 1}_{uuid.uuid4().hex[:5]}",
                    "op": "combine_datetime",
                    "label": _UI_OP_LABELS["combine_datetime"],
                    "params": {"date_col": date_col, "time_col": time_col, "output": joined},
                }
            )
            nxt["mapping"][tgt] = joined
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
        col = str(action.get("col") or "")
        sheet_row = action.get("sheet_row")
        if col and sheet_row is not None:
            sheet = str(action.get("sheet") or nxt.get("active_sheet") or "")
            key = f"{int(sheet_row)}::{int(action.get('part') or 0)}::{col}"
            nxt["cell_edits"].setdefault(sheet, {})[key] = action.get("value")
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
    names = Counter(o["label"] for o in opts)
    for o in opts:
        if names[o["label"]] > 1:
            o["label"] = numbered_label(o["label"], o["id"])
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


def _zoned_dates(
    cat: Catalogue, mapping: Mapping[str, str], timezone: str, dayfirst: bool
) -> tuple[list[StepSpec], dict[str, str]]:
    """Steps that place every mapped date in the file's timezone, and the mapping to their results.

    A column that already states a zone keeps it.
    """
    steps: list[StepSpec] = []
    zoned = dict(mapping)
    for f in cat.fields:
        col = mapping.get(f.key)
        if f.value_type == "datetime" and col:
            zoned[f.key] = f"{_ZONED_PREFIX}{f.key}"
            steps.append(
                StepSpec(
                    id=f"_zoned_{f.key}",
                    op="parse_datetime",
                    params={
                        "column": col,
                        "target": zoned[f.key],
                        "tz": timezone,
                        "dayfirst": dayfirst,
                        "on_parse_error": "keep",
                    },
                )
            )
    return steps, zoned


def _zoned_constants(
    cat: Catalogue, constants: Mapping[str, str], timezone: str, dayfirst: bool
) -> tuple[dict[str, Any], list[str]]:
    """``constants`` with their dates placed in ``timezone``, and the dates that cannot be."""
    zoned: dict[str, Any] = dict(constants)
    errors: list[str] = []
    for f in cat.fields:
        text = constants.get(f.key)
        if f.value_type != "datetime" or not text:
            continue
        step = StepSpec(
            id="_constant",
            op="parse_datetime",
            params={"column": "v", "target": "v", "tz": timezone, "dayfirst": dayfirst, "on_parse_error": "keep"},
        )
        run = run_dag(pd.DataFrame({"v": [text]}, dtype=object), [step])
        if run.errors:
            errors.append(f"{f.label}: {run.errors[0].message}")
            zoned.pop(f.key)
        else:
            zoned[f.key] = run.df["v"].iloc[0]
    return zoned, errors


def _separate_time(
    df: pd.DataFrame, cat: Catalogue, mapping: Mapping[str, str], steps: Sequence[StepSpec]
) -> dict[str, str] | None:
    """A mapped date without times of day, beside a column of times that nothing uses."""
    used = {*mapping.values(), *(str(s.params.get("time_col")) for s in steps)}
    time_col = next(
        (str(c) for c in df.columns if str(c) not in used and _TIME_HEADER_RE.fullmatch(str(c).strip())), None
    )
    if time_col is None:
        return None
    for f in cat.fields:
        col = mapping.get(f.key)
        if f.value_type != "datetime" or not col or col not in df.columns:
            continue
        given = [v for v in df[col].tolist() if _clean_cell_str(v).strip()]
        if given and not any(re.search(r"\d\s*[:hH]\s*\d", _clean_cell_str(v).replace("T00:00:00", "")) for v in given):
            return {"target_key": f.key, "label": f.label, "date_col": col, "time_col": time_col}
    return None


def evaluate_workspace(
    state: Mapping[str, Any],
    *,
    grids: Mapping[str, pd.DataFrame] | None = None,
    lookups: Mapping[str, list[dict[str, Any]]] | None = None,
    full: bool = False,
    may_create: Callable[[str], bool] = lambda table: True,
) -> tuple[dict[str, Any], PayloadBuildResult | None, SyncDiffResult | None]:
    """Run ``import_engine`` on ``state`` and produce the exact ``flow_surface`` data dict.

    ``full`` evaluates every row of a long file, as an import must; without it a long
    lab or sensor file is cut to a preview, which ``build_warnings`` says.
    ``may_create`` tells whether the signed-in account can add an entry to a table.
    """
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
    timezone = str(state.get("timezone") or DEFAULT_TIMEZONE)
    dayfirst = bool(state.get("dayfirst", True))
    user_steps = [
        ui_step_to_dag_spec(s, timezone=timezone, dayfirst=dayfirst) for s in state.get("steps") or []
    ]
    if target_kind in _LOGBOOK_KINDS:
        # An entry whose date cannot be read stays in the table, where it can be corrected
        for step in user_steps:
            if step.op == "combine_datetime":
                step.params["on_error"] = "keep"
            elif step.op == "parse_datetime":
                step.params["on_parse_error"] = "keep"
    source_edits = {
        sheet: parse_cell_edits(edits) for sheet, edits in (state.get("cell_edits") or {}).items()
    }
    mapping = dict(state.get("mapping") or {})
    constants = dict(state.get("constants") or {})
    bindings = dict(state.get("bindings") or {})
    committed_ledger = dict(state.get("committed_ledger") or {})
    zoned_constants, constant_errors = _zoned_constants(cat, constants, timezone, dayfirst)
    date_steps, zoned_mapping = _zoned_dates(cat, mapping, timezone, dayfirst)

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
    dag_runs: list[tuple[str, DagResult]] = []  # in the order of the rows of df_out
    skipped_sheets: dict[str, str] = {}
    recipe_error: str | None = None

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
            given = {k for r in filled_rows for k in r}
            date_steps, zoned_mapping = _zoned_dates(
                cat, {k: c for k, c in eff_mapping.items() if c in given}, timezone, dayfirst
            )
            live_res = prepare_live_sheet_append(
                filled_rows,
                steps=[*user_steps, *date_steps],
                target_kind=target_kind,
                mapping={**eff_mapping, **zoned_mapping},
                bindings=bindings,
                defaults=zoned_constants,
                lookups=lookups,
                committed_ledger=committed_ledger,
                context={"sheet_name": "LiveSheet", "file_name": str(state.get("workbook_name") or "LiveSheet")},
            )
            dag_res = live_res.dag_result
            build_res = live_res.build_result
            sync_diff = live_res.sync_diff
            df_out = dag_res.df
            dag_runs = [("", dag_res)]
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
        all_steps = [select_step, *user_steps, *date_steps]
        ctx = {"sheet_name": active_sheet, "file_name": str(state.get("file_name") or "")}

        if mode == "multitab" and len(grids) > 1:
            sweep = run_multitab_sweep(
                grids,
                steps=all_steps,
                target_kind=target_kind,
                mapping=zoned_mapping,
                sheet_pattern=str(state.get("sheet_pattern") or "*"),
                bindings=bindings,
                defaults=zoned_constants,
                lookups=lookups,
                source_edits_by_sheet=source_edits,
                committed_ledger=committed_ledger,
                file_name=str(state.get("file_name") or ""),
                context=ctx,
            )
            df_out = sweep.combined_df
            sync_diff = sweep.sync_diff
            skipped_sheets = sweep.skipped_sheets
            row_positions: list[int] = []
            row_errors: dict[int, str] = {}
            offset = 0
            for sheet, tab in sweep.per_tab.items():
                dag_runs.append((sheet, tab.dag_result))
                row_positions += [offset + pos for pos in tab.build_result.row_positions]
                row_errors |= {offset + pos: f"[{sheet}] {msg}" for pos, msg in tab.build_result.row_errors.items()}
                offset += len(tab.dag_result.df)
            if not sweep.per_tab:
                recipe_error = "No sheet has the columns these steps and fields use."
            build_res = PayloadBuildResult(
                target_kind=target_kind,
                row_positions=row_positions,
                row_errors=row_errors,
                ignored_rows=sum(tab.build_result.ignored_rows for tab in sweep.per_tab.values()),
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
            try:
                dag_res = run_dag(
                    raw_grid,
                    all_steps,
                    context=ctx,
                    source_edits=source_edits.get(active_sheet),
                    preview_limit=None if full or target_kind in _LOGBOOK_KINDS else DAG_PREVIEW_LIMIT,
                )
                if missing := missing_mapped_columns(zoned_mapping, dag_res.df):
                    recipe_error = f"This sheet has no column {', '.join(map(repr, missing))}."
            except (KeyError, IndexError, ValueError) as exc:
                recipe_error = str(exc.args[0]) if exc.args else str(exc)
                if absent_col := _ABSENT_COLUMN_RE.fullmatch(recipe_error):
                    recipe_error = f"This sheet has no column {absent_col.group(1)}."
                try:
                    dag_res = run_dag(raw_grid, [select_step], context=ctx, preview_limit=DAG_PREVIEW_LIMIT)
                except (KeyError, IndexError, ValueError):
                    dag_res = None
            if dag_res is not None:
                df_out = dag_res.df
                dag_runs = [(active_sheet, dag_res)]
            if dag_res is not None and recipe_error is None and (mapping or constants):
                build_res = build_payloads_for(
                    target_kind,
                    df_out,
                    zoned_mapping,
                    bindings=bindings,
                    defaults=zoned_constants,
                    lookups=lookups,
                    row_numbers=[row for row, _ in dag_res.origins],
                )
                sync_diff = diff_against_committed(
                    build_res.row_payloads,
                    committed_ledger,
                    target_kind=target_kind,
                )
        effective_mapping = mapping
    else:
        effective_mapping = mapping

    for sheet in sheets_meta:
        sheet["matched"] = sheet["name"] not in skipped_sheets

    origins: list[tuple[str, int, int]] = []  # aligned with df_out: sheet, row in it, part of that row
    row_messages: dict[int, str] = {}  # position in df_out -> why the row cannot be imported
    lost_rows: list[str] = []  # rows a step had to drop
    build_warnings: list[str] = [f"Sheet '{name}' is skipped: {why}." for name, why in skipped_sheets.items()]
    several = len(dag_runs) > 1
    for sheet, run in dag_runs:
        prefix = f"[{sheet}] " if several else ""
        position = {origin: len(origins) + i for i, origin in enumerate(run.origins)}
        positions_of_row: dict[int, list[int]] = {}
        for (row, _), pos in position.items():
            positions_of_row.setdefault(row, []).append(pos)
        origins += [(sheet, row, part) for row, part in run.origins]
        for acc in run.accounting:
            total = step_accounting_by_id.setdefault(
                acc.step_id,
                {"input_rows": 0, "emitted_rows": 0, "filtered_rows": 0, "errored_rows": 0, "duration_ms": 0.0},
            )
            total["input_rows"] += acc.input_rows
            total["emitted_rows"] += acc.emitted_rows
            total["filtered_rows"] += acc.filtered_rows
            total["errored_rows"] += acc.errored_rows
            total["duration_ms"] = round(total["duration_ms"] + acc.duration_ms, 2)
            build_warnings += [prefix + w for w in acc.warnings]
        for rerr in run.errors:
            message = f"{prefix}Row {rerr.source_row}: {rerr.message}"
            if not rerr.kept:
                lost_rows.append(message)
                continue
            for pos in positions_of_row.get(rerr.source_row or 0, []):
                row_error_map.setdefault(pos, {})[rerr.column or "_row"] = rerr.message
                row_messages.setdefault(pos, message)
        if run.preview_truncated:
            build_warnings.append(
                f"Only the first {len(run.df)} of {run.total_input_rows} rows are shown and counted here; "
                "all of them are checked and imported when you import."
            )

    df_out = df_out.loc[:, [not str(c).startswith(_ZONED_PREFIX) for c in df_out.columns]]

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
    if len(df_out) and recipe_error is None and (effective_mapping or constants):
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
                    "can_create": may_create(item.fk_table)
                    and (
                        (item.fk_table == "SamplingPoint" and len(lookups.get("Site") or []) == 1)
                        or (item.fk_table == "Person" and _is_full_name(item.raw_value))
                        or (item.fk_table != "Person" and item.fk_table in _CREATABLE_TABLES)
                    ),
                }
            )

    # Build preview rows with sync status + cell errors
    row_status_by_idx: dict[int, str] = {}
    general_errors: list[str] = [*([recipe_error] if recipe_error else []), *constant_errors]
    if build_res is not None:
        build_warnings += build_res.warnings
        build_res.row_sources = [(origins[pos][0], origins[pos][1]) for pos in build_res.row_positions]
        listed = set(build_res.row_errors.values())
        general_errors += [e for e in build_res.errors if e not in listed]
        for pos, message in build_res.row_errors.items():
            row_messages.setdefault(pos, message)
            row_error_map.setdefault(pos, {"_row": message})
        if sync_diff is not None:
            for rdiff in (*sync_diff.new_rows, *sync_diff.unchanged_rows, *sync_diff.changed_rows):
                row_status_by_idx[build_res.row_positions[rdiff.row_index]] = rdiff.status.lower()
            seen = {fingerprint_payload_row(target_kind, row)[0] for row in build_res.row_payloads}
            absent = len(set(committed_ledger) - seen)
            if target_kind in _LOGBOOK_KINDS and absent and sync_diff.counts["New"]:
                build_warnings.append(
                    f"{absent} entries imported earlier are not in this file and stay recorded. If you changed "
                    "the date, kind or target of one, it counts as a new entry: remove the earlier one yourself."
                )
    build_errors = [*general_errors, *lost_rows, *(row_messages[pos] for pos in sorted(row_messages))]

    preview_columns = [str(c) for c in df_out.columns]
    preview_rows: list[dict[str, Any]] = []
    # Past the first rows of a long file, still show the ones to look at
    shown = set(range(min(MAX_BROWSER_PREVIEW_ROWS, len(df_out))))
    shown.update(sorted(row_messages)[:MAX_BROWSER_PREVIEW_ROWS])
    to_import = sorted(pos for pos, status in row_status_by_idx.items() if status != "unchanged")
    shown.update(to_import[:MAX_BROWSER_PREVIEW_ROWS])
    for pos in sorted(shown):
        errs = row_error_map.get(pos, {})
        # A row that was looked at and gave neither a record nor an error holds nothing to import
        built = build_res is not None and bool(build_res.row_positions)
        status = "error" if errs else row_status_by_idx.get(pos, "ignored" if built else "unchecked")
        row_values = df_out.iloc[pos]
        vals = {col: _clean_cell_str(row_values[col]) for col in preview_columns}
        sheet, sheet_row, part = origins[pos]
        preview_rows.append(
            {
                "row_idx": pos,
                "sheet": sheet,
                "sheet_row": sheet_row,
                "part": part,
                "status": status,
                "values": vals,
                "errors": errs,
            }
        )

    # Count only user-step filtered rows (never header rows skipped by select_block)
    accounts = [acc for _, run in dag_runs for acc in run.accounting]
    total_filtered = sum(a.filtered_rows for a in accounts if a.op != "select_block")
    total_errored = len(general_errors) + len(lost_rows) + len(row_messages)
    blocks = [a.emitted_rows for a in accounts if a.op == "select_block"]
    input_rows = sum(blocks) if blocks else len(df_out)
    accounting = {
        "input_rows": int(input_rows),
        "emitted_rows": int(len(df_out)),
        "filtered_rows": int(total_filtered),
        "errored_rows": int(total_errored),
        "new_rows": int(sync_diff.counts["New"]) if sync_diff else 0,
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
        "timezone": timezone,
        "dayfirst": dayfirst,
        "dates_mapped": bool(date_steps) or any(
            f.value_type == "datetime" and constants.get(f.key) for f in cat.fields
        ),
        "separate_time": _separate_time(df_out, cat, mapping, user_steps) if mode != "live_sheet" else None,
        "layout_misfit": recipe_error is not None,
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
        "build_errors": build_errors,
        "build_warnings": build_warnings,
        "last_import": state.get("last_import"),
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
        "header_end_row": state.get("header_end_row") or None,
        "data_start_row": max(2, int(state.get("data_start_row") or 2)),
        "sheet_pattern": state.get("sheet_pattern"),
        "timezone": state.get("timezone") or DEFAULT_TIMEZONE,
        "dayfirst": bool(state.get("dayfirst", True)),
        "steps": [
            {"id": s.get("id"), "op": s.get("op"), "params": dict(s.get("params") or {})}
            for s in (state.get("steps") or [])
        ],
        "target_mappings": dict(state.get("mapping") or {}),
        "default_values_by_name": {
            (k[:-3] if k.endswith("_id") else k): strip_label_number(str(v))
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
    base["header_end_row"] = recipe.get("header_end_row") or None
    base["data_start_row"] = max(
        (base["header_end_row"] or base["header_row"]) + 1, int(recipe.get("data_start_row") or 2)
    )
    base["sheet_pattern"] = recipe.get("sheet_pattern") or "*"
    base["timezone"] = recipe.get("timezone") or DEFAULT_TIMEZONE
    base["dayfirst"] = recipe.get("dayfirst") is not False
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


@dataclasses.dataclass
class SubmitSummary:
    """What became of each record of an import."""

    submitted: int = 0
    updated: int = 0
    skipped: int = 0  # already recorded as they are
    failures: list[str] = dataclasses.field(default_factory=list)
    failed_rows: set[tuple[str, int]] = dataclasses.field(default_factory=set)  # (sheet, row in it) still to import
    ledger_updates: dict[str, str] = dataclasses.field(default_factory=dict)  # only what is now recorded

    def text(self) -> str:
        parts = [f"{self.submitted} recorded"]
        if self.updated:
            parts.append(f"{self.updated} updated")
        if self.skipped:
            parts.append(f"{self.skipped} already recorded")
        if self.failures:
            parts.append(f"{len(self.failures)} not imported")
        return ", ".join(parts) + "."


class _NotApplied(Exception):
    """A record was left as it is; the message says why."""


_EVENT_DETAILS = ("is_instantaneous", "end_datetime", "performed_by_person_id", "notes")
_DETAIL_NAMES = {
    "is_instantaneous": "duration (single moment or not)",
    "end_datetime": "end",
    "performed_by_person_id": "person",
    "notes": "note",
}
_READING_DETAILS = ("channel_id", "as_found_value", "as_left_value", "raw_signal", "raw_signal_unit_id")


def _find_event(api: Any, event: Mapping[str, Any]) -> dict[str, Any] | None:
    """The recorded event of the same kind, on the same target, at the same start."""
    arc = next(f for f in EVENT_ARC_FIELDS if event.get(f) is not None)
    start = pd.Timestamp(event["start_datetime"])
    for candidate in api.list_events(**{arc: event[arc]}):
        if candidate["event_kind_id"] != event["event_kind_id"]:
            continue
        recorded = pd.Timestamp(candidate["start_datetime"])
        if (recorded.tz_localize("UTC") if recorded.tzinfo is None else recorded) == start:
            return candidate
    return None


def _event_changes(event: Mapping[str, Any], recorded: Mapping[str, Any]) -> dict[str, Any]:
    """Details of ``event`` that differ from the recorded one; ``None`` where it has none."""

    def comparable(key: str, value: Any) -> Any:
        if value is None or value == "":
            return None
        if key == "end_datetime":
            ts = pd.Timestamp(value)
            return ts.tz_localize("UTC") if ts.tzinfo is None else ts
        return value

    return {
        key: event.get(key)
        for key in _EVENT_DETAILS
        if comparable(key, event.get(key)) != comparable(key, recorded.get(key))
    }


def _same_readings(bundle: Mapping[str, Any], recorded: list[dict[str, Any]]) -> bool:
    def key(reading: Mapping[str, Any]) -> tuple[str, ...]:
        return tuple(str(reading.get(k)) for k in _READING_DETAILS)

    return sorted(map(key, bundle["readings"])) == sorted(map(key, recorded))


def _import_event(
    api: Any, target_kind: str, payload: Mapping[str, Any], *, from_this_workbook: bool
) -> str:
    """Record one event (with its readings), or bring the recorded one up to date.

    Returns ``"submitted"``, ``"updated"`` or ``"skipped"``. An event someone recorded
    otherwise is never overwritten.
    """
    calibration = target_kind == "calibration"
    event = payload["event"] if calibration else payload
    recorded = _find_event(api, event) if from_this_workbook else None
    if recorded is None:
        try:
            if calibration:
                api.record_event({k: v for k, v in payload.items() if k in ("event", "readings", "curves")})
            else:
                api.create_event(payload)
            return "submitted"
        except APIError as exc:
            if exc.status_code != 409:
                raise
            recorded = _find_event(api, event)
            if recorded is None:
                raise

    event_id = int(recorded["event_id"])
    changes = _event_changes(event, recorded)
    readings = api.get_event_readings(event_id) if calibration else []
    same_readings = not calibration or _same_readings(payload, readings)
    if not changes and same_readings:
        return "skipped"
    if not from_this_workbook:
        what = [_DETAIL_NAMES[k] for k in changes] + ([] if same_readings else ["readings"])
        raise _NotApplied(f"already recorded, but with another {' and another '.join(what)}; the recorded one is kept.")
    if cleared := [_DETAIL_NAMES[k] for k, v in changes.items() if v is None]:
        raise _NotApplied(f"the file no longer gives its {', '.join(cleared)}; remove it on the event itself.")
    if same_readings:
        api.update_event(event_id, changes)
        return "updated"
    if len(readings) > len(payload["readings"]) or api.get_event_curves(event_id):
        raise _NotApplied("the recorded calibration holds more than this file; correct it on the event itself.")
    api.update_event_record(
        event_id, {"event": changes or None, "readings": payload["readings"], "curves": payload.get("curves") or []}
    )
    return "updated"


def _submit_events(
    target_kind: str,
    build_res: PayloadBuildResult,
    sync_diff: SyncDiffResult | None,
    *,
    api: Any,
) -> SubmitSummary:
    if sync_diff is None:
        sync_diff = diff_against_committed(build_res.row_payloads, {}, target_kind=target_kind)
    diffs = {d.row_index: d for d in (*sync_diff.new_rows, *sync_diff.unchanged_rows, *sync_diff.changed_rows)}

    def identity(event: Mapping[str, Any]) -> tuple[Any, ...]:
        return event["event_kind_id"], event["start_datetime"], *(event.get(f) for f in EVENT_ARC_FIELDS)

    rows_of: dict[tuple[Any, ...], list[int]] = {}
    for index, row in enumerate(build_res.row_payloads):
        rows_of.setdefault(identity(row["event"] if target_kind == "calibration" else row), []).append(index)

    summary = SubmitSummary()
    unreachable: str | None = None
    for payload in build_res.payloads:
        indices = rows_of[identity(payload["event"] if target_kind == "calibration" else payload)]
        rows = [diffs[i] for i in indices]
        sources = [build_res.row_sources[i] for i in indices]
        if all(row.status == "Unchanged" for row in rows):
            summary.skipped += 1
            continue
        try:
            if unreachable is not None:
                raise _NotApplied(unreachable)
            known = any(row.status != "New" for row in rows)
            outcome = _import_event(api, target_kind, payload, from_this_workbook=known)
        except (APIError, _NotApplied) as exc:
            message = exc.message if isinstance(exc, APIError) else str(exc)
            if isinstance(exc, APIError) and exc.status_code in (502, 503, 504):
                unreachable = message
            sheet, number = sources[0]
            summary.failures.append(f"{f'[{sheet}] ' if sheet else ''}Row {number}: {message}")
            summary.failed_rows.update(sources)
            continue
        setattr(summary, outcome, getattr(summary, outcome) + 1)
        summary.ledger_updates.update({row.identity_hash: row.content_hash for row in rows})
    return summary


def submit_built_payloads(
    target_kind: str,
    build_res: PayloadBuildResult,
    sync_diff: SyncDiffResult | None,
    *,
    api: Any,
) -> SubmitSummary:
    """Submit ``New`` / ``Changed`` payloads to the appropriate REST endpoints.

    Events and calibrations go one by one: one that is refused does not stop the
    others.
    """
    if target_kind in _LOGBOOK_KINDS:
        return _submit_events(target_kind, build_res, sync_diff, api=api)

    if not build_res.payloads:
        return SubmitSummary()
    if sync_diff is not None and sync_diff.counts["New"] == 0 and sync_diff.counts["Changed"] == 0:
        return SubmitSummary(skipped=sync_diff.counts["Unchanged"])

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
    else:
        raise ValueError(f"Unsupported target_kind: {target_kind!r}")

    return SubmitSummary(
        submitted=submitted,
        skipped=sync_diff.counts["Unchanged"] if sync_diff is not None else 0,
        ledger_updates=dict(sync_diff.ledger_updates) if sync_diff is not None else {},
    )


def create_inline_entity(
    table: str, raw_value: str, *, api: Any, site_id: int | None = None
) -> int | None:
    """Create a missing entity inline (#65) and return its new primary key ID."""
    first_name, _, last_name = raw_value.strip().partition(" ")
    creators: dict[str, tuple[str, dict[str, Any], str]] = {
        "Laboratory": ("create_laboratory", {"name": raw_value}, "laboratory_id"),
        "Person": ("create_person", {"first_name": first_name, "last_name": last_name}, "person_id"),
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
    "SubmitSummary",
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
