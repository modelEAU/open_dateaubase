"""Data-access layer for the Explore page.

Extracted from explore.py (Phase 5 follow-up): the value-type / quality
constants and the cached time-series / annotation / equipment-event loaders.
These read the shared explore_* session-state cache (seeded by explore.py's
_init_state) and call api_client; they hold no rendering logic. Re-exported from
explore.py so callers and tests reach them as ``explore.<name>``.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import cached_property
from typing import TypeVar

import numpy as np
import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    get_analysis_series_stats,
    get_analysis_series_timeseries,
    get_channel_timeseries,
    get_context_events,
    get_equipment_events,
    get_stream_pedigree,
)
from app.components import theme

_LOCAL_TZ: tzinfo = datetime.now().astimezone().tzinfo or timezone.utc


def _local_to_utc_iso(d: date, end_of_day: bool = False) -> str:
    """Convert a local calendar date to a UTC ISO 8601 string for API queries."""
    local_dt = datetime.combine(
        d,
        datetime.max.time() if end_of_day else datetime.min.time(),
    ).replace(tzinfo=_LOCAL_TZ)
    return local_dt.astimezone(timezone.utc).isoformat()


def _utc_to_local(ts_str: str | None) -> str:
    """Convert a naive UTC ISO timestamp string to local ISO string."""
    if not ts_str:
        return ""
    try:
        utc_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if utc_dt.tzinfo is None:
            utc_dt = utc_dt.replace(tzinfo=timezone.utc)
        return utc_dt.astimezone(_LOCAL_TZ).isoformat()
    except (ValueError, TypeError):
        return ts_str

# ---------------------------------------------------------------------------
# Value-type constants
# ---------------------------------------------------------------------------

VALUE_TYPE_SCALAR = 1
VALUE_TYPE_VECTOR = 2
VALUE_TYPE_MATRIX = 3
VALUE_TYPE_IMAGE = 4

VALUE_TYPE_NAMES = {
    VALUE_TYPE_SCALAR: "Scalar",
    VALUE_TYPE_VECTOR: "Vector",
    VALUE_TYPE_MATRIX: "Matrix",
    VALUE_TYPE_IMAGE: "Image",
}

QUALITY_COLORS = {
    1: theme.BORDER,  # Accepted — quiet, so the points that need a look stand out
    2: theme.FLAG,  # Suspect
    3: theme.CRITICAL,  # Rejected
    4: theme.INK_2,  # BelowLoD
    5: theme.SERIES[3],  # AboveLoQ
    6: theme.SERIES[7],  # Outlier
}
DEFAULT_QUALITY_COLOR = theme.BORDER

VIZ_MAX_POINTS = 1000

_VALUE_TYPE_OPTIONS: dict[str, int | None] = {
    "(all types)": None,
    "Scalar": VALUE_TYPE_SCALAR,
    "Vector": VALUE_TYPE_VECTOR,
    "Matrix": VALUE_TYPE_MATRIX,
    "Image": VALUE_TYPE_IMAGE,
}


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

_T = TypeVar("_T")


def _default_start() -> date:
    return date.today() - timedelta(days=30)


def _state_value(key: str, default_factory: Callable[[], _T]) -> _T:
    """Read a session-state key, initializing it via ``default_factory`` when absent.

    Supports Streamlit's ``SessionStateProxy`` (``setdefault``) as well as test
    doubles such as ``SimpleNamespace`` and ``MagicMock`` whose attributes live
    in ``__dict__``.
    """
    ss = st.session_state
    if key in getattr(ss, "__dict__", ()):
        return ss.__dict__[key]
    if callable(getattr(type(ss), "setdefault", None)) and not hasattr(ss, "_mock_name"):
        return ss.setdefault(key, default_factory())
    value = default_factory()
    setattr(ss, key, value)
    return value


def _load_timeseries(channel_id: int) -> dict | None:
    start = _state_value("explore_start", _default_start)
    end = _state_value("explore_end", date.today)
    cache = _state_value("explore_data", dict)
    key = (channel_id, str(start), str(end))
    if key not in cache:
        try:
            data = get_channel_timeseries(
                channel_id,
                start=_local_to_utc_iso(start),
                end=_local_to_utc_iso(end, end_of_day=True),
            )
            if data:
                for row in data.get("data", []):
                    row["timestamp"] = _utc_to_local(row.get("timestamp"))
            cache[key] = data
        except APIError as e:
            st.error(f"Failed to load channel {channel_id}: {e.message}")
            return None
    return cache[key]


def _load_series_timeseries(series_id: int) -> dict | None:
    """Load and cache the time series for a lab AnalysisSeries (Trace).

    Shares the explore_data cache with sensor channels, namespaced by a
    ("series", ...) key so the two id spaces never collide."""
    start = _state_value("explore_start", _default_start)
    end = _state_value("explore_end", date.today)
    cache = _state_value("explore_data", dict)
    key = ("series", series_id, str(start), str(end))
    if key not in cache:
        try:
            cache[key] = get_analysis_series_timeseries(
                series_id,
                start=_local_to_utc_iso(start),
                end=_local_to_utc_iso(end, end_of_day=True),
            )
            data = cache[key]
            if data:
                for row in data.get("data", []):
                    row["timestamp"] = _utc_to_local(row.get("timestamp"))
        except APIError as e:
            st.error(f"Failed to load series {series_id}: {e.message}")
            return None
    return cache[key]


def _fetch_series_stats(series_id: int) -> dict | None:
    cache = _state_value("explore_series_stats", dict)
    if series_id not in cache:
        try:
            cache[series_id] = get_analysis_series_stats(series_id)
        except APIError:
            cache[series_id] = None
    return cache[series_id]


def _load_trace_data(trace: tuple[str, int]) -> dict | None:
    """Load a single trace's data by ('channel'|'series', id)."""
    kind, _id = trace
    return _load_series_timeseries(_id) if kind == "series" else _load_timeseries(_id)


