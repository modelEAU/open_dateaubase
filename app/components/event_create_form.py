"""Create-Event form: kind, times, target and, for calibration-type kinds, readings."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import streamlit as st

from app import api_client
from app.api_client import APIError
from app.components.calibration_readings import (
    clear_readings,
    readings_problems,
    record_body,
    render_readings,
)
from app.components.schema_registry import describe

_READINGS = "event_readings"
_LAST_KEY = "event_form_last_created"
CREATED_KEY = "event_form_created"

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
    except APIError as e:
        st.error(f"Could not load the channels of the target: {e.message}")
    return []


def _ensure_iso_utc(raw: str) -> str:
    """Attach UTC if the entered ISO datetime lacks a timezone offset."""
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return raw
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def create_event_form(event_kind_options: dict[str, int]) -> None:
    """Render the form and, on Create, record the event and its readings in one call."""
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
        _READINGS,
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
        problems = readings_problems(_READINGS)
        if problems:
            st.error("\n\n".join(problems))
            return
        payload: dict = {
            "event_kind_id": event_kind_options[kind_name],
            "start_datetime": _ensure_iso_utc(start_dt),
            target_type: int(target_id),
        }
        if end_dt:
            payload["end_datetime"] = _ensure_iso_utc(end_dt)
        if notes:
            payload["notes"] = notes
        readings, curves = record_body(_READINGS)
        submission = json.dumps(
            {"event": payload, "readings": readings, "curves": curves}, sort_keys=True, default=str
        )
        if st.session_state.get(_LAST_KEY, (None,))[0] == submission:
            st.info(
                f"Event {st.session_state[_LAST_KEY][1]} was already created from these values. "
                "Change something to record another."
            )
            return
        try:
            if readings or curves:
                created = api_client.record_event(
                    {"event": payload, "readings": readings, "curves": curves}
                )["event"]
            else:
                created = api_client.create_event(payload)
        except APIError as e:
            st.error(f"Failed to create event: {e.message}")
            return
        st.session_state[_LAST_KEY] = (submission, created["event_id"])
        st.session_state[CREATED_KEY] = created["event_id"]
        clear_readings(_READINGS)
        st.rerun()
