"""Viewport-filling 3-lane Column-to-Field Flow Import work surface.

A browser-driven Streamlit v2 component (``st.components.v2.component``) for
open_datEAUbase's unified data-import workflow. All HTML, CSS and JavaScript are
vendored locally with zero external network requests.

Layout (fills ``100dvh`` with zero outer page scroll at desktop viewports):
- Header Strip (40px): mode tabs (Live Sheet, Drop-to-Sync, Multi-Tab), target
  domain badge, row accounting pill, sync diff pills, and primary commit action.
- Lane 1 (Left): workbook sheets (Multi-Tab), visual header/data-row selector
  (Drop-to-Sync / Multi-Tab), source/virtual/computed column cards with right
  connection ports, or Live Sheet schema columns + committed-history toggle.
- Lane 2 (Center): SVG Bezier wire overlay across the 3 lanes, Power Query-style
  transform pipeline with categorized transform picker and inline editors, and
  interactive bottom grid (live editable sheet or transformed preview table).
- Lane 3 (Right): grouped target schema fields with left connection ports,
  schema-dictionary help tooltips, constant inputs, and missing entity
  resolution panel.

JSON State Contract
-------------------
Inputs (``data`` dict passed from Python):
    mode: ``"live_sheet" | "drop_sync" | "multitab"``
    target_kind: ``"lab" | "sensor" | "event" | "calibration"``
    workbook_name: str
    sheets: list[{name, rows_count, cols_count, matched, active?}]
    header_row: int (1-indexed)
    data_start_row: int (1-indexed)
    timezone: str (zone of the times in the file that do not state one)
    dayfirst: bool (whether 03/04/2025 is 3 April)
    dates_mapped: bool (a date field has a column or a fixed value)
    separate_time: {target_key, label, date_col, time_col} | None (a mapped date
        without times, beside an unused column of times)
    layout_misfit: bool (the steps or fields use columns this sheet lacks)
    raw_preview_rows: list[list[str]]
    source_columns: list[{id, name, kind, dtype, samples, null_pct, banner?}]
    steps: list[{id, op, label, params, input_rows, emitted_rows, filtered_rows,
                 errored_rows, duration_ms}]
    target_fields: list[{key, label, group, scope, value_type, required, help,
                         ref, fk_table, mapped_from, constant_value?}]
    preview_columns: list[str]
    preview_rows: list[{row_idx, status, values, errors, sheet?, sheet_row?, part?}]
    committed_rows: list[{row_idx, values}]
    live_columns: list[{key, label, value_type, required, options?}]
    live_rows: list[dict] (optional editable rows in Live Sheet mode)
    show_history: bool (optional Live Sheet committed-history visibility)
    unresolved_entities: list[{table, raw_value, suggestion?, suggestion_id?,
                               count, options?}]
    accounting: {input_rows, emitted_rows, filtered_rows, errored_rows,
                 new_rows, unchanged_rows, changed_rows}
    build_errors: list[str] (why rows cannot be imported)
    build_warnings: list[str] (what importing would leave out or assume)
    last_import: {text, failures: list[str]} | None (outcome of the last import)
    commit_label: str (optional override for primary commit button label)
    state_rev: int (optional monotonic revision counter for round-trip tracking)

Outputs (emitted via ``setTriggerValue("action", payload)``; read from
``st.session_state[key].action`` or the returned ``ComponentResult.action``):
    - ``{"type": "connect", "source_col": str, "target_key": str}``
    - ``{"type": "disconnect", "target_key": str}``
    - ``{"type": "add_step", "op": str, "params": dict}``
    - ``{"type": "update_step", "step_id": str, "params": dict}``
    - ``{"type": "remove_step", "step_id": str}``
    - ``{"type": "reorder_step", "step_id": str, "direction": "up"|"down"}``
    - ``{"type": "set_rows", "header_row": int, "data_start_row": int}``
    - ``{"type": "cell_edit", "row_idx": int, "sheet": str, "sheet_row": int,
         "part": int, "col": str, "value": str}``
    - ``{"type": "live_rows_change", "rows": list[dict]}``
    - ``{"type": "toggle_history", "show": bool}``
    - ``{"type": "resolve_entity", "table": str, "raw_value": str,
         "action": "map"|"create", "target_id": int | None}``
    - ``{"type": "set_constant", "target_key": str, "value": str}``
    - ``{"type": "commit", "mode": str}``
    - ``{"type": "set_mode", "mode": str}``
    - ``{"type": "select_sheet", "sheet": str}``
    - ``{"type": "reset_sheet"}``
    - ``{"type": "set_dates", "timezone": str, "dayfirst": bool}``
    - ``{"type": "join_time", "date_col": str, "time_col": str, "target_key": str}``
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import streamlit as st
from streamlit.components.v2 import component

_HERE = Path(__file__).parent


def _read(*names: str) -> str:
    return "\n".join((_HERE / name).read_text(encoding="utf-8") for name in names)


def _noop() -> None:
    """Default no-op callback so Streamlit registers the trigger/state channels."""


_SURFACE_HTML = '<div class="iflow-mount" data-testid="import-flow-root"></div>'

_flow_surface = component(
    "import_flow_surface",
    html=_SURFACE_HTML,
    css=_read("flow.css"),
    js=_read("flow.js"),
)


def page_css() -> None:
    """Inject viewport-locking page layout rules so the surface fills 100dvh."""
    st.html(f"<style>{_read('page.css')}</style>")


def _normalize_data(data: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow-normalized copy with safe defaults for optional keys."""
    accounting = dict(data.get("accounting") or {})
    accounting.setdefault("input_rows", 0)
    accounting.setdefault("emitted_rows", 0)
    accounting.setdefault("filtered_rows", 0)
    accounting.setdefault("errored_rows", 0)
    accounting.setdefault("new_rows", 0)
    accounting.setdefault("unchanged_rows", 0)
    accounting.setdefault("changed_rows", 0)

    return {
        "mode": data.get("mode", "drop_sync"),
        "target_kind": data.get("target_kind", "lab"),
        "workbook_name": data.get("workbook_name", ""),
        "file_name": data.get("file_name", ""),
        "active_step": int(data.get("active_step", 1)),
        "sheets": list(data.get("sheets") or []),
        "header_row": int(data.get("header_row", 1)),
        "header_end_row": data.get("header_end_row"),
        "data_start_row": int(data.get("data_start_row", 2)),
        "timezone": data.get("timezone", ""),
        "dayfirst": bool(data.get("dayfirst", True)),
        "dates_mapped": bool(data.get("dates_mapped", False)),
        "separate_time": data.get("separate_time"),
        "layout_misfit": bool(data.get("layout_misfit", False)),
        "raw_preview_rows": list(data.get("raw_preview_rows") or []),
        "source_columns": list(data.get("source_columns") or []),
        "steps": list(data.get("steps") or []),
        "target_fields": list(data.get("target_fields") or []),
        "preview_columns": list(data.get("preview_columns") or []),
        "preview_rows": list(data.get("preview_rows") or []),
        "committed_rows": list(data.get("committed_rows") or []),
        "live_columns": list(data.get("live_columns") or []),
        "live_rows": list(data.get("live_rows") or []),
        "show_history": bool(data.get("show_history", True)),
        "unresolved_entities": list(data.get("unresolved_entities") or []),
        "build_errors": list(data.get("build_errors") or []),
        "build_warnings": list(data.get("build_warnings") or []),
        "last_import": data.get("last_import"),
        "accounting": accounting,
        "commit_label": data.get("commit_label"),
        "state_rev": int(data.get("state_rev", 0)),
    }


def flow_surface(
    data: dict[str, Any],
    *,
    key: str = "import_flow",
    on_change: Callable[[], None] | None = None,
) -> Any:
    """Mount the 3-lane Column-to-Field Flow Import work surface.

    Parameters
    ----------
    data:
        Structured state dictionary following the module JSON contract.
    key:
        Unique Streamlit component key (defaults to ``"import_flow"``).
    on_change:
        Optional callback invoked whenever the surface emits a structured
        ``action`` trigger (read via ``st.session_state[key].action``).

    Returns
    -------
    ComponentResult
        Streamlit v2 component result holding the latest ``action`` trigger
        and ``state`` snapshot.
    """
    callback = on_change if on_change is not None else _noop
    return _flow_surface(
        key=key,
        width="stretch",
        height="stretch",
        data=_normalize_data(data),
        default={"state": {}},
        on_action_change=callback,
        on_state_change=_noop,
    )
