"""Explore: a graph to work on, with a panel beside it.

The graph fills the window. Pan, zoom, crosshair and selection run in the browser
(``app.components.workspace``), so they never wait for Python. This page decides what is
plotted, loads it, and does what the panel asks:

- Streams: add, group, hide or remove streams, and read the notes on them;
- Record: annotate the selected period, or rewrite its quality codes;
- Inspect: one note, or one stream with its provenance.

Vector, matrix and image streams have their own views, drawn over the graph.
"""

from __future__ import annotations

import html
import importlib.metadata
import re
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import numpy as np
import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    bulk_set_quality_code,
    create_annotation,
    create_event,
    delete_annotation,
    get_analysis_series_timeseries,
    get_campaign,
    get_channel_stats,
    get_channel_timeseries,
    get_equipment_events,
    get_health,
    get_image_file,
    get_image_thumbnail,
    get_stream_pedigree,
    get_stream_provenance,
    get_stream_story,
    list_all_sampling_locations,
    list_analysis_series_lookup,
    list_annotation_kinds,
    list_campaigns_lookup,
    list_channels,
    list_deployment_traces_lookup,
    list_event_kinds,
    list_events,
    list_quality_codes,
    update_annotation,
)
from app.auth import get_current_user
from app.components import entity_story as story
from app.components import explore_export as export
from app.components import theme, workspace
from app.components.data_discovery import (
    build_quick_csv,
    normalize_stream_catalog,
    render_discovery_bar,
)
from app.components.explore_data import (  # noqa: F401  (tests reach the loaders here)
    _LOCAL_TZ,
    _RUNG_HINTS,
    _VALUE_TYPE_OPTIONS,
    VALUE_TYPE_IMAGE,
    VALUE_TYPE_MATRIX,
    VALUE_TYPE_NAMES,
    VALUE_TYPE_SCALAR,
    VALUE_TYPE_VECTOR,
    Points,
    _fetch_series_stats,
    _kind_options,
    _load_annotations,
    _load_context_events,
    _load_equipment_events,
    _load_series_annotations,
    _load_trace_data,
    _local_to_utc_iso,
    load_points,
)
from app.components.echarts_render import render_echarts
from app.components.explore_echarts import (
    IMAGE_TIMELINE_HEIGHT,
    _epoch,
    _load_quality_codes,
    build_image_timeline_option,
    thumbnail_data_uri,
)
from app.components.explore_matrix import (
    _matrix_axis_label_map,
    build_matrix_slice_line_option,
    build_matrix_timeslice_option,
)

# The provenance panel gets this page's callbacks as arguments, so it never imports it.
from app.components.explore_provenance import (  # noqa: F401  (tests reach these here)
    _ancestor_stream_ids,
    _build_dag_dot,
    _descendant_stream_ids,
    _load_provenance,
    _ordered_ancestor_steps,
    _render_provenance_panel,
    _trait_pills_html,
)
from app.components.explore_vector import (
    _bin_label,
    build_vector_heatmap_option,
    build_vector_slice_bin_option,
    build_vector_slice_time_option,
    build_vector_surface_figure,
)
from app.components.labels import NONE_LABEL
from app.components.moments import moment
from app.components.problems import explain
from app.components.recording import age_state
from app.components.schema_registry import describe
from app.components.timezone_select import local_timezone_name

NOTES_SHOWN = 40
READINGS_SHOWN = 1000


# ---------------------------------------------------------------------------
# Streams and page state
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Kind:
    active: str  # session-state key of the plotted ids
    meta: str
    stats: str
    id_field: str
    anchor: str  # what the API calls it
    prefix: str


_KINDS = {
    "ch": _Kind("explore_active_channels", "explore_channel_meta", "explore_channel_stats",
                "channel_id", "channel", "CH"),
    "s": _Kind("explore_active_series", "explore_series_meta", "explore_series_stats",
               "analysis_series_id", "series", "LAB"),
}


@dataclass(frozen=True)
class Stream:
    """One sensor channel (``ch``) or lab series (``s``), with its lookup row."""

    kind: str
    sid: int
    meta: dict = field(compare=False, default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.sid}"

    @property
    def slug(self) -> str:
        return f"{self.kind}_{self.sid}"

    @property
    def tag(self) -> str:
        return f"{_KINDS[self.kind].prefix}-{self.sid}"

    @property
    def trace(self) -> tuple[str, int]:
        return _KINDS[self.kind].anchor, self.sid

    @property
    def shape(self) -> int:
        return self.meta.get("value_kind_id") or VALUE_TYPE_SCALAR

    @property
    def name(self) -> str:
        return self.meta.get("parameter_name") or self.tag

    @property
    def place(self) -> str:
        if not self.meta.get("is_deployed", True):
            return "not deployed"
        return self.meta.get("sampling_point_label") or "no location"

    @property
    def source(self) -> str:
        """What tells it from another stream of the same parameter and place. A channel
        outlives the equipment wired to it, so its tag comes first."""
        if self.kind == "s":
            return "lab"
        return self.meta.get("tag_name") or self.meta.get("equipment_identifier") or self.tag


def _streams(kind: str, rows: Iterable[dict]) -> list[Stream]:
    """Lookup rows as streams, once each. A moved channel has one row per deployment: the
    latest says where it is, and all are kept, for what was on it at another time."""
    found: dict[int, list[dict]] = {}
    for row in rows:
        found.setdefault(row[_KINDS[kind].id_field], []).append(row)
    return [
        Stream(kind, sid, {**max(rows, key=lambda r: r.get("valid_from") or ""), "deployments": rows})
        for sid, rows in found.items()
    ]


def _equipment(s: Stream) -> dict[int, str]:
    """``id -> name`` of the equipment on a channel at any time in the loaded window."""
    if s.kind != "ch":
        return {}
    start, end = _window()
    return {
        i: row.get("equipment_identifier") or f"EQ-{i}"
        for row in s.meta.get("deployments") or [s.meta]
        if (i := row.get("equipment_id")) is not None
        and (_epoch(row.get("valid_from")) or start) <= end
        and (_epoch(row.get("valid_to")) or end) >= start
    }


def _active() -> list[Stream]:
    ss = st.session_state
    return [
        Stream(kind, sid, ss[k.meta].get(sid, {})) for kind, k in _KINDS.items() for sid in ss[k.active]
    ]


def _names(streams: list[Stream]) -> dict[str, tuple[str, str]]:
    """``key -> (parameter, place)``; the source is added only where two would read the same."""
    seen = [(s.name, s.place) for s in streams]
    out = {
        s.key: (s.name, s.place if seen.count((s.name, s.place)) == 1 else f"{s.place}, {s.source}")
        for s in streams
    }
    labels = list(out.values())
    for s in streams:
        if labels.count(out[s.key]) > 1:
            out[s.key] = (s.name, f"{s.place}, {s.source}, {s.tag}")
    return out


def _picker_label(s: Stream) -> str:
    campaign = s.meta.get("campaign_name")
    return f"{s.name}, {s.place} ({s.source})" + (f", {campaign}" if campaign else "")


def _told_apart(labels: dict, longer: dict) -> dict:
    """``labels``, with the longer wording where two are the same. A dropdown hands back
    the text that was chosen, so equal labels would all mean the first of them."""
    seen = Counter(labels.values())
    return {k: longer[k] if seen[label] > 1 else label for k, label in labels.items()}


