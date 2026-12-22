"""Channels CRUD page with filtering and form-based editing."""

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
    create_channel,
    delete_channel,
    list_channels,
    list_channel_roles,
    list_parameters_lookup,
    list_signal_interfaces_lookup,
    list_units_lookup,
    update_channel,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.id_format import record_frame
from app.components.labels import ALL_LABEL


st.title("Channels")

# Load lookup data for dropdowns
try:
    with st.spinner("Loading..."):
        signal_interfaces_lookup = list_signal_interfaces_lookup()
        parameters_lookup = list_parameters_lookup()
        channel_roles_lookup = list_channel_roles()
        units_lookup = list_units_lookup()
except APIError as e:
    st.error(f"Cannot load lookup data: {e.message}")
    st.stop()

# Prepare dropdown options
signal_interface_options = [
    {
        "id": si["signal_interface_id"],
        "label": si.get("name", f"SI-{si['signal_interface_id']}"),
    }
    for si in signal_interfaces_lookup
]
parameter_options = [
    {"id": p["parameter_id"], "label": p["parameter_name"]} for p in parameters_lookup
]
channel_role_options = [
    {"id": cr["channel_kind_id"], "label": cr["name"]} for cr in channel_roles_lookup
]
unit_options = [
    {"id": u["unit_id"], "label": u["unit"]} for u in units_lookup
]

# Filter section
st.markdown("### Filters")
filter_col1, filter_col2, filter_col3 = st.columns(3)

with filter_col1:
    signal_interface_filter_options = [
        {"id": None, "label": ALL_LABEL}
    ] + signal_interface_options
    selected_signal_interface_label = st.selectbox(
        "Signal Interface",
        options=[opt["label"] for opt in signal_interface_filter_options],
        index=0,
        key="filter_signal_interface",
        help="Filter channels by their publishing interface (PLC, SCADA, basestation, ...)",
    )
    signal_interface_id_filter = next(
        (
            opt["id"]
            for opt in signal_interface_filter_options
            if opt["label"] == selected_signal_interface_label
        ),
        None,
    )

with filter_col2:
    parameter_filter_options = [{"id": None, "label": ALL_LABEL}] + parameter_options
    selected_parameter_label = st.selectbox(
        "Parameter",
        options=[opt["label"] for opt in parameter_filter_options],
        index=0,
        key="filter_parameter",
        help="Filter channels by measured analyte or parameter",
    )
    parameter_id_filter = next(
        (
            opt["id"]
            for opt in parameter_filter_options
            if opt["label"] == selected_parameter_label
        ),
        None,
    )

with filter_col3:
    st.markdown("<br>", unsafe_allow_html=True)
    apply_filters = st.button("Apply Filters", type="primary")

# Load channels with filters
if apply_filters or "channels_loaded" not in st.session_state:
    try:
        with st.spinner("Loading channels..."):
            channels_data = list_channels(
                signal_interface_id=signal_interface_id_filter,
                parameter_id=parameter_id_filter,
            )
            channels = (
                channels_data.get("items", [])
                if isinstance(channels_data, dict)
                else channels_data
            )
            st.session_state.channels_loaded = True
            st.session_state.channels = channels
    except APIError as e:
        st.error(f"Cannot load channels: {e.message}")
        channels = []
else:
    channels = st.session_state.get("channels", [])


# Handler functions
def handle_create_channel(data: dict) -> bool:
    try:
        create_channel(data)
        st.success("Channel created successfully!")
        return True
    except APIError as e:
        st.error(f"Failed to create channel: {e.message}")
        return False


def handle_update_channel(channel_id: int, data: dict) -> bool:
    try:
        update_channel(channel_id, data)
        st.success("Channel updated successfully!")
        return True
    except APIError as e:
        st.error(f"Failed to update channel: {e.message}")
        return False


def handle_delete_channel(channel_id: int) -> None:
    try:
        delete_channel(channel_id)
        st.success("Channel deleted successfully!")
        st.rerun()
    except APIError as e:
        st.error(f"Failed to delete channel: {e.message}")


