"""Move a Sensor — guided wizard to relocate equipment or change its wiring.

Change Location tab:
  Step 1: Select the equipment to move.
  Step 2: Choose destination site, sampling point, campaign, and move timestamp.
  Step 3: Optionally record an equipment event (and calibration readings) alongside the move.
  Step 4: Review and confirm.
  Step 5: Summary.

Change Wiring tab:
  Step 1: Select the equipment to rewire.
  Step 2: Choose destination signal interface / port and timestamp.
  Step 3: Optionally record an equipment event (and calibration readings) alongside the rewire.
  Step 4: Review and confirm.
  Step 5: Summary.

Location and wiring are tracked per Equipment via history tables. A change is
saved in one request together with its optional event and readings. Which sensor
and which place a stored reading belongs to is worked out from those histories,
so the review step counts the stored readings that will be read differently.
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.api_client import (
    APIError,
    get_location_at_time,
    get_wiring_at_time,
    list_all_sampling_locations,
    list_campaigns_lookup,
    list_equipment_lookup,
    list_event_kinds_lookup,
    list_signal_interface_ports,
    list_signal_interfaces_lookup,
    list_site_sampling_locations,
    list_sites_lookup,
    preview_relocate,
    preview_rewire,
    relocate_equipment,
    rewire_equipment,
)
from app.components.calibration_readings import (
    clear_readings,
    readings_problems,
    record_body,
    render_readings,
)
from app.components.moments import moment
from app.components.problems import explain
from app.components.timezone_select import local_now, timezone_selector
from app.components.wizard_helpers import (
    clear_wizard,
    nav,
    render_page_link,
    render_wizard_header,
    render_wizard_result,
    restore_snapshot,
    snapshot_get,
)
from app.navigation import page

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

RELOCATE_STEPS = [
    "Select equipment",
    "Move details",
    "Equipment event",
    "Review & confirm",
    "Summary",
]

REWIRE_STEPS = [
    "Select equipment",
    "Wiring details",
    "Equipment event",
    "Review & confirm",
    "Summary",
]

_NO_PORT_LABEL = "No port"
_NO_CAMPAIGN_LABEL = "No campaign"

_TIMING_LABELS: dict[str, str] = {
    "moment": "It happened at one moment",
    "until": "It lasted until a later time",
    "ongoing": "It is still going on",
}

_MV_STEP_PREFIXES: dict[int, list[str]] = {
    0: ["mv_eq_", "mv_equipment_", "mv_origin_"],
    1: [
        "mv_dest_",
        "mv_campaign_",
        "mv_date",
        "mv_time",
        "mv_tz",
        "mv_notes",
    ],
    2: ["mv_add_event", "mv_event_"],
    3: [],
    4: [],
}

_MW_STEP_PREFIXES: dict[int, list[str]] = {
    0: ["mw_eq_", "mw_equipment_", "mw_origin_"],
    1: [
        "mw_dest_",
        "mw_date",
        "mw_time",
        "mw_tz",
        "mw_notes",
    ],
    2: ["mw_add_event", "mw_event_"],
    3: [],
    4: [],
}


# ---------------------------------------------------------------------------
# Session-state & formatting helpers
# ---------------------------------------------------------------------------


def _init() -> None:
    st.session_state.setdefault("mv_step", 0)
    st.session_state.setdefault("mw_step", 0)


def _reset(prefix: str) -> None:
    clear_readings(f"{prefix}_readings")
    clear_wizard(prefix)
    st.session_state.pop(f"_{prefix}_created", None)
    st.session_state.pop(f"_{prefix}_errors", None)
    st.session_state[f"{prefix}_step"] = 0


def _forget_event(prefix: str, step_prefixes: dict[int, list[str]]) -> None:
    """Drop the event and the readings entered for the change.

    Readings are entered for the channels of one sensor at one moment; they do
    not carry over to another sensor.
    """
    clear_readings(f"{prefix}_readings")
    st.session_state.pop(f"{prefix}_offered_channels", None)
    st.session_state.pop(f"_{prefix}_snap_2", None)
    for key in [
        k
        for k in st.session_state
        if isinstance(k, str) and any(k.startswith(p) for p in step_prefixes[2])
    ]:
        del st.session_state[key]


def _forget_port(prefix: str) -> None:
    """Drop the destination port chosen for another sensor, with what remembers it."""
    snapshot = st.session_state.get(f"_{prefix}_snap_1", {})
    for key in [k for k in (*st.session_state, *snapshot) if isinstance(k, str) and k.startswith(f"{prefix}_dest_port_")]:
        st.session_state.pop(key, None)
        snapshot.pop(key, None)


def _drop_readings_for_other_channels(prefix: str, preview: dict) -> None:
    """Drop the readings entered earlier when the change now offers other channels."""
    offered = sorted(c["channel_id"] for c in preview["event_channels"])
    if st.session_state.get(f"{prefix}_offered_channels") != offered:
        clear_readings(f"{prefix}_readings")
    st.session_state[f"{prefix}_offered_channels"] = offered


def _state_val(prefix: str, step: int, key: str, default=None):
    return snapshot_get(prefix, step, key, default)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _resolve_utc_dt(prefix: str) -> tuple[datetime, datetime, str]:
    """Return ``(local_dt, utc_dt, tz_name)`` from step-1 date/time/timezone state."""
    d = _state_val(prefix, 1, f"{prefix}_date") or date.today()
    t = _state_val(prefix, 1, f"{prefix}_time") or _now_utc().time().replace(
        second=0, microsecond=0
    )
    tz_name = _state_val(prefix, 1, f"{prefix}_tz") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except (KeyError, ValueError):
        tz = ZoneInfo("UTC")
        tz_name = "UTC"
    local_dt = datetime.combine(d, t, tzinfo=tz)
    utc_dt = local_dt.astimezone(timezone.utc)
    return local_dt, utc_dt, tz_name


def _format_place(site_name: str | None, sp_name: str | None, *, fallback: str = "Unassigned") -> str:
    if site_name and sp_name:
        return f"{site_name} › {sp_name}"
    if sp_name:
        return sp_name
    if site_name:
        return site_name
    return fallback


def _format_wiring(si_label: str | None, port_label: str | None, *, fallback: str = "Unwired") -> str:
    if not si_label:
        return fallback
    if port_label and port_label not in ("—", _NO_PORT_LABEL):
        return f"{si_label} (port {port_label})"
    return si_label


def _site_options(sites: list[dict]) -> list[dict]:
    counts = Counter(s["name"] for s in sites)
    return [
        {
            "site_id": s["site_id"],
            "name": s["name"],
            "label": s["name"] if counts[s["name"]] == 1 else f"{s['name']} (#{s['site_id']})",
        }
        for s in sites
    ]


def _event_end_utc(prefix: str, end_date: date, end_time: time) -> datetime:
    """The event's end as UTC, entered in the timezone chosen in step 1."""
    tz_name = _state_val(prefix, 1, f"{prefix}_tz") or "UTC"
    return datetime.combine(end_date, end_time, tzinfo=ZoneInfo(tz_name)).astimezone(timezone.utc)


