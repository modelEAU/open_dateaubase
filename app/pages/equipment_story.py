"""Equipment Report — a read-only lifetime view of one piece of equipment.

Tracks a sensor through its whole life: the campaigns it joined, everywhere it
has been installed, every lifecycle event, the streams it produced, and the
annotations on those streams. The merged chronological timeline is the spine.
Guests see a campaign-scoped report for equipment deployed in their campaigns.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from open_dateaubase.calibration import analysis
from app.api_client import (
    APIError,
    get_campaign_equipment_report,
    get_channel_calibration_history,
    get_equipment_story,
    list_campaign_equipment,
    list_campaigns,
    list_equipment_lookup,
)
from app.auth import org_role
from app.components import entity_story as story
from app.components.moments import day, moment, span
from app.components.problems import explain


def _short_date(v) -> str:
    """ISO timestamp -> 'YYYY-MM-DD' (or '' / passthrough)."""
    if not v:
        return ""
    return str(v)[:10]


def _sort_key(v) -> datetime:
    """Parse an ISO date for descending sort; missing dates sort oldest."""
    if not v:
        return datetime.min
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return datetime.min


def _build_timeline(s: dict) -> list[dict]:
    """Merge events, location moves, and campaign stints into one sorted spine."""
    items: list[tuple[datetime, dict]] = []

    for ev in s["events"]:
        name = (ev.get("kind") or "Event").lower()
        kind = "bad" if any(w in name for w in ("fail", "fault", "broke")) else ""
        when = moment(ev.get("start"))
        if not ev.get("instantaneous") and ev.get("end"):
            when = span(ev["start"], ev["end"])
        by = f"by {ev['performed_by']}" if ev.get("performed_by") else ""
        items.append((_sort_key(ev.get("start")), {
            "when": when, "title": ev.get("kind") or "Event",
            "desc": " · ".join(filter(None, [ev.get("notes"), by])), "kind": kind,
        }))

    for loc in s["location_history"]:
        when = _short_date(loc.get("valid_from"))
        if loc.get("valid_to"):
            when += f" → {_short_date(loc['valid_to'])}"
        desc = loc.get("campaign") or loc.get("notes") or ""
        items.append((_sort_key(loc.get("valid_from")), {
            "when": when, "title": f"Installed at {loc.get('location') or '?'}",
            "desc": desc, "kind": "note", "tag": "Move",
        }))

    for c in s["campaigns"]:
        when = _short_date(c.get("start"))
        if c.get("end"):
            when += f" → {_short_date(c['end'])}"
        items.append((_sort_key(c.get("start")), {
            "when": when, "title": c.get("name") or "Campaign",
            "desc": c.get("role") or (c.get("kind") or ""), "kind": "", "tag": "Campaign",
        }))

    items.sort(key=lambda t: t[0], reverse=True)
    return [it for _, it in items]


_SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_CALIBRATION_KINDS = ("Calibration", "Cleaning", "Validation")


def _num(v) -> str:
    return "—" if v is None else f"{v:g}"


def _reference_text(ref: dict | None, equipment_names: dict[int, str]) -> str:
    """The reference value and where it came from; empty when there is none."""
    if not ref:
        return ""
    unit = f" {ref['unit_name']}" if ref.get("unit_name") else ""
    meter = ref.get("analysis_equipment_id")
    if meter is not None:
        source = [f"in-situ meter {equipment_names.get(meter) or f'Equipment {meter}'}"]
    else:
        source = [
            x for x in (ref.get("sample_kind_name"), ref.get("sample_identifier"),
                        ref.get("procedure_name")) if x
        ]
    return f"reference {_num(ref.get('value'))}{unit}" + (f" ({', '.join(source)})" if source else "")


def _curve_text(curve: dict) -> str:
    coefs = analysis.curve_terms(curve)
    if set(coefs) <= {0, 1}:
        return f"reported: offset {_num(coefs.get(0, 0.0))}, gain {_num(coefs.get(1, 0.0))}"
    terms = []
    for power in sorted(coefs):
        x = {0: "", 1: "x"}.get(power, f"x{str(power).translate(_SUPERSCRIPT)}")
        terms.append(f"{_num(coefs[power])}·{x}" if x else _num(coefs[power]))
    return "reported: " + " + ".join(terms)


def _adjustment_text(entry: dict, unit: str = "") -> str:
    curve = entry.get("curve")
    if curve:
        return _curve_text(curve)
    kind = entry.get("event_kind_name")
    removed = analysis.fouling_bias(entry)
    if kind == "Cleaning" and removed is not None:
        reading = " (read low)" if removed < 0 else " (read high)" if removed > 0 else ""
        return f"fouling bias (before − after): {removed:+.3f}{unit}{reading}"
    if kind == "Validation":
        return "no adjustment"
    est = analysis.estimated_parameters(entry)
    if est is not None:
        gain = f"{est.slope:.4g}" + (" (assumed)" if est.gain_assumed else "")
        return f"estimated from readings: offset {est.offset:.4g}, gain {gain}"
    if removed is None:
        return "no as-left recorded"
    return "no adjustment"


def _reading_text(r: dict, unit: str, equipment_names: dict[int, str]) -> str:
    parts = [
        _reference_text(r.get("reference"), equipment_names),
        f"as found {_num(r.get('as_found_value'))}{unit}",
    ]
    if r.get("as_left_value") is not None:
        parts.append(f"as left {_num(r['as_left_value'])}{unit}")
    if r.get("raw_signal") is not None:
        parts.append(f"raw signal {_num(r['raw_signal'])} {r.get('raw_signal_unit_name') or ''}".rstrip())
    return " · ".join(p for p in parts if p)


def _calibration_details(s: dict) -> tuple[list[dict], list[str]]:
    """Per event and channel: the readings and adjustment from the channel history, and the
    streams whose history could not be loaded."""
    wanted = {
        ev["id"]: ev for ev in s["events"]
        if ev.get("kind") in _CALIBRATION_KINDS and ev.get("id") is not None
    }
    if not wanted:
        return [], []
    out: list[dict] = []
    failed: list[str] = []
    for stream in s["streams"]:
        try:
            history = get_channel_calibration_history(stream["stream_id"])
        except APIError:
            failed.append(stream.get("tag_name") or str(stream["stream_id"]))
            continue
        for entry in history["events"]:
            ev = wanted.get(entry["event_id"])
            if ev is None:
                continue
            out.append({"event": ev, "stream": stream, "unit": history.get("unit_name"), "entry": entry})
    out.sort(key=lambda d: _sort_key(d["event"].get("start")), reverse=True)
    return out, failed


def _open_calibration_page(equipment_id: int, channel_id: int) -> None:
    st.session_state["calibration_page_equipment_id"] = equipment_id
    st.session_state["calibration_page_channel_id"] = channel_id
    st.switch_page("pages/calibration_fouling.py")


def _render_calibration_details(
    details: list[dict], equipment_id: int, equipment_names: dict[int, str]
) -> None:
    for d in details:
        ev, stream, entry = d["event"], d["stream"], d["entry"]
        title = f"{_short_date(ev.get('start'))} · {ev['kind']} · {stream.get('parameter_name') or 'Channel'}"
        with st.expander(title):
            unit = f" {d['unit']}" if d.get("unit") else ""
            if ev.get("notes"):
                st.caption(ev["notes"])
            for r in entry.get("readings") or []:
                st.markdown(f"- {_reading_text(r, unit, equipment_names)}")
            if not entry.get("readings"):
                st.caption("No readings recorded.")
            text = _adjustment_text(entry, unit)
            st.markdown(text if text.startswith("fouling bias") else f"**Adjustment:** {text}")
            if st.button(
                "Open in Calibration & Fouling",
                key=f"calfoul_{ev['id']}_{stream['stream_id']}",
            ):
                _open_calibration_page(equipment_id, stream["stream_id"])


story.inject()
st.title("Equipment Report")

_is_guest = org_role() == "guest"

if _is_guest:
    try:
        campaigns = list_campaigns()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

    if not campaigns:
        st.info("No campaigns to show.")
        st.stop()

    camp_labels = {c["campaign_id"]: c["name"] for c in campaigns}
    cid = st.selectbox(
        "Campaign",
        options=list(camp_labels),
        format_func=lambda i: camp_labels[i],
        key="equipment_report_campaign",
        help="Guests see equipment deployed in the campaigns they hold a role in.",
    )
    if cid is None:
        st.stop()

    try:
        equipment = list_campaign_equipment(cid)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

    if not equipment:
        st.info("No equipment deployed in this campaign.")
        st.stop()

    labels = {e["equipment_id"]: e.get("identifier") or f"Equipment {e['equipment_id']}" for e in equipment}
    eid = st.selectbox(
        "Equipment",
        options=list(labels),
        format_func=lambda i: labels[i],
        key="equipment_story_pick",
        help="Which piece of equipment to report on.",
    )
    if eid is None:
        st.stop()

    try:
        s = get_campaign_equipment_report(cid, eid)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()
else:
    try:
        equipment = list_equipment_lookup()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

    if not equipment:
        st.info("No equipment yet. Add some in the Equipment page.")
        st.stop()

    labels = {e["equipment_id"]: e.get("identifier") or f"Equipment {e['equipment_id']}" for e in equipment}
    # Allow the Equipment CRUD page to deep-link a selection.
    _target = st.session_state.pop("equipment_story_target", None)
    if _target in labels:
        st.session_state["equipment_story_pick"] = _target
    eid = st.selectbox(
        "Equipment",
        options=list(labels),
        format_func=lambda i: labels[i],
        key="equipment_story_pick",
        help="Which piece of equipment to report on.",
    )
    if eid is None:
        st.stop()

    try:
        s = get_equipment_story(eid)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

eq = s["equipment"]

# --- Header band -----------------------------------------------------------
story.header(
    eq.get("identifier") or f"Equipment {eq['equipment_id']}",
    badges=[("In service", "ok") if eq.get("is_active") else ("Decommissioned", "grey")],
    meta=[
        ("Model", eq.get("model") or "—"),
        ("Serial", eq.get("serial_number") or "—"),
        ("Owner", eq.get("owner") or "—"),
        ("Currently at", eq.get("current_location") or "—"),
        ("Purchased", day(eq.get("purchase_date"))),
    ],
)

# --- KPI strip -------------------------------------------------------------
story.kpis([
    ("Campaigns", len(s["campaigns"])),
    ("Lifecycle events", len(s["events"])),
    ("Streams produced", len(s["streams"])),
    ("Locations", len(s["location_history"])),
])

# --- Timeline (dominant) + side panels -------------------------------------
left, right = st.columns([1.5, 1])
with left:
    with st.container(border=True):
        st.markdown("### Lifetime")
        st.caption("Events, moves and campaigns, newest first.")
        story.timeline(_build_timeline(s))
with right:
    with st.container(border=True):
        st.markdown("### Where it's been")
        if s["location_history"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Location": loc.get("location"),
                        "From": _short_date(loc.get("valid_from")),
                        "To": _short_date(loc.get("valid_to")) or "now",
                    }
                    for loc in s["location_history"]
                ]),
                hide_index=True, width="stretch",
            )
        else:
            st.caption("No location history.")
    with st.container(border=True):
        st.markdown("### Streams produced")
        if s["streams"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Parameter": st_.get("parameter_name"),
                        "Unit": st_.get("unit_name"),
                        "Kind": st_.get("channel_kind"),
                        "Points": st_.get("point_count"),
                    }
                    for st_ in s["streams"]
                ]),
                hide_index=True, width="stretch",
            )
        else:
            st.caption("No streams produced.")

# --- Calibration, cleaning and validation detail ---------------------------
if not _is_guest:
    _details, _failed = _calibration_details(s)
    if _failed:
        st.caption(f"Calibration details could not be loaded for: {', '.join(_failed)}.")
    if _details:
        with st.container(border=True):
            st.markdown("### Calibration, cleaning and validation")
            st.caption("Readings and adjustment, per channel.")
            _render_calibration_details(_details, eq["equipment_id"], labels)

# --- Annotations -----------------------------------------------------------
with st.container(border=True):
    st.markdown(f"### Annotations on this equipment's streams · {len(s['annotations'])}")
    story.annotation_feed(s["annotations"])
