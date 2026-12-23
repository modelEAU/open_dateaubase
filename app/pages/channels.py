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
    list_channel_lookup,
    list_channel_roles,
    list_channels,
    list_data_provenance_lookup,
    list_parameters_lookup,
    list_signal_interface_ports,
    list_signal_interfaces_lookup,
    list_units_lookup,
    update_channel,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.labels import ALL_LABEL
from app.components.problems import explain
from app.components.schema_registry import describe_table
from open_dateaubase.schema_dictionary import DEFAULT_TABLES_DIR, load_table_doc


st.title("Channels")
st.caption(describe_table("Channel"))

# Load lookup data for dropdowns
try:
    with st.spinner("Loading..."):
        signal_interfaces_lookup = list_signal_interfaces_lookup()
        parameters_lookup = list_parameters_lookup()
        channel_roles_lookup = list_channel_roles()
        units_lookup = list_units_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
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
# ValueKind is seeded by the schema and has no API lookup, so its rows come from
# the dictionary that seeds them.
value_kind_options = [
    {"id": row["ValueKind_ID"], "label": row["Name"], "description": row["Description"]}
    for row in load_table_doc("ValueKind", DEFAULT_TABLES_DIR)["table"]["seed_data"]
]

# Filter section
st.markdown("### Filters")
filter_col1, filter_col2 = st.columns(2)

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

# Loaded on every run, so a write shows at once.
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
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()