def _readings_text(count: int) -> str:
    return f"{count:,} stored reading{'s' if count != 1 else ''}"


def _channel_counts(rows: list[dict]) -> str:
    return ", ".join(f"{r.get('name') or 'channel #' + str(r['channel_id'])} ({r['observations']:,})" for r in rows)


def _render_effect_on_readings(preview: dict | None) -> None:
    """Say how many stored readings change place or sensor with this change."""
    if not preview:
        return
    since = moment(preview["effective_from"])
    lines: list[str] = []
    if preview["kind"] == "move":
        moved = preview["changing_place"]
        total = sum(r["observations"] for r in moved)
        if total:
            lines.append(
                f"{_readings_text(total)} from {since} on will be read as taken at the new place: "
                f"{_channel_counts(moved)}."
            )
        else:
            lines.append(f"No stored readings are dated {since} or later, so none change place.")
    else:
        leaving = preview["leaving"]
        joining = preview["joining"]
        n_out = sum(r["observations"] for r in leaving)
        n_in = sum(r["observations"] for r in joining)
        if n_out:
            lines.append(
                f"{_readings_text(n_out)} from {since} on will stop being this sensor's: "
                f"{_channel_counts(leaving)}."
            )
        if n_in:
            lines.append(
                f"{_readings_text(n_in)} from {since} on will start being this sensor's: "
                f"{_channel_counts(joining)}."
            )
        if not n_out and not n_in:
            lines.append(f"No stored readings are dated {since} or later, so none change sensor.")
    undetermined = preview["undetermined"]
    if undetermined:
        lines.append(
            f"{_readings_text(sum(r['observations'] for r in undetermined))} "
            f"({_channel_counts(undetermined)}) cannot be tied to one sensor: the interface is shared and the "
            "channel has no port. They are not counted above."
        )
    lines.append(
        "The readings themselves are not rewritten; the histories decide whose and where they are. "
        "Processed series derived from this sensor's channels follow it too and are not counted here."
    )
    with st.container(border=True):
        st.markdown("**Effect on stored readings**")
        for line in lines:
            st.markdown(f"- {line}")


def _offered_channels(prefix: str) -> list[dict]:
    """The channels readings recorded with the change can be given for, as the preview lists them."""
    preview = st.session_state.get(f"{prefix}_dest_preview") or {}
    return [
        {
            "channel_id": c["channel_id"],
            "tag_name": c["name"] or f"Channel #{c['channel_id']}",
            "parameter_id": c["parameter_id"],
            "unit_id": c["unit_id"],
        }
        for c in preview.get("event_channels", [])
    ]


def _render_readings_summary(readings_prefix: str, *, channel_names: dict[int, str] | None = None) -> None:
    """Summarize any calibration / verification readings and curves on the Review step."""
    readings, curves = record_body(readings_prefix)
    if not readings and not curves:
        return

    names = channel_names or {}
    if readings:
        st.markdown(f"**Calibration / verification readings ({len(readings)}):**")
        for idx, row in enumerate(readings, start=1):
            ch_id = row.get("channel_id")
            ch_label = names.get(ch_id, f"Channel #{ch_id}") if ch_id is not None else "Channel"
            parts = [f"as found: {row.get('as_found_value')}"]
            if row.get("as_left_value") is not None:
                parts.append(f"as left: {row['as_left_value']}")
            if row.get("reference_observation_id") is not None:
                parts.append(f"lab observation #{row['reference_observation_id']}")
            elif isinstance(row.get("reference"), dict):
                ref = row["reference"]
                if ref.get("value") is not None:
                    ref_text = f"ref: {ref['value']}"
                    if ref.get("lot"):
                        ref_text += f" (lot {ref['lot']})"
                    parts.append(ref_text)
            st.markdown(f"- Point {idx} ({ch_label}): {', '.join(parts)}")

    if curves:
        st.markdown(f"**Calibration curves ({len(curves)}):**")
        for curve in curves:
            ch_id = curve.get("channel_id")
            ch_label = names.get(ch_id, f"Channel #{ch_id}") if ch_id is not None else "Channel"
            coeffs = curve.get("coefficients") or []
            terms = ", ".join(f"x^{c['power']}={c['value']}" for c in coeffs)
            span_bits = []
            if curve.get("input_min") is not None:
                span_bits.append(f"min {curve['input_min']}")
            if curve.get("input_max") is not None:
                span_bits.append(f"max {curve['input_max']}")
            span_str = f" [{', '.join(span_bits)}]" if span_bits else ""
            st.markdown(f"- {ch_label}: {terms or 'no terms'}{span_str}")


# ---------------------------------------------------------------------------
# Step 0: Select equipment
# ---------------------------------------------------------------------------