def _init_state() -> None:
    defaults: dict[str, Any] = {
        "explore_active_channels": [],
        "explore_channel_meta": {},
        "explore_channel_stats": {},
        "explore_active_series": [],
        "explore_series_meta": {},
        "explore_series_stats": {},
        "explore_plot_of": {},  # stream key -> plot
        "explore_color_of": {},  # stream key -> place in the palette
        "explore_hidden": set(),
        "explore_campaign_filter_id": None,
        "explore_start": date.today() - timedelta(days=30),
        "explore_end": date.today(),
        # Loaded over the window above; see _invalidate_data_cache.
        "explore_data": {},
        "explore_annotations": {},
        "explore_series_annotations": {},
        "explore_eq_events": {},
        "explore_ctx_events": {},
        "explore_load_errors": {},  # stream key -> what went wrong
        # The graph keeps the view and selection. A *_rev tells it that Python changed one.
        "explore_sel": None,  # {a, b, key, point, i}, plus obs for an image
        "explore_sel_rev": 0,
        "explore_window_rev": 0,
        "explore_focus_rev": 0,
        "explore_note": None,  # id of the open note
        "explore_shown": "stream",  # what Inspect is about: "stream" or "note"
        "explore_dock": True,
        "explore_panel": "Streams",
        "explore_back": None,  # (dock, panel) to return to after recording
        "explore_failed": [],  # stream keys a recording did not reach
        "explore_problem": None,
        "explore_toast": None,
        "explore_lookups": {},  # kinds, quality codes and pedigrees, once per session
        "explore_notes_shown": NOTES_SHOWN,
        "explore_thumbs": {},
        "explore_selected_images": [],
        "explore_image_open": None,
        "_img_click_t": None,
        "picker_campaign_id": None,
        "picker_location_id": None,
        "picker_parameter_id": None,
        "picker_equipment_id": None,
        "picker_vtype_id": None,
        "picker_search_text": "",
        "explore_inspect_trail": [],  # (anchor, stream id); the last one is shown
        "explore_provenance_cache": {},
        "explore_prov_tab": "Lineage",
        "explore_discovery_open": None,  # None = expanded when empty, collapsed once plotted
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


# A half-written recording survives closing the panel: Streamlit drops the value of a
# widget it did not draw, unless it is assigned again.
_KEPT = (
    "explore_panel", "explore_prov_tab", "explore_view", "rec_act", "rec_target", "rec_kind",
    "rec_when", "rec_start", "rec_end", "rec_pin", "rec_details", "rec_event_id", "qc_sel", "qc_scope",
)


def _keep_drafts() -> None:
    for key in _KEPT:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def _invalidate_export_cache() -> None:
    ss = st.session_state
    for key in (
        "explore_export_zip",
        "explore_export_count",
        "explore_export_warnings",
        "explore_export_signature",
    ):
        if isinstance(ss, dict):
            ss.pop(key, None)
        elif hasattr(ss, "__delitem__") and not hasattr(ss, "_mock_name"):
            if key in ss:
                del ss[key]
        elif key in getattr(ss, "__dict__", {}):
            del ss.__dict__[key]


def _invalidate_data_cache() -> None:
    for name in ("data", "annotations", "series_annotations", "eq_events", "ctx_events", "load_errors"):
        setattr(st.session_state, f"explore_{name}", {})
    _invalidate_export_cache()


def _bump(name: str) -> None:
    st.session_state[f"explore_{name}_rev"] += 1


def _lookup(key: Any, fetch) -> Any:
    """Vocabulary and pedigrees, asked for once per session. A failure is not kept."""
    cache = st.session_state.explore_lookups
    if key not in cache:
        cache[key] = fetch()
    return cache[key]


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------


def _tz() -> tzinfo:
    """The browser's zone: what the graph shows, so what the panel must say."""
    try:
        name = st.context.timezone
        return ZoneInfo(name) if name else _LOCAL_TZ
    except Exception:  # noqa: BLE001 - no browser (tests), or a zone this machine lacks
        return _LOCAL_TZ


def _when(t: float) -> str:
    return f"{datetime.fromtimestamp(t, _tz()):%Y-%m-%d %H:%M}"


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def _day(t: float) -> date:
    return datetime.fromtimestamp(t, _LOCAL_TZ).date()


def _window() -> list[float]:
    """What is loaded, in epoch seconds: whole days, both included."""
    ss = st.session_state
    return [
        datetime.combine(ss.explore_start, time.min, _LOCAL_TZ).timestamp(),
        datetime.combine(ss.explore_end, time.max, _LOCAL_TZ).timestamp(),
    ]


def _set_window(start: date, end: date, *, move: bool) -> None:
    """Load another window. ``move`` also takes the graph there; when the graph itself
    asked, it is already on its way."""
    st.session_state.explore_start, st.session_state.explore_end = start, end
    _invalidate_data_cache()
    if move:
        _bump("window")


def _on_period() -> None:
    if ask := st.session_state.period.window:
        _set_window(_day(ask["a"]), _day(ask["b"]), move=False)


def _stats(s: Stream) -> dict:
    return (_fetch_series_stats(s.sid) if s.kind == "s" else _fetch_channel_stats(s.sid, s.meta)) or {}


def _extent(s: Stream) -> tuple[float, float] | None:
    """First and last stored reading, or None when there is none (or it is unknown)."""
    stats = _stats(s)
    a, b = (_epoch(stats.get(k)) for k in ("min_timestamp", "max_timestamp"))
    return None if a is None or b is None else (a, b)


def _span(streams: list[Stream]) -> list[float] | None:
    ends = [e for s in streams if (e := _extent(s))]
    return [min(a for a, _ in ends), max(b for _, b in ends)] if ends else None


def _fetch_channel_stats(ch_id: int, meta: dict) -> dict | None:
    """Lazily fetch and cache stats for a channel. Returns None on failure."""
    cache = st.session_state.explore_channel_stats
    if ch_id not in cache:
        try:
            cache[ch_id] = get_channel_stats(ch_id)
        except APIError:
            cache[ch_id] = None
    return cache[ch_id]


def _stream_stats_span(stats: dict | None) -> tuple[str, str, tuple[str, str]]:
    """``(first, last, freshness mark)`` for a stream's cached stats.

    Freshness is the recording sheet's own fact, not a second colour code: the
    mark says what the last point is, and the label says it in words.
    """
    stats = stats or {}
    min_ts = stats.get("min_timestamp")
    max_ts = stats.get("max_timestamp")
    min_str = str(min_ts)[:10] if min_ts else "—"
    max_str = str(max_ts)[:10] if max_ts else "—"
    return min_str, max_str, age_state(max_ts)


# ---------------------------------------------------------------------------
# What is plotted
# ---------------------------------------------------------------------------


def _add(kind: str, node: dict, rerun: bool) -> bool:
    ss, k = st.session_state, _KINDS[kind]
    sid = node[k.id_field]
    if sid in ss[k.active]:
        return False
    first = not _active()
    ss[k.active].append(sid)
    ss[k.meta][sid] = node
    # The first stream may have nothing recent: show its last 30 days, not an empty graph.
    ends = _extent(Stream(kind, sid, node))
    if first and ends and ss.explore_campaign_filter_id is None:
        a, b = _window()
        if ends[1] < a or ends[0] > b:
            last = _day(ends[1])
            _set_window(last - timedelta(days=30), last, move=True)
    _invalidate_export_cache()
    if rerun:
        st.rerun()
    return True


def _add_channel_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Plot a sensor channel from its lookup row or provenance node. True if it was new."""
    return _add("ch", node, rerun)


def _add_series_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Plot a lab series from its lookup row or provenance node. True if it was new."""
    return _add("s", node, rerun)


def _add_node_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Plot a provenance node, whichever kind it is."""
    if node.get("kind") == "series":
        return _add_series_to_plot(node, rerun=rerun)
    return _add_channel_to_plot(node, rerun=rerun)


def _settle(pool: list[Stream]) -> list[Stream]:
    """Give every plotted stream its lookup row, a plot and a colour. A stream joins the
    plot of an earlier one with the same parameter and place, else it gets its own."""
    ss = st.session_state
    known = {s.key: s.meta for s in pool}
    plots, colors = ss.explore_plot_of, ss.explore_color_of
    for s in _active():
        if s.key in known:
            ss[_KINDS[s.kind].meta][s.sid] = known[s.key]
    streams = _active()
    for s in streams:
        if s.key not in plots:
            alike = [
                plots[o.key] for o in streams
                if o.key in plots and s.meta and (o.name, o.place) == (s.name, s.place)
            ]
            plots[s.key] = alike[0] if alike else max(plots.values(), default=0) + 1
        if s.key not in colors:
            colors[s.key] = next(i for i in range(len(streams) + 1) if i not in colors.values())
    return streams


def _remove(s: Stream) -> None:
    ss, k = st.session_state, _KINDS[s.kind]
    ss[k.active].remove(s.sid)
    for store, key in (
        (ss[k.meta], s.sid), (ss[k.stats], s.sid), (ss.explore_plot_of, s.key),
        (ss.explore_color_of, s.key), (ss.explore_load_errors, s.key),
    ):
        store.pop(key, None)
    ss.explore_hidden.discard(s.key)
    if ss.explore_sel and ss.explore_sel["key"] == s.key:
        _select(None)
    _invalidate_export_cache()


def _move(s: Stream) -> None:
    plots = st.session_state.explore_plot_of
    to = st.session_state[f"move_{s.slug}"]
    plots[s.key] = max(plots.values()) + 1 if to == "own" else to


def _hide(s: Stream) -> None:
    st.session_state.explore_hidden ^= {s.key}


def _points(s: Stream) -> Points | None:
    """The stream's readings, or None with the reason in ``explore_load_errors``."""
    errors = st.session_state.explore_load_errors
    if s.key in errors:
        return None
    try:
        return load_points(s.trace)
    except APIError as exc:
        errors[s.key] = explain(exc, action="loaded")
        return None


# ---------------------------------------------------------------------------
# What the graph and the panel ask for
# ---------------------------------------------------------------------------


def _take(sel: dict | None) -> None:
    """Hold a selection, and set the form to it. Another stream means another question, so
    only then are the target and the kind asked again."""
    ss = st.session_state
    old, ss.explore_sel = ss.explore_sel, dict(sel) if sel else None
    ss.explore_failed, ss.explore_problem = [], None
    ss.pop("qc_confirm", None)
    if not sel:
        return
    if not old or old["key"] != sel["key"]:
        for key in ("rec_target", "rec_kind", "rec_event_id"):
            ss.pop(key, None)
    if not old or old["point"] != sel["point"] or "rec_when" not in ss:
        ss.rec_when = "Moment" if sel["point"] else "Range"
    for key, t in (("rec_start", sel["a"]), ("rec_end", sel["b"])):
        ss[key] = datetime.fromtimestamp(t, _tz()).replace(tzinfo=None, second=0, microsecond=0)


def _select(sel: dict | None) -> None:
    """Change the selection from Python; the graph follows."""
    _take(sel)
    _bump("sel")


def _on_time(end: str, key: str) -> None:
    """A date was typed: the graph shows the period the form now holds."""
    ss = st.session_state
    if ss[key] is None:
        return
    ss.explore_sel[end] = ss[key].replace(tzinfo=_tz()).timestamp()
    ss.explore_sel.update(point=False, i=None, obs=None)
    ss.pop("qc_confirm", None)
    _bump("sel")


def _on_selection() -> None:
    _take(st.session_state.canvas.selection)


def _open_record(sel: dict, *, from_graph: bool = False) -> None:
    ss = st.session_state
    if not ss.explore_dock or ss.explore_panel != "Record":
        ss.explore_back = (ss.explore_dock, ss.explore_panel)
    ss.explore_dock, ss.explore_panel, ss.rec_act = True, "Record", "Annotate"
    _take(sel) if from_graph else _select(sel)


def _on_annotate() -> None:
    if sel := st.session_state.canvas.annotate:
        _open_record(sel, from_graph=True)


def _on_active() -> None:
    ss = st.session_state
    ss.explore_note = (ss.canvas.active or {}).get("id")
    if ss.explore_note:
        ss.explore_shown = "note"


def _on_details() -> None:
    ss = st.session_state
    if note := ss.canvas.details:
        ss.explore_note, ss.explore_shown = note, "note"
        ss.explore_dock, ss.explore_panel = True, "Inspect"


def _open_note(note: str | None) -> None:
    ss = st.session_state
    ss.explore_note, ss.explore_shown = note, "note"
    _bump("focus")


def _on_panel() -> None:
    st.session_state.explore_back = None


def _toggle_dock() -> None:
    st.session_state.explore_dock = not st.session_state.explore_dock


def _discovery_is_open(streams: list[Stream]) -> bool:
    explicit = st.session_state.get("explore_discovery_open")
    if explicit is not None:
        return bool(explicit)
    return not streams


def _toggle_discovery(streams: list[Stream]) -> None:
    st.session_state.explore_discovery_open = not _discovery_is_open(streams)


def _after_saving(done: str) -> None:
    """Clear the form and put the panel back the way it was before Annotate."""
    ss = st.session_state
    ss.explore_toast = done
    _select(None)
    for key in (
        "rec_target", "rec_kind", "rec_when", "rec_details", "rec_pin", "rec_event_id",
        "qc_sel", "qc_scope",
    ):
        ss.pop(key, None)
    if ss.explore_back:
        ss.explore_dock, ss.explore_panel = ss.explore_back
        ss.explore_back = None
    _invalidate_export_cache()


def _inspect_stream(kind: str, stream_id: int) -> None:
    """Show a stream's provenance. The trail is independent of what is plotted, so
    removing a stream never breaks it."""
    trail = st.session_state.explore_inspect_trail
    if not trail or trail[-1] != (kind, stream_id):
        trail.append((kind, stream_id))
    st.rerun()


def _look(s: Stream) -> None:
    ss = st.session_state
    ss.explore_inspect_trail = [s.trace]
    ss.explore_shown, ss.explore_panel = "stream", "Inspect"


# ---------------------------------------------------------------------------
# Small pieces of the panel
# ---------------------------------------------------------------------------


def _md(text: object) -> str:
    """Text from the database, safe inside a Markdown label."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|:$~])", r"\\\1", str(text))


def _short(text: str, n: int = 34) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _facts(rows: list[tuple], head: tuple | None = None) -> None:
    def line(cells, cell="td"):
        return "<tr>" + "".join(f"<{cell}>{html.escape(str(c))}</{cell}>" for c in cells) + "</tr>"

    st.html(
        '<table class="facts">' + (line(head, "th") if head else "") + "".join(map(line, rows)) + "</table>"
    )


def _color(s: Stream) -> tuple[str, bool]:
    """Its colour, and whether its line is dashed because the palette has come round."""
    i = st.session_state.explore_color_of[s.key]
    return theme.SERIES[i % len(theme.SERIES)], i >= len(theme.SERIES)


# ---------------------------------------------------------------------------
# Panel: streams
# ---------------------------------------------------------------------------

_SEARCHED = ("sampling_point_label", "parameter_name", "equipment_identifier", "tag_name")
_FACETS = {  # widget key -> (label, applied filter, id column, name column)
    "upicker_campaign": ("Campaign", "picker_campaign_id", "campaign_id", "campaign_name"),
    "upicker_parameter": ("Parameter", "picker_parameter_id", "parameter_id", "parameter_name"),
    "upicker_location": ("Location", "picker_location_id", "sampling_point_id", "sampling_point_label"),
    "upicker_equipment": ("Equipment", "picker_equipment_id", "equipment_id", "equipment_identifier"),
}


def _campaigns_of(item: dict) -> list[tuple[int, str | None]]:
    """A deployment trace is of one campaign; a lab series is used by any number."""
    if "campaigns" in item:
        return [(c["campaign_id"], c["name"]) for c in item["campaigns"]]
    return [(item["campaign_id"], item.get("campaign_name"))] if item.get("campaign_id") else []


def _build_picker_opts(
    deployment_traces: list[dict], series_list: list[dict]
) -> tuple[dict[str, int | None], ...]:
    """The campaign, location, parameter and equipment choices these streams offer."""

    def options(every: str, id_field: str, name_field: str) -> dict[str, int | None]:
        found: dict[str, int | None] = {every: None}
        for item in [*deployment_traces, *series_list]:
            value = item.get(id_field)
            if value and value not in found.values():
                found[item.get(name_field) or str(value)] = value
        return found

    campaigns: dict[str, int | None] = {"(all campaigns)": None}
    for item in [*deployment_traces, *series_list]:
        for campaign_id, name in _campaigns_of(item):
            if campaign_id not in campaigns.values():
                campaigns[name or str(campaign_id)] = campaign_id

    return (
        campaigns,
        options("(all locations)", "sampling_point_id", "sampling_point_label"),
        options("(all parameters)", "parameter_id", "parameter_name"),
        options("(all equipment)", "equipment_id", "equipment_identifier"),
    )


def _apply_picker_filters(
    deployment_traces: list[dict],
    series_list: list[dict],
    campaign_id: int | None,
    location_id: int | None,
    parameter_id: int | None,
    equipment_id: int | None,
    vtype_id: int | None,
    search_text: str,
) -> tuple[list[dict], list[dict]]:
    """Filter both lists by the chosen facets and the text search."""
    needle = search_text.strip().lower()
    wanted = {
        "sampling_point_id": location_id,
        "parameter_id": parameter_id, "value_kind_id": vtype_id,
    }

    def keep(item: dict, **more: int | None) -> bool:
        if any(v is not None and item.get(k) != v for k, v in {**wanted, **more}.items()):
            return False
        campaigns = _campaigns_of(item)
        if campaign_id is not None and campaign_id not in (c for c, _ in campaigns):
            return False
        words = [str(item.get(k) or "") for k in _SEARCHED] + [name or "" for _, name in campaigns]
        return needle in " ".join(words).lower()

    return (
        [d for d in deployment_traces if keep(d, equipment_id=equipment_id)],
        [s for s in series_list if keep(s)],
    )


def _scope_to_campaign(
    deployment_traces: list[dict],
    series_list: list[dict],
    campaign_id: int | None,
) -> tuple[list[dict], list[dict]]:
    """Restrict the pickable sensor traces + lab series to one campaign. With the
    source lists scoped, the picker can only add that campaign's streams, so the
    plot and the export stay within the campaign (its time window is snapped
    separately)."""
    if campaign_id is None:
        return deployment_traces, series_list
    return (
        [d for d in deployment_traces if d.get("campaign_id") == campaign_id],
        [s for s in series_list if campaign_id in (c for c, _ in _campaigns_of(s))],
    )


def _picker_apply(options: dict[str, dict[str, int | None]]) -> None:
    ss = st.session_state
    ss.picker_search_text = ss.upicker_search or ""
    ss.picker_vtype_id = _VALUE_TYPE_OPTIONS[ss.upicker_vtype]
    for key, (_label, applied, _id, _name) in _FACETS.items():
        ss[applied] = options[key][ss[key]]


def _picker_clear() -> None:
    ss = st.session_state
    ss.picker_search_text, ss.picker_vtype_id = "", None
    for key in ("upicker_search", "upicker_vtype", *_FACETS):
        ss.pop(key, None)
    for _label, applied, _id, _name in _FACETS.values():
        ss[applied] = None


def _on_pick(matches: dict[str, Stream]) -> None:
    ss = st.session_state
    if s := matches.get(ss.upicker_trace_select):
        add = _add_channel_to_plot if s.kind == "ch" else _add_series_to_plot
        add(s.meta, rerun=False)
    ss.upicker_trace_select = None


def _render_picker(traces: list[dict], series: list[dict]) -> None:
    """One box to find and add a stream by typing, and its filters behind a button."""
    ss = st.session_state
    applied = [ss[a] for _l, a, _i, _n in _FACETS.values()]
    campaign, parameter, location, equipment = applied
    n_filters = sum(v is not None for v in [*applied, ss.picker_vtype_id]) + bool(ss.picker_search_text)
    kept = _apply_picker_filters(
        traces, series, campaign, location, parameter, equipment,
        ss.picker_vtype_id, ss.picker_search_text,
    )
    plotted = {s.key for s in _active()}
    found = [*_streams("ch", kept[0]), *_streams("s", kept[1])]
    matches = {s.key: s for s in sorted(found, key=_picker_label) if s.key not in plotted}
    labels = {k: _picker_label(s) for k, s in matches.items()}
    labels = _told_apart(labels, {k: f"{labels[k]}, {s.tag}" for k, s in matches.items()})

    with st.container(key="picker", horizontal=True):
        st.selectbox(
            "Add a stream", [None, *matches], key="upicker_trace_select", label_visibility="collapsed", placeholder="Add a stream",
            on_change=_on_pick, args=(matches,), disabled=not matches,
            format_func=lambda k: labels[k] if k else "Add a stream",
            help="Type part of a place, parameter, tag or campaign.",
        )
        with st.popover(f"Filter ({n_filters})" if n_filters else "Filter", width="content"):
            opts: dict[str, dict[str, int | None]] = dict(zip(
                ("upicker_campaign", "upicker_location", "upicker_parameter", "upicker_equipment"),
                _build_picker_opts(traces, series),
            ))
            with st.form("picker_filters", border=False):
                st.text_input(
                    "Search", value=ss.picker_search_text, key="upicker_search",
                    placeholder="location, parameter, equipment or campaign…",
                    help="Keeps a stream when the text is in its campaign, location, parameter, "
                         "equipment or tag.",
                )
                for key, (label, current, _id, _name) in _FACETS.items():
                    values = list(opts[key].values())
                    st.selectbox(
                        label, list(opts[key]), key=key,
                        index=values.index(ss[current]) if ss[current] in values else 0,
                        help="Lab series have no equipment and stay listed." if label == "Equipment" else None,
                    )
                st.selectbox(
                    "Type", list(_VALUE_TYPE_OPTIONS), key="upicker_vtype",
                    index=list(_VALUE_TYPE_OPTIONS.values()).index(ss.picker_vtype_id),
                    help=describe("Channel", "value_kind_id"),
                )
                st.form_submit_button("Apply filters", on_click=_picker_apply, args=(opts,))
            st.button("Clear filters", key="picker_clear", on_click=_picker_clear)
    if not found:
        st.caption(
            "No streams match these filters. Widen them, or clear them, and try again."
            if n_filters else "There are no streams to add here."
        )
    elif n_filters:
        st.caption(f"{len(found)} stream(s) match the filters")


def _render_row(s: Stream, streams: list[Stream], names: dict[str, tuple[str, str]]) -> None:
    """One plotted stream: its colour, name, state, and what can be done to it."""
    ss = st.session_state
    name, place = names[s.key]
    ends, window = _extent(s), _window()
    hidden = s.key in ss.explore_hidden
    failed = s.key in ss.explore_load_errors
    if failed:
        state = "couldn't be loaded"
    elif hidden:
        state = "hidden"
    elif not ends:
        state = "no data"
    elif ends[1] < window[0] or ends[0] > window[1]:
        state = f"none in this period, last {_when(ends[1])[:10]}"
    else:
        state = f"last {_when(ends[1])[:10]}"
    with st.container(key=f"row_{s.slug}", horizontal=True):
        color, dash = _color(s)
        look = "lab" if s.kind == "s" else "dash" if dash else ""
        st.html(f'<i class="swatch {look}" style="--c:{color}"></i>', width="content")
        st.button(
            f"{_md(_short(name))}  \n:gray[{_md(_short(place, 40))}, {_md(state)}]",
            key=f"look_{s.slug}", type="tertiary", on_click=_look, args=(s,),
            help=f"Inspect {_md(name)}, {_md(place)}",
        )
        if failed:
            st.button(
                "Try again", key=f"retry_{s.slug}", width="content",
                on_click=ss.explore_load_errors.pop, args=(s.key, None),
                help=ss.explore_load_errors[s.key],
            )
        with st.popover(
            f"Options for {_md(_short(f'{name}, {place}'))}", icon=":material/more_horiz:",
            type="tertiary", width="content",
        ):
            if s.shape == VALUE_TYPE_SCALAR:
                _render_move(s, streams, names)
                st.button("Show" if hidden else "Hide", key=f"hide_{s.slug}", on_click=_hide, args=(s,))
            st.button("Remove", key=f"rm_{s.slug}", on_click=_remove, args=(s,))


def _render_move(s: Stream, streams: list[Stream], names: dict[str, tuple[str, str]]) -> None:
    plots = st.session_state.explore_plot_of
    others: dict[int, list[Stream]] = {}
    for o in streams:
        if o.key != s.key and o.shape == VALUE_TYPE_SCALAR:
            others.setdefault(plots[o.key], []).append(o)
    shared = plots[s.key] in others
    choices: list = (["own"] if shared else []) + [p for p in others if p != plots[s.key]]
    if not choices:
        return
    labels = _told_apart(
        {p: "With " + _short(" and ".join(o.name for o in group)) for p, group in others.items()},
        {p: "With " + " and ".join(", ".join(names[o.key]) for o in group) for p, group in others.items()},
    )
    labels |= {None: "Another plot", "own": "Its own plot"}
    key = f"move_{s.slug}"
    st.session_state[key] = None
    st.selectbox(
        "Move to", [None, *choices], key=key, on_change=_move, args=(s,),
        format_func=lambda p: labels[p],
        help="Streams in one plot share its height, with an axis for each unit.",
    )


def _render_notes(notes: list[dict]) -> None:
    ss = st.session_state
    if not notes and not _active():
        return
    st.markdown(f"#### Annotations and events :gray[{len(notes)}]")
    if not notes:
        st.caption("None in this period. Drag across the graph, then choose Annotate.")
    for n in notes[::-1][: ss.explore_notes_shown]:
        body = f"  \n{_md(_short(n['title'], 120))}" if n["title"] else ""
        chosen = ss.explore_note == n["id"]
        st.button(
            f"**{_md(n['kind'])}**  :gray[{_md(_when(n['a']))}]{body}", key=f"note_{n['id']}",
            type="primary" if chosen else "secondary",
            on_click=_open_note, args=(None if chosen else n["id"],),
        )
        if chosen and n.get("is_annotation"):
            _render_annotation_controls(n, key_prefix="note_list")
    if (more := len(notes) - ss.explore_notes_shown) > 0:
        st.button(
            f"Show {min(NOTES_SHOWN, more)} more", type="tertiary",
            on_click=ss.update, args=({"explore_notes_shown": ss.explore_notes_shown + NOTES_SHOWN},),
        )


# ---------------------------------------------------------------------------
# Panel: record
#
# The target chooses the vocabulary and the table. A verdict on the data is an annotation,
# one row per stream; something that happened in the plant is an event, one row on exactly
# one thing (ADR-0006, ADR-0007).
# ---------------------------------------------------------------------------


def _stream_label(ped: dict) -> str:
    parts = [ped.get("label") or f"Stream {ped['stream_id']}", ped.get("parameter")]
    return " · ".join(str(p) for p in parts if p)


def _shared_rungs(
    rung_sets: list[dict[str, tuple[int, str]]],
) -> dict[str, tuple[int, str]]:
    """The rungs every set agrees on, id included. A cause is one row on one
    thing, so a rung two selections disagree about is a rung neither can be
    blamed for — it is simply not offered."""
    if not rung_sets:
        return {}
    shared = dict(rung_sets[0])
    for other in rung_sets[1:]:
        shared = {k: v for k, v in shared.items() if other.get(k, (None, ""))[0] == v[0]}
    return shared


def _pedigree_rungs(ped: dict) -> dict[str, tuple[int, str]]:
    """Every arc target a stream's pedigree can name, as arc FK → (id, label).

    Deployment-bound rungs are intersected across the window's segments: a stream
    that was moved mid-selection has no single equipment the recording is about.
    """
    rungs: dict[str, tuple[int, str]] = {}
    if ped.get("kind") == "sensor":
        rungs["channel_id"] = (ped["stream_id"], _stream_label(ped))
    for key in ("signal_interface", "data_acquisition_system"):
        node = ped.get(key)
        if node:
            rungs[f"{key}_id"] = (node["id"], node.get("name") or f"#{node['id']}")

    seg_rungs = []
    for seg in ped.get("deployments") or []:
        one: dict[str, tuple[int, str]] = {}
        if seg.get("equipment_id"):
            one["equipment_id"] = (
                seg["equipment_id"],
                seg.get("equipment_identifier") or f"#{seg['equipment_id']}",
            )
        for arc, node, name_key in (
            ("sampling_point_id", seg.get("sampling_location"), "name"),
            ("process_unit_id", seg.get("process_unit"), "tag"),
            ("site_id", seg.get("site"), "name"),
            ("campaign_id", seg.get("campaign"), "name"),
        ):
            if node and node.get(arc):
                one[arc] = (
                    node[arc],
                    node.get(name_key) or node.get("name") or f"#{node[arc]}",
                )
        seg_rungs.append(one)
    rungs.update(_shared_rungs(seg_rungs))
    return rungs


def _targets(s: Stream, streams: list[Stream], sel: dict) -> dict[str, tuple[str, list[Stream] | None, int | None]]:
    """What the recording can be about: ``choice -> (label, streams, id of the thing)``."""
    ss = st.session_state
    names = _names(_active())
    drawn = [o for o in streams if o.shape == VALUE_TYPE_SCALAR and o.key not in ss.explore_hidden]
    pane = [o for o in drawn if ss.explore_plot_of[o.key] == ss.explore_plot_of[s.key]]
    out: dict[str, tuple[str, list[Stream] | None, int | None]] = {
        "stream": (", ".join(names[s.key]), [s], None)
    }
    if s in drawn and len(pane) > 1:
        out["plot"] = (f"All {len(pane)} streams in this plot", pane, None)
    if s in drawn and len(drawn) > len(pane):
        out["graph"] = (f"All {len(drawn)} streams on the graph", drawn, None)
    if failed := [o for o in streams if o.key in ss.explore_failed]:
        out["failed"] = (f"The {len(failed)} that failed", failed, None)
    a, b = _iso(sel["a"]), _iso(sel["b"])
    try:
        ped = _lookup(("pedigree", s.sid, a, b), lambda: get_stream_pedigree(s.sid, start=a, end=b))
    except APIError as exc:
        st.caption(f"Only the data can be annotated for now. {explain(exc, action='loaded')}")
        return out
    rungs = _pedigree_rungs(ped)
    for arc, hint in _RUNG_HINTS.items():
        if arc in rungs:
            out[arc] = (f"{rungs[arc][1]} · {hint}", None, rungs[arc][0])
    return out


def _observation(s: Stream, sel: dict) -> int | None:
    """The one observation a single-point selection is about."""
    if not sel.get("point"):
        return None
    if sel.get("obs") is not None:
        return sel["obs"]
    i, points = sel.get("i"), _points(s)
    return points.obs[i] if points and i is not None and i < len(points.obs) else None


_EVENT_DROPDOWN_LIMIT = 30


def _load_operational_events() -> list[dict]:
    """Load operational events for optional annotation linking; falls back cleanly on API error."""
    cache = st.session_state.explore_lookups
    if "operational_events" not in cache:
        try:
            cache["operational_events"] = list_events()
        except APIError:
            return []
    return cache["operational_events"]


def _event_target_name(
    ev: dict,
    target_names: dict[str, dict[int, str]] | None = None,
) -> str:
    """Resolve a human-readable target name for an event without exposing raw database IDs."""
    for attr in (
        "equipment_identifier",
        "equipment_name",
        "sampling_point_name",
        "sampling_point_label",
        "site_name",
        "campaign_name",
        "target_name",
    ):
        val = ev.get(attr)
        if val and str(val).strip():
            return str(val).strip()
    names = target_names
    if names is None:
        lookups = getattr(st.session_state, "explore_lookups", None)
        if isinstance(lookups, dict):
            names = lookups.get("event_target_names")
    if isinstance(names, dict):
        for attr, bucket in (
            ("equipment_id", "equipment"),
            ("sampling_point_id", "sampling_point"),
            ("channel_id", "channel"),
            ("campaign_id", "campaign"),
        ):
            raw_id = ev.get(attr)
            if raw_id is not None:
                found = names.get(bucket, {}).get(int(raw_id))
                if found:
                    return found
    return ""


def _format_event_time(raw: Any, tz: tzinfo) -> str:
    if raw in (None, ""):
        return ""
    if isinstance(raw, datetime):
        dt = raw
    else:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return str(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_local = dt.astimezone(tz)
    tz_label = dt_local.tzname() or ""
    suffix = f" {tz_label}" if tz_label else ""
    return f"{dt_local:%b %d %H:%M}{suffix}"


def _format_event_option(
    ev: dict,
    *,
    tz: tzinfo | None = None,
    target_names: dict[str, dict[int, str]] | None = None,
) -> str:
    """Human-readable label for an operational event without raw database IDs."""
    kind = ev.get("event_kind_name") or "Operational event"
    target = _event_target_name(ev, target_names)
    when = _format_event_time(ev.get("start_datetime"), tz or _tz()) if ev.get("start_datetime") else ""
    notes = _short(str(ev.get("notes") or "").strip(), 40)
    parts = [p for p in (kind, target, when) if p]
    base = " · ".join(parts)
    return f"{base} — {notes}" if notes else base


def _ordered_operational_events(
    events: list[dict],
    *,
    stream: Stream | None = None,
    current_event_id: int | None = None,
    limit: int = _EVENT_DROPDOWN_LIMIT,
) -> list[dict]:
    """Order events matching the targeted stream first and cap the dropdown list."""
    valid = [ev for ev in events if ev.get("event_id") is not None]
    if not valid:
        return []

    eq_ids: set[int] = set()
    sp_ids: set[int] = set()
    ch_id: int | None = None
    if stream is not None:
        if stream.kind == "ch":
            ch_id = stream.sid
        if stream.meta.get("equipment_id") is not None:
            eq_ids.add(int(stream.meta["equipment_id"]))
        if stream.meta.get("sampling_point_id") is not None:
            sp_ids.add(int(stream.meta["sampling_point_id"]))
        for dep in stream.meta.get("deployments") or ():
            if dep.get("equipment_id") is not None:
                eq_ids.add(int(dep["equipment_id"]))
            if dep.get("sampling_point_id") is not None:
                sp_ids.add(int(dep["sampling_point_id"]))

    def _matches_stream(ev: dict) -> bool:
        if ch_id is not None and ev.get("channel_id") == ch_id:
            return True
        if eq_ids and ev.get("equipment_id") in eq_ids:
            return True
        if sp_ids and ev.get("sampling_point_id") in sp_ids:
            return True
        return False

    matching = [ev for ev in valid if _matches_stream(ev)]
    others = [ev for ev in valid if not _matches_stream(ev)]
    ordered = [*matching, *others]
    selected = ordered[:limit]
    if current_event_id is not None and all(ev["event_id"] != current_event_id for ev in selected):
        current = next((ev for ev in ordered if ev["event_id"] == current_event_id), None)
        if current is not None:
            selected = [*selected, current]
    return selected


def _save(where: str, streams: list[Stream] | None, arc: tuple[str, int] | None, kind_id: int, obs: int | None) -> None:
    ss = st.session_state
    sel, when, kind = ss.explore_sel, ss.rec_when, ss.rec_kind
    start, end = _iso(sel["a"]), _iso(sel["b"]) if when == "Range" else None
    details = (ss.get("rec_details") or "").strip() or None
    if arc:
        try:
            made = create_event({
                "event_kind_id": kind_id, "start_datetime": start, "end_datetime": end,
                "is_instantaneous": when == "Moment", "notes": details, arc[0]: arc[1],
            })
        except APIError as exc:
            ss.explore_problem = explain(exc, action="recorded")
            return
        ss.explore_ctx_events, ss.explore_eq_events = {}, {}
        ss.explore_lookups.pop("operational_events", None)
        if made and made.get("event_id"):
            _open_note(f"e{made['event_id']}")
        _after_saving(f"{kind} recorded on {where}")
        return

    payload: dict[str, Any] = {
        "annotation_type": kind_id, "start_time": start, "end_time": end, "comment": details,
    }
    if obs is not None:
        payload["observation_id"] = obs
    if (linked_event_id := ss.get("rec_event_id")) is not None:
        payload["event_id"] = linked_event_id
    saved: list[str] = []
    failed: dict[str, str] = {}
    names = _names(_active())
    for s in streams or []:
        try:
            made = create_annotation(stream_id=s.sid, data=payload, anchor_kind=s.trace[0])
        except APIError as exc:
            failed[s.key] = (
                f"the point you clicked (#{obs}) is not part of this series. Try refreshing the graph."
                if exc.status_code == 422 and obs is not None else explain(exc, action="recorded")
            )
            continue
        saved.append(", ".join(names[s.key]))
        cache = ss.explore_series_annotations if s.kind == "s" else ss.explore_annotations
        cache.pop(s.sid, None)
        if made and made.get("annotation_id"):
            _open_note(f"a{made['annotation_id']}")
    if failed:
        lines = [f"- {_md(', '.join(names[k]))}: {why}" for k, why in failed.items()]
        head = f"Recorded on {_md('; '.join(saved))}. Not on:" if saved else "Some recordings failed:"
        ss.explore_problem = "\n".join([head, *lines])
        ss.explore_failed = list(failed)
        if saved:
            ss.rec_target = "failed"
            _invalidate_export_cache()
        return
    _after_saving(f"{kind} recorded on {saved[0] if len(saved) == 1 else f'{len(saved)} streams'}")


def _render_times(ranged: bool) -> None:
    limits = {"min_value": datetime(1970, 1, 2), "max_value": datetime(2100, 1, 1), "step": 60}
    st.datetime_input("From" if ranged else "At", key="rec_start", on_change=_on_time, args=("a", "rec_start"), **limits)
    if ranged:
        st.datetime_input("To", key="rec_end", on_change=_on_time, args=("b", "rec_end"), **limits)


def _render_record_panel(streams: list[Stream]) -> None:
    ss = st.session_state
    sel = ss.explore_sel
    s = next((o for o in streams if sel and o.key == sel["key"]), None)
    if not s:
        st.markdown("#### Choose a period")
        st.caption(
            "Drag across the graph, or click a single reading." if streams else "Plot a stream first."
        )
        if ss.get("rec_details"):
            st.caption("Your unsaved text is kept.")
        return
    act = st.segmented_control(
        "What to do", ["Annotate", "Change quality code"], key="rec_act", required=True,
        default=None if "rec_act" in ss else "Annotate", label_visibility="collapsed",
    )
    (_render_quality_form if act == "Change quality code" else _render_annotate_form)(s, streams, sel)


def _render_annotate_form(s: Stream, streams: list[Stream], sel: dict) -> None:
    ss = st.session_state
    try:
        verdicts = _lookup("verdicts", list_annotation_kinds)
        causes = _lookup("causes", list_event_kinds)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    targets = _targets(s, streams, sel)
    if ss.get("rec_target") not in targets:
        ss.pop("rec_target", None)
    choice = st.selectbox(
        "What did this happen to?", list(targets), format_func=lambda t: targets[t][0],
        key="rec_target",
        help="The stream if the data is what's wrong. Otherwise the thing in the plant it happened to.",
    )
    label, chosen, arc_id = targets[choice]
    on_data = chosen is not None
    ids = {k["name"]: k["id" if on_data else "event_kind_id"] for k in (verdicts if on_data else causes)}
    about = {k["name"]: k.get("description") for k in (verdicts if on_data else causes)}
    if ss.get("rec_kind") not in ids:
        ss.pop("rec_kind", None)
    with st.container(key="kindbox"):
        if on_data:
            kind = st.pills("What's wrong with the data?", list(ids), key="rec_kind")
            if about.get(kind):
                st.caption(about[kind])
        else:
            kind = st.selectbox(
                "What happened to it?", [None, *ids], key="rec_kind", help="Recorded as an event on that thing.",
                format_func=lambda n: f"{n} — {about[n]}" if about.get(n) else n or NONE_LABEL,
            )
    # An annotation with no end is stored the same whether it is a moment or still going.
    whens = ["Range", "Moment"] if on_data else ["Range", "Moment", "Still going"]
    if ss.get("rec_when") not in whens:
        ss.rec_when = "Moment" if sel["point"] else "Range"
    when = st.segmented_control("When", whens, key="rec_when", required=True)
    _render_times(when == "Range")
    obs = _observation(s, sel) if choice == "stream" and when == "Moment" else None
    if obs is not None and not st.checkbox(
        f"Only the point I clicked (#{obs})", value=True, key="rec_pin",
        help="Ties the annotation to this exact observation, not to everything at that time.",
    ):
        obs = None
    if on_data:
        op_events = _ordered_operational_events(_load_operational_events(), stream=s)
        event_by_id = {ev["event_id"]: ev for ev in op_events}
        if ss.get("rec_event_id") not in event_by_id:
            ss.pop("rec_event_id", None)
        st.selectbox(
            "Linked operational event (optional)",
            [None, *event_by_id],
            key="rec_event_id",
            format_func=lambda eid: NONE_LABEL if eid is None else _format_event_option(event_by_id[eid]),
            help="Optionally tie this annotation to the operational event that caused it.",
        )
    st.text_area("Details", key="rec_details", height=72, placeholder="Membrane fouled, cleaned with 5% HCl",
                 help="Optional. Anyone reading this stream sees it.")
    backwards = when == "Range" and sel["b"] < sel["a"]
    if backwards:
        st.caption("The end is before the start.")
    st.button(
        "Record", type="primary", key="rec_save", disabled=not kind or backwards, on_click=_save,
        args=(label.split(" · ")[0], chosen, None if on_data else (choice, arc_id), ids.get(kind), obs),
        help=None if kind else "Choose a kind first",
    )
    if ss.explore_problem:
        st.error(ss.explore_problem)
    _render_readings(chosen or [s], sel)


def _render_readings(streams: list[Stream], sel: dict) -> None:
    """What the selected period holds, before anything is written about it."""
    names = _names(_active())
    rows, tables, left = [], [], READINGS_SHOWN
    for s in streams:
        points = _points(s) if s.shape == VALUE_TYPE_SCALAR else None
        if points is None:
            continue
        cut = points.between(sel["a"], sel["b"])
        if sel["point"] and sel.get("i") is not None and s.key == sel["key"]:
            cut = slice(sel["i"], sel["i"] + 1)
        n = cut.stop - cut.start
        v = points.v[cut]
        v = v[~np.isnan(v)]
        if len(v):
            rows.append((_short(names[s.key][0], 14), *(f"{x:.3g}" for x in (v.min(), v.mean(), v.max())), f"{n:,}"))
        cut = slice(cut.start, min(cut.stop, cut.start + left))
        left -= max(0, cut.stop - cut.start)
        if cut.stop > cut.start:
            tables.append(pd.DataFrame({
                "Stream": s.tag, "Time": [_when(t) for t in points.t[cut]], "Value": points.v[cut],
                "Quality": points.q[cut], "Observation": points.obs[cut],
            }))
    if rows:
        _facts(rows, ("In this period", "Min", "Mean", "Max", "Points"))
    if tables:
        with st.expander("Readings"):
            if left <= 0:
                st.caption(f"The first {READINGS_SHOWN:,}. Export has them all.")
            st.dataframe(pd.concat(tables), hide_index=True, height=240)


def _rewrite(streams: list[Stream], code: dict) -> None:
    ss = st.session_state
    sel, updated, failed = ss.explore_sel, 0, []
    for s in streams:
        try:
            result = bulk_set_quality_code(
                channel_id=s.sid, start_time=_iso(sel["a"]), end_time=_iso(sel["b"]),
                quality_code_id=code["quality_code_id"],
            )
        except APIError as exc:
            failed.append(f"- {s.tag}: {explain(exc, action='rewritten')}")
            continue
        updated += result.get("updated_count", 0)
        for key in [k for k in ss.explore_data if k[:3] == ("points", *s.trace)]:
            del ss.explore_data[key]
        _invalidate_export_cache()
    if failed:
        ss.pop("qc_confirm", None)
        head = f"{updated:,} readings rewritten, but some streams failed:" if updated else "Some streams failed:"
        ss.explore_problem = "\n".join([head, *failed])
        return
    ss.pop("qc_confirm", None)
    _after_saving(f"{updated:,} readings are now {code['name']}")


def _render_quality_form(s: Stream, streams: list[Stream], sel: dict) -> None:
    """Rewrites the stored code of every reading in the period. An edit to the data, not a
    note about it, so what will change is stated first and has to be confirmed."""
    ss = st.session_state
    if s.kind != "ch" or s.shape != VALUE_TYPE_SCALAR:
        st.caption("Only the readings of a sensor stream carry a quality code that can be rewritten.")
        return
    try:
        codes = {q["quality_code_id"]: q for q in list_quality_codes()}
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    unsure = {"on_change": ss.pop, "args": ("qc_confirm", None)}
    pane = [
        o for o in streams
        if o.kind == "ch" and o.shape == VALUE_TYPE_SCALAR and o.key not in ss.explore_hidden
        and ss.explore_plot_of[o.key] == ss.explore_plot_of[s.key]
    ]
    chosen = [s]
    if len(pane) > 1:
        scopes = ["This stream", f"All {len(pane)} sensors in this plot"]
        if ss.get("qc_scope") not in scopes:
            ss.pop("qc_scope", None)
        chosen = pane if st.selectbox("Which readings?", scopes, key="qc_scope", **unsure) == scopes[1] else [s]
    code = st.selectbox(
        "New quality code", [None, *codes], key="qc_sel",
        format_func=lambda c: f"{codes[c]['name']} ({'usable' if codes[c].get('is_usable') else 'not usable'})"
        if c is not None else NONE_LABEL,
        help=describe("Value", "QualityCode"), **unsure,
    )
    _render_times(ranged=True)
    names = _names(_active())
    count = 0
    for o in chosen:
        if points := _points(o):
            cut = points.between(sel["a"], sel["b"])
            count += max(0, cut.stop - cut.start)
    _facts([
        *(("Stream", ", ".join(names[o.key])) for o in chosen),
        ("From", _when(sel["a"])), ("To", _when(sel["b"])), ("Readings loaded here", f"{count:,}"),
    ])
    loaded = _window()
    if sel["a"] < loaded[0] or sel["b"] > loaded[1]:
        st.warning("This period goes past what is loaded. Stored readings out there are rewritten too.")
    st.caption("This edits the stored data. It is not a note.")
    sure = st.checkbox(
        "Rewrite these stored codes", key="qc_confirm", help="The codes they replace are not kept.",
    )
    qc_disabled_reasons: list[str] = []
    if not chosen:
        qc_disabled_reasons.append("select an editable sensor stream")
    if code is None:
        qc_disabled_reasons.append("choose a new quality code")
    if sel["b"] < sel["a"]:
        qc_disabled_reasons.append("select a valid time period where To is at or after From")
    if not sure:
        qc_disabled_reasons.append("tick 'Rewrite these stored codes' to confirm")
    qc_help = (
        "Disabled — " + "; ".join(qc_disabled_reasons) + "."
        if qc_disabled_reasons
        else "Rewrites the stored quality codes on the selected readings for this period."
    )
    st.button(
        "Rewrite quality codes", type="primary", key="btn_apply_qc", on_click=_rewrite,
        disabled=bool(qc_disabled_reasons), args=(chosen, codes.get(code)), help=qc_help,
    )
    if ss.explore_problem:
        st.error(ss.explore_problem)


# ---------------------------------------------------------------------------
# Panel: inspect
# ---------------------------------------------------------------------------


def _render_stream_story(stream_id: int) -> None:
    """What the inspected stream records, where it has been, its freshness and its
    annotation log. Drawn in the provenance panel, so it stays in one narrow column."""
    try:
        s = get_stream_story(stream_id)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return

    rec = s["record"]
    st.markdown("#### What it records")
    kind_label = "Sensor channel" if rec.get("kind") == "sensor" else "Lab series"
    last = rec.get("last_point")
    st.markdown(
        f"- **Parameter:** {rec.get('parameter_name') or '—'}\n"
        f"- **Unit / shape:** {rec.get('unit_name') or '—'} · "
        f"{rec.get('value_kind_name') or '—'}\n"
        f"- **Kind:** {kind_label}\n"
        f"- **First point:** {rec.get('first_point') or '—'}\n"
        f"- **Last point:** {last or '—'} ({story.relative_age(last)})\n"
        f"- **Total points:** {rec.get('point_count', 0)}"
    )
    st.markdown("#### Where it's been")
    if not s["location_history"]:
        st.caption("No location history.")
    for loc in s["location_history"]:
        span = str(loc.get("valid_from") or "")[:10]
        span += f" → {str(loc.get('valid_to'))[:10]}" if loc.get("valid_to") else " → now"
        eq = f" · {loc['equipment']}" if loc.get("equipment") else ""
        st.markdown(
            f"- **{loc.get('location') or '?'}** <span class='deau-stale'>{span}{eq}</span>",
            unsafe_allow_html=True,
        )
    st.markdown(f"#### Annotations on this stream · {len(s['annotations'])}")
    story.annotation_feed(s["annotations"])


def _clear_annotation_caches() -> None:
    ss = st.session_state
    ss.explore_annotations = {}
    ss.explore_series_annotations = {}
    _invalidate_export_cache()


def _render_annotation_controls(note: dict, *, key_prefix: str) -> None:
    """Compact inline Edit and Delete (with confirmation) controls for one annotation."""
    ann_id = note.get("annotation_id")
    if not note.get("is_annotation") or ann_id is None:
        return
    ss = st.session_state

    with st.expander("Edit annotation", expanded=False):
        try:
            verdicts = _lookup("verdicts", list_annotation_kinds)
        except APIError:
            verdicts = []
        kind_options = {v["id"]: v["name"] for v in verdicts if v.get("id") is not None}
        current_kind_id = note.get("kind_id")
        if kind_options:
            kind_ids = list(kind_options)
            kind_idx = kind_ids.index(current_kind_id) if current_kind_id in kind_ids else 0
            picked_kind_id = st.selectbox(
                "Kind",
                kind_ids,
                index=kind_idx,
                format_func=lambda kid: kind_options[kid],
                key=f"{key_prefix}_edit_kind_{ann_id}",
                help="Category describing this annotation.",
            )
        else:
            picked_kind_id = current_kind_id

        title_val = st.text_input(
            "Title",
            value=note.get("raw_title") or "",
            key=f"{key_prefix}_edit_title_{ann_id}",
            help="Short headline for this annotation.",
        )
        comment_val = st.text_area(
            "Note",
            value=note.get("raw_comment") or "",
            height=72,
            key=f"{key_prefix}_edit_comment_{ann_id}",
            help="Explanation or context for this annotation.",
        )

        current_event_id = note.get("event_id")
        note_stream = next(
            (o for o in _active() if o.key == note.get("stream_key")),
            None,
        )
        op_events = _ordered_operational_events(
            _load_operational_events(),
            stream=note_stream,
            current_event_id=current_event_id,
        )
        event_by_id = {ev["event_id"]: ev for ev in op_events}
        event_choices: list[int | None] = [None, *event_by_id]
        event_idx = event_choices.index(current_event_id) if current_event_id in event_choices else 0
        picked_event_id = st.selectbox(
            "Linked operational event (optional)",
            event_choices,
            index=event_idx,
            format_func=lambda eid: NONE_LABEL if eid is None else _format_event_option(event_by_id[eid]),
            key=f"{key_prefix}_edit_event_{ann_id}",
            help="Optional operational event that caused or explains this annotation.",
        )

        if st.button("Save changes", type="primary", key=f"{key_prefix}_edit_save_{ann_id}"):
            update_payload: dict[str, Any] = {
                "title": title_val.strip() or None,
                "comment": comment_val.strip() or None,
            }
            if picked_kind_id is not None:
                update_payload["annotation_type"] = picked_kind_id
            if picked_event_id is not None or current_event_id is not None:
                update_payload["event_id"] = picked_event_id
            try:
                update_annotation(ann_id, update_payload)
            except APIError as exc:
                st.error(explain(exc, action="updated"))
            else:
                _clear_annotation_caches()
                ss.explore_toast = "Annotation updated."
                st.rerun()

    if st.button("Delete annotation", key=f"{key_prefix}_del_btn_{ann_id}"):
        _open_delete_annotation_dialog(ann_id, note)


def _open_delete_annotation_dialog(ann_id: int, note: dict) -> None:
    from app.components.generic_crud import confirm_delete_dialog

    ss = st.session_state

    def _on_confirm() -> bool | None:
        try:
            delete_annotation(ann_id)
        except APIError as exc:
            st.error(explain(exc, action="deleted"))
            return False
        if ss.explore_note == note["id"]:
            ss.explore_note = None
        _clear_annotation_caches()
        ss.explore_toast = "Annotation deleted."
        return True

    confirm_delete_dialog(
        title="Annotations",
        singular="annotation",
        item_label=note.get("raw_title") or note.get("kind") or "this annotation",
        on_confirm=_on_confirm,
    )


def _render_note(notes: list[dict]) -> None:
    i = next((i for i, n in enumerate(notes) if n["id"] == st.session_state.explore_note), None)
    if i is None:
        st.caption("Choose a stream or an annotation to see its details.")
        return
    n = notes[i]
    end = "still going" if n["open"] else _when(n["b"]) if n["b"] and n["b"] > n["a"] else "same moment"
    st.markdown(f"#### {_md(n['title'] or n['kind'])}")
    if n["text"]:
        st.markdown(_md(n["text"]))
    fact_rows = [
        ("Kind", n["kind"]), ("Applies to", n["on"]), ("Started", _when(n["a"])), ("Ended", end),
        ("Recorded by", n["by"] or "not recorded"),
    ]
    if n.get("event_id") is not None:
        ev_map = {
            ev["event_id"]: ev
            for ev in _load_operational_events()
            if ev.get("event_id") is not None
        }
        linked = ev_map.get(n["event_id"])
        fact_rows.append(
            ("Linked event", _format_event_option(linked) if linked else "Linked operational event")
        )
    _facts(fact_rows)
    if n.get("is_annotation"):
        _render_annotation_controls(n, key_prefix="note_detail")
    with st.container(horizontal=True):
        for label, step in (("Previous", -1), ("Next", 1)):
            st.button(label, key=f"step_{label}", on_click=_open_note, args=(notes[(i + step) % len(notes)]["id"],))


def _render_stream_panel(streams: list[Stream]) -> None:
    trail = st.session_state.explore_inspect_trail
    if not trail:
        st.caption("Choose a stream or an annotation to see its details.")
        return
    s = next((o for o in streams if o.trace == trail[-1]), None)
    if s:
        st.markdown(f"#### {_md(', '.join(_names(streams)[s.key]))}")
        first, last, (_, freshness) = _stream_stats_span(_stats(s))
        rows = [("First to last reading", f"{first} to {last}"), ("State", freshness)]
        points = _points(s) if s.shape == VALUE_TYPE_SCALAR else None
        if points and len(points.t):
            v = points.v[~np.isnan(points.v)]
            rows += [("Unit", points.unit or "none"), ("Readings in this period", f"{len(points.t):,}")]
            if len(v):
                rows.append(("Min, mean, max", f"{v.min():.3g}, {v.mean():.3g}, {v.max():.3g}"))
            names = _codes()
            for code, n in zip(*np.unique(points.q[points.q > 1], return_counts=True)):
                rows.append((names.get(int(code), f"Code {code}"), f"{n:,}"))
        _facts(rows)
    _render_provenance_panel(_add_node_to_plot, _inspect_stream, _render_stream_story)


# ---------------------------------------------------------------------------
# Vector, matrix and image streams
# ---------------------------------------------------------------------------


def _render_overlay_table(overlay_rows: list[dict]) -> None:
    """The annotations & equipment-events summary under a chart. The [#] column
    matches the [ref] labels on the chart's markLines."""
    if not overlay_rows:
        return
    st.divider()
    st.subheader("Annotations & equipment events")
    df_ov = pd.DataFrame(overlay_rows)[
        ["ref", "kind", "source", "category", "title", "start", "end", "comment"]
    ]
    df_ov.columns = [
        "#",
        "Type",
        "Channel / Equipment",
        "Category",
        "Title / Notes",
        "Start",
        "End",
        "Comment",
    ]
    for bound in ("Start", "End"):
        df_ov[bound] = [moment(v) if v else "" for v in df_ov[bound]]
    st.dataframe(df_ov, width="stretch", hide_index=True)


def _choose(shape: int, streams: list[Stream], key: str, what: str) -> tuple[Stream | None, dict, list[dict]]:
    """The stream to show in a view, with its data. No stream when there is nothing to draw."""
    ss = st.session_state
    options = _kind_options(
        shape, ss.explore_active_channels, ss.explore_channel_meta,
        ss.explore_active_series, ss.explore_series_meta,
    )
    trace = options[st.selectbox(f"{VALUE_TYPE_NAMES[shape]} stream", list(options), key=key, help=what)]
    data = _load_trace_data(trace)
    if data is None:
        return None, {}, []
    if not data.get("data"):
        st.info("No data in this period.")
        return None, {}, []
    return next(s for s in streams if s.trace == trace), data, data["data"]


def _record_button(s: Stream, stamps: Sequence[float | None], obs: int | None, key: str) -> None:
    known = [t for t in stamps if t is not None]
    if not known:
        return
    sel = {"a": min(known), "b": max(known), "key": s.key, "point": obs is not None, "i": None, "obs": obs}
    st.button("Record what happened", key=key, on_click=_open_record, args=(sel,))


def _chart(option: dict, height: int, key: str, *, on_select: str = "ignore") -> Any:
    return render_echarts(option, height=height, key=key, on_select=on_select)  # type: ignore[arg-type]


def _selected_image_obs(event: Any, rows: Sequence[dict]) -> int | None:
    """Resolve the observation id from a native ``st.echarts_chart`` selection event."""
    if not event:
        return None
    selection = event.get("selection") if isinstance(event, dict) else getattr(event, "selection", None)
    if not selection:
        return None
    selected = selection.get("selected") if isinstance(selection, dict) else getattr(selection, "selected", None)
    for group in selected or ():
        indices = group.get("data_indices") if isinstance(group, dict) else getattr(group, "data_indices", None)
        for idx in indices or ():
            if 0 <= idx < len(rows):
                obs = rows[idx].get("observation_id")
                if obs is not None:
                    return int(obs)
    return None


def _render_vector_view(streams: list[Stream]) -> None:
    s, data, rows = _choose(
        VALUE_TYPE_VECTOR, streams, "vec_chan_sel",
        "Vector streams store one array of values per timestamp, such as a particle size distribution.",
    )
    if not s:
        return
    if st.toggle("Show as 3D surface", key="vec_3d", help="Time, bin and value as a surface you can turn."):
        st.plotly_chart(build_vector_surface_figure(data), width="stretch", key="vector_chart_3d")
    else:
        _chart(build_vector_heatmap_option(data), 440, "vector_chart_2d")
    cut = st.radio(
        "Slice", ["None", "Time slice (value vs bin)", "Bin slice (value vs time)"],
        horizontal=True, key="vec_slice_type",
        help="A time slice shows every bin at one timestamp. A bin slice follows one bin over time.",
    )
    if cut.startswith("Time"):
        at = st.select_slider("Timestamp", sorted({str(r.get("timestamp", "")) for r in rows}), key="vec_slice_ts")
        _chart(build_vector_slice_time_option(data, at), 320, "vec_slice_time_chart")
    elif cut.startswith("Bin"):
        bins = pd.DataFrame(rows).drop_duplicates("bin_index").set_index("bin_index").apply(_bin_label, axis=1)
        choices = {str(label): int(str(i)) for i, label in sorted(bins.items())}
        at = st.select_slider("Bin", list(choices), key="vec_slice_bin")
        _chart(build_vector_slice_bin_option(data, choices[at]), 320, "vec_slice_bin_chart")
    _record_button(s, _window(), None, "vec_ann_btn")


def _render_matrix_view(streams: list[Stream]) -> None:
    s, data, rows = _choose(
        VALUE_TYPE_MATRIX, streams, "mat_chan_sel",
        "Matrix streams store a grid of values per timestamp, such as a fluorescence EEM.",
    )
    if not s:
        return
    cut = st.radio(
        "View mode",
        ["Time slice (heatmap at timestamp)", "Row slice (time series)", "Column slice (time series)"],
        horizontal=True, key="mat_view_mode",
        help="A time slice shows the whole grid at one timestamp. A row or column slice follows one bin over time.",
    )
    frame = pd.DataFrame(rows)
    if cut.startswith("Time"):
        stamps = sorted(frame["timestamp"].astype(str).unique().tolist())
        at = st.select_slider("Timestamp", stamps, key="mat_ts_slider")
        _chart(build_matrix_timeslice_option(data, at), 440, "matrix_chart")
    else:
        axis, name = ("row", "Row") if cut.startswith("Row") else ("col", "Column")
        choices = {str(label): i for i, label in sorted(_matrix_axis_label_map(frame, axis).items())}
        at = st.selectbox(f"{name} bin", list(choices), key=f"mat_{axis}_sel", help=f"The {name.lower()} to follow over time.")
        _chart(build_matrix_slice_line_option(data, axis, choices[at]), 380, f"matrix_{axis}_chart")
    _record_button(s, _window(), None, "mat_ann_btn")


def _thumbnail(obs: int) -> bytes | None:
    cache = st.session_state.explore_thumbs
    if obs not in cache:
        try:
            cache[obs] = get_image_thumbnail(obs)
        except APIError:
            return None
    return cache[obs]


def _open_image(obs: int | None) -> None:
    st.session_state.explore_image_open = obs


def _tick_image(obs: int, key: str) -> None:
    chosen = st.session_state.explore_selected_images
    (chosen.append if st.session_state[key] else chosen.remove)(obs)


def _render_image_view(streams: list[Stream]) -> None:
    ss = st.session_state
    s, _data, rows = _choose(
        VALUE_TYPE_IMAGE, streams, "img_chan_sel", "Image streams store one picture per timestamp."
    )
    if not s:
        return
    # An image is its Observation: lab replicates of one sample share a timestamp.
    stamp = {r["observation_id"]: str(r.get("timestamp", "")) for r in rows}
    thumbs = {obs: image for obs in stamp if (image := _thumbnail(obs))}

    if ss.explore_image_open in stamp:
        obs = ss.explore_image_open
        with st.container(key="image_open"):
            try:
                st.image(get_image_file(obs), caption=moment(stamp[obs]))
            except APIError as exc:
                st.warning(explain(exc, action="loaded"))
            with st.container(horizontal=True):
                _record_button(s, [_epoch(stamp[obs])], obs, "img_open_record")
                st.button("Close image", key="img_close", on_click=_open_image, args=(None,))

    equipment = _equipment(s)
    option, overlays = build_image_timeline_option(
        rows,
        {obs: thumbnail_data_uri(image) for obs, image in thumbs.items()},
        annotations=(_load_annotations if s.kind == "ch" else _load_series_annotations)(s.sid),
        events=[e for i in equipment for e in _load_equipment_events(i)],
        context_events=_load_context_events(s.sid),
        source=s.tag,
        equipment_label=", ".join(equipment.values()),
    )
    clicked = _chart(
        option, IMAGE_TIMELINE_HEIGHT, f"img_timeline_{s.trace[0]}_{s.sid}", on_select="rerun"
    )
    st.caption(f"{len(rows)} image(s). Hover over a tick to preview it, click to open it.")
    selected_obs = _selected_image_obs(clicked, rows)
    if selected_obs is not None and selected_obs != ss._img_click_t:
        ss._img_click_t = selected_obs
        _open_image(selected_obs)
        st.rerun()

    chosen = [obs for obs in ss.explore_selected_images if obs in stamp]
    if chosen:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"**{len(chosen)} image(s) selected**", width="content")
            _record_button(
                s, [_epoch(stamp[obs]) for obs in chosen], chosen[0] if len(chosen) == 1 else None, "img_record"
            )
    else:
        st.caption("Tick images to record something about several at once.")
    for at in range(0, len(rows), 4):
        for column, row in zip(st.columns(4), rows[at : at + 4]):
            obs = row["observation_id"]
            key = f"{s.trace[0]}_{s.sid}_{obs}"
            with column:
                st.checkbox(
                    moment(stamp[obs]), value=obs in ss.explore_selected_images, key=f"img_sel_{key}",
                    on_change=_tick_image, args=(obs, f"img_sel_{key}"), help="Include this image in what you record.",
                )
                if obs in thumbs:
                    st.image(thumbs[obs], width="stretch")
                else:
                    st.caption(f"No preview ({row.get('image_width', '?')}x{row.get('image_height', '?')})")
                st.button("View", key=f"view_{key}", on_click=_open_image, args=(obs,))
    _render_overlay_table(overlays)


_VIEWS = {
    VALUE_TYPE_VECTOR: _render_vector_view,
    VALUE_TYPE_MATRIX: _render_matrix_view,
    VALUE_TYPE_IMAGE: _render_image_view,
}


# ---------------------------------------------------------------------------
# Export: a zip of per-stream CSV (UTC) and pedigree YAML
# ---------------------------------------------------------------------------


def _raw_annotations(path: str, start_iso: str, end_iso: str) -> list[dict]:
    """List a stream's annotations over [start,end] WITHOUT the display-time
    local conversion the cached loaders apply — the export keeps UTC throughout."""
    import httpx
    from app.api_client import _get_client, _raise_for_status

    try:
        with _get_client() as client:
            r = client.get(path, params={"from": start_iso, "to": end_iso})
        _raise_for_status(r)
    except httpx.ConnectError as exc:
        raise APIError(503, "Cannot reach API") from exc
    return r.json().get("annotations", [])


def _stream_export_filename(prefix: str, sid: int, meta: dict) -> str:
    parameter = meta.get("parameter_name") or "data"
    loc = meta.get("sampling_point_label") or meta.get("equipment_identifier") or ""
    base = f"{prefix}-{sid}_{parameter}"
    return f"{base}_{loc}" if loc else base


def _stream_images(
    data: dict | None,
    *,
    warnings: list[str] | None = None,
    stream_label: str = "",
) -> dict:
    """Fetch full-res image bytes per observation id for an image stream."""
    images: dict = {}
    if not data:
        return images
    for row in data.get("data", []):
        obs_id = row.get("observation_id")
        if obs_id is None:
            continue
        try:
            images[obs_id] = get_image_file(obs_id)
        except APIError as exc:
            if warnings is not None:
                prefix = f"{stream_label}: " if stream_label else ""
                warnings.append(
                    f"{prefix}failed to fetch image observation {obs_id} ({exc.message})"
                )
    return images


def _build_export_entries(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int],
    series_meta: dict[int, dict],
) -> tuple[list[dict], list[str]]:
    """One entry per stream (raw UTC data, annotations, events, pedigree, provenance,
    images), and a warning for everything that could not be fetched."""
    start = _local_to_utc_iso(st.session_state.explore_start)
    end = _local_to_utc_iso(st.session_state.explore_end, end_of_day=True)
    entries: list[dict] = []
    warnings: list[str] = []
    streams = [Stream("ch", i, channel_meta.get(i, {})) for i in active_channels]
    streams += [Stream("s", i, series_meta.get(i, {})) for i in active_series]

    def fetch(tag: str, what: str, default, call, *args, **query):
        try:
            return call(*args, **query)
        except APIError as exc:
            warnings.append(f"{tag}: failed to fetch {what} ({exc.message})")
            return default

    for s in streams:
        sensor = s.kind == "ch"
        read = get_channel_timeseries if sensor else get_analysis_series_timeseries
        data = fetch(s.tag, "timeseries", False, read, s.sid, start=start, end=end)
        if data is False:
            continue
        path = f"/{'timeseries' if sensor else 'analysis-series'}/{s.sid}/annotations"
        annotations = fetch(s.tag, "annotations", [], _raw_annotations, path, start, end)
        events = [
            e for i in _equipment(s)
            for e in fetch(s.tag, "equipment events", [], get_equipment_events, i, from_dt=start, to_dt=end)
        ]
        entries.append({
            "filename": _stream_export_filename(_KINDS[s.kind].prefix, s.sid, s.meta),
            "stream_id": s.sid,
            "stream_kind": "sensor" if sensor else "lab",
            "value_kind": s.meta.get("value_kind_id"),
            "data": data or {},
            "annotations": [export.overlay_from_annotation(a) for a in annotations],
            "events": [export.overlay_from_event(e) for e in events],
            "images": _stream_images(data, warnings=warnings, stream_label=s.tag)
            if s.shape == VALUE_TYPE_IMAGE else {},
            "pedigree": fetch(s.tag, "pedigree", {}, get_stream_pedigree, s.sid, start=start, end=end),
            "provenance": fetch(s.tag, "provenance", {}, get_stream_provenance, s.sid),
        })
    return entries, warnings