# Handler functions
def handle_create_channel(data: dict) -> bool:
    try:
        create_channel(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Channel created.")
    return True


def handle_update_channel(channel_id: int, data: dict) -> bool:
    try:
        update_channel(channel_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Channel updated.")
    return True


def handle_delete_channel(channel_id: int) -> bool:
    try:
        delete_channel(channel_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Channel deleted.")
    return True


def _port_options(channel: dict | None) -> list[dict]:
    """Every interface's ports, each tagged with its interface so the form can narrow them."""
    options = [
        {
            "id": port["signal_interface_port_id"],
            "label": port["port_identifier"],
            "signal_interface_id": si["signal_interface_id"],
        }
        for si in signal_interfaces_lookup
        for port in list_signal_interface_ports(si["signal_interface_id"])
    ]
    # The channel's own port must stay on offer, or saving would drop it.
    shown = channel or {}
    current = shown.get("signal_interface_port_id")
    if current is not None and all(o["id"] != current for o in options):
        options.append(
            {
                "id": current,
                "label": shown.get("signal_interface_port_identifier") or f"#{current}",
                "signal_interface_id": shown.get("signal_interface_id"),
            }
        )
    return options


def _step_options() -> list[dict]:
    """The processing steps that produced a channel; the API lists no steps of their own."""
    every = list_channels(page_size=1000).get("items", [])
    produced = {
        c["produced_by_step_id"]: c.get("display_name") or c["channel_id"]
        for c in every
        if c.get("produced_by_step_id") is not None
    }
    return [
        {"id": step, "label": f"Step #{step} (produced {name})"} for step, name in produced.items()
    ]


def _channel_fields(channel: dict | None = None) -> list[dict]:
    """The create/edit form. Names come from form_specs (guarded against ChannelIn).

    Built when a dialog opens, so its lookups are not paid on every run.
    """
    channel_id = (channel or {}).get("channel_id")
    overlays = {
        "signal_interface_id": {
            "type": "select", "options": signal_interface_options, "label": "Signal Interface",
            "help": "The SignalInterface (PLC, SCADA, basestation, ...) that publishes this tag",
        },
        "signal_interface_port_id": {
            "type": "select", "options": _port_options(channel), "within": "signal_interface_id",
            "label": "Signal Interface Port",
            "help": "Current physical port (if known) this Channel is gated through",
        },
        "tag_name": {"label": "Tag Name", "help": "Tag string as published by the SignalInterface"},
        "parent_channel_id": {
            "type": "select", "label": "Parent Channel",
            "options": [
                {"id": c["channel_id"], "label": f"{c['name']} (#{c['channel_id']})"}
                for c in list_channel_lookup()
                if c["channel_id"] != channel_id
            ],
            "help": "For sub-signal Channels, points to the parent Value Channel",
        },
        "channel_kind_id": {"type": "select", "options": channel_role_options, "label": "Channel Kind",
            "help": "Kind of information this Channel carries (Value, Status, Alarm, Uncertainty)"},
        "parameter_id": {"type": "select", "options": parameter_options, "label": "Parameter",
            "help": "Measured analyte or parameter (e.g. TSS, pH)"},
        "data_provenance_kind_id": {
            "type": "select", "label": "Data Provenance",
            "options": [
                {
                    "id": p["data_provenance_kind_id"],
                    "label": p["name"],
                    "description": p.get("description") or "",
                }
                for p in list_data_provenance_lookup()
            ],
            "help": "How this data was produced (Sensor, Laboratory, Manual Entry, ...)",
        },
        "produced_by_step_id": {"type": "select", "options": _step_options(), "label": "Produced By Step",
            "help": "Processing step that produced this channel (for derived channels)"},
        "value_kind_id": {"type": "select", "options": value_kind_options, "label": "Value Kind",
            "help": "Shape of stored values"},
        "unit_id": {"type": "select", "options": unit_options, "label": "Unit",
            "help": "Unit of measurement for values stored in this channel (immutable once created)"},
    }
    fields = []
    for field in get_form_fields("channel"):
        field = dict(field)
        field.pop("options_fn", None)
        field.update(overlays.get(field["name"], {}))
        fields.append(field)
    return fields


# Action buttons
actions = st.container(horizontal=True)
with actions:
    if st.button("New", type="primary"):
        try:
            create_form_dialog(
                fields=_channel_fields(),
                on_submit=lambda data: handle_create_channel(data),
                title="Create New Channel",
            )
        except APIError as e:
            st.error(explain(e, action="loaded"))

# Store selected row
if "selected_channel_id" not in st.session_state:
    st.session_state.selected_channel_id = None

# Display table
selected_item = None
if channels:
    df = pd.DataFrame(display_order(channels, "channel_id"))
    # A channel's processing state is the accumulated OperationKind trait set
    # (ChannelTrait), not a single processing degree (ADR 0005). Render the
    # trait list as a readable comma-joined "Operations" column when present.
    if "traits" in df.columns:
        df["traits"] = df["traits"].apply(
            lambda t: ", ".join(t) if isinstance(t, (list, tuple)) else t
        )
    selection = st.dataframe(
        record_frame(df, pk_field="channel_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selection or {}).get("selection", {}).get("rows", [])
    selected_item = selected_row(channels, "channel_id", rows)
    st.session_state.selected_channel_id = selected_item["channel_id"] if selected_item else None
else:
    st.info("No channels found. Click 'New' to create one or adjust filters.")

with actions:
    if st.button("Edit", disabled=selected_item is None):
        if selected_item:
            try:
                edit_form_dialog(
                    item_data=selected_item,
                    fields=[f for f in _channel_fields(selected_item) if f["name"] != "unit_id"],
                    on_submit=lambda data: handle_update_channel(
                        selected_item["channel_id"], data
                    ),
                    title=f"Edit Channel: {selected_item.get('channel_id', '')}",
                )
            except APIError as e:
                st.error(explain(e, action="loaded"))

with actions:
    if st.button("Delete", disabled=selected_item is None, type="secondary"):
        if selected_item:
            confirm_delete_dialog(
                title="Channels",
                item_label=selected_item.get("display_name")
                or selected_item.get("tag_name")
                or str(selected_item["channel_id"]),
                on_confirm=lambda: handle_delete_channel(selected_item["channel_id"]),
            )