def _render_equipment_info_panel(label: str, loc: dict, origin_site: str | None) -> None:
    with st.container(border=True):
        st.markdown(f"**{label}**")
        sp_name = loc.get("sampling_point_name")
        place = _format_place(origin_site, sp_name, fallback="—")
        since = loc.get("valid_from")
        delta = f"since {since[:10]}" if since else ""
        st.metric("Current location", place, delta=delta, delta_color="off")


def _render_equipment_wiring_info(wiring: dict) -> None:
    with st.container(border=True):
        st.markdown("**Current wiring**")
        si_name = wiring.get("signal_interface_name") or "—"
        port_id = wiring.get("signal_interface_port_identifier") or (
            _NO_PORT_LABEL if wiring.get("signal_interface_id") is not None else "—"
        )
        since = wiring.get("valid_from")
        delta = f"since {since[:10]}" if since else ""
        col1, col2 = st.columns(2)
        with col1:
            st.metric("Interface", si_name, delta=delta, delta_color="off")
        with col2:
            st.metric("Port", port_id)


def _step_select_equipment(
    equipment_lookup: list[dict],
    *,
    prefix: str,
    steps: list[str],
    step_prefixes: dict[int, list[str]],
    sp_site_map: dict[int, str] | None = None,
    show_wiring: bool = False,
) -> None:
    restore_snapshot(prefix, 0)

    eq_map = {e["identifier"]: e["equipment_id"] for e in equipment_lookup}
    eq_labels = list(eq_map.keys())

    if not eq_labels:
        st.warning("No equipment found in the database. Register equipment first:")
        render_page_link(
            page("field_system_wizard.py").path,
            label="Open New Field System Wizard",
        )
        nav(
            wiz_id=prefix,
            step=0,
            steps=steps,
            step_prefixes=step_prefixes,
            on_next=lambda: ["No equipment available."],
            on_cancel=lambda: _reset(prefix),
            is_dirty=False,
        )
        return

    equipment_label_key = f"{prefix}_equipment_label"
    prev_label = st.session_state.get(equipment_label_key)
    default_idx = (
        eq_labels.index(prev_label) if prev_label and prev_label in eq_labels else 0
    )

    selected_label = st.selectbox(
        "Equipment *",
        eq_labels,
        index=default_idx,
        key=f"{prefix}_eq_select",
        help="The physical instrument whose location or wiring will be changed",
    )
    if selected_label is None:
        st.error("Please select an equipment.")
        nav(
            wiz_id=prefix,
            step=0,
            steps=steps,
            step_prefixes=step_prefixes,
            on_next=lambda: ["No equipment selected."],
            on_cancel=lambda: _reset(prefix),
            is_dirty=False,
        )
        return

    selected_eq_id = eq_map[selected_label]

    now_str = _now_utc().isoformat()
    try:
        loc = get_location_at_time(selected_eq_id, now_str)
    except APIError:
        loc = {}

    origin_sp_id = loc.get("sampling_point_id")
    origin_sp_name = loc.get("sampling_point_name")
    origin_site_name = (sp_site_map or {}).get(origin_sp_id) if origin_sp_id is not None else None
    _render_equipment_info_panel(selected_label, loc, origin_site_name)

    wiring: dict = {}
    if show_wiring:
        try:
            wiring = get_wiring_at_time(selected_eq_id, now_str)
        except APIError:
            wiring = {}
        _render_equipment_wiring_info(wiring)

    def on_next() -> list[str]:
        previous_id = st.session_state.get(f"{prefix}_equipment_id")
        if previous_id is not None and previous_id != selected_eq_id:
            _forget_event(prefix, step_prefixes)
            _forget_port(prefix)
        st.session_state[f"{prefix}_equipment_id"] = selected_eq_id
        st.session_state[equipment_label_key] = selected_label
        st.session_state[f"{prefix}_origin_sp_id"] = origin_sp_id
        st.session_state[f"{prefix}_origin_sp_name"] = origin_sp_name
        st.session_state[f"{prefix}_origin_site_name"] = origin_site_name
        if show_wiring:
            st.session_state[f"{prefix}_origin_si_id"] = wiring.get("signal_interface_id")
            st.session_state[f"{prefix}_origin_si_name"] = wiring.get("signal_interface_name")
            st.session_state[f"{prefix}_origin_port_id"] = wiring.get("signal_interface_port_id")
            st.session_state[f"{prefix}_origin_port_label"] = wiring.get(
                "signal_interface_port_identifier"
            )
        return []

    nav(
        wiz_id=prefix,
        step=0,
        steps=steps,
        step_prefixes=step_prefixes,
        on_next=on_next,
        on_cancel=lambda: _reset(prefix),
        is_dirty=False,
    )


# ---------------------------------------------------------------------------
# Step 1: Move details (relocate)
# ---------------------------------------------------------------------------


