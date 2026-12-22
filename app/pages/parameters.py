"""Parameters CRUD page with form-based editing."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st
import pandas as pd

from app.api_client import (
    APIError,
    create_parameter,
    delete_parameter,
    list_parameters_full,
    update_parameter,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.id_format import record_frame
from app.auth import is_platform_admin



st.title("Parameters")
_read_only = not is_platform_admin()
if _read_only:
    st.caption("Shared by every organization; only a platform admin can change it.")

# Load parameters
try:
    with st.spinner("Loading..."):
        parameters = list_parameters_full()
except APIError as e:
    st.error(f"Cannot load data: {e.message}")
    st.stop()


# Handler functions
def handle_create_parameter(data: dict) -> bool:
    try:
        create_parameter(data)
        st.success("Parameter created successfully!")
        return True
    except APIError as e:
        st.error(f"Failed to create parameter: {e.message}")
        return False


def handle_update_parameter(param_id: int, data: dict) -> bool:
    try:
        update_parameter(param_id, data)
        st.success("Parameter updated successfully!")
        return True
    except APIError as e:
        st.error(f"Failed to update parameter: {e.message}")
        return False


def handle_delete_parameter(param_id: int) -> None:
    try:
        delete_parameter(param_id)
        st.success("Parameter deleted successfully!")
        st.rerun()
    except APIError as e:
        st.error(f"Failed to delete parameter: {e.message}")


# Schema-derived; field names guarded by test_form_coverage against ParameterIn.
# (Units are managed via the ParameterHasUnit junction, not this form.)
_FORM_FIELDS = get_form_fields("parameter")

# Action buttons
actions = st.container(horizontal=True)
with actions:
    if st.button("New", type="primary", disabled=_read_only):
        create_form_dialog(
            fields=_FORM_FIELDS,
            on_submit=lambda data: handle_create_parameter(data),
            title="Create New Parameter",
        )

# Store selected row
if "selected_parameter_id" not in st.session_state:
    st.session_state.selected_parameter_id = None

# Display table
if parameters:
    df = pd.DataFrame(parameters)
    selected_indices = st.dataframe(
        record_frame(df, pk_field="parameter_id"),
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    if selected_indices and selected_indices.get("selection", {}).get("rows"):
        row_idx = selected_indices["selection"]["rows"][0]
        st.session_state.selected_parameter_id = df.iloc[row_idx]["parameter_id"]
        selected_item = parameters[row_idx]
    else:
        selected_item = None
        st.session_state.selected_parameter_id = None
else:
    st.info("No parameters found. Click 'New' to create one.")
    selected_item = None

with actions:
    if st.button("Edit", disabled=_read_only or selected_item is None):
        if selected_item:
            edit_form_dialog(
                item_data=selected_item,
                fields=_FORM_FIELDS,
                on_submit=lambda data: handle_update_parameter(
                    selected_item["parameter_id"], data
                ),
                title=f"Edit Parameter: {selected_item.get('parameter_name', '')}",
            )

with actions:
    if st.button("Delete", disabled=_read_only or selected_item is None, type="secondary"):
        if selected_item:
            handle_delete_parameter(selected_item["parameter_id"])
