"""Parameter – Unit Associations — manage ParameterHasUnit associations."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    add_parameter_unit,
    clear_lookup_caches,
    list_parameter_units,
    list_parameters_full,
    list_units_lookup,
    remove_parameter_unit,
)
from app.auth import is_platform_admin
from app.components.generic_crud import display_order, selected_row
from app.components.id_format import record_frame
from app.components.problems import explain
from app.components.schema_registry import describe_table

st.title("Parameter – Unit Associations")
_read_only = not is_platform_admin()
_intro = [describe_table("ParameterHasUnit")]
if _read_only:
    _intro.append("Shared by every organization; only a platform admin can change it.")
st.caption("\n\n".join(text for text in _intro if text))

try:
    with st.spinner("Loading…"):
        all_parameters = list_parameters_full()
        all_units = list_units_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    all_parameters = []
    all_units = []

if not all_parameters:
    st.info("No parameters found.")
else:
    shown_parameters = display_order(all_parameters, "parameter_id")
    params_df = pd.DataFrame(shown_parameters)
    display_cols = [
        c
        for c in ["parameter_id", "parameter_name", "description"]
        if c in params_df.columns
    ]
    sel = st.dataframe(
        record_frame(
            pd.DataFrame(params_df[display_cols]) if display_cols else params_df,
            pk_field="parameter_id",
        ),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="param_units_sel",
    )

    selected_rows = sel.get("selection", {}).get("rows", []) if sel else []
    param = selected_row(all_parameters, "parameter_id", selected_rows)

    if param is None:
        st.info("Select a parameter above to manage its valid units.")
    else:
        parameter_id = param["parameter_id"]
        param_label = param.get("parameter_name", str(parameter_id))

        st.markdown("---")
        st.subheader(param_label)
        st.info(
            "Allowed units are seeded from the standard QUDT unit catalogue when the database is built. "
            "Manual changes made here may be replaced the next time the catalogue is rebuilt."
        )

        try:
            current_units = list_parameter_units(parameter_id)
        except APIError as e:
            st.error(explain(e, action="loaded"))
            current_units = []

        shown_units = display_order(current_units, "unit_id")
        linked_unit_ids = {u["unit_id"] for u in shown_units}
        unlinked_units = [u for u in all_units if u["unit_id"] not in linked_unit_ids]

        if _read_only:
            st.markdown("**Current units**")
            if shown_units:
                units_df = pd.DataFrame(shown_units).reindex(
                    columns=["unit_id", "unit"]
                )
                st.dataframe(
                    record_frame(units_df, pk_field="unit_id"),
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.info("No units linked yet.")
        else:
            col_left, col_right = st.columns([6, 4])

            with col_left:
                st.markdown("**Current units**")
                if shown_units:
                    units_df = pd.DataFrame(shown_units).reindex(
                        columns=["unit_id", "unit"]
                    )
                    remove_sel = st.dataframe(
                        record_frame(units_df, pk_field="unit_id"),
                        width="stretch",
                        hide_index=True,
                        on_select="rerun",
                        selection_mode="multi-row",
                        key=f"remove_units_{parameter_id}",
                    )
                    remove_rows = (
                        remove_sel.get("selection", {}).get("rows", [])
                        if remove_sel
                        else []
                    )
                    if st.button(
                        "Remove selected",
                        key=f"btn_remove_units_{parameter_id}",
                        disabled=not remove_rows,
                    ):
                        removed = 0
                        for ri in remove_rows:
                            uid = shown_units[ri]["unit_id"]
                            try:
                                remove_parameter_unit(parameter_id, uid)
                                removed += 1
                            except APIError as e:
                                st.error(explain(e, action="removed"))
                        if removed:
                            clear_lookup_caches()
                            st.toast(f"Removed {removed} unit link(s).")
                            st.rerun()
                else:
                    st.info("No units linked yet.")

            with col_right:
                st.markdown("**Add units**")
                if unlinked_units:
                    unit_opts = {
                        f"{u['unit']} (#{u['unit_id']})": u["unit_id"]
                        for u in unlinked_units
                    }
                    selected_labels = st.multiselect(
                        "Select units to add",
                        options=list(unit_opts.keys()),
                        key=f"add_units_select_{parameter_id}",
                        help="The units this parameter may be reported in. These are the only units offered when a series measures this parameter.",
                    )
                    if st.button(
                        "Add selected",
                        key=f"btn_add_units_{parameter_id}",
                        disabled=not selected_labels,
                    ):
                        added = 0
                        for label in selected_labels:
                            uid = unit_opts[label]
                            try:
                                add_parameter_unit(parameter_id, uid)
                                added += 1
                            except APIError as e:
                                st.error(explain(e, action="added"))
                        if added:
                            clear_lookup_caches()
                            st.toast(f"Added {added} unit link(s).")
                            st.rerun()
                else:
                    st.info("All units already linked.")