def _export_signature(active_channels: list[int], active_series: list[int]) -> tuple:
    return (
        str(st.session_state.get("explore_start")),
        str(st.session_state.get("explore_end")),
        st.session_state.get("explore_campaign_filter_id"),
        tuple(active_channels),
        tuple(active_series),
    )


def _build_export_context(campaigns: list[dict] | None = None) -> tuple[dict, list[str]]:
    """Return the manifest context and the warnings raised while gathering it."""
    start_iso = _local_to_utc_iso(st.session_state.explore_start)
    end_iso = _local_to_utc_iso(st.session_state.explore_end, end_of_day=True)
    campaign_id = st.session_state.get("explore_campaign_filter_id")

    try:
        software_version = importlib.metadata.version("open-dateaubase")
    except importlib.metadata.PackageNotFoundError:
        software_version = "unknown"

    warnings: list[str] = []
    schema_version: str | None = None
    api_version: str | None = None
    try:
        health = get_health()
        schema_version = health.get("schema_version")
        api_version = health.get("api_version")
    except APIError as exc:
        warnings.append(
            f"Database schema version unavailable ({exc.message}); left out of the manifest."
        )

    campaign_name = None
    if campaign_id is not None and campaigns:
        campaign_name = next(
            (c.get("name") for c in campaigns if c.get("campaign_id") == campaign_id),
            None,
        )

    query: dict = {
        "start_utc": start_iso,
        "end_utc": end_iso,
        "campaign_id": campaign_id,
    }
    if campaign_name is not None:
        query["campaign_name"] = campaign_name

    ctx: dict = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "query": query,
        "software_version": software_version,
        "schema_version": schema_version,
    }
    if api_version is not None:
        ctx["api_version"] = api_version
    return ctx, warnings


