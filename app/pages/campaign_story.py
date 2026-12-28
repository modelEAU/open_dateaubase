"""Campaign Report — a read-only narrative view of a single campaign.

Pulls together everything tied to a campaign: the site/watershed, the sampling
points monitored, the data acquisition systems and equipment deployed (with
status), a combined plot of every series tracked (reusing the Explore scalar
figure builder), the lab series and panels, per-stream freshness, and the
campaign annotation log.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    get_campaign_channel_timeseries,
    get_campaign_lab_series_timeseries,
    get_campaign_overview,
    list_campaign_channels,
    list_campaigns,
    list_campaigns_lookup,
    list_channels,
)
from app.auth import org_role

from app.components import entity_story as story
from app.components import theme
from app.components.explore_data import (
    VALUE_TYPE_SCALAR,
    _local_to_utc_iso,
    _utc_to_local,
)
from app.components.moments import day, span
from app.components.problems import explain
from app.components.timeseries_chart import (
    build_scalar_timeseries_payload,
    render_timeseries_chart,
)

_MAX_PLOT_CHANNELS = 12  # chart-noise ceiling; lab series added on top
_MAX_PLOT_SERIES = 8


def _parse_date(v) -> date | None:
    """Parse an ISO timestamp/date to a date; None when missing/unparseable."""
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _to_date(v, fallback: date) -> date:
    """Parse to a date, falling back when missing/unparseable."""
    return _parse_date(v) or fallback


def _period_badge(campaign: dict) -> tuple[str, str]:
    """Where today falls in the campaign's dates, both ends included."""
    start = _parse_date(campaign.get("start_date"))
    end = _parse_date(campaign.get("end_date"))
    if start and start > date.today():
        return "Upcoming", "grey"
    if end and end < date.today():
        return "Ended", "grey"
    return "Ongoing", "ok"


def _plot_window(
    overview: dict, campaign: dict, *, clamp_to_campaign: bool = False
) -> tuple[date, date]:
    """Time window for the combined plot: span the streams' actual data so
    sparse or out-of-period series still appear; fall back to the campaign span.
    When ``clamp_to_campaign`` is True, keep the window inside the campaign's dates."""
    c_start = _parse_date(campaign.get("start_date"))
    c_end = _parse_date(campaign.get("end_date"))
    pts = [
        d
        for f in overview["freshness"]
        for d in (_parse_date(f.get("first_point")), _parse_date(f.get("last_point")))
        if d
    ]
    if pts:
        win_start, win_end = min(pts), max(pts) + timedelta(days=1)
    else:
        win_start = c_start or (date.today() - timedelta(days=365))
        win_end = c_end or date.today()
    if clamp_to_campaign:
        if c_start is not None:
            win_start = max(win_start, c_start)
        if c_end is not None:
            win_end = min(win_end, c_end)
        if win_end < win_start:
            win_end = win_start
    return win_start, win_end


def _seed_explore_state(start: date, end: date) -> None:
    """Seed the session-state keys the reused Explore data loaders read.

    ``build_scalar_timeseries_payload`` pulls data through explore_data's loaders,
    which read a time window and per-entity caches from session state. This page
    isn't Explore, so it must provide them; the window is the campaign's own span.
    """
    st.session_state["explore_start"] = start
    st.session_state["explore_end"] = end
    for cache in (
        "explore_data", "explore_annotations", "explore_series_annotations",
        "explore_eq_events", "explore_ctx_events", "explore_series_stats",
        "explore_channel_stats",
    ):
        st.session_state.setdefault(cache, {})


def _status_badge(e: dict) -> tuple[str, str]:
    """Map a campaign-equipment row to a (label, tone) status badge."""
    if e.get("ongoing_event"):
        return (e["ongoing_event"], "warn")
    if not e.get("is_active", True):
        return ("Decommissioned", "grey")
    return ("In service", "ok")


story.inject()
st.title("Campaign Report")

_is_guest = org_role() == "guest"

# --- Campaign picker -------------------------------------------------------
try:
    campaigns = list_campaigns() if _is_guest else list_campaigns_lookup()
except APIError as exc:
    st.error(explain(exc, action="loaded"))
    st.stop()

if not campaigns:
    if _is_guest:
        st.info("No campaigns to show.")
    else:
        st.info("No campaigns yet. Create one in the Campaigns page.")
    st.stop()

