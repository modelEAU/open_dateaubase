"""Signal Interfaces CRUD page with ports and channels detail tabs."""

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
    create_signal_interface,
    create_signal_interface_port,
    delete_signal_interface,
    list_channels_for_interface,
    list_das_lookup,
    list_signal_interface_ports,
    list_signal_interfaces,
    update_signal_interface,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.labels import ALL_LABEL
from app.components.problems import explain
from app.components.schema_registry import describe_table, max_length


st.title("Signal Interfaces")
st.caption(describe_table("SignalInterface"))

# Load lookup data for dropdowns
try:
    with st.spinner("Loading..."):
        das_lookup = list_das_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

# Prepare dropdown options
das_options = [{"id": d["das_id"], "label": d["name"]} for d in das_lookup]


def _interface_fields() -> list[dict]:
    """Schema-derived fields (names guarded against SignalInterfaceIn), with the
    DAS FK wired to a live dropdown. Replaces the old hand-written list that sent
    ``das_id`` — a name the API ignored, silently dropping the DAS link."""
    fields = []
    for f in get_form_fields("signal_interface"):
        f = dict(f)
        if f["name"] == "data_acquisition_system_id":
            f.pop("options_fn", None)
            f["type"] = "select"
            f["options"] = das_options
            f["label"] = "Data Acquisition System"
        fields.append(f)
    return fields

# Filter section
st.markdown("### Filters")
filter_col, _ = st.columns([3, 9])

with filter_col:
    das_filter_options = [{"id": None, "label": ALL_LABEL}] + das_options
    selected_das_label = st.selectbox(
        "Data Acquisition System",
        options=[opt["label"] for opt in das_filter_options],
        index=0,
        key="filter_das",
        help="Filter interfaces belonging to a specific Data Acquisition System",
    )
    das_id_filter = next(
        (opt["id"] for opt in das_filter_options if opt["label"] == selected_das_label),
        None,
    )

# Loaded on every run, so a write shows at once.
try:
    with st.spinner("Loading signal interfaces..."):
        interfaces_data = list_signal_interfaces(das_id=das_id_filter)
        interfaces = (
            interfaces_data.get("items", [])
            if isinstance(interfaces_data, dict)
            else interfaces_data
        )
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()


# Handler functions
def handle_create(data: dict) -> bool:
    try:
        create_signal_interface(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Signal interface created.")
    return True


def handle_update(si_id: int, data: dict) -> bool:
    try:
        update_signal_interface(si_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Signal interface updated.")
    return True


def handle_delete(si_id: int) -> bool:
    try:
        delete_signal_interface(si_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Signal interface deleted.")
    return True


def _handle_create_port(si_id: int, data: dict) -> bool:
    try:
        create_signal_interface_port(si_id, data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Port created.")
    return True


# Action buttons
actions = st.container(horizontal=True)

with actions:
    if st.button("New", type="primary"):
        create_form_dialog(
            fields=_interface_fields(),
            on_submit=lambda data: handle_create(data),
            title="Create New Signal Interface",
        )

# Store selected row
if "selected_signal_interface_id" not in st.session_state:
    st.session_state.selected_signal_interface_id = None

# Display table
selected_interface = None
if interfaces:
    df = pd.DataFrame(display_order(interfaces, "signal_interface_id"))
    selection = st.dataframe(
        record_frame(df, pk_field="signal_interface_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selection or {}).get("selection", {}).get("rows", [])
    selected_interface = selected_row(interfaces, "signal_interface_id", rows)
    st.session_state.selected_signal_interface_id = (
        selected_interface["signal_interface_id"] if selected_interface else None
    )
else:
    st.info("No signal interfaces found. Click 'New' to create one or adjust filters.")

with actions:
    if st.button("Edit", disabled=selected_interface is None):
        if selected_interface:
            edit_form_dialog(
                item_data=selected_interface,
                fields=_interface_fields(),
                on_submit=lambda data: handle_update(
                    selected_interface["signal_interface_id"], data
                ),
                title=f"Edit Signal Interface: {selected_interface.get('name', '')}",
            )

with actions:
    if st.button("Delete", disabled=selected_interface is None, type="secondary"):
        if selected_interface:
            confirm_delete_dialog(
                title="Signal Interfaces",
                item_label=selected_interface.get("name")
                or str(selected_interface["signal_interface_id"]),
                on_confirm=lambda: handle_delete(selected_interface["signal_interface_id"]),
            )

# Detail panel when interface is selected
if selected_interface:
    st.divider()
    st.subheader(f"Interface: {selected_interface.get('name', '')}")

    si_id = selected_interface["signal_interface_id"]

    tab_ports, tab_channels = st.tabs(["Ports", "Channels"])

    with tab_ports:
        try:
            ports = list_signal_interface_ports(si_id)
        except APIError as e:
            st.error(explain(e, action="loaded"))
            ports = []

        if ports:
            st.dataframe(record_frame(pd.DataFrame(ports)), width="stretch")
        else:
            st.info("No ports configured for this interface.")

        if st.button("Add Port", key=f"add_port_{si_id}"):
            create_form_dialog(
                fields=[
                    {
                        "name": "port_identifier",
                        "label": "Port Identifier",
                        "type": "text",
                        "required": True,
                        "max_length": max_length("SignalInterfacePort", "port_identifier"),
                        "help": "Identifier used by the interface (e.g. 'slot6/Ch0', 'COM2', 'ProbeA')",
                    },
                    {
                        "name": "description",
                        "label": "Description",
                        "type": "text",
                        "required": False,
                        "max_length": max_length("SignalInterfacePort", "description"),
                        "help": "Free-text notes about this port",
                    },
                ],
                on_submit=lambda data: _handle_create_port(si_id, data),
                title="Add Port",
            )

    with tab_channels:
        try:
            channels = list_channels_for_interface(si_id)
            if channels:
                st.dataframe(record_frame(pd.DataFrame(channels)), width="stretch")
            else:
                st.info("No channels configured for this interface.")
        except APIError as e:
            st.error(explain(e, action="loaded"))
