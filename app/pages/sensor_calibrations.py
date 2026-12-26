"""Last Calibrations — every sensor in use, the one longest without a calibration first.

Read from ``GET /equipment/last-calibrations``. The page shows how long ago each
sensor was last calibrated and says nothing about whether that is too long: no
calibration interval is stored.
"""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    list_campaigns_lookup,
    list_sensors_by_last_calibration,
    list_sites_lookup,
)
from app.components.moments import elapsed, moment
from app.components.problems import explain
from app.components.wizard_helpers import render_page_link
from app.navigation import page

_NEVER = "Never calibrated in this app"
_NOT_RECORDED = "Not recorded"
_ALL = None
_SHARED_CONNECTION = "A calibration on a shared connection could not be tied to one sensor"


def _row(sensor: dict) -> dict:
    calibrated = sensor["last_calibration_at"] is not None
    return {
        "Sensor": sensor["identifier"],
        "Model": sensor.get("model_name") or "—",
        "Place": f"{sensor['site_name']} · {sensor['sampling_point_name']}",
        "Last calibration": moment(sensor["last_calibration_at"]) if calibrated else _NEVER,
        "Time since": elapsed(sensor.get("age_days")),
        "Done by": (sensor.get("performed_by_name") or _NOT_RECORDED) if calibrated else "—",
        "Recorded on": (sensor.get("recorded_on_channel_tag") or "The sensor itself") if calibrated else "—",
        "Note": _SHARED_CONNECTION if sensor.get("shared_connection_calibration") else "",
    }


def _open_report(equipment_id: int) -> None:
    st.session_state["equipment_story_target"] = equipment_id
    st.switch_page("pages/equipment_story.py")


def main() -> None:
    st.title("Last Calibrations")
    st.caption(
        "Sensors in use, longest without a calibration first. A sensor is in use when it is active, "
        "is an online sensor and is installed at a sampling point now; offline analyzers, samplers, "
        "other equipment and sensors not installed anywhere are left out, as is equipment whose model "
        "is missing or has no recorded kind. Calibrations recorded on a sensor or on its channels count; "
        "a calibration on a channel with no port that several sensors share is not counted for any of them. "
        "A sensor with no calibration recorded in this app is listed first. No calibration interval is "
        "stored, so nothing here says whether a sensor is due."
    )

    try:
        sites = list_sites_lookup()
        campaigns = list_campaigns_lookup()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

    site_names = {s["site_id"]: s["name"] for s in sites}
    campaign_names = {c["campaign_id"]: c["name"] for c in campaigns}
    left, right = st.columns(2)
    site_id = left.selectbox(
        "Site",
        options=[_ALL, *site_names],
        format_func=lambda i: "All sites" if i is _ALL else site_names[i],
        key="sensor_calibrations_site",
        help="Only sensors installed at a sampling point of this site.",
    )
    campaign_id = right.selectbox(
        "Campaign",
        options=[_ALL, *campaign_names],
        format_func=lambda i: "All campaigns" if i is _ALL else campaign_names[i],
        key="sensor_calibrations_campaign",
        help="Only sensors listed in the campaign, installed at one of its sampling locations or deployed under it.",
    )

    try:
        listing = list_sensors_by_last_calibration(site_id=site_id, campaign_id=campaign_id)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()
    sensors = listing["sensors"]

    if listing["unclassified_count"]:
        st.caption(
            f"{listing['unclassified_count']} installed, active equipment left out here: "
            "its model is missing or has no recorded kind."
        )
        render_page_link(page("data_health.py").path, label="Open Data Health")

    if not sensors:
        st.info("No sensor in use matches.")
        st.stop()

    st.dataframe(pd.DataFrame([_row(s) for s in sensors]), width="stretch", hide_index=True)

    labels = {s["equipment_id"]: s["identifier"] for s in sensors}
    picked = st.selectbox(
        "Sensor",
        options=list(labels),
        format_func=lambda i: labels[i],
        key="sensor_calibrations_pick",
        help="The sensor whose Equipment Report to open.",
    )
    if st.button("Open Equipment Report", key="sensor_calibrations_open") and picked is not None:
        _open_report(picked)


main()