def _generate_export(campaigns: list[dict]) -> None:
    ss = st.session_state
    problems: list[str] = []
    try:
        labels = {q["quality_code_id"]: q.get("name") for q in list_quality_codes()}
    except APIError as exc:
        labels = {}
        problems.append(f"Quality code labels unavailable ({exc.message}); raw codes exported.")
    entries, warnings = _build_export_entries(
        ss.explore_active_channels, ss.explore_channel_meta, ss.explore_active_series, ss.explore_series_meta
    )
    problems += warnings
    _invalidate_export_cache()
    if entries:
        context, warnings = _build_export_context(campaigns)
        problems += warnings
        ss.explore_export_zip = export.build_export_zip(entries, labels, export_context=context)
        ss.explore_export_count = len(entries)
        ss.explore_export_signature = _export_signature(ss.explore_active_channels, ss.explore_active_series)
    ss.explore_export_warnings = problems if entries else problems or ["No streams could be exported."]


def _quick_csv_bytes() -> tuple[bytes, str]:
    """Build an ISO 8601 local-offset quick CSV for the currently plotted scalar streams."""
    ss = st.session_state
    tz_name = local_timezone_name()
    start_utc = datetime.fromisoformat(_local_to_utc_iso(ss.explore_start))
    end_utc = datetime.fromisoformat(_local_to_utc_iso(ss.explore_end, end_of_day=True))
    streams = _active()
    names = _names(streams)
    code_labels = _codes()
    frames: list[dict[str, Any]] = []
    for s in streams:
        if s.shape != VALUE_TYPE_SCALAR:
            continue
        points = _points(s)
        if points is None:
            continue
        rows = [
            {
                "timestamp": datetime.fromtimestamp(float(ts), timezone.utc),
                "value": None if np.isnan(val) else float(val),
                "quality_code": int(qc) if int(qc) else None,
            }
            for ts, val, qc in zip(points.t, points.v, points.q, strict=True)
        ]
        frames.append(
            {
                "label": ", ".join(names[s.key]),
                "source": "Lab" if s.kind == "s" else "Sensor",
                "unit": points.unit or s.meta.get("unit_name") or "",
                "rows": rows,
                "quality_labels": code_labels,
            }
        )
    return build_quick_csv(frames, start_utc=start_utc, end_utc=end_utc, tz_name=tz_name), tz_name