def _step_move_details(sites: list[dict], campaign_opts: list[dict]) -> None:
    restore_snapshot("mv", 1)

    eq_label = _state_val("mv", 0, "mv_equipment_label")
    eq_id = _state_val("mv", 0, "mv_equipment_id")
    st.info(f"Moving **{eq_label}**.")

    site_opts = _site_options(sites)
    site_map = {o["label"]: o for o in site_opts}
    site_labels = list(site_map.keys())

    if not site_labels:
        st.warning("No sites configured yet. Create a site and sampling locations first:")
        render_page_link(page("site_wizard.py").path, label="Open New Site Wizard")
        nav(
            wiz_id="mv",
            step=1,
            steps=RELOCATE_STEPS,
            step_prefixes=_MV_STEP_PREFIXES,
            on_next=lambda: ["No destination sites available."],
            on_cancel=lambda: _reset("mv"),
        )
        return

    prev_site_label = st.session_state.get("mv_dest_site_label")
    default_site_idx = (
        site_labels.index(prev_site_label)
        if prev_site_label and prev_site_label in site_labels
        else 0
    )
    dest_site_label = st.selectbox(
        "Destination site *",
        site_labels,
        index=default_site_idx,
        key="mv_dest_site_widget",
        help="Site where this equipment will be installed. Sampling locations below are scoped to this site.",
    )
    dest_site = site_map[dest_site_label]
    dest_site_id = dest_site["site_id"]
    dest_site_name = dest_site["name"]

    try:
        site_sps = list_site_sampling_locations(dest_site_id)
    except APIError as e:
        st.error(explain(e, action="loaded"))
        site_sps = []

    sp_map = {
        (sp.get("name") or sp.get("label") or f"Point #{sp.get('id', sp.get('sampling_point_id'))}"): (
            sp.get("id") if sp.get("id") is not None else sp.get("sampling_point_id")
        )
        for sp in site_sps
    }
    sp_labels = list(sp_map.keys())

    dest_label: str | None = None
    if not sp_labels:
        st.warning(f"No sampling locations found at **{dest_site_name}**. Add one first:")
        render_page_link(
            page("sampling_locations.py").path,
            label="Open Sampling Locations",
        )
    else:
        prev_sp_label = st.session_state.get("mv_dest_sp_label")
        default_sp_idx = (
            sp_labels.index(prev_sp_label)
            if prev_sp_label and prev_sp_label in sp_labels
            else 0
        )
        dest_label = st.selectbox(
            "Destination sampling point *",
            sp_labels,
            index=default_sp_idx,
            key=f"mv_dest_sp_widget_{dest_site_id}",
            help="Sampling location at the selected site where this equipment will be installed",
        )

    # Campaign picker — optional: a deployment need not belong to a campaign
    camp_map: dict[str, int | None] = {
        _NO_CAMPAIGN_LABEL: None,
        **{c["name"]: c["campaign_id"] for c in campaign_opts},
    }
    camp_labels = list(camp_map.keys())
    prev_camp_label = st.session_state.get("mv_campaign_label")
    selected_camp_label = st.selectbox(
        "Campaign (optional)",
        camp_labels,
        index=camp_labels.index(prev_camp_label) if prev_camp_label in camp_labels else 0,
        key="mv_campaign_widget",
        help="The campaign this deployment is part of, if it is part of one.",
    )

    col_date, col_time, col_tz = st.columns([2, 2, 3])
    with col_date:
        move_date = st.date_input(
            "Move date *",
            value=st.session_state.get("mv_date") or local_now().date(),
            key="mv_date_widget",
            help="When the equipment physically moved. The old deployment is closed and the new one opened at this instant.",
        )
    with col_time:
        move_time = st.time_input(
            "Move time *",
            value=st.session_state.get("mv_time")
            or local_now().time().replace(second=0, microsecond=0),
            key="mv_time_widget",
            step=60,
            help="Local wall-clock time of the move in the timezone selected on the right.",
        )
    with col_tz:
        tz = timezone_selector(
            key="mv_tz_widget",
            label="Timezone *",
            help="Timezone of the move date and time. Converted to UTC on submit.",
            default=st.session_state.get("mv_tz"),
        )

    preview_utc = datetime.combine(move_date, move_time, tzinfo=tz).astimezone(timezone.utc)
    st.caption(f"Will be recorded as **{moment(preview_utc)}**")
    if preview_utc > _now_utc():
        st.info(
            "This date is in the future. The move is saved now and counts for readings from that date on. "
            "Lists that show where a sensor is now already show the new place."
        )

    notes = st.text_area(
        "Notes (optional)",
        value=st.session_state.get("mv_notes") or "",
        key="mv_notes_widget",
        placeholder="Reason for move, calibration status, etc.",
        help="Free-text notes about the deployment or relocation",
    )

    def on_next() -> list[str]:
        dest_sp_id = sp_map.get(dest_label) if dest_label is not None else None
        if dest_sp_id is None:
            return ["Select a destination sampling point."]

        try:
            preview = preview_relocate(eq_id, dest_sp_id, preview_utc.isoformat())
        except APIError as e:
            return [explain(e, action="saved")]

        _drop_readings_for_other_channels("mv", preview)
        st.session_state["mv_dest_preview"] = preview
        st.session_state["mv_dest_site_id"] = dest_site_id
        st.session_state["mv_dest_site_name"] = dest_site_name
        st.session_state["mv_dest_site_label"] = dest_site_label
        st.session_state["mv_dest_sp_id"] = dest_sp_id
        st.session_state["mv_dest_sp_label"] = dest_label
        st.session_state["mv_campaign_id"] = camp_map[selected_camp_label]
        st.session_state["mv_campaign_label"] = selected_camp_label
        st.session_state["mv_date"] = move_date
        st.session_state["mv_time"] = move_time
        st.session_state["mv_tz"] = tz.key
        st.session_state["mv_notes"] = notes
        return []

    nav(
        wiz_id="mv",
        step=1,
        steps=RELOCATE_STEPS,
        step_prefixes=_MV_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=lambda: _reset("mv"),
    )


# ---------------------------------------------------------------------------
# Step 1: Wiring details (rewire)
# ---------------------------------------------------------------------------