labels = {c["campaign_id"]: c["name"] for c in campaigns}
cid = st.selectbox(
    "Campaign",
    options=list(labels),
    help="Which campaign to report on.",
    format_func=lambda i: labels[i],
    key="campaign_story_pick",
)
if cid is None:
    st.stop()
assert cid is not None
campaign_id: int = cid

try:
    ov = get_campaign_overview(cid)
except APIError as exc:
    st.error(explain(exc, action="loaded"))
    st.stop()

camp = ov["campaign"]

# --- Header band -----------------------------------------------------------
ws = ov.get("watershed") or {}
story.header(
    camp["name"],
    tags=[camp.get("campaign_kind_name") or "Campaign"],
    badges=[_period_badge(camp)],
    meta=[
        ("Site", ", ".join(camp.get("site_names") or []) or "—"),
        ("Watershed", ws.get("name") or "—"),
        ("Period", span(camp.get("start_date"), camp.get("end_date"), fmt=day)),
        ("Lead", camp.get("responsible_person_name") or "—"),
    ],
)

# --- KPI strip -------------------------------------------------------------
n_sensor = sum(1 for f in ov["freshness"] if f["kind"] == "sensor")
n_lab = sum(1 for f in ov["freshness"] if f["kind"] == "lab")
# One number per figure: a slash bundles two facts and hides both.
story.kpis([
    ("Sampling points", len(ov["sampling_points"])),
    ("Equipment", len(ov["equipment"])),
    ("Acquisition systems", len(ov["data_acquisition_systems"])),
    ("Streams", n_sensor + n_lab),
])
story.kpis([
    ("Sensor streams", n_sensor),
    ("Lab series", len(ov["lab_series"])),
    ("Lab panels", len(ov["lab_panels"])),
])

# --- Sites surveilled (map) + freshness ------------------------------------
left, right = st.columns([1.4, 1])
with left:
    with st.container(border=True):
        st.markdown("### Where it's monitored")
        pts = [p for p in ov["sampling_points"] if p.get("lat") and p.get("lon")]
        if pts:
            places = pd.DataFrame([{"lat": p["lat"], "lon": p["lon"]} for p in pts])
            # Fitted to the points of a single plant, the map would show little but the first dot.
            one_place = (places.max() - places.min()).max() < 0.01
            st.map(places, zoom=14 if one_place else None)
        if ov["sampling_points"]:
            st.caption(" · ".join(p["name"] for p in ov["sampling_points"]))
        else:
            st.caption("No sampling points recorded for this campaign.")
with right:
    with st.container(border=True):
        st.markdown("### Data freshness")
        st.caption("Last point per stream, and how long ago it was.")
        story.freshness_table(ov["freshness"])

# --- Equipment & status ----------------------------------------------------
with st.container(border=True):
    st.markdown("### Equipment & current status")
    if ov["equipment"]:
        rows = []
        for e in ov["equipment"]:
            label, tone = _status_badge(e)
            rows.append(
                "<tr>"
                f"<td>{story._esc(e.get('identifier') or e['equipment_id'])}</td>"
                f"<td>{story._esc(e.get('model') or '—')}</td>"
                f"<td>{story._esc(e.get('role') or '—')}</td>"
                f"<td>{story._esc(e.get('location') or '—')}</td>"
                f"<td>{theme.badge(label, tone=tone)}</td>"
                "</tr>"
            )
        st.markdown(
            "<table class='deau-table'><thead><tr>"
            "<th>Equipment</th><th>Model</th><th>Role</th><th>Location</th><th>Status</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>",
            unsafe_allow_html=True,
        )
    else:
        st.caption("No equipment deployed.")