def _render_export(campaigns: list[dict]) -> None:
    """Quick CSV (ISO 8601) alongside the full Research .zip export."""
    ss = st.session_state
    active = ss.explore_active_channels, ss.explore_active_series
    if ss.get("explore_export_zip") and ss.get("explore_export_signature") != _export_signature(*active):
        _invalidate_export_cache()
    has_scalar = any(s.shape == VALUE_TYPE_SCALAR for s in _active())
    tz_name = local_timezone_name()
    start_utc = datetime.fromisoformat(_local_to_utc_iso(ss.explore_start))
    end_utc = datetime.fromisoformat(_local_to_utc_iso(ss.explore_end, end_of_day=True))
    try:
        display_tz: tzinfo = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        display_tz = timezone.utc
    start_local_day = start_utc.astimezone(display_tz).date()
    end_local_day = end_utc.astimezone(display_tz).date()
    if has_scalar:
        csv_bytes, tz_name = _quick_csv_bytes()
        st.caption(
            f"Quick CSV in {tz_name} (ISO 8601 with offset) for {start_local_day} to {end_local_day}."
        )
        st.download_button(
            "Quick CSV (ISO 8601)",
            data=csv_bytes,
            file_name=f"dateaubase_{start_local_day}_{end_local_day}.csv",
            mime="text/csv",
            key="btn_quick_csv_download",
        )
    else:
        st.caption(
            "Quick CSV exports scalar streams only. Use Research bundle (.zip) below for vector, matrix, or image streams."
        )
        st.download_button(
            "Quick CSV (ISO 8601)",
            data=b"",
            file_name=f"dateaubase_{start_local_day}_{end_local_day}.csv",
            mime="text/csv",
            key="btn_quick_csv_download",
            disabled=True,
        )
    st.divider()
    st.caption(
        f"Research bundle: all {len(active[0]) + len(active[1])} stream(s) from {ss.explore_start} to "
        f"{ss.explore_end}, every reading, in one zip: a CSV per stream (UTC, with its annotations and "
        "equipment events), its pedigree and provenance, and a manifest."
    )
    if st.button("Generate export", key="btn_generate_export"):
        with st.spinner("Building export…"):
            _generate_export(campaigns)
    if problems := ss.get("explore_export_warnings"):
        st.warning("\n".join(["Some export data or metadata could not be fetched:", *(f"- {p}" for p in problems)]))
    if blob := ss.get("explore_export_zip"):
        st.download_button(
            f"Download zip ({len(blob) // 1024} KB, {ss.get('explore_export_count', 0)} stream(s))",
            data=blob, file_name="dateaubase_export.zip", mime="application/zip", key="btn_download_export",
        )


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------