def _step_mw_wiring_details(si_opts: list[dict]) -> None:
    restore_snapshot("mw", 1)

    eq_label = _state_val("mw", 0, "mw_equipment_label")
    eq_id = _state_val("mw", 0, "mw_equipment_id")
    st.info(f"Rewiring **{eq_label}**.")

    si_map = {
        f'{s["das_name"]} › {s["name"]}': s["signal_interface_id"] for s in si_opts
    }
    si_labels = list(si_map.keys())

    if not si_labels:
        st.warning("No signal interfaces found. Configure a field system first:")
        render_page_link(
            page("field_system_wizard.py").path,
            label="Open New Field System Wizard",
        )
        nav(
            wiz_id="mw",
            step=1,
            steps=REWIRE_STEPS,
            step_prefixes=_MW_STEP_PREFIXES,
            on_next=lambda: ["No signal interfaces available."],
            on_cancel=lambda: _reset("mw"),
        )
        return

    prev_label = st.session_state.get("mw_dest_si_label")
    default_idx = (
        si_labels.index(prev_label) if prev_label and prev_label in si_labels else 0
    )
    dest_si_label = st.selectbox(
        "Destination signal interface *",
        si_labels,
        index=default_idx,
        key="mw_dest_si_label_widget",
        help="The SignalInterface (PLC, SCADA, basestation, ...) this equipment will be wired to",
    )
    dest_si_id = si_map.get(dest_si_label)

    port_opts: list[dict] = []
    ports_failed = False
    if dest_si_id:
        try:
            port_opts = list_signal_interface_ports(dest_si_id)
        except APIError as e:
            ports_failed = True
            st.error(explain(e, action="loaded"))

    port_map = {p["port_identifier"]: p["signal_interface_port_id"] for p in port_opts}
    has_ports = bool(port_map)
    port_labels = [*port_map, _NO_PORT_LABEL]
    port_map_with_none: dict[str, int | None] = {**port_map, _NO_PORT_LABEL: None}

    # A port chosen earlier is offered back only for the same sensor and interface;
    # a sensor that stays on its interface is offered its own port; otherwise the
    # choice is left to the user.
    port_widget_key = f"mw_dest_port_label_widget_{dest_si_id}"
    port_owner = (eq_id, dest_si_id)
    if st.session_state.get("mw_dest_port_owner") != port_owner:
        st.session_state.pop(port_widget_key, None)
        st.session_state.pop("mw_dest_port_label", None)
    st.session_state["mw_dest_port_owner"] = port_owner
    origin_si_id = _state_val("mw", 0, "mw_origin_si_id")
    origin_port_id = _state_val("mw", 0, "mw_origin_port_id")
    default_port_label: str | None = st.session_state.get("mw_dest_port_label")
    if default_port_label not in port_labels:
        default_port_label = None
        if dest_si_id is not None and dest_si_id == origin_si_id:
            default_port_label = next(
                (lbl for lbl, pid in port_map_with_none.items() if pid == origin_port_id),
                None,
            )

    dest_port_label: str | None = None
    if has_ports:
        dest_port_label = st.selectbox(
            "Destination port *",
            port_labels,
            index=port_labels.index(default_port_label) if default_port_label else None,
            placeholder="Choose a port",
            key=port_widget_key,
            help="The port on the interface this sensor is connected to (e.g. 'slot6/Ch0', 'ProbeA').",
        )
        st.caption(
            f"Choosing '{_NO_PORT_LABEL}' wires the sensor to the interface as a whole. "
            "Channels that have a port are then no longer read as this sensor's."
        )
    elif not ports_failed:
        st.caption("This interface has no ports defined, so the sensor is wired to the interface as a whole.")
    dest_port_id = port_map_with_none.get(dest_port_label) if dest_port_label else None

    col_date, col_time, col_tz = st.columns([2, 2, 3])
    with col_date:
        rewire_date = st.date_input(
            "Rewire date *",
            value=st.session_state.get("mw_date") or local_now().date(),
            key="mw_date_widget",
            help="When the equipment was rewired to the new signal interface.",
        )
    with col_time:
        rewire_time = st.time_input(
            "Rewire time *",
            value=st.session_state.get("mw_time")
            or local_now().time().replace(second=0, microsecond=0),
            key="mw_time_widget",
            step=60,
            help="Local wall-clock time of the rewire in the timezone selected on the right.",
        )
    with col_tz:
        tz = timezone_selector(
            key="mw_tz_widget",
            label="Timezone *",
            help="Timezone of the rewire date and time. Converted to UTC on submit.",
            default=st.session_state.get("mw_tz"),
        )

    preview_utc = datetime.combine(rewire_date, rewire_time, tzinfo=tz).astimezone(timezone.utc)
    st.caption(f"Will be recorded as **{moment(preview_utc)}**")
    if preview_utc > _now_utc():
        st.info(
            "This date is in the future. The change is saved now and counts for readings from that date on. "
            "Lists that show how a sensor is wired now, such as the channel list, already show the new wiring."
        )

    notes = st.text_area(
        "Notes (optional)",
        value=st.session_state.get("mw_notes") or "",
        key="mw_notes_widget",
        placeholder="Reason for rewire, configuration details, etc.",
        help="Free-text notes about the wiring change",
    )

    def on_next() -> list[str]:
        if dest_si_id is None:
            return ["Select a destination signal interface."]
        if ports_failed:
            return ["The ports of that interface could not be loaded. Reload the page and try again."]
        if has_ports and dest_port_label is None:
            return [f"Choose a destination port, or '{_NO_PORT_LABEL}' if the sensor is wired to the interface as a whole."]

        try:
            preview = preview_rewire(eq_id, dest_si_id, preview_utc.isoformat(), dest_port_id)
        except APIError as e:
            return [explain(e, action="saved")]

        _drop_readings_for_other_channels("mw", preview)
        st.session_state["mw_dest_preview"] = preview
        st.session_state["mw_dest_si_id"] = dest_si_id
        st.session_state["mw_dest_si_label"] = dest_si_label
        st.session_state["mw_dest_port_id"] = dest_port_id
        st.session_state["mw_dest_port_label"] = dest_port_label
        st.session_state["mw_date"] = rewire_date
        st.session_state["mw_time"] = rewire_time
        st.session_state["mw_tz"] = tz.key
        st.session_state["mw_notes"] = notes
        return []

    nav(
        wiz_id="mw",
        step=1,
        steps=REWIRE_STEPS,
        step_prefixes=_MW_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=lambda: _reset("mw"),
    )


# ---------------------------------------------------------------------------
# Step 2: Equipment event (optional)
# ---------------------------------------------------------------------------