# Form field definitions (shared between create and edit). Names come from
# form_specs (guarded against ChannelIn); widgets/options overlaid here.
_OVERLAYS = {
    "signal_interface_id": {
        "type": "select", "options": signal_interface_options, "label": "Signal Interface",
        "help": "The SignalInterface (PLC, SCADA, basestation, ...) that publishes this tag",
    },
    "signal_interface_port_id": {"type": "number", "label": "Signal Interface Port",
        "help": "Current physical port (if known) this Channel is gated through"},
    "tag_name": {"label": "Tag Name", "help": "Tag string as published by the SignalInterface"},
    "parent_channel_id": {"type": "number", "label": "Parent Channel",
        "help": "For sub-signal Channels, points to the parent Value Channel"},
    "channel_kind_id": {"type": "select", "options": channel_role_options, "label": "Channel Kind",
        "help": "Kind of information this Channel carries (Value, Status, Alarm, Uncertainty)"},
    "parameter_id": {"type": "select", "options": parameter_options, "label": "Parameter",
        "help": "Measured analyte or parameter (e.g. TSS, pH)"},
    "data_provenance_kind_id": {"type": "number", "label": "Data Provenance",
        "help": "How this data was produced (Sensor, Laboratory, Manual Entry, ...)"},
    "produced_by_step_id": {"type": "number", "label": "Produced By Step",
        "help": "Processing step that produced this channel (for derived channels)"},
    "value_kind_id": {"type": "number", "label": "Value Kind",
        "help": "Shape of stored values (1=Scalar, 2=Vector, 3=Matrix, 4=Image)"},
    "unit_id": {"type": "select", "options": unit_options, "label": "Unit",
        "help": "Unit of measurement for values stored in this channel (immutable once created)"},
}
_FORM_FIELDS = []
for _f in get_form_fields("channel"):
    _f = dict(_f)
    _f.pop("options_fn", None)
    _f.update(_OVERLAYS.get(_f["name"], {}))
    _FORM_FIELDS.append(_f)
_EDIT_FORM_FIELDS = [f for f in _FORM_FIELDS if f["name"] != "unit_id"]

# Action buttons
actions = st.container(horizontal=True)
with actions:
    if st.button("New", type="primary"):
        create_form_dialog(
            fields=_FORM_FIELDS,
            on_submit=lambda data: handle_create_channel(data),
            title="Create New Channel",
        )

# Store selected row
if "selected_channel_id" not in st.session_state:
    st.session_state.selected_channel_id = None

# Display table
if channels:
    df = pd.DataFrame(channels)
    # A channel's processing state is the accumulated OperationKind trait set
    # (ChannelTrait), not a single processing degree (ADR 0005). Render the
    # trait list as a readable comma-joined "Operations" column when present.
    if "traits" in df.columns:
        df["traits"] = df["traits"].apply(
            lambda t: ", ".join(t) if isinstance(t, (list, tuple)) else t
        )
    selected_indices = st.dataframe(
        record_frame(df, pk_field="channel_id"),
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    if selected_indices and selected_indices.get("selection", {}).get("rows"):
        row_idx = selected_indices["selection"]["rows"][0]
        st.session_state.selected_channel_id = df.iloc[row_idx]["channel_id"]
        selected_item = channels[row_idx]
    else:
        selected_item = None
        st.session_state.selected_channel_id = None
else:
    st.info("No channels found. Click 'New' to create one or adjust filters.")
    selected_item = None

with actions:
    if st.button("Edit", disabled=selected_item is None):
        if selected_item:
            edit_form_dialog(
                item_data=selected_item,
                fields=_EDIT_FORM_FIELDS,
                on_submit=lambda data: handle_update_channel(
                    selected_item["channel_id"], data
                ),
                title=f"Edit Channel: {selected_item.get('channel_id', '')}",
            )

with actions:
    if st.button("Delete", disabled=selected_item is None, type="secondary"):
        if selected_item:
            handle_delete_channel(selected_item["channel_id"])