def _codes() -> dict[int, str]:
    return {i: q["name"] for i, q in _lookup("codes", _load_quality_codes).items()}


def _notes(streams: list[Stream]) -> list[dict]:
    """Every annotation and event around the plotted streams, once each, oldest first."""
    names, window = _names(streams), _window()
    found: dict[str, dict] = {}

    def put(
        note_id: str, start, end, instant: bool, kind, title, text, on, by=None, color=None,
        **extra: Any,
    ) -> None:
        a, b, going = _epoch(start), _epoch(end) if end else None, not end and not instant
        # The API takes a missing end for "still going", so it also returns every past moment.
        if a is not None and (going or max(a, b or a) >= window[0]):
            found.setdefault(note_id, {
                "id": note_id, "a": a, "b": b, "open": going,
                "kind": kind or "Event", "title": title or "", "text": text or "", "on": on, "by": by or "",
                "color": color,
                **extra,
            })

    def put_event(e: dict, kind, on: str) -> None:
        put(f"e{e['event_id']}", e.get("start_datetime"), e.get("end_datetime"),
            bool(e.get("is_instantaneous")), kind, e.get("notes"), None, on, e.get("recorded_by_name"),
            is_annotation=False)

    for s in streams:
        for a in (_load_series_annotations if s.kind == "s" else _load_annotations)(s.sid):
            kind = a.get("type") or {}
            title, comment = a.get("title"), a.get("comment")
            put(f"a{a['annotation_id']}", a.get("start_time"), a.get("end_time"), True,
                kind.get("name") or "Annotation", title or comment, comment if title else None,
                ", ".join(names[s.key]), (a.get("author") or {}).get("name"), kind.get("color"),
                is_annotation=True,
                annotation_id=a["annotation_id"],
                kind_id=kind.get("id"),
                event_id=a.get("event_id"),
                stream_key=s.key,
                raw_title=title or "",
                raw_comment=comment or "")
        for equipment, name in _equipment(s).items():
            for e in _load_equipment_events(equipment):
                put_event(e, e.get("event_type_name") or e.get("event_kind_name"), name)
        for e in _load_context_events(s.sid):
            put_event(e, e.get("event_kind_name"), f"{e['context']['name']} ({e['context']['level']})")
    return sorted(found.values(), key=lambda n: n["a"])