def _step_equipment_event(
    event_types: list[dict],
    *,
    prefix: str,
    steps: list[str],
    step_prefixes: dict[int, list[str]],
) -> None:
    restore_snapshot(prefix, 2)

    st.write(
        "Optionally record an equipment event (maintenance, re-calibration, inspection) "
        "that goes with this change. It is saved together with the change, or not at all."
    )

    add_event_key = f"{prefix}_add_event"
    event_type_label_key = f"{prefix}_event_type_label"
    event_type_id_key = f"{prefix}_event_type_id"
    event_notes_key = f"{prefix}_event_notes"
    timing_key = f"{prefix}_event_timing"
    end_date_key = f"{prefix}_event_end_date"
    end_time_key = f"{prefix}_event_end_time"

    add_event = st.checkbox(
        "Record an equipment event alongside this change",
        value=bool(st.session_state.get(add_event_key, False)),
        key=f"{prefix}_add_event_widget",
        help="Also log an Event against this equipment (e.g. the calibration or cleaning done at the time).",
    )

    et_labels: list[str] = []
    et_map: dict[str, int] = {}
    et_label: str | None = None
    event_notes: str = ""
    timing = "moment"
    end_date: date | None = None
    end_time: time | None = None
    event_start_utc = _resolve_utc_dt(prefix)[1]

    if add_event:
        et_map = {et["name"]: et["event_kind_id"] for et in event_types}
        et_labels = list(et_map.keys())

        if not et_labels:
            st.warning("No equipment event types found in the database. Add one first:")
            render_page_link(page("event_kinds.py").path, label="Open Event Kinds")
        else:
            prev_label = st.session_state.get(event_type_label_key)
            default_idx = (
                et_labels.index(prev_label)
                if prev_label and prev_label in et_labels
                else 0
            )
            et_label = st.selectbox(
                "Event type *",
                et_labels,
                index=default_idx,
                key=f"{prefix}_event_type_widget",
                help="Kind of lifecycle event (calibration, maintenance, failure, ...)",
            )
            timing_options = list(_TIMING_LABELS)
            timing = st.radio(
                "When did it take place?",
                timing_options,
                index=timing_options.index(st.session_state.get(timing_key) or "moment"),
                format_func=_TIMING_LABELS.__getitem__,
                key=f"{prefix}_event_timing_widget",
                help=(
                    "The event starts at the time of the change. Say whether it was over in "
                    "that moment, ended later, or has not ended yet."
                ),
            )
            if timing == "until":
                col_end_date, col_end_time = st.columns(2)
                tz_name = _state_val(prefix, 1, f"{prefix}_tz") or "UTC"
                default_end = event_start_utc.astimezone(ZoneInfo(tz_name))
                with col_end_date:
                    end_date = st.date_input(
                        "Ended on *",
                        value=st.session_state.get(end_date_key) or default_end.date(),
                        key=f"{prefix}_event_end_date_widget",
                        help=f"Date in {tz_name}, the timezone chosen for the change.",
                    )
                with col_end_time:
                    end_time = st.time_input(
                        "Ended at *",
                        value=st.session_state.get(end_time_key) or default_end.time().replace(second=0, microsecond=0),
                        key=f"{prefix}_event_end_time_widget",
                        step=60,
                        help=f"Local time in {tz_name}, the timezone chosen for the change.",
                    )
            event_notes = st.text_area(
                "Notes",
                value=st.session_state.get(event_notes_key) or "",
                key=f"{prefix}_event_notes_widget",
                help="Free-text notes about the event",
            )

    readings_prefix = f"{prefix}_readings"
    channels: list[dict] = []
    if add_event:
        channels = _offered_channels(prefix)
        if prefix == "mw":
            st.caption(
                "Readings recorded here belong to the sensor as wired after this change, "
                "so only the channels connected to the new interface and port are offered."
            )
        else:
            st.caption(
                "Readings recorded here are given for the channels connected to this sensor "
                "at the time of the move."
            )
    render_readings(
        readings_prefix,
        kind_name=et_label if add_event and et_labels else None,
        channels=channels,
        event_datetime=event_start_utc,
    )

    def on_next() -> list[str]:
        st.session_state[add_event_key] = add_event
        if add_event:
            if not et_labels:
                return [
                    "No event types available — uncheck the event option to proceed."
                ]
            if et_label is None:
                return ["Select an event type."]
            if timing == "until":
                if end_date is None or end_time is None:
                    return ["Say when the event ended."]
                if _event_end_utc(prefix, end_date, end_time) <= event_start_utc:
                    return ["The event must end after the change it goes with."]
            if problems := readings_problems(readings_prefix):
                return problems
            st.session_state[event_type_id_key] = et_map.get(et_label)
            st.session_state[event_type_label_key] = et_label
            st.session_state[event_notes_key] = event_notes or ""
            st.session_state[timing_key] = timing
            st.session_state[end_date_key] = end_date
            st.session_state[end_time_key] = end_time
        else:
            st.session_state[event_type_id_key] = None
            st.session_state[event_type_label_key] = None
            st.session_state[event_notes_key] = ""
            st.session_state[timing_key] = "moment"
            st.session_state[end_date_key] = None
            st.session_state[end_time_key] = None
        return []

    nav(
        wiz_id=prefix,
        step=2,
        steps=steps,
        step_prefixes=step_prefixes,
        on_next=on_next,
        on_cancel=lambda: _reset(prefix),
    )


# ---------------------------------------------------------------------------
# Step 3: Review & Confirm (shared)
# ---------------------------------------------------------------------------


def _render_event_summary(prefix: str) -> None:
    """Describe the event that will be saved with the change, if one was asked for."""
    if not _state_val(prefix, 2, f"{prefix}_add_event", False):
        return
    timing = _state_val(prefix, 2, f"{prefix}_event_timing") or "moment"
    event_notes = _state_val(prefix, 2, f"{prefix}_event_notes") or ""
    with st.container(border=True):
        st.markdown("**Equipment event will be recorded:**")
        st.markdown(f"- Type: {_state_val(prefix, 2, f'{prefix}_event_type_label') or '—'}")
        st.markdown(f"- {_TIMING_LABELS[timing]}")
        if timing == "until":
            end = _event_end_utc(
                prefix,
                _state_val(prefix, 2, f"{prefix}_event_end_date"),
                _state_val(prefix, 2, f"{prefix}_event_end_time"),
            )
            st.markdown(f"- Ended: {moment(end)}")
        if event_notes:
            st.markdown(f"- Notes: {event_notes}")
        _render_readings_summary(f"{prefix}_readings")


