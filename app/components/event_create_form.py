"""Create-Event form: kind, times, domain-first target picker and, for calibration-type kinds, readings."""

from __future__ import annotations

import json
from datetime import datetime, time, timezone

import streamlit as st

from app import api_client
from app.api_client import APIError
from app.components.calibration_readings import (
    clear_readings,
    readings_problems,
    record_body,
    render_readings,
)
from app.components.kind_select import kind_select
from app.components.moments import moment, span
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.timezone_select import local_now, timezone_selector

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

ARC_TARGET_LABELS: dict[str, str] = {
    "channel_id": "Channel",
    "equipment_id": "Equipment",
    "signal_interface_id": "Signal interface",
    "data_acquisition_system_id": "Data acquisition system",
    "sampling_point_id": "Sampling point",
    "process_unit_id": "Process unit",
    "site_id": "Site",
    "campaign_id": "Campaign",
}

_LABEL_TO_ARC: dict[str, str] = {label: field for field, label in ARC_TARGET_LABELS.items()}


def _target_channels(target_type: str, target_id: int | None) -> list[dict]:
    """Channels that readings can be recorded against for the chosen target."""
    if target_id is None:
        return []
    try:
        if target_type == "channel_id":
            channel = api_client.get_channel(target_id)
            return [channel] if channel else []
        if target_type == "equipment_id":
            return api_client.list_channels(equipment_id=target_id, page_size=1000).get("items", [])
    except APIError as e:
        st.error(explain(e, action="loaded"))
    return []


def _format_target_rows(target_type: str, rows: list[dict]) -> dict[int, str]:
    """Map target entity ID -> human-readable display label (disambiguating duplicates)."""
    raw_pairs: list[tuple[int, str]] = []
    for r in rows:
        if target_type == "channel_id":
            tid = r.get("channel_id") if r.get("channel_id") is not None else r.get("id")
            label = r.get("name") or r.get("display_name") or r.get("tag_name") or f"Channel #{tid}"
        elif target_type == "equipment_id":
            tid = r.get("equipment_id") if r.get("equipment_id") is not None else r.get("id")
            label = r.get("identifier") or r.get("name") or f"Equipment #{tid}"
        elif target_type == "signal_interface_id":
            tid = r.get("signal_interface_id") if r.get("signal_interface_id") is not None else r.get("id")
            das = r.get("das_name")
            name = r.get("name") or f"Interface #{tid}"
            label = f"{das} › {name}" if das else name
        elif target_type == "data_acquisition_system_id":
            tid = (
                r.get("das_id")
                if r.get("das_id") is not None
                else r.get("data_acquisition_system_id")
                if r.get("data_acquisition_system_id") is not None
                else r.get("id")
            )
            label = r.get("name") or f"DAS #{tid}"
        elif target_type == "sampling_point_id":
            tid = r.get("sampling_point_id") if r.get("sampling_point_id") is not None else r.get("id")
            label = r.get("label") or r.get("name") or f"Sampling point #{tid}"
        elif target_type == "process_unit_id":
            tid = r.get("id") if r.get("id") is not None else r.get("process_unit_id")
            name = r.get("name") or f"Process unit #{tid}"
            tag = r.get("tag")
            label = f"{name} ({tag})" if tag else name
        elif target_type == "site_id":
            tid = r.get("site_id") if r.get("site_id") is not None else r.get("id")
            label = r.get("name") or f"Site #{tid}"
        else:  # campaign_id
            tid = r.get("campaign_id") if r.get("campaign_id") is not None else r.get("id")
            label = r.get("name") or f"Campaign #{tid}"
        if tid is not None:
            raw_pairs.append((int(tid), str(label)))

    counts: dict[str, int] = {}
    for _, lbl in raw_pairs:
        counts[lbl] = counts.get(lbl, 0) + 1
    return {
        tid: (f"{lbl} (#{tid})" if counts[lbl] > 1 else lbl)
        for tid, lbl in raw_pairs
    }


def _load_target_options(target_type: str) -> tuple[dict[int, str], bool]:
    """Load named entity choices for ``target_type``. Returns ``(options, ok)``."""
    try:
        if target_type == "channel_id":
            rows = api_client.list_channel_lookup()
        elif target_type == "equipment_id":
            rows = api_client.list_equipment_lookup()
        elif target_type == "signal_interface_id":
            rows = api_client.list_signal_interfaces_lookup()
        elif target_type == "data_acquisition_system_id":
            rows = api_client.list_das_lookup()
        elif target_type == "sampling_point_id":
            rows = api_client.list_sampling_points_lookup()
        elif target_type == "process_unit_id":
            rows = api_client.list_process_units_lookup()
        elif target_type == "site_id":
            rows = api_client.list_sites_lookup()
        elif target_type == "campaign_id":
            rows = api_client.list_campaigns_lookup()
        else:
            rows = []
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return {}, False
    return _format_target_rows(target_type, rows), True