def _on_campaign(ids: dict[str, int | None]) -> None:
    """Scope the page to a campaign: its dates, its streams in the picker, and the export."""
    ss = st.session_state
    ss.explore_campaign_filter_id = campaign_id = ids[ss.explore_campaign_filter_sel]
    _invalidate_export_cache()
    if campaign_id is None:
        return
    try:
        campaign = get_campaign(campaign_id)
        start = date.fromisoformat(str(campaign.get("start_date"))[:10])
    except (APIError, ValueError):
        return
    end = campaign.get("end_date")
    _set_window(start, date.fromisoformat(str(end)[:10]) if end else date.today(), move=True)


def _render_bar(streams: list[Stream], campaigns: list[dict], campaigns_failed: bool) -> int:
    """Everything above the graph. Returns the shape of stream being viewed."""
    ss = st.session_state
    with st.container(key="bar", horizontal=True):
        st.html("<h1>Data</h1>", width="content")
        ids: dict[str, int | None] = {"All campaigns": None}
        ids |= {c.get("name") or str(c["campaign_id"]): c["campaign_id"] for c in campaigns}
        st.selectbox(
            "Campaign", list(ids), key="explore_campaign_filter_sel", label_visibility="collapsed",
            index=list(ids.values()).index(ss.explore_campaign_filter_id)
            if ss.explore_campaign_filter_id in ids.values() else 0,
            on_change=_on_campaign, args=(ids,), disabled=campaigns_failed,
            help="The campaign list is unavailable, so the scope is off." if campaigns_failed
            else "Limits the period, the streams you can add and the export to one campaign.",
        )
        shapes = sorted({s.shape for s in streams})
        view = shapes[0] if shapes else VALUE_TYPE_SCALAR
        if len(shapes) > 1:
            if ss.get("explore_view") not in shapes:
                ss.explore_view = view
            st.segmented_control(
                "View", shapes, key="explore_view", required=True, label_visibility="collapsed",
                format_func=lambda v: "Series" if v == VALUE_TYPE_SCALAR else VALUE_TYPE_NAMES[v],
            )
            view = ss.explore_view
        workspace.period(_span(streams), _window(), _on_period)
        st.space("stretch")
        st.button(
            "Hide search" if _discovery_is_open(streams) else "Find data",
            key="toggle_discovery",
            type="tertiary",
            on_click=_toggle_discovery,
            args=(streams,),
            width="content",
        )
        if streams:
            with st.popover("Export", type="tertiary", width="content"):
                _render_export(campaigns)
        st.button(
            "Hide panel" if ss.explore_dock else "Show panel", key="toggle_dock", type="tertiary",
            on_click=_toggle_dock, width="content",
        )
    return view