@dataclass(frozen=True)
class Points:
    """One scalar stream's readings, in time order. Nothing is dropped: a missing value
    stays as NaN, and lab replicates that share a timestamp keep their order."""

    t: np.ndarray  # epoch seconds
    v: np.ndarray
    q: np.ndarray  # quality code, 0 when unflagged
    obs: list  # Observation id, or None
    unit: str

    @cached_property
    def packed(self) -> tuple[int, bytes]:
        """``(version, bytes)`` for the graph; the layout is read back in ``workspace/feed.js``."""
        raw = (
            np.diff(self.t, prepend=0).astype("<f8").tobytes()
            + self.v.astype("<f4").tobytes()
            + self.q.astype("<u2").tobytes()
        )
        return zlib.crc32(raw), zlib.compress(raw, 1)

    def between(self, a: float, b: float) -> slice:
        """The readings from ``a`` to ``b``, both ends included."""
        return slice(
            int(np.searchsorted(self.t, a, "left")), int(np.searchsorted(self.t, b, "right"))
        )


def load_points(trace: tuple[str, int]) -> Points:
    """Every reading of a scalar stream over the loaded window, cached beside the other
    time series. Raises ``APIError``: an outage must not look like an empty stream."""
    start = _state_value("explore_start", _default_start)
    end = _state_value("explore_end", date.today)
    cache = _state_value("explore_data", dict)
    key = ("points", *trace, str(start), str(end))
    if key not in cache:
        fetch = get_analysis_series_timeseries if trace[0] == "series" else get_channel_timeseries
        data = fetch(
            trace[1],
            start=_local_to_utc_iso(start),
            end=_local_to_utc_iso(end, end_of_day=True),
        ) or {}
        rows = data.get("data") or []
        stamps = pd.to_datetime([r.get("timestamp") for r in rows], utc=True, format="ISO8601")
        t = stamps.as_unit("ns").asi8 / 1e9
        order = np.argsort(t, kind="stable")
        value = [r.get("value") for r in rows]
        unit = data.get("unit") or ""
        cache[key] = Points(
            t=t[order],
            v=np.array([np.nan if x is None else x for x in value], dtype="f8")[order],
            q=np.array([r.get("quality_code") or 0 for r in rows], dtype="i8")[order],
            obs=[rows[i].get("observation_id") for i in order],
            unit="" if unit == "-" else unit,
        )
    return cache[key]