def _event_body(prefix: str) -> dict | None:
    """The event saved with the change, readings and curves included; ``None`` when none was asked for."""
    event_kind_id = _state_val(prefix, 2, f"{prefix}_event_type_id")
    if not _state_val(prefix, 2, f"{prefix}_add_event", False) or not event_kind_id:
        return None
    timing = _state_val(prefix, 2, f"{prefix}_event_timing") or "moment"
    readings, curves = record_body(f"{prefix}_readings")
    event: dict = {
        "event_kind_id": event_kind_id,
        "is_instantaneous": timing == "moment",
        "notes": _state_val(prefix, 2, f"{prefix}_event_notes") or None,
        "readings": readings,
        "curves": curves,
    }
    if timing == "until":
        event["end_datetime"] = _event_end_utc(
            prefix,
            _state_val(prefix, 2, f"{prefix}_event_end_date"),
            _state_val(prefix, 2, f"{prefix}_event_end_time"),
        ).isoformat()
    return event


# ---------------------------------------------------------------------------
# Step 3: Review & Confirm (relocate)
# ---------------------------------------------------------------------------


def _step_mv_review() -> None:
    for s in range(3):
        restore_snapshot("mv", s)

    eq_id = _state_val("mv", 0, "mv_equipment_id")
    eq_label = _state_val("mv", 0, "mv_equipment_label")
    origin_site = _state_val("mv", 0, "mv_origin_site_name")
    origin_sp = _state_val("mv", 0, "mv_origin_sp_name")
    dest_site = _state_val("mv", 1, "mv_dest_site_name")
    dest_sp_id = _state_val("mv", 1, "mv_dest_sp_id")
    dest_sp = _state_val("mv", 1, "mv_dest_sp_label")
    camp_id = _state_val("mv", 1, "mv_campaign_id")
    camp_label = _state_val("mv", 1, "mv_campaign_label")
    notes = _state_val("mv", 1, "mv_notes") or ""
    preview = _state_val("mv", 1, "mv_dest_preview")

    local_dt, utc_dt, tz_name = _resolve_utc_dt("mv")
    origin_display = _format_place(origin_site, origin_sp, fallback="Unassigned")
    dest_display = _format_place(dest_site, dest_sp, fallback="—")

    st.write("Review the details below and click **Confirm Move** to apply.")

    with st.container(border=True):
        st.markdown(f"**Equipment:** {eq_label}")
        st.markdown(f"**Route:** {origin_display} → {dest_display}")
        st.markdown(f"**From:** {origin_display}")
        st.markdown(f"**To:** {dest_display}")
        st.markdown(f"**Campaign:** {camp_label or '—'}")
        if tz_name != "UTC":
            st.markdown(
                f"**Move timestamp:** {local_dt.strftime('%Y-%m-%d %H:%M')} {tz_name} "
                f"({moment(utc_dt)})"
            )
        else:
            st.markdown(f"**Move timestamp:** {moment(utc_dt)}")
        if notes:
            st.markdown(f"**Notes:** {notes}")

    _render_effect_on_readings(preview)
    _render_event_summary("mv")

    def on_next() -> list[str]:
        payload: dict = {
            "sampling_point_id": dest_sp_id,
            "valid_from": utc_dt.isoformat(),
        }
        if camp_id is not None:
            payload["campaign_id"] = camp_id
        if notes:
            payload["notes"] = notes
        if (event := _event_body("mv")) is not None:
            payload["event"] = event

        try:
            relocate_equipment(eq_id, payload)
        except APIError as e:
            return [explain(e, action="saved")]

        created: list[dict] = [
            {
                "label": f"{eq_label} moved: {origin_display} → {dest_display}",
                "detail": moment(utc_dt),
            }
        ]
        if event is not None:
            created.append(
                {
                    "label": f"Equipment event: {_state_val('mv', 2, 'mv_event_type_label') or 'event'}",
                    "detail": None,
                }
            )
        clear_readings("mv_readings")
        st.session_state["_mv_created"] = created
        st.session_state["_mv_errors"] = []
        return []

    nav(
        wiz_id="mv",
        step=3,
        steps=RELOCATE_STEPS,
        step_prefixes=_MV_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=lambda: _reset("mv"),
        next_label="Confirm Move",
        show_spinner=True,
        spinner_text="Recording equipment relocation…",
    )


def _step_mv_summary() -> None:
    render_wizard_result(
        wiz_id="mv",
        title="Relocation",
        created=st.session_state.get("_mv_created", []),
        errors=st.session_state.get("_mv_errors", []),
        on_restart=lambda: _reset("mv"),
        next_links=[
            (page("equipment_story.py").path, "Open Equipment Story"),
            (page("equipment.py").path, "View Equipment"),
            (page("events.py").path, "View Events"),
        ],
        restart_label="Move another sensor",
    )


# ---------------------------------------------------------------------------
# Step 3: Review & Confirm (rewire)
# ---------------------------------------------------------------------------


