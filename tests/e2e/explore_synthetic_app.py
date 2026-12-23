"""The Explore page on synthetic data, for browser tests and speed measurements.

Not a test file. Run with ``streamlit run``; it needs no API and no database: every
API function the page calls is replaced, before the page is imported, by one that
answers from memory. What is saved is kept for the life of the server, per ``world``.

Query parameters: ``world`` (any name; give each test its own), ``points`` (readings per stream, default 5,000), ``on`` (comma
separated stream ids plotted on arrival, lab series as ``L21``; 31, 32 and 33 are a vector, a
matrix and an image stream), ``slow`` (seconds each stream takes), ``down`` (1: the stream list
cannot be loaded), ``notes`` (how many
annotations exist on arrival), ``case=hard``: a logger that changed rate, a stream with one
reading left inside a long gap, an empty stream, one that fails to load, and a hostile name.
"""

from __future__ import annotations

import importlib
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

_root = str(Path(__file__).resolve().parents[2])
if _root not in sys.path:
    sys.path.insert(0, _root)

import numpy as np
import streamlit as st

END = datetime(2026, 12, 20, tzinfo=timezone.utc)
STEP_S = 60


@st.cache_resource
def _new_world(name: str, notes: int, hard: bool) -> dict:
    """Everything the fake API can answer, and what the page has written to it."""
    rng = np.random.default_rng(2)
    begin = END - timedelta(seconds=STEP_S * _points())
    annotations = []
    for i in range(1, notes + 1):
        start = begin + rng.random() * 0.95 * (END - begin)
        length = float(rng.choice([0, 0.02, 0.05])) * (END - begin)
        annotations.append({
            "annotation_id": i, "type": KINDS[i % len(KINDS)], "stream": 1 + i % 2,
            "start_time": start.isoformat(), "end_time": (start + length).isoformat() if length else None,
            "title": f"Synthetic note {i}", "comment": "Written by the test data", "anchor": "channel",
            "observation_id": None, "author": {"name": "Demo"},
        })
    return {"annotations": annotations, "events": [], "codes": {}, "fail": {6} if hard else set(), "calls": []}


def _hard() -> bool:
    return st.query_params.get("case") == "hard"


def _world() -> dict:
    q = st.query_params
    return _new_world(q.get("world", ""), int(q.get("notes", 0)), _hard())


KINDS = [
    {"id": 1, "name": "Anomaly", "description": "Looks wrong", "color": "#C2410C"},
    {"id": 2, "name": "Data Quality", "description": "Suspect data", "color": "#B0122B"},
    {"id": 3, "name": "Note", "description": "General commentary", "color": "#555555"},
]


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
SHAPES = {31: 2, 32: 3, 33: 4}  # stream id -> value kind
STREAMS |= {
    31: ("Particle size", "%", "Effluent"), 32: ("Fluorescence", "RFU", "Influent"),
    33: ("Microscopy", "-", "Aeration tank 2"),
}
HOSTILE = '<b style="position:fixed;inset:0;background:red">TSS</b> <img src=/x onerror=alert(1)> long name' 