def channel_legend_label(ch_id: int, meta: dict) -> str:
    """Legend / option label for a plotted sensor channel: the stream's tag when
    known (a stream can span equipment swaps), else equipment and parameter."""
    if meta.get("tag_name"):
        return f"CH-{ch_id}: {meta['tag_name']}"
    equipment = meta.get("equipment_identifier") or "?"
    parameter = meta.get("parameter_name") or "?"
    return f"CH-{ch_id}: {equipment} / {parameter}"


def _kind_options(
    value_type: int,
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int],
    series_meta: dict[int, dict],
) -> dict[str, tuple[str, int]]:
    """Build a {label: ('channel'|'series', id)} option map for a value type,
    merging sensor channels and lab series of that type."""
    opts: dict[str, tuple[str, int]] = {}
    for ch in active_channels:
        m = channel_meta.get(ch, {})
        if m.get("value_kind_id") == value_type:
            opts[channel_legend_label(ch, m)] = ("channel", ch)
    for s in active_series:
        m = series_meta.get(s, {})
        if m.get("value_kind_id") == value_type:
            label = f"LAB-{s}: {m.get('parameter_name', '?')} @ {m.get('sampling_point_label') or 'no location'}"
            opts[label] = ("series", s)
    return opts


def _load_annotations(channel_id: int) -> list[dict]:
    cache = _state_value("explore_annotations", dict)
    if channel_id not in cache:
        try:
            start = _state_value("explore_start", _default_start)
            end = _state_value("explore_end", date.today)
            cache[channel_id] = _api_list_annotations_for_channel(
                channel_id, start, end
            )
        except APIError as e:
            st.warning(f"Could not load annotations of channel {channel_id}: {e.message}")
            return []
    return cache[channel_id]


def _api_list_annotations_for_channel(
    channel_id: int, start: date, end: date
) -> list[dict]:
    """Call GET /timeseries/{channel_id}/annotations with time range."""
    from app.api_client import _get_client, _raise_for_status, APIError
    import httpx

    params = {
        "from": _local_to_utc_iso(start),
        "to": _local_to_utc_iso(end, end_of_day=True),
    }
    try:
        with _get_client() as client:
            r = client.get(f"/timeseries/{channel_id}/annotations", params=params)
    except httpx.ConnectError:
        raise APIError(503, "Cannot reach API")
    _raise_for_status(r)
    data = r.json()
    annotations = data.get("annotations", [])
    for ann in annotations:
        ann["start_time"] = _utc_to_local(ann.get("start_time"))
        if ann.get("end_time"):
            ann["end_time"] = _utc_to_local(ann.get("end_time"))
    return annotations


def _load_series_annotations(series_id: int) -> list[dict]:
    cache = _state_value("explore_series_annotations", dict)
    if series_id not in cache:
        try:
            start = _state_value("explore_start", _default_start)
            end = _state_value("explore_end", date.today)
            cache[series_id] = _api_list_annotations_for_series(
                series_id, start, end
            )
        except APIError as e:
            st.warning(f"Could not load annotations of series {series_id}: {e.message}")
            return []
    return cache[series_id]


def _api_list_annotations_for_series(
    series_id: int, start: date, end: date
) -> list[dict]:
    """Call GET /analysis-series/{series_id}/annotations with time range."""
    from app.api_client import _get_client, _raise_for_status, APIError
    import httpx

    params = {
        "from": _local_to_utc_iso(start),
        "to": _local_to_utc_iso(end, end_of_day=True),
    }
    try:
        with _get_client() as client:
            r = client.get(f"/analysis-series/{series_id}/annotations", params=params)
    except httpx.ConnectError:
        raise APIError(503, "Cannot reach API")
    _raise_for_status(r)
    data = r.json()
    annotations = data.get("annotations", [])
    for ann in annotations:
        ann["start_time"] = _utc_to_local(ann.get("start_time"))
        if ann.get("end_time"):
            ann["end_time"] = _utc_to_local(ann.get("end_time"))
    return annotations


# Narrow → wide. Key = the arc FK a recording on that level writes; value = what
# the level *is*, in the operator's words.
_RUNG_HINTS: dict[str, str] = {
    "channel_id": "the channel",
    "signal_interface_id": "the wire",
    "data_acquisition_system_id": "the logger",
    "equipment_id": "the probe",
    "sampling_point_id": "where it sits",
    "process_unit_id": "the unit",
    "site_id": "the plant",
    "campaign_id": "why it was there",
}

