"""Binning Axes CRUD page."""

from __future__ import annotations

import math
import sys
from html import escape
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import numpy as np
import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_binning_axis,
    delete_binning_axis,
    get_binning_axis,
    list_binning_axes,
    list_units_lookup,
    update_binning_axis,
)
from app.auth import is_platform_admin
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.problems import explain
from app.components.schema_registry import describe, describe_table, max_length
from app.components.wording import in_words

st.title("Binning Axes")
_read_only = not is_platform_admin()
_intro = [describe_table("ValueBinningAxis")]
if _read_only:
    _intro.append("Shared by every organization; only a platform admin can change it.")
st.caption("\n\n".join(text for text in _intro if text))
st.markdown(
    "Define the bin structure for spectral or distribution channels "
    "(e.g., wavelength 200–700 nm or particle size 0.5–500 µm). "
    "Vector channels use one axis; matrix channels use two."
)

# Load data
try:
    with st.spinner("Loading…"):
        axes = list_binning_axes()
        units = list_units_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

unit_options = {u["unit_id"]: u["unit"] for u in units}

BIN_MODE_OPTIONS = ["interval", "interval_with_nominal", "nominal"]
BIN_MODE_LABELS = {
    "interval": "Interval — lower + upper bounds",
    "interval_with_nominal": "Interval with nominal — bounds + center value",
    "nominal": "Nominal — single value per bin",
}


def _bin_kind_columns(mode: str) -> list[str]:
    if mode == "interval":
        return ["lower_bound", "upper_bound"]
    if mode == "interval_with_nominal":
        return ["lower_bound", "upper_bound", "nominal_value"]
    return ["nominal_value"]


def _editor_column_config(mode: str) -> dict:
    cfg: dict = {}
    if mode in ("interval", "interval_with_nominal"):
        cfg["lower_bound"] = st.column_config.NumberColumn(
            "Lower Bound", required=True, help=describe("ValueBin", "lower_bound")
        )
        cfg["upper_bound"] = st.column_config.NumberColumn(
            "Upper Bound", required=True, help=describe("ValueBin", "upper_bound")
        )
    if mode in ("interval_with_nominal", "nominal"):
        cfg["nominal_value"] = st.column_config.NumberColumn(
            "Nominal Value", required=True, help=describe("ValueBin", "nominal_value")
        )
    return cfg


def _empty_bins_df(mode: str, n: int) -> pd.DataFrame:
    cols = _bin_kind_columns(mode)
    return pd.DataFrame({c: [None] * n for c in cols})


def _resize_bins_df(df: pd.DataFrame, mode: str, target_rows: int) -> pd.DataFrame:
    """Resize a bin editor DataFrame to ``target_rows``, preserving existing entries."""
    cols = _bin_kind_columns(mode)
    base = df.reindex(columns=cols).reset_index(drop=True)
    current = len(base)
    if target_rows == current:
        return base
    if target_rows < current:
        return base.iloc[:target_rows].reset_index(drop=True)
    extra = _empty_bins_df(mode, target_rows - current)
    return pd.concat([base, extra], ignore_index=True)


def generate_bins_df(
    mode: str,
    min_val: float,
    max_val: float,
    n_bins: int,
    scale: str = "Linear",
) -> pd.DataFrame:
    """Generate evenly or logarithmically spaced bins for the chosen ``mode``."""
    if n_bins < 1:
        raise ValueError("Number of bins must be at least 1.")
    if min_val >= max_val:
        raise ValueError("Min must be strictly less than Max.")
    if scale == "Logarithmic" and min_val <= 0:
        raise ValueError("Logarithmic scale requires Min > 0.")

    def _clean(value: float) -> float:
        return round(float(value), 10)

    if mode == "nominal":
        if n_bins == 1:
            centers = [min_val]
        elif scale == "Logarithmic":
            centers = list(np.geomspace(min_val, max_val, n_bins))
        else:
            centers = list(np.linspace(min_val, max_val, n_bins))
        return pd.DataFrame({"nominal_value": [_clean(v) for v in centers]})

    if scale == "Logarithmic":
        edges = list(np.geomspace(min_val, max_val, n_bins + 1))
    else:
        edges = list(np.linspace(min_val, max_val, n_bins + 1))

    lowers = [_clean(edges[i]) for i in range(n_bins)]
    uppers = [_clean(edges[i + 1]) for i in range(n_bins)]
    if mode == "interval":
        return pd.DataFrame({"lower_bound": lowers, "upper_bound": uppers})

    if scale == "Logarithmic":
        nominals = [_clean(math.sqrt(lo * hi)) for lo, hi in zip(lowers, uppers)]
    else:
        nominals = [_clean((lo + hi) / 2.0) for lo, hi in zip(lowers, uppers)]
    return pd.DataFrame(
        {"lower_bound": lowers, "upper_bound": uppers, "nominal_value": nominals}
    )


