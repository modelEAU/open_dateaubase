"""Campaign Data — read and download every measurement made for a campaign.

The campaign's sensor channels during its dates, and the lab results of its samples.
Guests of the organization read the campaigns they hold a role in here.
"""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st
from streamlit_echarts import st_echarts

from app.api_client import (
    APIError,
    get_campaign_channel_timeseries,
    get_campaign_image_file,
    get_campaign_image_thumbnail,
    get_campaign_lab_series_timeseries,
    list_campaign_channels,
    list_campaign_lab_series,
    list_campaigns,
)
from app.components import theme
from app.components.explore_data import (
    VALUE_TYPE_IMAGE,
    VALUE_TYPE_MATRIX,
    VALUE_TYPE_SCALAR,
    VALUE_TYPE_VECTOR,
    _local_to_utc_iso,
    _utc_to_local,
)
from app.components.explore_echarts import build_scalar_echarts_option
from app.components.explore_matrix import build_matrix_timeslice_option
from app.components.explore_vector import build_vector_heatmap_option
from app.components.kind_select import pick_id
from app.components.moments import moment
from app.components.wording import words

Trace = tuple[str, int]
IMAGES_PER_PAGE = 12
FIRST_SHOWN = 4

st.title("Campaign Data")

try:
    campaigns = list_campaigns()
except APIError as e:
    st.error(f"Cannot load campaigns: {e.message}")
    st.stop()
if not campaigns:
    st.info("No campaigns to show.")
    st.stop()

by_id = {c["campaign_id"]: c for c in campaigns}
picked = st.selectbox(
    "Campaign",
    list(by_id),
    format_func=lambda cid: by_id[cid]["name"],
    key="cd_campaign",
    help="Guests see only the campaigns they were given a role in.",
)
if picked is None:
    st.stop()
campaign_id: int = picked

try:
    channels = {c["channel_id"]: c for c in list_campaign_channels(campaign_id)}
    lab_series = {
        s["analysis_series_id"]: {**s, "sampling_point_label": s["sampling_point_name"]}
        for s in list_campaign_lab_series(campaign_id)
    }
except APIError as e:
    st.error(e.message)
    st.stop()

if not channels and not lab_series:
    st.info(
        "This campaign has no measurements to show. Its sensor channels are chosen on Campaign Access; "
        "its lab results are those of its samples."
    )
    st.stop()


def _label(trace: Trace) -> str:
    kind, stream_id = trace
    if kind == "channel":
        return f"Sensor · {channels[stream_id]['display_name']} (#{stream_id})"
    s = lab_series[stream_id]
    made_by = f", {s['laboratory_name']}" if s["laboratory_name"] else ""
    return f"Lab · {s['name']}{made_by} (#{stream_id})"


def _value_kind(trace: Trace) -> int:
    kind, stream_id = trace
    return (channels if kind == "channel" else lab_series)[stream_id]["value_kind_id"]


# --- What to show ------------------------------------------------------------

traces: list[Trace] = [("channel", i) for i in channels] + [("series", i) for i in lab_series]
chosen: list[Trace] = st.multiselect(
    "Measurements",
    traces,
    default=traces[:FIRST_SHOWN],
    format_func=_label,
    key=f"cd_traces_{campaign_id}",
    help="The campaign's sensor channels and the lab results of its samples.",
)

col_from, col_to = st.columns(2)
start = col_from.date_input(
    "From", value=None, key=f"cd_from_{campaign_id}", help="Leave empty to start at the first measurement."
)
end = col_to.date_input(
    "To", value=None, key=f"cd_to_{campaign_id}", help="Leave empty to go up to the last measurement."
)
st.caption(
    "A sensor's measurements belong to the campaign during its dates. Lab results belong to it "
    "through their sample, whenever the sample was taken."
)
if start and end and start > end:
    st.error("The first day must come before the last.")
    st.stop()
if not chosen:
    st.info("Choose at least one measurement.")
    st.stop()

# Kept for one campaign and one period: a rerun redraws without asking again.
period = (campaign_id, start, end)
if st.session_state.get("cd_period") != period:
    st.session_state["cd_period"] = period
    st.session_state["cd_loaded"] = {}
loaded: dict = st.session_state["cd_loaded"]