# Equipment is left out: its events already have their own overlay.
_CONTEXT_ARCS = tuple(k for k in _RUNG_HINTS if k != "equipment_id")


def _context_targets(ped: dict) -> dict[tuple[str, int], dict]:
    """The contexts a stream was in, from its pedigree: (arc FK, id) → query
    target plus its display name. Location, unit, site and campaign are bounded
    by their deployment segment; channel, wire and logger hold for the window."""
    found: dict[tuple[str, int], dict] = {}

    def _add(arc, node_id, name, valid_from=None, valid_to=None) -> None:
        key = (arc, node_id)
        target = {"arc": arc, "id": node_id}
        if valid_from:
            target["valid_from"] = valid_from
        if valid_to:
            target["valid_to"] = valid_to
        # Same context in two segments: keep every span, one name.
        found.setdefault(key, {"name": name, "targets": []})["targets"].append(target)

    if ped.get("kind") == "sensor":
        _add("channel_id", ped["stream_id"], ped.get("label") or f"Stream {ped['stream_id']}")
    for arc, node in (
        ("signal_interface_id", ped.get("signal_interface")),
        ("data_acquisition_system_id", ped.get("data_acquisition_system")),
    ):
        if node:
            _add(arc, node["id"], node.get("name") or f"#{node['id']}")
    for seg in ped.get("deployments") or []:
        for arc, node, name_key in (
            ("sampling_point_id", seg.get("sampling_location"), "name"),
            ("process_unit_id", seg.get("process_unit"), "tag"),
            ("site_id", seg.get("site"), "name"),
            ("campaign_id", seg.get("campaign"), "name"),
        ):
            if node and node.get(arc):
                _add(
                    arc, node[arc],
                    node.get(name_key) or node.get("name") or f"#{node[arc]}",
                    seg.get("valid_from"), seg.get("valid_to"),
                )
    return found


def _load_context_events(stream_id: int) -> list[dict]:
    """Events filed on the levels this stream sat in during the visible window
    (its channel, wire, logger, sampling point, unit, site, campaign), each tagged
    with the level's name and plain-words role under ``context``. Cached per stream."""
    cache = _state_value("explore_ctx_events", dict)
    if stream_id in cache:
        return cache[stream_id]
    start_iso = _local_to_utc_iso(_state_value("explore_start", _default_start))
    end_iso = _local_to_utc_iso(_state_value("explore_end", date.today), end_of_day=True)
    try:
        found = _context_targets(
            get_stream_pedigree(stream_id, start=start_iso, end=end_iso)
        )
        raw = (
            get_context_events(
                [t for c in found.values() for t in c["targets"]],
                window_start=start_iso,
                window_end=end_iso,
            )
            if found else []
        )
    except APIError as e:
        st.warning(f"Could not load events around stream {stream_id}: {e.message}")
        return []
    events = []
    for ev in raw:
        arc = next((a for a in _CONTEXT_ARCS if ev.get(a) is not None), None)
        if arc is None:
            continue
        ev["start_datetime"] = _utc_to_local(ev.get("start_datetime"))
        if ev.get("end_datetime"):
            ev["end_datetime"] = _utc_to_local(ev.get("end_datetime"))
        ev["context"] = {
            "level": _RUNG_HINTS[arc],
            "name": found[(arc, ev[arc])]["name"],
        }
        events.append(ev)
    cache[stream_id] = events
    return events


def _load_equipment_events(equipment_id: int) -> list[dict]:
    """Load and cache equipment events for a given equipment over the active time range."""
    cache = _state_value("explore_eq_events", dict)
    if equipment_id not in cache:
        start = _state_value("explore_start", _default_start)
        end = _state_value("explore_end", date.today)
        try:
            events = get_equipment_events(
                equipment_id,
                from_dt=_local_to_utc_iso(start),
                to_dt=_local_to_utc_iso(end, end_of_day=True),
            )
            for ev in events:
                ev["start_datetime"] = _utc_to_local(ev.get("start_datetime"))
                if ev.get("end_datetime"):
                    ev["end_datetime"] = _utc_to_local(ev.get("end_datetime"))
            cache[equipment_id] = events
        except APIError as e:
            st.warning(f"Could not load events of equipment {equipment_id}: {e.message}")
            return []
    return cache[equipment_id]