def _bins_from_editor(df: pd.DataFrame, mode: str) -> list[dict]:
    """Convert data_editor DataFrame to API bin dicts, filtering empty rows."""
    bins = []
    cols = _bin_kind_columns(mode)
    for row in df.itertuples(index=False):
        vals = {c: getattr(row, c, None) for c in cols}
        # Skip entirely empty rows
        if all(v is None or (isinstance(v, float) and pd.isna(v)) for v in vals.values()):
            continue
        entry: dict = {"bin_index": len(bins)}
        for c in cols:
            v = vals[c]
            entry[c] = (
                float(v)
                if v is not None and not (isinstance(v, float) and pd.isna(v))
                else None
            )
        bins.append(entry)
    return bins


def validate_bins(bins: list[dict], mode: str) -> list[str]:
    """Return human-readable validation errors for bin rows (naming offending rows)."""
    errors: list[str] = []
    for idx, b in enumerate(bins, start=1):
        row_num = b.get("bin_index", idx - 1) + 1
        if mode in ("interval", "interval_with_nominal"):
            lo = b.get("lower_bound")
            hi = b.get("upper_bound")
            if lo is None or hi is None:
                errors.append(f"Row {row_num}: both Lower Bound and Upper Bound are required.")
            elif lo >= hi:
                errors.append(
                    f"Row {row_num}: Lower Bound ({lo:g}) must be strictly less than "
                    f"Upper Bound ({hi:g})."
                )
        if mode in ("interval_with_nominal", "nominal"):
            if b.get("nominal_value") is None:
                errors.append(f"Row {row_num}: Nominal Value is required.")
    return errors


def _bins_to_df(bins: list[dict], mode: str) -> pd.DataFrame:
    """Convert API bin dicts to a DataFrame for data_editor."""
    cols = _bin_kind_columns(mode)
    rows = []
    for b in sorted(bins, key=lambda x: x["bin_index"]):
        rows.append({c: b.get(c) for c in cols})
    return pd.DataFrame(rows) if rows else _empty_bins_df(mode, 5)


def _selection_rows(selection: object) -> list[int]:
    if isinstance(selection, dict):
        return list(selection.get("selection", {}).get("rows", []))
    sel = getattr(selection, "selection", None)
    if isinstance(sel, dict):
        return list(sel.get("rows", []))
    return list(getattr(sel, "rows", []) or [])


def _clear_new_axis_bins() -> None:
    prefixes = (
        "new_axis_bins_",
        "new_axis_row_count_",
        "new_axis_editor_ver_",
        "new_axis_editor_",
        "new_axis_gen_",
    )
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(prefixes):
            del st.session_state[key]


def _clear_edit_axis_bins() -> None:
    prefixes = (
        "edit_axis_bins_",
        "edit_axis_editor_ver_",
        "edit_axis_editor_",
        "edit_axis_gen_",
    )
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(prefixes):
            del st.session_state[key]