@st.cache_data
def _rows(stream_id: int, points: int, hard: bool = False) -> list[dict]:
    rng = np.random.default_rng(stream_id)
    t0 = END - timedelta(seconds=STEP_S * points)
    i = np.arange(points)
    v = 20 + 5 * np.sin(i / 229 + stream_id) + np.cumsum(rng.normal(0, 0.02, points))
    v[points // 2] = v.max() * 1.6  # one spike the page must never hide
    q = np.ones(points, int)
    q[points // 3 : points // 3 + max(1, points // 200)] = 2
    keep = np.ones(points, bool)
    keep[int(points * 0.7) : int(points * 0.72)] = False  # one outage
    if hard and stream_id == 2:  # the logger went from 1 to 15 minutes
        keep[points // 2 :] &= (i[points // 2 :] % 15) == 0
    if hard and stream_id == 3:
        keep[:] = False
    if hard and stream_id == 4:  # missing values, with one reading left inside
        v[points // 5 : points // 2] = np.nan
        v[points // 3] = 26
    if hard and stream_id == 5:  # beside the detection limit
        v = 0.002 + 0.0009 * np.sin(i / 229)
        q = np.where(v < 0.0015, 3, 1)
    return [
        {
            "timestamp": (t0 + timedelta(seconds=int(k) * STEP_S)).isoformat(),
            "value": None if np.isnan(v[k]) else float(v[k]),
            "quality_code": int(q[k]),
            "observation_id": stream_id * 10_000_000 + int(k),
        }
        for k in i[keep]
    ]


def _utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _window(rows: list[dict], start: str | None, end: str | None) -> list[dict]:
    lo = start or ""
    hi = end or "9"
    return [dict(r) for r in rows if lo <= r["timestamp"] <= hi]


def _install() -> None:
    """Replace the API client's functions. The page binds them by name on import, so
    this must run before ``app.pages.explore`` is imported for the first time."""
    from app import api_client as api

    def shaped(sid: int) -> list[dict]:
        """A few timestamps of a vector, a matrix or an image."""
        rows = []
        for k in range(12):
            at = {"timestamp": (END - timedelta(hours=6 * k)).isoformat()}
            if SHAPES[sid] == 2:
                rows += [{**at, "bin_index": b, "nominal_value": 10 * b, "value": float(np.exp(-((b - 5 - k / 4) ** 2) / 8)),
                          "axis_name": "Diameter", "axis_unit": "um"} for b in range(20)]
            elif SHAPES[sid] == 3:
                rows += [{**at, "row_bin_index": a, "col_bin_index": b, "row_nominal_value": 200 + 10 * a,
                          "col_nominal_value": 300 + 10 * b, "value": float(np.exp(-((a - 4) ** 2 + (b - 5) ** 2) / (6 + k)))}
                         for a in range(9) for b in range(12)]
            else:
                rows.append({**at, "observation_id": 330 + k, "image_width": 320, "image_height": 240})
        return rows

    def picture(obs: int) -> bytes:
        import io

        from PIL import Image

        a, b = np.mgrid[0:240, 0:320]
        wave = (127 + 120 * np.sin(a / (9 + obs % 7)) * np.cos(b / 17)).astype("uint8")
        out = io.BytesIO()
        Image.fromarray(np.dstack([wave, wave // 2 + 90, 255 - wave // 3]).astype("uint8")).save(out, "JPEG")
        return out.getvalue()

    def payload(sid: int, meta: tuple, rows: list[dict]) -> dict:
        codes = _world()["codes"].get(sid, [])
        for row in rows:
            for a, b, code in codes:
                if _utc(a) <= _utc(row["timestamp"]) <= _utc(b):
                    row["quality_code"] = code
        return {
            "parameter": meta[0], "unit": meta[1], "location": meta[2],
            "sampling_point": meta[2], "data_shape": "Scalar",
            "row_count": len(rows), "data": rows,
        }

    def channel(channel_id, start=None, end=None):
        world = _world()
        world["calls"].append(("channel", channel_id))
        time.sleep(float(st.query_params.get("slow", 0)))
        if channel_id in world["fail"]:
            world["fail"].discard(channel_id)  # the next try works
            raise api.APIError(503, "Cannot reach API")
        rows = shaped(channel_id) if channel_id in SHAPES else _rows(channel_id, _points(), _hard())
        rows = _window(rows, start, end)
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
        if st.query_params.get("down"):
            raise api.APIError(503, "Cannot reach API")
        return [
            {
                "channel_id": i, "equipment_id": i, "equipment_identifier": f"Probe-{i:02d}",
                "tag_name": f"{n}-{i:02d}", "sampling_point_id": i, "sampling_point_label": p,
                "parameter_id": i, "value_kind_id": SHAPES.get(i, 1),
                "parameter_name": HOSTILE if _hard() and i == 1 else n,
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
        world = _world()
        kind = next(k for k in KINDS if k["id"] == data["annotation_type"])
        row = {
            "annotation_id": len(world["annotations"]) + 1, "type": kind,
            "start_time": data["start_time"], "end_time": data.get("end_time"),
            "anchor": anchor_kind, "author": {"name": "You"},
            "title": data.get("title"), "comment": data.get("comment"),
            "observation_id": data.get("observation_id"), "stream": stream_id,
        }
        world["annotations"].append(row)
        return row

    def causes():
        return [
            {"event_kind_id": 1, "name": "Cleaning", "description": "Physically cleaned"},
            {"event_kind_id": 2, "name": "Calibration", "description": "Adjusted"},
        ]

    def add_event(data):
        world = _world()
        kind = next(k for k in causes() if k["event_kind_id"] == data["event_kind_id"])
        row = {"event_id": len(world["events"]) + 1, "event_kind_name": kind["name"], **data}
        world["events"].append(row)
        return row

    def provenance(sid):
        lab = sid in LAB
        name, unit, place = (LAB if lab else STREAMS)[sid]
        return {"root_stream_id": sid, "ancestors": [], "descendants": [], "nodes": [{
            "stream_id": sid, "kind": "series" if lab else "channel", "label": f"{name}-{sid:02d}",
            "tag_name": f"{name}-{sid:02d}", "parameter_name": name, "unit_name": unit,
            "sampling_point_label": place, "provenance_kind_name": "Lab" if lab else "Sensor",
            "channel_kind_name": "Value", "is_derived": False, "traits": [],
        }]}

    def rewrite(channel_id, start_time, end_time, quality_code_id):
        _world()["codes"].setdefault(channel_id, []).append((start_time, end_time, quality_code_id))
        a, b = _utc(start_time), _utc(end_time)
        return {"updated_count": sum(a <= _utc(r["timestamp"]) <= b for r in _rows(channel_id, _points()))}

    def context(targets, window_start=None, window_end=None):
        wanted = {(t["arc"], t["id"]) for t in targets}
        return [dict(e) for e in _world()["events"] if any(e.get(a) == i for a, i in wanted)]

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
        "get_stream_provenance": provenance,
        "get_stream_story": lambda sid: {
            "stream_id": sid, "record": {}, "location_history": [], "annotations": [],
        },
        "get_context_events": context,
        "get_equipment_events": lambda eid, from_dt=None, to_dt=None: [
            {**e, "event_type_name": e["event_kind_name"]}
            for e in _world()["events"] if e.get("equipment_id") == eid
        ],
        "list_annotation_kinds": lambda: [dict(k) for k in KINDS],
        "get_image_thumbnail": picture,
        "get_image_file": picture,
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
        return [dict(a) for a in _world()["annotations"] if a["stream"] == sid]

    data._api_list_annotations_for_channel = annotations
    data._api_list_annotations_for_series = annotations


def _points() -> int:
    return int(st.query_params.get("points", 5000))


st.set_page_config(page_title="Explore", layout="wide")  # what Home.py does before every page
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
    _span = timedelta(seconds=STEP_S * _points())
    st.session_state.explore_start = (END - _span).date() - timedelta(days=1)
    st.session_state.explore_end = END.date() + timedelta(days=1)

explore.main()