def _load(trace: Trace) -> dict | None:
    """The trace's measurements, with local timestamps; None when they cannot be read."""
    if trace not in loaded:
        kind, stream_id = trace
        fetch = get_campaign_channel_timeseries if kind == "channel" else get_campaign_lab_series_timeseries
        try:
            data = fetch(
                campaign_id,
                stream_id,
                start=_local_to_utc_iso(start) if start else None,
                end=_local_to_utc_iso(end, end_of_day=True) if end else None,
            )
        except APIError as e:
            st.error(f"Cannot load {_label(trace)}: {e.message}")
            return None
        for row in data["data"]:
            row["timestamp"] = _utc_to_local(row["timestamp"])
        loaded[trace] = data
    return loaded[trace]


def _image(fetch, observation_id: int) -> bytes | None:
    key = (fetch.__name__, observation_id)
    if key not in loaded:
        try:
            loaded[key] = fetch(campaign_id, observation_id)
        except APIError:
            return None
    return loaded[key]


def _images(trace: Trace, rows: list[dict]) -> None:
    pages = -(-len(rows) // IMAGES_PER_PAGE)
    page = 1
    if pages > 1:
        page = int(
            st.number_input(
                f"Page (of {pages})",
                1,
                pages,
                key=f"cd_page_{trace[0]}_{trace[1]}",
                help=f"Images are shown {IMAGES_PER_PAGE} at a time, oldest first.",
            )
        )
    shown = rows[(page - 1) * IMAGES_PER_PAGE : page * IMAGES_PER_PAGE]
    for i in range(0, len(shown), 4):
        for col, row in zip(st.columns(4), shown[i : i + 4]):
            thumbnail = _image(get_campaign_image_thumbnail, row["observation_id"])
            with col:
                if thumbnail is None:
                    st.caption("No preview")
                else:
                    st.image(thumbnail)
                st.caption(moment(row["timestamp"]))
    full = pick_id(
        "Open at full size",
        {r["observation_id"]: f"{moment(r['timestamp'])} (#{r['observation_id']})" for r in shown},
        key=f"cd_full_{trace[0]}_{trace[1]}",
        help="Images on this page, by the time they were taken.",
    )
    if full is not None:
        content = _image(get_campaign_image_file, full)
        if content is None:
            st.warning("The image file could not be read.")
        else:
            st.image(content)


# --- Charts ------------------------------------------------------------------

scalars = [t for t in chosen if _value_kind(t) == VALUE_TYPE_SCALAR]
if any((_load(t) or {}).get("data") for t in scalars):
    option, _, _ = build_scalar_echarts_option(
        [i for kind, i in scalars if kind == "channel"],
        channels,
        "viz",
        [i for kind, i in scalars if kind == "series"],
        lab_series,
        load=_load,
        overlays=False,
    )
    option.pop("toolbox")
    option.pop("brush")
    st_echarts(theme=theme.CHART, options=option, height="480px", key=f"cd_scalar_{campaign_id}")

for trace in chosen:
    data = _load(trace)
    if data is None:
        continue
    rows = data["data"]
    with st.container(border=True):
        st.markdown(f"#### {_label(trace)}")
        if not rows:
            st.caption("Nothing measured in this period.")
            continue
        value_kind = _value_kind(trace)
        if value_kind == VALUE_TYPE_VECTOR:
            st_echarts(
                theme=theme.CHART,
                options=build_vector_heatmap_option(data),
                height="440px",
                key=f"cd_vec_{trace[0]}_{trace[1]}",
            )
        elif value_kind == VALUE_TYPE_MATRIX:
            at = st.selectbox(
                "Measured at",
                sorted({r["timestamp"] for r in rows}),
                key=f"cd_at_{trace[0]}_{trace[1]}",
                help="A matrix is measured whole at one time; choose which one to draw.",
            )
            st_echarts(
                theme=theme.CHART,
                options=build_matrix_timeslice_option(data, str(at)),
                height="440px",
                key=f"cd_mat_{trace[0]}_{trace[1]}",
            )
        elif value_kind == VALUE_TYPE_IMAGE:
            _images(trace, rows)
        frame = pd.DataFrame(rows).drop(columns=["storage_backend", "storage_path"], errors="ignore")
        unit = f" ({data['unit']})" if data.get("unit") else ""
        st.caption(f"{len(frame)} rows · {data.get('parameter') or 'no parameter'}{unit} · local time")
        with st.expander("Table"):
            st.dataframe(frame.rename(columns=words), width="stretch", hide_index=True)
        st.download_button(
            "Download CSV",
            frame.to_csv(index=False).encode("utf-8"),
            file_name=f"campaign-{campaign_id}-{trace[0]}-{trace[1]}.csv",
            mime="text/csv",
            key=f"cd_csv_{trace[0]}_{trace[1]}",
        )