def _render_bin_generator(
    *,
    prefix: str,
    mode: str,
    df_key: str,
    ver_key: str,
) -> None:
    """Render a compact Linear / Logarithmic bin generator that populates ``df_key``."""
    with st.container(border=True):
        st.caption("Generate bins automatically")
        c_min, c_max, c_n, c_scale = st.columns([1, 1, 1, 1.3])
        with c_min:
            gen_min = st.number_input(
                "Min",
                value=1.0,
                format="%g",
                key=f"{prefix}_gen_min_{mode}",
                help="Lowest bin edge (or first nominal value).",
            )
        with c_max:
            gen_max = st.number_input(
                "Max",
                value=100.0,
                format="%g",
                key=f"{prefix}_gen_max_{mode}",
                help="Highest bin edge (or last nominal value).",
            )
        with c_n:
            gen_n = int(
                st.number_input(
                    "Number of bins",
                    min_value=1,
                    max_value=1000,
                    value=10,
                    step=1,
                    key=f"{prefix}_gen_n_{mode}",
                    help="How many bins to generate across [Min, Max].",
                )
            )
        with c_scale:
            gen_scale = st.radio(
                "Scale",
                options=["Linear", "Logarithmic"],
                horizontal=True,
                key=f"{prefix}_gen_scale_{mode}",
                help="Linear spacing or geometric (logarithmic) spacing.",
            )
        if st.button("Generate bins", key=f"{prefix}_gen_btn_{mode}"):
            try:
                generated = generate_bins_df(mode, float(gen_min), float(gen_max), gen_n, gen_scale)
            except ValueError as err:
                st.error(str(err))
            else:
                st.session_state[df_key] = generated
                st.session_state[ver_key] = st.session_state.get(ver_key, 0) + 1