# --- Combined series plot (reuses Explore's scalar figure builder) ---------
with st.container(border=True):
    st.markdown("### All series tracked")
    sensor_ids = [f["stream_id"] for f in ov["freshness"] if f["kind"] == "sensor"]

    active_channels: list[int] = []
    channel_meta: dict[int, dict] = {}
    if _is_guest:
        try:
            guest_channels = list_campaign_channels(cid)
        except APIError as exc:
            st.error(explain(exc, action="loaded"))
            guest_channels = []
        meta_by_id = {it["channel_id"]: it for it in guest_channels}
        for sid in sensor_ids:
            m = meta_by_id.get(sid)
            if not m or m.get("value_kind_id", VALUE_TYPE_SCALAR) != VALUE_TYPE_SCALAR:
                continue
            active_channels.append(sid)
            channel_meta[sid] = {
                "tag_name": m.get("tag_name") or m.get("display_name"),
                "parameter_name": m.get("parameter_name"),
                "unit_name": m.get("unit_name"),
            }
    else:
        ch_items = list_channels(campaign_id=cid, page_size=300).get("items", [])
        meta_by_id = {it["channel_id"]: it for it in ch_items}
        for sid in sensor_ids:
            m = meta_by_id.get(sid, {})
            if m.get("channel_kind_name", "Value") != "Value":
                continue  # skip Status/Alarm/Uncertainty sub-channels
            active_channels.append(sid)
            channel_meta[sid] = {
                "parameter_name": m.get("parameter_name"),
                "unit_name": m.get("unit_name"),
                "equipment_identifier": m.get("equipment_identifier"),
                "equipment_id": m.get("equipment_id"),
            }
    active_channels = active_channels[:_MAX_PLOT_CHANNELS]

    if _is_guest:
        active_series = [
            s["stream_id"]
            for s in ov["lab_series"]
            if s.get("value_kind_name") in (None, "Scalar")
        ][:_MAX_PLOT_SERIES]
    else:
        active_series = [s["stream_id"] for s in ov["lab_series"]][:_MAX_PLOT_SERIES]
    series_meta = {
        s["stream_id"]: {
            "name": s.get("name"),
            "parameter_name": s.get("parameter_name"),
            "sampling_point_label": s.get("sampling_point_label"),
            "unit_name": s.get("unit_name"),
        }
        for s in ov["lab_series"]
    }

    if active_channels or active_series:
        win_start, win_end = _plot_window(ov, camp, clamp_to_campaign=_is_guest)
        if _is_guest:
            def _load(trace: tuple[str, int]) -> dict | None:
                kind, stream_id = trace
                fetch = (
                    get_campaign_channel_timeseries
                    if kind == "channel"
                    else get_campaign_lab_series_timeseries
                )
                try:
                    data = fetch(
                        campaign_id,
                        stream_id,
                        start=_local_to_utc_iso(win_start),
                        end=_local_to_utc_iso(win_end, end_of_day=True),
                    )
                except APIError:
                    return None
                for row in data.get("data", []):
                    row["timestamp"] = _utc_to_local(row["timestamp"])
                return data

            payload = build_scalar_timeseries_payload(
                active_channels,
                channel_meta,
                active_series,
                series_meta,
                load=_load,
                overlays=False,
            )
        else:
            # The reused explore_data loaders read their time window + caches from
            # session state; seed them to the streams' data span so series show.
            _seed_explore_state(win_start, win_end)
            payload = build_scalar_timeseries_payload(
                active_channels, channel_meta, active_series, series_meta
            )
        render_timeseries_chart(payload, height=480, key="campaign_story_scalar")
        if n_sensor > len(active_channels):
            st.caption(f"Showing {len(active_channels)} of {n_sensor} sensor streams (value channels).")
        if len(ov["lab_series"]) > len(active_series):
            if _is_guest:
                st.caption(f"Showing {len(active_series)} of {len(ov['lab_series'])} lab series.")
            else:
                st.caption(
                    f"Showing {len(active_series)} of {len(ov['lab_series'])} lab series; "
                    "open Visualize Data for the full set."
                )
    else:
        st.info("No scalar series to plot for this campaign yet.")

# --- Lab series / panels + annotation log ----------------------------------
lcol, rcol = st.columns(2)
with lcol:
    with st.container(border=True):
        st.markdown("### Lab series & panels")
        if ov["lab_series"]:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Series": s.get("name"),
                        "Parameter": s.get("parameter_name"),
                        "Unit": s.get("unit_name"),
                        "Type": s.get("value_kind_name"),
                    }
                    for s in ov["lab_series"]
                ]),
                hide_index=True,
                width="stretch",
            )
        else:
            st.caption("No lab series in this campaign.")
        for p in ov["lab_panels"]:
            st.markdown(
                theme.tag("Panel") + f" {story._esc(p['name'])} "
                f"<span class='deau-stale'>· {p['series_count']} series</span>",
                unsafe_allow_html=True,
            )
with rcol:
    with st.container(border=True):
        st.markdown(f"### Campaign log · {len(ov['annotations'])}")
        story.annotation_feed(ov["annotations"])