def _step_mw_review() -> None:
    for s in range(3):
        restore_snapshot("mw", s)

    eq_id = _state_val("mw", 0, "mw_equipment_id")
    eq_label = _state_val("mw", 0, "mw_equipment_label")
    origin_si = _state_val("mw", 0, "mw_origin_si_name")
    origin_port = _state_val("mw", 0, "mw_origin_port_label")
    dest_si_id = _state_val("mw", 1, "mw_dest_si_id")
    dest_si_label = _state_val("mw", 1, "mw_dest_si_label")
    dest_port_id = _state_val("mw", 1, "mw_dest_port_id")
    dest_port_label = _state_val("mw", 1, "mw_dest_port_label")
    notes = _state_val("mw", 1, "mw_notes") or ""
    preview = _state_val("mw", 1, "mw_dest_preview")

    local_dt, utc_dt, tz_name = _resolve_utc_dt("mw")
    origin_display = _format_wiring(origin_si, origin_port, fallback="Unwired")
    dest_display = _format_wiring(dest_si_label, dest_port_label, fallback="—")

    st.write("Review the details below and click **Confirm Rewire** to apply.")

    with st.container(border=True):
        st.markdown(f"**Equipment:** {eq_label}")
        st.markdown(f"**Wiring change:** {origin_display} → {dest_display}")
        st.markdown(f"**From:** {origin_display}")
        st.markdown(f"**To:** {dest_display}")
        if tz_name != "UTC":
            st.markdown(
                f"**Rewire timestamp:** {local_dt.strftime('%Y-%m-%d %H:%M')} {tz_name} "
                f"({moment(utc_dt)})"
            )
        else:
            st.markdown(f"**Rewire timestamp:** {moment(utc_dt)}")
        if notes:
            st.markdown(f"**Notes:** {notes}")

    _render_effect_on_readings(preview)
    _render_event_summary("mw")

    def on_next() -> list[str]:
        payload: dict = {
            "signal_interface_id": dest_si_id,
            "valid_from": utc_dt.isoformat(),
        }
        if dest_port_id is not None:
            payload["signal_interface_port_id"] = dest_port_id
        if notes:
            payload["note"] = notes
        if (event := _event_body("mw")) is not None:
            payload["event"] = event

        try:
            rewire_equipment(eq_id, payload)
        except APIError as e:
            return [explain(e, action="saved")]

        created: list[dict] = [
            {
                "label": f"{eq_label} rewired: {origin_display} → {dest_display}",
                "detail": moment(utc_dt),
            }
        ]
        if event is not None:
            created.append(
                {
                    "label": f"Equipment event: {_state_val('mw', 2, 'mw_event_type_label') or 'event'}",
                    "detail": None,
                }
            )
        clear_readings("mw_readings")
        st.session_state["_mw_created"] = created
        st.session_state["_mw_errors"] = []
        return []

    nav(
        wiz_id="mw",
        step=3,
        steps=REWIRE_STEPS,
        step_prefixes=_MW_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=lambda: _reset("mw"),
        next_label="Confirm Rewire",
        show_spinner=True,
        spinner_text="Recording wiring change…",
    )


def _step_mw_summary() -> None:
    render_wizard_result(
        wiz_id="mw",
        title="Rewire",
        created=st.session_state.get("_mw_created", []),
        errors=st.session_state.get("_mw_errors", []),
        on_restart=lambda: _reset("mw"),
        next_links=[
            (page("equipment_story.py").path, "Open Equipment Story"),
            (page("channels.py").path, "View Channels"),
            (page("equipment.py").path, "View Equipment"),
        ],
        restart_label="Rewire another sensor",
    )


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

st.title("Move a Sensor")
st.markdown(
    "Guided workflow to relocate equipment to a new sampling point, "
    "change its wiring to a new signal interface or port, "
    "and optionally log an equipment event with its readings. "
    "The change and the event are saved together. "
    "Before you confirm, the review says how many stored readings "
    "will be read differently."
)

_init()

# Load shared lookups
try:
    with st.spinner("Loading…"):
        _event_types = list_event_kinds_lookup()
        _equipment_lookup = list_equipment_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

tab_relocate, tab_rewire = st.tabs(["Change Location", "Change Wiring"])

with tab_relocate:
    try:
        with st.spinner("Loading…"):
            _sites = list_sites_lookup()
            _campaign_opts = list_campaigns_lookup()
            try:
                _all_sps = list_all_sampling_locations()
            except APIError:
                _all_sps = []
    except APIError as e:
        st.error(explain(e, action="loaded"))
        st.stop()

    _sp_site_map = {
        sp["id"]: sp["site_name"]
        for sp in _all_sps
        if sp.get("id") is not None and sp.get("site_name")
    }

    mv_step = st.session_state["mv_step"]
    render_wizard_header(mv_step, RELOCATE_STEPS)

    if mv_step == 0:
        _step_select_equipment(
            _equipment_lookup,
            prefix="mv",
            steps=RELOCATE_STEPS,
            step_prefixes=_MV_STEP_PREFIXES,
            sp_site_map=_sp_site_map,
        )
    elif mv_step == 1:
        _step_move_details(_sites, _campaign_opts)
    elif mv_step == 2:
        _step_equipment_event(
            _event_types,
            prefix="mv",
            steps=RELOCATE_STEPS,
            step_prefixes=_MV_STEP_PREFIXES,
        )
    elif mv_step == 3:
        _step_mv_review()
    elif mv_step == 4:
        _step_mv_summary()

with tab_rewire:
    try:
        with st.spinner("Loading…"):
            _si_opts = list_signal_interfaces_lookup()
    except APIError as e:
        st.error(explain(e, action="loaded"))
        st.stop()

    mw_step = st.session_state["mw_step"]
    render_wizard_header(mw_step, REWIRE_STEPS)

    if mw_step == 0:
        _step_select_equipment(
            _equipment_lookup,
            prefix="mw",
            steps=REWIRE_STEPS,
            step_prefixes=_MW_STEP_PREFIXES,
            show_wiring=True,
        )
    elif mw_step == 1:
        _step_mw_wiring_details(_si_opts)
    elif mw_step == 2:
        _step_equipment_event(
            _event_types,
            prefix="mw",
            steps=REWIRE_STEPS,
            step_prefixes=_MW_STEP_PREFIXES,
        )
    elif mw_step == 3:
        _step_mw_review()
    elif mw_step == 4:
        _step_mw_summary()