def _render_canvas(drawn: list[Stream], names: dict[str, tuple[str, str]]) -> None:
    ss = st.session_state
    sel = ss.explore_sel
    series = []
    for s in drawn:
        color, dash = _color(s)
        series.append({
            "key": s.key, "name": names[s.key][0], "loc": names[s.key][1], "color": color, "dash": dash,
            "kind": "lab" if s.kind == "s" else "sensor", "pane": ss.explore_plot_of[s.key],
        })
    workspace.canvas(
        {
            "series": series, "codes": {str(i): name for i, name in _codes().items()},
            "window": _window(), "window_rev": ss.explore_window_rev,
            "sel": {k: sel.get(k) for k in ("a", "b", "key", "point", "i")}
            if sel and any(s.key == sel["key"] for s in drawn) else None,
            "sel_rev": ss.explore_sel_rev, "active": ss.explore_note, "focus_rev": ss.explore_focus_rev,
            "record": ss.explore_dock and ss.explore_panel == "Record",
        },
        on_selection_change=_on_selection, on_active_change=_on_active,
        on_annotate_change=_on_annotate, on_details_change=_on_details,
    )


def _hydrate_discovery_metadata(
    traces: list[dict], series: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Populate unit_name on sensor traces and site_name on traces + lab series for discovery."""
    needs_units = any(
        row.get("channel_id") is not None and not (row.get("unit_name") or row.get("unit"))
        for row in traces
    )
    needs_sites = any(
        row.get("sampling_point_id") is not None and not row.get("site_name")
        for row in (*traces, *series)
    )
    unit_by_channel: dict[int, str] = {}
    if needs_units:
        try:
            raw_channels = _lookup("discovery_channels", lambda: list_channels(page_size=1000))
        except (APIError, TypeError, AttributeError):
            raw_channels = []
        items = raw_channels.get("items", []) if isinstance(raw_channels, dict) else (raw_channels or [])
        for ch in items:
            cid = ch.get("channel_id")
            unit = ch.get("unit_name") or ch.get("unit_symbol")
            if cid is not None and unit:
                unit_by_channel[int(cid)] = str(unit).strip()

    site_by_sp: dict[int, str] = {}
    if needs_sites:
        try:
            raw_locs = _lookup("discovery_sampling_locations", list_all_sampling_locations)
        except (APIError, TypeError, AttributeError):
            raw_locs = []
        for loc in raw_locs or []:
            sp_id = (
                loc.get("sampling_point_id")
                if loc.get("sampling_point_id") is not None
                else loc.get("id")
            )
            site = loc.get("site_name")
            if sp_id is not None and site:
                site_by_sp[int(sp_id)] = str(site).strip()

    if not unit_by_channel and not site_by_sp:
        return traces, series

    hydrated_traces: list[dict] = []
    for row in traces:
        updates: dict[str, Any] = {}
        cid = row.get("channel_id")
        if cid is not None and not (row.get("unit_name") or row.get("unit")):
            if int(cid) in unit_by_channel:
                updates["unit_name"] = unit_by_channel[int(cid)]
        sp_id = row.get("sampling_point_id")
        if sp_id is not None and not row.get("site_name"):
            if int(sp_id) in site_by_sp:
                updates["site_name"] = site_by_sp[int(sp_id)]
        hydrated_traces.append({**row, **updates} if updates else row)

    hydrated_series: list[dict] = []
    for row in series:
        sp_id = row.get("sampling_point_id")
        if sp_id is not None and not row.get("site_name") and int(sp_id) in site_by_sp:
            hydrated_series.append({**row, "site_name": site_by_sp[int(sp_id)]})
        else:
            hydrated_series.append(row)

    return hydrated_traces, hydrated_series


def _seed_event_target_names(
    traces: list[dict], series: list[dict], campaigns: list[dict]
) -> None:
    """Cache target ID -> display label maps from already-loaded lookups for event dropdown labels."""
    eq_map: dict[int, str] = {}
    sp_map: dict[int, str] = {}
    ch_map: dict[int, str] = {}
    camp_map: dict[int, str] = {}
    for row in traces:
        if row.get("equipment_id") is not None and row.get("equipment_identifier"):
            eq_map[int(row["equipment_id"])] = str(row["equipment_identifier"]).strip()
        if row.get("sampling_point_id") is not None and row.get("sampling_point_label"):
            sp_map[int(row["sampling_point_id"])] = str(row["sampling_point_label"]).strip()
        if row.get("channel_id") is not None:
            label = row.get("tag_name") or row.get("parameter_name")
            if label:
                ch_map[int(row["channel_id"])] = str(label).strip()
    for row in series:
        if row.get("sampling_point_id") is not None and row.get("sampling_point_label"):
            sp_map.setdefault(int(row["sampling_point_id"]), str(row["sampling_point_label"]).strip())
    for camp in campaigns:
        if camp.get("campaign_id") is not None and camp.get("name"):
            camp_map[int(camp["campaign_id"])] = str(camp["name"]).strip()
    st.session_state.explore_lookups["event_target_names"] = {
        "equipment": eq_map,
        "sampling_point": sp_map,
        "channel": ch_map,
        "campaign": camp_map,
    }


def _render_page_body(
    traces: list[dict], series: list[dict], campaigns: list[dict],
    load_error: str | None = None, campaigns_failed: bool = False,
) -> None:
    ss = st.session_state
    _seed_event_target_names(traces, series, campaigns)
    streams = _settle([*_streams("ch", traces), *_streams("s", series)])
    names = _names(streams)
    scalars = [s for s in streams if s.shape == VALUE_TYPE_SCALAR]
    drawn = [s for s in scalars if s.key not in ss.explore_hidden]
    failed_before = set(ss.explore_load_errors)
    late = None  # the part of the panel that needs the notes, filled once they are loaded

    with st.container(key="ws"):
        view = _render_bar(streams, campaigns, campaigns_failed)
        with st.container(key="cv"):
            _render_canvas(drawn, names)
            discovery_open = not load_error and _discovery_is_open(streams)
            if discovery_open:
                with st.container(key="alt"):
                    scoped_traces, scoped_series = _scope_to_campaign(
                        traces, series, ss.explore_campaign_filter_id
                    )
                    scoped_traces, scoped_series = _hydrate_discovery_metadata(
                        scoped_traces, scoped_series
                    )
                    catalog = normalize_stream_catalog(scoped_traces, scoped_series)
                    raw_by_key = {
                        (item["kind"], item["stream_id"]): item["raw"] for item in catalog
                    }

                    def _fetch_discovery_stats(key: tuple[str, int]) -> dict | None:
                        kind, sid = key
                        if kind == "series":
                            return _fetch_series_stats(sid)
                        return _fetch_channel_stats(sid, raw_by_key.get(key, {}))

                    picked = render_discovery_bar(
                        catalog,
                        stats_fetcher=_fetch_discovery_stats,
                        active_keys={s.trace for s in streams},
                        tz=_tz(),
                    )
                    if picked:
                        for kind, sid in picked:
                            raw = raw_by_key.get((kind, sid))
                            if raw is None:
                                continue
                            if kind == "series":
                                _add_series_to_plot(raw, rerun=False)
                            else:
                                _add_channel_to_plot(raw, rerun=False)
                        ss.explore_discovery_open = False
                        st.rerun()
            elif not streams and not load_error:
                st.html('<div class="void"><h2>Nothing plotted yet</h2>'
                        "<p>Pick a stream in the panel to draw it here.</p></div>")
            notices = st.container(key="notices")
            if load_error:
                # A failure is not missing data, and must not look like it.
                with notices:
                    st.error(f"The list of streams couldn't be loaded. {load_error}")
                    st.button("Try again", key="explore_retry", type="primary")
            if not discovery_open and view != VALUE_TYPE_SCALAR:
                with st.container(key="alt"):
                    _VIEWS[view](streams)
        if ss.explore_dock:
            with st.container(key="dock"):
                panel = st.segmented_control(
                    "Panel", ["Streams", "Record", "Inspect"], key="explore_panel", required=True,
                    on_change=_on_panel, label_visibility="collapsed", width="stretch",
                )
                if panel == "Record":
                    _render_record_panel(streams)
                elif panel == "Inspect" and ss.explore_shown == "stream":
                    _render_stream_panel(streams)
                elif panel == "Inspect":
                    late = (st.container(key="note"), _render_note)
                else:
                    if not load_error:
                        scope = ss.explore_campaign_filter_id
                        _render_picker(*_scope_to_campaign(traces, series, scope))
                    with st.container(key="streams"):
                        for s in streams:
                            _render_row(s, streams, names)
                    late = (st.container(key="notes"), _render_notes)
        # Last, so the page can be used while the readings arrive.
        with st.container(key="feeds"):
            for s in scalars:
                points = _points(s)
                if points is None:
                    workspace.feed(s.key, {"key": s.key, "ver": 0, "n": 0, "unit": "", "err": True})
                    continue
                version, body = points.packed
                head = {"key": s.key, "ver": version, "n": len(points.t), "unit": points.unit, "err": False}
                workspace.feed(s.key, head, body)
            with notices:
                notes = _notes(streams)
            graph_note_fields = ("id", "a", "b", "open", "kind", "title", "text", "on", "by", "color")
            workspace.feed(
                "notes",
                {"notes": [{k: n[k] for k in graph_note_fields} for n in notes]},
            )
        if late:
            with late[0]:
                late[1](notes)
    if set(ss.explore_load_errors) - failed_before:
        st.rerun()  # its row was drawn before the failure was known


def main() -> None:
    st.set_page_config(initial_sidebar_state="collapsed")
    user = get_current_user()
    if (
        user is not None
        and not user.get("is_platform_admin")
        and user.get("role") not in ("admin", "member")
    ):
        st.info("Data explorer is available to organization members and administrators.")
        st.stop()
    _init_state()
    _keep_drafts()
    workspace.page_css()
    if done := st.session_state.explore_toast:
        st.toast(done)
        st.session_state.explore_toast = None

    problems: list[str] = []

    def look_up(fetch) -> list[dict]:
        try:
            return fetch()
        except APIError as exc:
            problems.append(explain(exc, action="loaded"))
            return []

    traces = look_up(list_deployment_traces_lookup)
    series = look_up(list_analysis_series_lookup)
    streams_failed = problems[0] if problems else None
    problems.clear()
    # Only the scope control needs the campaigns, so their failure costs only that control.
    campaigns = look_up(list_campaigns_lookup)
    _render_page_body(traces, series, campaigns, streams_failed, campaigns_failed=bool(problems))


def _in_streamlit_run() -> bool:
    """True when executing inside a Streamlit script run (real app or AppTest).

    Lets unit tests import this module to exercise pure helpers without firing
    main() (which would hit the API)."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        return get_script_run_ctx() is not None
    except Exception:
        return True


if _in_streamlit_run():
    main()
