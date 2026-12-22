"""The Explore page on synthetic data, for browser tests and speed measurements.

Not a test file. Run with ``streamlit run``; it needs no API and no database: every
API function the page calls is replaced, before the page is imported, by one that
answers from memory. Saved annotations and events are kept for the life of the server.

Query parameters: ``points`` (readings per stream, default 5,000), ``on`` (comma
separated stream ids plotted on arrival, lab series as ``L21``), ``case=hard``.
"""

from __future__ import annotations

import importlib
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_root = str(Path(__file__).resolve().parents[2])
if _root not in sys.path:
    sys.path.insert(0, _root)

import numpy as np
import streamlit as st

END = datetime(2026, 12, 20, tzinfo=timezone.utc)
STEP_S = 60


@st.cache_resource
def _world() -> dict:
    """Everything the fake API can answer, and what the page has written to it."""
    return {"annotations": [], "events": [], "codes": {}, "fail": set(), "calls": []}


STREAMS = {
    i: (name, unit, place)
    for i, (name, unit, place) in enumerate(
        [
            ("TSS", "mg/L", "Effluent"),
            ("Flow", "m3/h", "Influent"),
            ("Ammonium", "mg/L", "Aeration tank 2"),
            ("Dissolved oxygen", "mg/L", "Aeration tank 2"),
            ("Temperature", "degC", "Aeration tank 2"),
            ("pH", "-", "Influent"),
            ("Conductivity", "uS/cm", "Influent"),
            ("Nitrate", "mg/L", "Effluent"),
        ],
        start=1,
    )
}
LAB = {21: ("TSS", "mg/L", "Effluent")}


