"""Create-Event form: kind, times, target and, for calibration-type kinds, readings."""

from __future__ import annotations

import streamlit as st

from app import api_client
from app.api_client import APIError
from app.components.calibration_readings import (
    readings_problems,
    render_readings,
    save_readings,
)
from app.components.schema_registry import describe

ARC_TARGETS = [
    "channel_id",
    "equipment_id",
    "signal_interface_id",
    "data_acquisition_system_id",
    "sampling_point_id",
    "process_unit_id",
    "site_id",
    "campaign_id",
]


def _target_channels(target_type: str, target_id: int) -> list[dict]:
    """Channels that readings can be recorded against for the chosen target."""
    try:
        if target_type == "channel_id":
            return [api_client.get_channel(target_id)]
        if target_type == "equipment_id":
            return api_client.list_channels(equipment_id=target_id, page_size=1000).get("items", [])
    except APIError:
        pass
    return []


def create_event_form(event_kind_options: dict[str, int]) -> None:
    """Render the form and, on Create, record the event and its readings."""
    kind_name = st.selectbox(
        "Event kind *",
        options=list(event_kind_options.keys()),
        index=0 if event_kind_options else None,
        help=describe("Event", "event_kind_id"),
    )
    start_dt = st.text_input(
        "Start datetime * (YYYY-MM-DD HH:MM:SS)",
        help=describe("Event", "event_date_time_start"),
    )
    end_dt = st.text_input(
        "End datetime (optional, YYYY-MM-DD HH:MM:SS)",
        help=describe("Event", "event_date_time_end"),
    )
    notes = st.text_area("Notes", help=describe("Event", "notes"))

    st.markdown("**Target** — pick exactly one arc FK")
    target_type = st.selectbox(
        "Target type *",
        options=ARC_TARGETS,
        help="Which kind of entity this event is about. An event names exactly one target.",
    )
    target_id = st.number_input(
        "Target ID *",
        min_value=1,
        step=1,
        help="The id of the target entity — the row in the table chosen above.",
    )

    render_readings(
        "event_readings",
        kind_name=kind_name,
        channels=_target_channels(target_type, int(target_id)),
    )

    if st.button("Create", type="primary"):
        if not kind_name or not start_dt or not target_id:
            st.error("Event kind, start datetime, and target ID are required.")
            return
        if kind_name not in event_kind_options:
            st.error("Please select a valid event kind.")
            return
        problems = readings_problems("event_readings")
        if problems:
            st.error("\n\n".join(problems))
            return
        payload: dict = {
            "event_kind_id": event_kind_options[kind_name],
            "start_datetime": start_dt,
            target_type: int(target_id),
        }
        if end_dt:
            payload["end_datetime"] = end_dt
        if notes:
            payload["notes"] = notes
        try:
            created = api_client.create_event(payload)
        except APIError as e:
            st.error(f"Failed to create event: {e.message}")
            return
        try:
            save_readings("event_readings", created["event_id"])
        except APIError as e:
            st.error(
                f"Event {created['event_id']} was created, but its readings could not be saved: "
                f"{e.message}"
            )
            return
        st.success("Event created.")
        st.rerun()