def _handle_delete_axis(axis_id: int) -> bool:
    try:
        delete_binning_axis(axis_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Binning axis deleted.")
    return True


@st.dialog("Define New Axis", width="large", on_dismiss=_clear_new_axis_bins)
def new_axis_dialog() -> None:
    """Dialog for creating a new measurement axis."""
    name = st.text_input(
        "Name *",
        placeholder="e.g., UV-Vis 200-700nm 2nm",
        max_chars=max_length("ValueBinningAxis", "name"),
        help=describe("ValueBinningAxis", "name")
        or "Human-readable name identifying this axis configuration (e.g. 'S::CAN spectro::lyser UV-Vis')",
    )
    description = st.text_area(
        "Description",
        placeholder="Optional description",
        max_chars=max_length("ValueBinningAxis", "description"),
        help=describe("ValueBinningAxis", "description")
        or "Optional description of this axis",
    )

    unit_id = st.selectbox(
        "Unit *",
        options=list(unit_options.keys()),
        format_func=lambda x: unit_options.get(x, "Unknown"),
        help=describe("ValueBinningAxis", "unit_id")
        or "Physical unit of the axis coordinates (e.g. nm, µm, m/s) — distinct from the measured value unit stored in Channel",
    )

    st.markdown("### Bin Mode")
    bin_kind = st.radio(
        "How are bins defined?",
        options=BIN_MODE_OPTIONS,
        help=describe("ValueBinningAxis", "bin_kind_id"),
        format_func=lambda x: BIN_MODE_LABELS[x],
        horizontal=True,
    )

    st.markdown("### Bins")
    init_key = f"new_axis_bins_{bin_kind}"
    count_key = f"new_axis_row_count_{bin_kind}"
    ver_key = f"new_axis_editor_ver_{bin_kind}"

    n_initial = int(
        st.number_input(
            "Initial number of rows",
            min_value=1,
            max_value=1000,
            value=10,
            step=1,
            key=f"new_axis_n_initial_{bin_kind}",
            help="Resize the blank bin table below, or use the generator to populate bins automatically.",
        )
    )

    if init_key not in st.session_state:
        st.session_state[init_key] = _empty_bins_df(bin_kind, n_initial)
        st.session_state[count_key] = n_initial
    elif st.session_state.get(count_key) != n_initial:
        st.session_state[init_key] = _resize_bins_df(
            st.session_state[init_key], bin_kind, n_initial
        )
        st.session_state[count_key] = n_initial
        st.session_state[ver_key] = st.session_state.get(ver_key, 0) + 1

    _render_bin_generator(
        prefix="new_axis",
        mode=bin_kind,
        df_key=init_key,
        ver_key=ver_key,
    )

    editor_ver = st.session_state.get(ver_key, 0)
    edited_df = st.data_editor(
        st.session_state[init_key],
        column_config=_editor_column_config(bin_kind),
        num_rows="dynamic",
        width="stretch",
        key=f"new_axis_editor_{bin_kind}_{editor_ver}",
    )

    bins = _bins_from_editor(edited_df, bin_kind)
    bin_errors = validate_bins(bins, bin_kind)
    if bin_errors:
        st.error("\n\n".join(bin_errors))
    elif bins:
        st.caption(f"{len(bins)} valid bin(s) ready to submit.")

    feedback = st.container()
    col_submit, col_cancel = st.columns([1, 4])
    with col_submit:
        submitted = st.button(
            "Create Axis",
            type="primary",
            disabled=not (name and unit_id and bins and not bin_errors),
        )
    with col_cancel:
        cancelled = st.button("Cancel")

    if cancelled:
        _clear_new_axis_bins()
        st.rerun()
    if submitted:
        if bin_errors:
            with feedback:
                st.error("\n\n".join(bin_errors))
            return
        data = {
            "name": name,
            "description": description if description else None,
            "unit_id": unit_id,
            "bin_kind": bin_kind,
            "bins": bins,
        }
        with feedback:
            try:
                create_binning_axis(data)
            except APIError as e:
                st.error(explain(e, action="created"))
                return
        st.toast(f"Binning axis created with {len(bins)} bins.")
        _clear_new_axis_bins()
        st.rerun()


@st.dialog("Edit Axis", width="large", on_dismiss=_clear_edit_axis_bins)
def edit_axis_dialog(current: dict) -> None:
    """Dialog for editing an existing measurement axis."""
    axis_id = current["value_binning_axis_id"]
    current_mode = current.get("bin_kind", "interval")

    name = st.text_input(
        "Name *",
        value=current["name"],
        max_chars=max_length("ValueBinningAxis", "name"),
        help=describe("ValueBinningAxis", "name")
        or "Human-readable name identifying this axis configuration (e.g. 'S::CAN spectro::lyser UV-Vis')",
    )
    description = st.text_area(
        "Description",
        value=current.get("description") or "",
        max_chars=max_length("ValueBinningAxis", "description"),
        help=describe("ValueBinningAxis", "description")
        or "Optional description of this axis",
    )

    unit_keys = list(unit_options.keys())
    unit_id = st.selectbox(
        "Unit *",
        options=unit_keys,
        index=unit_keys.index(current["unit_id"]) if current["unit_id"] in unit_options else 0,
        format_func=lambda x: unit_options.get(x, "Unknown"),
        help=describe("ValueBinningAxis", "unit_id")
        or "Physical unit of the axis coordinates (e.g. nm, µm, m/s) — distinct from the measured value unit stored in Channel",
    )

    st.markdown("### Bins")
    st.caption(
        f"Current bin mode: **{BIN_MODE_LABELS.get(current_mode, current_mode)}** — {current['number_of_bins']} bins"
    )
    replace_bins = st.checkbox(
        "Replace bin definitions",
        help="Discard every bin on this axis and define the set again from scratch.",
    )

    new_bins: list | None = None
    new_mode: str = current_mode
    bin_errors: list[str] = []

    if replace_bins:
        new_mode = st.radio(
            "New bin mode",
            options=BIN_MODE_OPTIONS,
            help=describe("ValueBinningAxis", "bin_kind_id"),
            format_func=lambda x: BIN_MODE_LABELS[x],
            index=BIN_MODE_OPTIONS.index(current_mode),
            horizontal=True,
            key=f"edit_bin_kind_{axis_id}",
        )

        # Load current bins to pre-populate the editor
        edit_init_key = f"edit_axis_bins_{axis_id}_{new_mode}"
        edit_ver_key = f"edit_axis_editor_ver_{axis_id}_{new_mode}"
        if edit_init_key not in st.session_state:
            try:
                axis_detail = get_binning_axis(axis_id)
                existing_bins = axis_detail.get("bins", []) if axis_detail else []
                if existing_bins and new_mode == current_mode:
                    st.session_state[edit_init_key] = _bins_to_df(existing_bins, new_mode)
                else:
                    st.session_state[edit_init_key] = _empty_bins_df(
                        new_mode, current["number_of_bins"]
                    )
            except APIError:
                st.session_state[edit_init_key] = _empty_bins_df(new_mode, 10)

        _render_bin_generator(
            prefix=f"edit_axis_{axis_id}",
            mode=new_mode,
            df_key=edit_init_key,
            ver_key=edit_ver_key,
        )

        edit_ver = st.session_state.get(edit_ver_key, 0)
        edited_df = st.data_editor(
            st.session_state[edit_init_key],
            column_config=_editor_column_config(new_mode),
            num_rows="dynamic",
            width="stretch",
            key=f"edit_axis_editor_{axis_id}_{new_mode}_{edit_ver}",
        )

        new_bins = _bins_from_editor(edited_df, new_mode)
        bin_errors = validate_bins(new_bins, new_mode)
        if bin_errors:
            st.error("\n\n".join(bin_errors))
        elif new_bins:
            st.caption(f"{len(new_bins)} valid bin(s) ready to submit.")

    feedback = st.container()
    save_disabled = not name or (replace_bins and (not new_bins or bool(bin_errors)))
    col_submit, col_cancel = st.columns([1, 4])
    with col_submit:
        submitted = st.button("Save Changes", type="primary", disabled=save_disabled)
    with col_cancel:
        cancelled = st.button("Cancel")

    if cancelled:
        _clear_edit_axis_bins()
        st.rerun()
    if submitted:
        if replace_bins and bin_errors:
            with feedback:
                st.error("\n\n".join(bin_errors))
            return
        payload: dict = {}
        if name != current["name"]:
            payload["name"] = name
        new_desc = description if description else None
        if new_desc != current.get("description"):
            payload["description"] = new_desc
        if unit_id != current["unit_id"]:
            payload["unit_id"] = unit_id
        if replace_bins and new_bins is not None:
            payload["bins"] = new_bins
            payload["bin_kind"] = new_mode

        with feedback:
            if not payload:
                st.info("No changes to save.")
                return
            try:
                update_binning_axis(axis_id, payload)
            except APIError as e:
                st.error(explain(e, action="updated"))
                return
        st.toast("Binning axis updated.")
        _clear_edit_axis_bins()
        st.rerun()


# Action toolbar
actions = st.container(horizontal=True, vertical_alignment="center")
with actions:
    if not _read_only and st.button("New Axis", type="primary"):
        new_axis_dialog()

# Show axes table
selected_axis: dict | None = None
if axes:
    shown = display_order(axes, "value_binning_axis_id")
    df = pd.DataFrame(shown)
    df_display = df[["name", "bin_kind", "unit_name", "number_of_bins", "description"]].copy()
    df_display.columns = ["Name", "Bin Mode", "Unit", "Bins", "Description"]

    event = st.dataframe(
        df_display,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="axes_table",
    )

    selected_axis = selected_row(axes, "value_binning_axis_id", _selection_rows(event))
else:
    st.info("No axes defined yet.")

item_label = str(selected_axis["name"]) if selected_axis else ""

with actions:
    btn_edit = (
        not _read_only
        and st.button("Edit Axis", disabled=selected_axis is None)
    )
    btn_del = (
        not _read_only
        and st.button("Delete Axis", disabled=selected_axis is None, type="secondary")
    )
    if axes:
        note = f"Selected: {item_label or 'none'}"
        st.markdown(
            f'<div class="deau-stage-note">{escape(note)}</div>',
            unsafe_allow_html=True,
        )

if btn_edit and selected_axis:
    edit_axis_dialog(selected_axis)

if btn_del and selected_axis:
    confirm_delete_dialog(
        title="Binning Axes",
        item_label=item_label,
        on_confirm=lambda: _handle_delete_axis(selected_axis["value_binning_axis_id"]),
        singular="binning axis",
        note="All bins on this axis will also be removed.",
    )

# Show detail panel when an axis is selected
if selected_axis:
    selected_axis_id = selected_axis["value_binning_axis_id"]
    with st.expander("Bin Details", expanded=True):
        try:
            axis_detail = get_binning_axis(selected_axis_id)
            if axis_detail and axis_detail.get("bins"):
                mode = axis_detail.get("bin_kind", "interval")
                cols = ["bin_index"] + _bin_kind_columns(mode)
                bins_df = pd.DataFrame(axis_detail["bins"]).reindex(columns=cols)
                st.dataframe(in_words(bins_df), width="stretch", hide_index=True)
                st.caption(
                    f"Total bins: {len(axis_detail['bins'])} — mode: {BIN_MODE_LABELS.get(mode, mode)}"
                )
            else:
                st.info("No bin details available.")
        except APIError as e:
            st.error(explain(e, action="loaded"))