@st.cache_data
def _rows(stream_id: int, points: int) -> list[dict]:
    rng = np.random.default_rng(stream_id)
    t0 = END - timedelta(seconds=STEP_S * points)
    i = np.arange(points)
    v = 20 + 5 * np.sin(i / 229 + stream_id) + np.cumsum(rng.normal(0, 0.02, points))
    v[points // 2] = v.max() * 1.6  # one spike the page must never hide
    q = np.ones(points, int)
    q[points // 3 : points // 3 + max(1, points // 200)] = 2
    keep = np.ones(points, bool)
    keep[int(points * 0.7) : int(points * 0.72)] = False  # one outage
    return [
        {
            "timestamp": (t0 + timedelta(seconds=int(k) * STEP_S)).isoformat(),
            "value": float(v[k]),
            "quality_code": int(q[k]),
            "observation_id": stream_id * 10_000_000 + int(k),
        }
        for k in i[keep]
    ]


def _window(rows: list[dict], start: str | None, end: str | None) -> list[dict]:
    lo = start or ""
    hi = end or "9"
    return [dict(r) for r in rows if lo <= r["timestamp"] <= hi]


def _install() -> None:
    """Replace the API client's functions. The page binds them by name on import, so
    this must run before ``app.pages.explore`` is imported for the first time."""
    from app import api_client as api

    world = _world()

    def payload(sid: int, meta: tuple, rows: list[dict]) -> dict:
        codes = world["codes"].get(sid, [])
        for row in rows:
            for a, b, code in codes:
                if a <= row["timestamp"] <= b:
                    row["quality_code"] = code
        return {
            "parameter": meta[0], "unit": meta[1], "location": meta[2],
            "sampling_point": meta[2], "data_shape": "Scalar",
            "row_count": len(rows), "data": rows,
        }

    def channel(channel_id, start=None, end=None):
        world["calls"].append(("channel", channel_id))
        if channel_id in world["fail"]:
            raise api.APIError(503, "Cannot reach API")
        rows = _window(_rows(channel_id, _points()), start, end)
        return payload(channel_id, STREAMS[channel_id], rows)

    def series(series_id, start=None, end=None):
        rows = _window(_rows(series_id, _points())[::1440], start, end)
        return payload(series_id, LAB[series_id], rows)

    def stats(points_of: int) -> dict:
        return {
            "min_timestamp": (END - timedelta(seconds=STEP_S * points_of)).isoformat(),
            "max_timestamp": END.isoformat(), "count": points_of,
        }

    def traces(**_):
        return [
            {
                "channel_id": i, "equipment_id": i, "equipment_identifier": f"Probe-{i:02d}",
                "tag_name": f"{n}-{i:02d}", "sampling_point_id": i, "sampling_point_label": p,
                "parameter_id": i, "parameter_name": n, "value_kind_id": 1,
                "campaign_id": 1, "campaign_name": "Winter 2026", "is_deployed": True,
            }
            for i, (n, _u, p) in STREAMS.items()
        ]

    def lab_lookup():
        return [
            {
                "analysis_series_id": i, "name": f"{n} at {p}", "parameter_id": 1,
                "parameter_name": n, "sampling_point_id": 1, "sampling_point_label": p,
                "unit_name": u, "value_kind_id": 1, "campaign_id": 1,
                "campaign_name": "Winter 2026",
            }
            for i, (n, u, p) in LAB.items()
        ]

    def pedigree(stream_id, start=None, end=None):
        lab = stream_id in LAB
        name, _unit, place = (LAB if lab else STREAMS)[stream_id]
        return {
            "stream_id": stream_id, "kind": "lab" if lab else "sensor", "parameter": name,
            "label": f"{name}-{stream_id:02d}", "signal_interface": None,
            "data_acquisition_system": {"id": 1, "name": "Logger 1"},
            "deployments": [{
                "equipment_id": None if lab else stream_id,
                "equipment_identifier": None if lab else f"Probe-{stream_id:02d}",
                "sampling_location": {"sampling_point_id": 1, "name": place},
                "process_unit": None, "site": {"site_id": 1, "name": "Demo plant"},
                "campaign": {"campaign_id": 1, "name": "Winter 2026"},
            }],
        }

    def add_annotation(stream_id, data, *, anchor_kind="channel"):
        kind = next(k for k in kinds() if k["id"] == data["annotation_type"])
        row = {
            "annotation_id": len(world["annotations"]) + 1, "type": kind,
            "start_time": data["start_time"], "end_time": data.get("end_time"),
            "title": data.get("title"), "comment": data.get("comment"),
            "observation_id": data.get("observation_id"), "stream": stream_id,
        }
        world["annotations"].append(row)
        return row

    def kinds():
        return [
            {"id": 1, "name": "Anomaly", "description": "Looks wrong", "color": "#C2410C"},
            {"id": 2, "name": "Data Quality", "description": "Suspect data", "color": "#B0122B"},
            {"id": 3, "name": "Note", "description": "General commentary", "color": "#555555"},
        ]

    def causes():
        return [
            {"event_kind_id": 1, "name": "Cleaning", "description": "Physically cleaned"},
            {"event_kind_id": 2, "name": "Calibration", "description": "Adjusted"},
        ]

    def add_event(data):
        kind = next(k for k in causes() if k["event_kind_id"] == data["event_kind_id"])
        row = {"event_id": len(world["events"]) + 1, "event_kind_name": kind["name"], **data}
        world["events"].append(row)
        return row

    def rewrite(channel_id, start_time, end_time, code):
        world["codes"].setdefault(channel_id, []).append((start_time, end_time, code))
        return {"updated": 1}

    def context(targets, window_start=None, window_end=None):
        wanted = {(t["arc"], t["id"]) for t in targets}
        return [dict(e) for e in world["events"] if any(e.get(a) == i for a, i in wanted)]

    replacements = {
        "get_channel_timeseries": channel,
        "get_analysis_series_timeseries": series,
        "get_channel_stats": lambda _id: stats(_points()),
        "get_analysis_series_stats": lambda _id: stats(_points()),
        "list_deployment_traces_lookup": traces,
        "list_analysis_series_lookup": lab_lookup,
        "list_campaigns_lookup": lambda: [{"campaign_id": 1, "name": "Winter 2026"}],
        "get_campaign": lambda _id: {"start_date": "2026-12-01", "end_date": "2026-12-20"},
        "get_stream_pedigree": pedigree,
        "get_stream_provenance": lambda sid: {"nodes": [], "edges": [], "root_stream_id": sid},
        "get_stream_story": lambda sid: {
            "stream_id": sid, "record": {}, "location_history": [], "annotations": [],
        },
        "get_context_events": context,
        "get_equipment_events": lambda eid, from_dt=None, to_dt=None: [
            dict(e) for e in world["events"] if e.get("equipment_id") == eid
        ],
        "list_annotation_kinds": kinds,
        "list_event_kinds": causes,
        "list_quality_codes": lambda: [
            {"quality_code_id": i, "name": n, "is_usable": i == 1}
            for i, n in enumerate(["Accepted", "Suspect", "Rejected"], start=1)
        ],
        "create_annotation": add_annotation,
        "create_event": add_event,
        "bulk_set_quality_code": rewrite,
        "get_health": lambda: {"status": "ok"},
    }
    for name, fn in replacements.items():
        assert hasattr(api, name), f"api_client has no {name}"
        setattr(api, name, fn)

    from app.components import explore_data as data

    def annotations(sid, _start, _end):
        return [dict(a) for a in world["annotations"] if a["stream"] == sid]

    data._api_list_annotations_for_channel = annotations
    data._api_list_annotations_for_series = annotations


def _points() -> int:
    return int(st.query_params.get("points", 5000))


st.set_page_config(page_title="Explore", layout="wide")
if "app.pages.explore" not in sys.modules:
    _install()
    # A component registers itself only when imported by a running script.
    importlib.import_module("streamlit_echarts")
    # Imported off the script thread, where the page's own auto-run stays quiet.
    _t = threading.Thread(target=importlib.import_module, args=("app.pages.explore",))
    _t.start()
    _t.join()

from app.components import theme  # noqa: E402
from app.pages import explore  # noqa: E402

theme.inject_css()
if "synthetic_ready" not in st.session_state:
    st.session_state.synthetic_ready = True
    explore._init_state()
    plotted = [p for p in st.query_params.get("on", "").split(",") if p]
    st.session_state.explore_active_channels = [int(p) for p in plotted if p.isdigit()]
    st.session_state.explore_active_series = [int(p[1:]) for p in plotted if p.startswith("L")]
    st.session_state.explore_mode = st.query_params.get("mode", "viz")
    _span = timedelta(seconds=STEP_S * _points())
    st.session_state.explore_start = (END - _span).date() - timedelta(days=1)
    st.session_state.explore_end = END.date() + timedelta(days=1)
    st.session_state.explore_range_preset = "Custom"

explore.main()