def _normalize_event_kinds(event_kinds: list[dict] | dict[str, int]) -> list[dict]:
    """Accept either full EventKind lookup rows (with descriptions) or a name -> id mapping."""
    if isinstance(event_kinds, dict):
        return [
            {"event_kind_id": kid, "name": name, "description": ""}
            for name, kid in event_kinds.items()
        ]
    normalized: list[dict] = []
    for row in event_kinds:
        kid = row.get("event_kind_id") if row.get("event_kind_id") is not None else row.get("id")
        if kid is None:
            continue
        normalized.append(
            {
                "event_kind_id": kid,
                "name": row.get("name", ""),
                "description": row.get("description") or "",
            }
        )
    return normalized


def create_event_form(event_kinds: list[dict] | dict[str, int]) -> None:
    """Render the domain-first Create Event form and save event + readings in one call."""
    kind_rows = _normalize_event_kinds(event_kinds)
    kind_name_by_id = {row["event_kind_id"]: row["name"] for row in kind_rows}

    selected_kind_id = kind_select(
        "Event kind *",
        kind_rows,
        key="event_form_kind",
        id_field="event_kind_id",
        name_field="name",
        desc_field="description",
        help=describe("Event", "event_kind_id"),
    )
    kind_name = kind_name_by_id.get(selected_kind_id) if selected_kind_id is not None else None

    tz = timezone_selector(
        key="event_form_tz",
        label="Timezone",
        help="Timezone for the start and end times below. Converted to UTC on save.",
    )

    st.session_state.setdefault("event_form_start_date", local_now().date())
    st.session_state.setdefault("event_form_start_time", time(9, 0))
    sc1, sc2 = st.columns(2)
    with sc1:
        start_date = st.date_input(
            "Start date *",
            key="event_form_start_date",
            help=describe("Event", "event_date_time_start"),
        )
    with sc2:
        start_time = st.time_input(
            "Start time *",
            key="event_form_start_time",
            step=60,
            help="Local start time in the timezone selected above.",
        )

    start_utc = datetime.combine(start_date, start_time, tzinfo=tz).astimezone(timezone.utc)

    has_end = st.checkbox(
        "Include end time",
        value=False,
        key="event_form_has_end",
        help=describe("Event", "event_date_time_end"),
    )
    end_utc: datetime | None = None
    if has_end:
        st.session_state.setdefault("event_form_end_date", start_date)
        st.session_state.setdefault("event_form_end_time", start_time)
        ec1, ec2 = st.columns(2)
        with ec1:
            end_date = st.date_input(
                "End date",
                key="event_form_end_date",
                help=describe("Event", "event_date_time_end"),
            )
        with ec2:
            end_time = st.time_input(
                "End time",
                key="event_form_end_time",
                step=60,
                help="Local end time in the timezone selected above.",
            )
        end_utc = datetime.combine(end_date, end_time, tzinfo=tz).astimezone(timezone.utc)

    if end_utc is not None:
        st.caption(f"UTC preview: **{span(start_utc, end_utc)}**")
    else:
        st.caption(f"UTC preview: **{moment(start_utc)}**")

    notes = st.text_area(
        "Notes",
        max_chars=max_length("Event", "notes"),
        key="event_form_notes",
        help=describe("Event", "notes"),
    )

    st.markdown("**Target**")
    target_label = st.selectbox(
        "Target type *",
        options=list(_LABEL_TO_ARC),
        key="event_form_target_type",
        help="Which kind of entity this event applies to.",
    )
    target_type = _LABEL_TO_ARC[target_label]
    target_options, lookup_ok = _load_target_options(target_type)
    target_id: int | None = None
    if lookup_ok:
        if target_options:
            target_id = st.selectbox(
                f"{target_label} *",
                options=list(target_options),
                format_func=lambda tid: target_options[tid],
                key=f"event_form_target_{target_type}",
                help=describe("Event", target_type)
                or f"Select the {target_label.lower()} this event applies to.",
            )
        else:
            st.info(f"No {target_label.lower()} records available yet.")

    render_readings(
        _READINGS,
        kind_name=kind_name,
        channels=_target_channels(target_type, target_id),
        event_datetime=start_utc,
    )

    if st.button("Create", type="primary"):
        if selected_kind_id is None or target_id is None:
            st.error("Event kind and target are required.")
            return
        if end_utc is not None and end_utc < start_utc:
            st.error("End time must be at or after start time.")
            return
        problems = readings_problems(_READINGS)
        if problems:
            st.error("\n\n".join(problems))
            return
        payload: dict = {
            "event_kind_id": selected_kind_id,
            "start_datetime": start_utc.isoformat(),
            target_type: int(target_id),
        }
        if end_utc is not None:
            payload["end_datetime"] = end_utc.isoformat()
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
            st.error(explain(e, action="created"))
            return
        st.session_state[_LAST_KEY] = (submission, created["event_id"])
        st.session_state[CREATED_KEY] = created["event_id"]
        clear_readings(_READINGS)
        st.rerun()
