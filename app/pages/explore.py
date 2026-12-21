"""Data Explorer page — the folio where a researcher reads what was recorded.

Supports multi-series visualization and extraction for all four value types:
  Scalar  — overlaid line charts with annotation overlays and point selection
  Vector  — 2D heatmap (time × bin, color = value) with optional 3D toggle
  Matrix  — time-slice heatmap OR row/col slice line chart
  Image   — thumbnail gallery with fullscreen dialog and multi-select actions

Arrangement (Reference Edition, "chart-first"):
  - Runhead: the page's name and the Viz/Extract toggle.
  - One control panel: the campaign scope and a single range control.
  - Two panels: the left holds the picker and the streams already in the folio;
    the right holds the charts and the export. The chart is visible on arrival,
    not buried under six stacked blocks.

The picker is search-first: a stream is found by name (or narrowed by campaign
and parameter), with the remaining facets behind one disclosure, and its edits
land on "Apply filters" — never on a keystroke.
"""

from __future__ import annotations

import importlib.metadata
import html as _html
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)


import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    bulk_set_quality_code,
    create_annotation,
    get_channel_stats,
    get_health,
    get_image_thumbnail,
    get_image_file,
    list_annotation_kinds,
    list_event_kinds,
    list_quality_codes,
    create_event,
    list_analysis_series_lookup,
    list_deployment_traces_lookup,
    get_stream_story,
    get_stream_pedigree,
    get_stream_provenance,
    get_channel_timeseries,
    get_analysis_series_timeseries,
    get_equipment_events,
    get_campaign,
    list_campaigns_lookup,
)
from app.components import entity_story as story
from app.components import explore_export as export
from app.components import theme
from app.components.labels import NONE_LABEL
from app.components.problems import explain
from app.components.recording import age_state
from app.components.schema_registry import describe

# Provenance inspector lives in its own module (Phase 5 split). Re-exported here
# so the panel is callable as before and tests can reach the helpers via
# ``explore.<name>``. The panel receives ``_add_node_to_plot`` and
# ``_inspect_stream`` as callbacks so it never needs to import this page.
from app.components.explore_provenance import (  # noqa: E402,F401
    PROVENANCE_COLORS,
    DEFAULT_PROVENANCE_COLOR,
    OPERATION_COLORS,
    DEFAULT_OPERATION_COLOR,
    _ancestor_stream_ids,
    _descendant_stream_ids,
    _ordered_ancestor_steps,
    _build_dag_dot,
    _prov_badge_html,
    _op_badge_html,
    _trait_pills_html,
    _load_provenance,
    _render_provenance_panel,
)
from app.components.explore_vector import (  # noqa: F401
    _bin_label,
    _vector_value_label,
    build_vector_heatmap_option,
    build_vector_surface_option,
    build_vector_slice_time_option,
    build_vector_slice_bin_option,
)
from app.components.explore_matrix import (  # noqa: F401
    _matrix_axis_label_map,
    build_matrix_timeslice_option,
    build_matrix_slice_line_option,
)
from app.components.explore_echarts import (  # noqa: F401
    BRUSH_SELECTED_JS,
    CLICK_SELECTED_JS,
    IMAGE_CLICK_JS,
    IMAGE_TIMELINE_HEIGHT,
    build_image_timeline_option,
    build_scalar_echarts_option,
    resolve_brush_selection,
    thumbnail_data_uri,
)
from app.components.explore_image import _image_viewer_dialog  # noqa: F401
from streamlit_echarts import st_echarts


# ---------------------------------------------------------------------------
# Constants & data loaders live in app.components.explore_data (re-exported
# below). Provenance colour maps live in explore_provenance (re-exported above).
# ---------------------------------------------------------------------------

from app.components.explore_data import (  # noqa: E402,F401
    VALUE_TYPE_SCALAR,
    VALUE_TYPE_VECTOR,
    VALUE_TYPE_MATRIX,
    VALUE_TYPE_IMAGE,
    VALUE_TYPE_NAMES,
    QUALITY_COLORS,
    DEFAULT_QUALITY_COLOR,
    VIZ_MAX_POINTS,
    _VALUE_TYPE_OPTIONS,
    _local_to_utc_iso,
    _load_timeseries,
    _load_series_timeseries,
    _fetch_series_stats,
    _load_trace_data,
    _kind_options,
    _load_annotations,
    _api_list_annotations_for_channel,
    _load_series_annotations,
    _api_list_annotations_for_series,
    _load_equipment_events,
    _load_context_events,
    _RUNG_HINTS,
)


# ---------------------------------------------------------------------------
# Session state helpers
# ---------------------------------------------------------------------------


def _init_state() -> None:
    defaults: dict = {
        "explore_active_channels": [],  # list[int]
        "explore_channel_meta": {},     # channel_id -> channel dict (cached lookup)
        "explore_active_series": [],    # list[int] analysis_series_id (lab Traces)
        "explore_series_meta": {},      # series_id -> AnalysisSeries dict
        "explore_series_stats": {},     # series_id -> stats dict (cached)
        # Multi-plot workspace: streams stay in the canonical active_* lists; this
        # layer just groups them across one or more scalar plots.
        "explore_plots": [1],           # ordered list of plot ids
        "explore_next_plot_id": 2,      # next id handed out by "+ Add plot"
        "explore_plot_of": {},          # "ch:<id>" / "s:<id>" -> plot id
        "explore_target_plot": 1,       # plot new streams are added to
        "explore_campaign_filter_id": None,  # page-level campaign scope (None=off)
        "explore_start": date.today() - timedelta(days=30),
        "explore_end": date.today(),
        "explore_mode": "viz",
        "explore_data": {},  # (channel_id, start, end) → timeseries dict
        "explore_annotations": {},  # channel_id → list[dict]
        "explore_series_annotations": {},  # analysis_series_id → list[dict]
        "explore_eq_events": {},  # equipment_id → list[dict]
        "explore_ctx_events": {},  # stream_id → events on the levels it sat in
        "explore_channel_stats": {},     # channel_id -> stats dict (cached)
        "explore_selected_images": [],  # list[int] observation ids
        "explore_image_detail_ch": None,
        "explore_image_detail_obs": None,
        "explore_image_detail_ts": None,
        "_img_click_t": None,  # nonce of the last handled timeline-tick click
        "_show_annotation_dialog": False,
        "_ann_trace": None,  # (kind, id) of the stream the lightbox asked to annotate
        "_ann_obs_id": None,
        "_ann_start": None,
        "_ann_end": None,
        # Unified picker filter state
        "picker_campaign_id": None,
        "picker_location_id": None,
        "picker_parameter_id": None,
        "picker_equipment_id": None,
        "picker_vtype_id": None,
        "picker_search_text": "",
        # Provenance panel
        "explore_inspect_trail": [],       # list[tuple[str, int]] — current = trail[-1]
        "explore_provenance_cache": {},    # stream_id -> resolved provenance graph
        "explore_prov_tab": "Lineage",     # active sub-tab in the panel
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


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
    st.session_state.explore_data = {}
    st.session_state.explore_annotations = {}
    st.session_state.explore_series_annotations = {}
    st.session_state.explore_eq_events = {}
    st.session_state.explore_ctx_events = {}
    _invalidate_export_cache()


def _channel_label(ch: dict) -> str:
    eq = ch.get("equipment_identifier") or ch.get("display_name") or f"EQ-{ch.get('equipment_id') or '?'}"
    param = ch.get("parameter_name") or f"P-{ch.get('parameter_id', '?')}"
    vk = ch.get("value_kind_id")
    vtype = ch.get("value_type_name") or (VALUE_TYPE_NAMES.get(vk, "?") if isinstance(vk, int) else "?")
    return f"CH-{ch['channel_id']}: {eq} / {param} [{vtype}]"


# ---------------------------------------------------------------------------
# Multi-plot workspace helpers (scalar plots only)
# ---------------------------------------------------------------------------


def _stream_key(kind: str, sid: int) -> str:
    """Assignment-map key for a stream. kind is "ch" (sensor) or "s" (lab)."""
    return f"{kind}:{sid}"


def _plot_of(kind: str, sid: int) -> int:
    """Plot a stream is assigned to (defaults to the first plot)."""
    plots = st.session_state.explore_plots
    default = plots[0] if plots else 1
    return st.session_state.explore_plot_of.get(_stream_key(kind, sid), default)


def _assign_stream_to_plot(kind: str, sid: int, plot_id: int) -> None:
    st.session_state.explore_plot_of[_stream_key(kind, sid)] = plot_id


def _add_plot() -> int:
    """Append a new empty plot and make it the target for new streams."""
    pid = st.session_state.explore_next_plot_id
    st.session_state.explore_plots.append(pid)
    st.session_state.explore_next_plot_id = pid + 1
    st.session_state.explore_target_plot = pid
    return pid


def _delete_plot(plot_id: int) -> None:
    """Delete a plot. Its streams are not removed — they fall back to the first
    remaining plot (each stream keeps its own Remove for actual removal). Never
    deletes the last plot."""
    plots = st.session_state.explore_plots
    if plot_id not in plots or len(plots) <= 1:
        return
    plots.remove(plot_id)
    fallback = plots[0]
    for k, v in list(st.session_state.explore_plot_of.items()):
        if v == plot_id:
            st.session_state.explore_plot_of[k] = fallback
    if st.session_state.explore_target_plot == plot_id:
        st.session_state.explore_target_plot = fallback


def _render_plot_badges() -> None:
    """Plot-management zone: one cell per plot (the target takes new streams;
    "Delete" removes it) plus an Add-plot control.

    The target is named in words — "Plot 2 · target" — so the state is not
    carried by the button's colour alone.
    """
    plots = st.session_state.explore_plots
    target = st.session_state.explore_target_plot
    st.markdown(
        '<div class="deau-apparatus">Plots · new streams go to the plot marked target</div>',
        unsafe_allow_html=True,
    )
    cols = st.columns(len(plots) + 1)
    for i, pid in enumerate(plots):
        is_target = pid == target
        sel_col, del_col = cols[i].columns([3, 1])
        if sel_col.button(
            f"Plot {pid} · target" if is_target else f"Plot {pid}",
            key=f"seltgt_{pid}",
            type="primary" if is_target else "secondary",
            help="Send newly added streams to this plot",
            use_container_width=True,
        ):
            st.session_state.explore_target_plot = pid
            st.rerun()
        if del_col.button(
            "Delete", key=f"delplot_{pid}", disabled=len(plots) <= 1,
            help=f"Delete Plot {pid} (its streams move to the first remaining plot)",
        ):
            _delete_plot(pid)
            st.rerun()
    if cols[-1].button("Add plot", key="btn_add_plot", use_container_width=True):
        _add_plot()
        st.rerun()


def _streams_in_plot(
    plot_id: int, active_channels: list[int], active_series: list[int]
) -> tuple[list[int], list[int]]:
    chans = [c for c in active_channels if _plot_of("ch", c) == plot_id]
    sers = [s for s in active_series if _plot_of("s", s) == plot_id]
    return chans, sers


def _plot_move_control(col, kind: str, sid: int) -> None:
    """Per-chip selectbox to move a stream to another plot (only when >1 plot)."""
    plots = st.session_state.explore_plots
    if len(plots) <= 1:
        return
    current = _plot_of(kind, sid)
    labels = {f"Plot {p}": p for p in plots}
    cur_label = next((lbl for lbl, v in labels.items() if v == current), list(labels)[0])
    sel = col.selectbox(
        "Plot", list(labels), index=list(labels).index(cur_label),
        key=f"move_{kind}_{sid}", label_visibility="collapsed",
        help="Moves this stream to another plot in the workspace.",
    )
    if labels[sel] != current:
        _assign_stream_to_plot(kind, sid, labels[sel])
        st.rerun()


# ---------------------------------------------------------------------------
# Chart builders
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------


# --- Recording (ADR-0006 / ADR-0007, wayfinder tickets 004 + 007) -----------
#
# One gesture, one row. The user picks a *named pedigree rung* and a kind; the
# rung alone routes the write — the series takes the 5 verdicts and writes an
# Annotation, every other rung takes the 15 causes and writes an Event on that
# rung's arc FK. The Event/Annotation split never reaches the user's face.

_STREAM_RUNG = "__stream__"
_DEFAULT_RUNG = "equipment_id"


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


@st.dialog("Record what happened", width="large")
def _recording_dialog(
    streams: list[tuple[str, int]],
    start_time: str | None,
    end_time: str | None,
    observation_id: int | None = None,
) -> None:
    """``streams`` is what the user selected on the chart: (anchor kind, Stream_ID)
    pairs, where the kind is "channel" (sensor) or "series" (lab)."""
    if not streams:
        st.warning("Nothing selected.")
        return

    try:
        peds = [
            get_stream_pedigree(sid, start=start_time, end=end_time)
            for _kind, sid in streams
        ]
        verdicts = list_annotation_kinds()
        causes = list_event_kinds()
    except APIError as e:
        st.error(explain(e, action="recorded"))
        st.caption("Recording opens from the series' own lineage; that lookup failed.")
        return

    rungs = _shared_rungs([_pedigree_rungs(p) for p in peds])
    rung_keys = [_STREAM_RUNG] + [k for k in _RUNG_HINTS if k in rungs]
    stream_label = (
        _stream_label(peds[0]) if len(peds) == 1
        else f"The {len(peds)} selected series"
    )

    def _rung_label(key: str) -> str:
        if key == _STREAM_RUNG:
            return f"{stream_label}  ·  the series you're looking at"
        return f"{rungs[key][1]}  ·  {_RUNG_HINTS[key]}"

    target = st.selectbox(
        "What did this happen to?",
        rung_keys,
        index=rung_keys.index(_DEFAULT_RUNG) if _DEFAULT_RUNG in rung_keys else 0,
        format_func=_rung_label,
        key="rec_target",
        help=(
            "Everything these series passed through. Pick the rung it happened to — "
            "the series itself if the *data* is what's wrong."
        ),
    )
    on_stream = target == _STREAM_RUNG

    # The rung chose the vocabulary: verdicts about data, causes in the plant.
    kinds = verdicts if on_stream else causes
    id_key = "id" if on_stream else "event_kind_id"
    kind_ids = {k["name"]: k[id_key] for k in kinds}
    kind_help = {k["name"]: k.get("description") or "" for k in kinds}
    # NONE_LABEL first so nothing is silently preselected (house sentinel style);
    # Record stays disabled until a real kind is chosen.
    sel_kind = st.selectbox(
        "What's wrong with the data?" if on_stream else "What happened to it?",
        [NONE_LABEL] + list(kind_ids),
        index=0,
        format_func=lambda n: f"{n} — {kind_help[n]}" if kind_help.get(n) else n,
        key="rec_kind",
        help=(
            "A verdict about the data (drift, fouling, exclusion, …)." if on_stream
            else "Something that happened in the plant (cleaning, calibration, …)."
        ),
    )
    kind_name = None if sel_kind == NONE_LABEL else sel_kind

    when = st.segmented_control(
        "When", ["Moment", "Range", "Still going"], default="Range", key="rec_when"
    ) or "Range"
    col1, col2 = st.columns(2)
    t_start = col1.text_input(
        "Started",
        value=start_time or datetime.now(timezone.utc).isoformat(),
        key="rec_start",
    )
    t_end: str | None = None
    if when == "Range":
        t_end = col2.text_input("Ended", value=end_time or "", key="rec_end")
    else:
        col2.text_input(
            "Ended",
            value="not yet" if when == "Still going" else "—",
            disabled=True,
            key="rec_end_disabled",
        )

    pin = False
    if on_stream and observation_id is not None:
        pin = st.checkbox(
            f"Only the point I clicked (#{observation_id})",
            value=True,
            key="rec_pin",
            help=(
                "Pin this recording to the exact observation you clicked, instead "
                "of the whole selected range."
            ),
        )

    details = st.text_area(
        "Details",
        placeholder="Membrane fouled; cleaned with 5% HCl.",
        key="rec_details",
        help="Free-text note stored with the recording.",
    )

    if not st.button("Record", type="primary", disabled=not kind_name, key="rec_save"):
        return

    if on_stream:
        payload: dict = {
            "annotation_type": kind_ids[kind_name],
            "start_time": t_start,
            "end_time": t_end or None,
            "comment": details or None,
        }
        if pin:
            payload["observation_id"] = observation_id
        # One verdict per selected stream: N rows in one table, not a dual write.
        errors = []
        for anchor_kind, stream_id in streams:
            label = f"{'CH' if anchor_kind == 'channel' else 'LAB'}-{stream_id}"
            try:
                create_annotation(
                    stream_id=stream_id, data=payload, anchor_kind=anchor_kind
                )
            except APIError as e:
                if e.status_code == 422 and pin:
                    errors.append(
                        f"{label}: the point you clicked (#{observation_id}) is not "
                        "part of this series. Try refreshing the chart."
                    )
                else:
                    errors.append(f"{label}: {explain(e, action='recorded')}")
            except Exception as e:  # noqa: BLE001 - surface whatever the client raised
                errors.append(f"{label}: {e}")
        if errors:
            st.error("Some recordings failed:\n" + "\n".join(errors))
            return
        st.success(f"Recorded on {len(streams)} series.")
    else:
        try:
            create_event({
                "event_kind_id": kind_ids[kind_name],
                "start_datetime": t_start,
                "end_datetime": t_end or None,
                "is_instantaneous": when == "Moment",
                "notes": details or None,
                target: rungs[target][0],  # exactly one arc FK
            })
        except APIError as e:
            st.error(explain(e, action="recorded"))
            return
        st.success(f"Recorded on {rungs[target][1]}.")

    _invalidate_data_cache()
    st.rerun()


def _quality_preview_count(
    channel_ids: list[int], start_iso: str | None, end_iso: str | None
) -> int:
    """How many *already-loaded* points a rewrite would touch.

    An honest estimate, not a promise: the folio only knows the points it has
    loaded, so the dialog states plainly that stored points outside the loaded
    window are rewritten too.
    """

    def _parse(value):
        if not value:
            return None
        try:
            ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)

    lo, hi = _parse(start_iso), _parse(end_iso)
    if lo is None or hi is None or hi < lo:
        return 0
    wanted = set(channel_ids)
    count = 0
    for key, payload in (st.session_state.get("explore_data") or {}).items():
        ch_id = key[0] if isinstance(key, tuple) and key else None
        if ch_id not in wanted:
            continue
        for row in (payload or {}).get("data", []):
            ts = _parse(row.get("timestamp"))
            if ts is not None and lo <= ts <= hi:
                count += 1
    return count


@st.dialog("Rewrite quality codes", width="large")
def _quality_flag_dialog(
    channel_ids: list[int],
    start_time: str | None,
    end_time: str | None,
) -> None:
    """Not a recording: this **rewrites** the stored quality flag on every point in
    the range. Sensor-only, and deliberately not a tab on the Recording dialog —
    a recording is a claim you can retract, this is an edit to the data.

    Finding F14: the scope is shown *before* it is carried out — which channels,
    which window, which code, and how many loaded points — and the write is gated
    by an explicit acknowledgement. It is an edit, so it is isolated from the
    recording gesture."""
    st.warning(
        "This rewrites the stored quality code on every data point in the window, "
        "on every selected channel. It is an edit to the data, not a note."
    )

    try:
        qc_list = list_quality_codes()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    if not qc_list:
        st.warning("No quality codes available.")
        return

    qc_options = {
        f"{qc['name']} ({'usable' if qc.get('is_usable') else 'non-usable'})":
            qc["quality_code_id"]
        for qc in qc_list
    }
    sel_qc_label = st.selectbox(
        "Quality code *",
        list(qc_options),
        key="qc_sel",
        help=describe("Value", "QualityCode"),
    )

    col1, col2 = st.columns(2)
    qc_start = col1.text_input(
        "Start time (ISO)",
        value=start_time or datetime.now(timezone.utc).isoformat(),
        key="qc_start",
        help="First timestamp re-flagged.",
    )
    qc_end = col2.text_input(
        "End time (ISO)",
        value=end_time or datetime.now(timezone.utc).isoformat(),
        key="qc_end",
        help="Last timestamp re-flagged.",
    )

    # --- Preview: what will change, stated before it changes (F14) ---
    preview = _quality_preview_count(channel_ids, qc_start, qc_end)
    chans = ", ".join(f"CH-{c}" for c in channel_ids)
    st.markdown(
        '<div class="deau-card"><div class="deau-cb">'
        '<div class="deau-apparatus">This will rewrite</div>'
        f'<div class="deau-fact"><span>channels</span><b>{_html.escape(chans)}</b></div>'
        f'<div class="deau-fact"><span>window</span>'
        f'<b>{_html.escape(str(qc_start))} → {_html.escape(str(qc_end))}</b></div>'
        f'<div class="deau-fact"><span>new code</span>'
        f'<b>{_html.escape(sel_qc_label)}</b></div>'
        f'<div class="deau-fact"><span>≈ loaded points</span><b>{preview}</b></div>'
        "</div></div>",
        unsafe_allow_html=True,
    )
    st.caption(
        "Points stored outside the loaded window are rewritten too; the count above "
        "is only what this folio has loaded."
    )

    confirmed = st.checkbox(
        "I understand this rewrites stored quality codes",
        key="qc_confirm",
        help="Gates the rewrite; nothing changes until this is ticked.",
    )
    st.markdown('<div class="deau-seam"></div>', unsafe_allow_html=True)
    if not st.button(
        "Rewrite quality codes",
        key="btn_apply_qc",
        disabled=not confirmed,
    ):
        return

    errors = []
    total_updated = 0
    for ch_id in channel_ids:
        try:
            result = bulk_set_quality_code(
                channel_id=ch_id,
                start_time=qc_start,
                end_time=qc_end,
                quality_code_id=qc_options[sel_qc_label],
            )
            total_updated += result.get("updated_count", 0)
        except APIError as e:
            errors.append(f"CH-{ch_id}: {explain(e, action='rewritten')}")

    if errors:
        st.error("Some channels failed:\n" + "\n".join(errors))
    else:
        st.success(
            f"Quality code rewritten on {total_updated} row(s) across "
            f"{len(channel_ids)} channel(s)."
        )
        _invalidate_data_cache()
        st.rerun()


# ---------------------------------------------------------------------------
# Runhead — the folio's name + the Viz/Extract mode
# ---------------------------------------------------------------------------

_MODE_OPTIONS = ["Viz", "Extract"]


def _render_top_bar() -> None:
    """The runhead: the folio's name, and the Viz/Extract mode as one control.

    Viz draws at most :data:`VIZ_MAX_POINTS` points per sensor series (LTTB
    downsampling, display only); Extract plots every raw point. Exports always
    contain full-resolution data, so the choice never changes what is saved.
    """
    st.markdown(
        '<div class="deau-runhead">'
        '<span class="deau-apparatus">open_datEAUbase</span>'
        '<span class="deau-sp"></span>'
        '<span class="deau-apparatus">Visualize Data</span>'
        "</div>"
        '<div class="deau-hd"><h1>Visualize Data</h1>'
        '<span class="deau-stage-note">read what was recorded</span></div>',
        unsafe_allow_html=True,
    )

    if "explore_mode_pick" not in st.session_state:
        st.session_state["explore_mode_pick"] = (
            "Viz" if st.session_state.explore_mode == "viz" else "Extract"
        )
    mode_val = st.segmented_control(
        "Mode",
        _MODE_OPTIONS,
        key="explore_mode_pick",
        help=(
            f"Viz draws at most {VIZ_MAX_POINTS} points per sensor series (LTTB "
            "downsampling, for display only); Extract plots every raw point in the "
            "range. Exports always contain the full-resolution data."
        ),
    )
    if mode_val is not None:
        st.session_state.explore_mode = "viz" if mode_val == "Viz" else "extract"


_RANGE_PRESETS = ["Last 7 days", "Last 30 days", "All data", "Custom"]


def _range_preset_changed() -> None:
    """A range preset was picked: queue the new window for the next run.

    The date-input widgets are drawn after the segmented control, so a new value
    is queued in ``_tstrip_pending`` and applied at the top of the next run —
    Streamlit forbids writing a widget key after that widget has been drawn.
    """
    preset = st.session_state.get("explore_range_preset")
    gmin = st.session_state.get("_tstrip_min")
    gmax = st.session_state.get("_tstrip_max")
    end = gmax or date.today()
    if preset == "Last 7 days":
        st.session_state._tstrip_pending = (end - timedelta(days=7), end)
    elif preset == "Last 30 days":
        st.session_state._tstrip_pending = (end - timedelta(days=30), end)
    elif preset == "All data" and gmin and gmax:
        st.session_state._tstrip_pending = (gmin, gmax)
    else:
        # Custom keeps the window as it stands; the dates below are the control.
        return
    _invalidate_data_cache()


def _range_custom_changed() -> None:
    """A date was edited by hand: the window is a custom one, not a preset."""
    st.session_state.explore_range_preset = "Custom"
    _invalidate_data_cache()


def _render_time_strip(
    channel_meta: dict[int, dict],
    channel_stats: dict[int, dict | None],
    series_stats: dict[int, dict | None],
) -> None:
    """One time window for the whole folio: a preset control, then the dates.

    The window every chart, overlay and export reads. It is one control group —
    a preset (7 days / 30 days / all / custom) that drives the two dates, and the
    dates themselves for a custom span. Editing a date moves the preset to
    "Custom"; the populated span is printed so the window is never implied.
    """

    def _to_date(ts) -> date | None:
        if ts is None:
            return None
        return ts.date() if hasattr(ts, "date") else date.fromisoformat(str(ts)[:10])

    # Collect min/max across all active traces (eager stats already fetched at add time)
    all_min: list[date] = []
    all_max: list[date] = []
    for stats in channel_stats.values():
        if stats:
            d = _to_date(stats.get("min_timestamp"))
            if d:
                all_min.append(d)
            d = _to_date(stats.get("max_timestamp"))
            if d:
                all_max.append(d)
    for stats in series_stats.values():
        if stats:
            d = _to_date(stats.get("min_timestamp"))
            if d:
                all_min.append(d)
            d = _to_date(stats.get("max_timestamp"))
            if d:
                all_max.append(d)

    global_min = min(all_min) if all_min else None
    global_max = max(all_max) if all_max else None

    # Cache the span so the preset callback can compute the new window before the
    # script body runs again.
    st.session_state["_tstrip_min"] = global_min
    st.session_state["_tstrip_max"] = global_max

    # Apply any queued window *before* the date widgets are drawn so they pick it up.
    pending = st.session_state.get("_tstrip_pending")
    if pending is not None:
        st.session_state.explore_start, st.session_state.explore_end = pending
        del st.session_state["_tstrip_pending"]

    if "explore_range_preset" not in st.session_state:
        st.session_state["explore_range_preset"] = "Last 30 days"

    with st.container(border=True):
        st.markdown('<div class="deau-apparatus">Time window</div>', unsafe_allow_html=True)
        st.segmented_control(
            "Range",
            _RANGE_PRESETS,
            key="explore_range_preset",
            on_change=_range_preset_changed,
            label_visibility="collapsed",
            help=(
                "One window for every chart, overlay and export. Pick a preset, or "
                "set a custom span with the two dates below."
            ),
        )
        from_col, to_col = st.columns(2)
        # A range change must drop the id-keyed annotation/event caches; the
        # timeseries cache is range-keyed and refreshes itself.
        from_col.date_input(
            "From",
            key="explore_start",
            on_change=_range_custom_changed,
            help="Start of the window — charts, overlays and exports all read it.",
        )
        to_col.date_input(
            "To",
            key="explore_end",
            on_change=_range_custom_changed,
            help="End of the window (inclusive, to end of day).",
        )
        start = st.session_state.explore_start
        end = st.session_state.explore_end
        days = (end - start).days + 1 if start and end else 0
        st.markdown(
            f'<div class="deau-apparatus" style="margin-top:4px">'
            f"window · {start} → {end} · {days} day(s)</div>",
            unsafe_allow_html=True,
        )


# ---------------------------------------------------------------------------
# Unified picker (sensor Deployment Traces + lab AnalysisSeries)
# ---------------------------------------------------------------------------


def _deployment_trace_label(item: dict) -> str:
    """URI-style label for a sensor channel.

    Deployed:   Campaign › Location / Parameter (stream)
    Undeployed: [undeployed] Parameter (stream)

    The stream is named by its tag: one channel outlives the equipment wired to
    it, so equipment is only the fallback for a channel without a tag.
    """
    stream = item.get("tag_name") or item.get("equipment_identifier") or "?"
    parameter = item.get("parameter_name") or "?"
    if not item.get("is_deployed", True):
        return f"[undeployed] {parameter} ({stream})"
    campaign = item.get("campaign_name") or "—"
    location = item.get("sampling_point_label") or "?"
    return f"{campaign} › {location} / {parameter} ({stream})"


def _series_label(item: dict) -> str:
    """URI-style label: Campaign › Location / Parameter (Lab)."""
    campaign = item.get("campaign_name") or "—"
    location = item.get("sampling_point_label") or "?"
    parameter = item.get("parameter_name") or "?"
    return f"{campaign} › {location} / {parameter} (Lab)"


def _build_picker_opts(
    deployment_traces: list[dict],
    series_list: list[dict],
) -> tuple[
    dict[str, int | None],
    dict[str, int | None],
    dict[str, int | None],
    dict[str, int | None],
]:
    """Build campaign / location / parameter / equipment option dicts from the combined lists."""
    campaign_opts: dict[str, int | None] = {"(all campaigns)": None}
    location_opts: dict[str, int | None] = {"(all locations)": None}
    parameter_opts: dict[str, int | None] = {"(all parameters)": None}
    equipment_opts: dict[str, int | None] = {"(all equipment)": None}

    seen_campaigns: set = set()
    seen_locations: set = set()
    seen_parameters: set = set()
    seen_equipment: set = set()

    for item in deployment_traces:
        cid = item.get("campaign_id")
        if cid and cid not in seen_campaigns:
            seen_campaigns.add(cid)
            campaign_opts[item.get("campaign_name") or str(cid)] = cid
        lid = item.get("sampling_point_id")
        if lid and lid not in seen_locations:
            seen_locations.add(lid)
            location_opts[item.get("sampling_point_label") or str(lid)] = lid
        pid = item.get("parameter_id")
        if pid and pid not in seen_parameters:
            seen_parameters.add(pid)
            parameter_opts[item.get("parameter_name") or str(pid)] = pid
        eid = item.get("equipment_id")
        if eid and eid not in seen_equipment:
            seen_equipment.add(eid)
            equipment_opts[item.get("equipment_identifier") or str(eid)] = eid

    for item in series_list:
        cid = item.get("campaign_id")
        if cid and cid not in seen_campaigns:
            seen_campaigns.add(cid)
            campaign_opts[item.get("campaign_name") or str(cid)] = cid
        lid = item.get("sampling_point_id")
        if lid and lid not in seen_locations:
            seen_locations.add(lid)
            location_opts[item.get("sampling_point_label") or str(lid)] = lid
        pid = item.get("parameter_id")
        if pid and pid not in seen_parameters:
            seen_parameters.add(pid)
            parameter_opts[item.get("parameter_name") or str(pid)] = pid

    return campaign_opts, location_opts, parameter_opts, equipment_opts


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
    """Filter both lists by active dropdown values and text search."""
    needle = search_text.strip().lower()

    def dt_matches(item: dict) -> bool:
        if campaign_id is not None and item.get("campaign_id") != campaign_id:
            return False
        if location_id is not None and item.get("sampling_point_id") != location_id:
            return False
        if parameter_id is not None and item.get("parameter_id") != parameter_id:
            return False
        if equipment_id is not None and item.get("equipment_id") != equipment_id:
            return False
        if vtype_id is not None and item.get("value_kind_id") != vtype_id:
            return False
        if needle:
            haystack = " ".join([
                item.get("campaign_name") or "",
                item.get("sampling_point_label") or "",
                item.get("parameter_name") or "",
                item.get("equipment_identifier") or "",
            ]).lower()
            if needle not in haystack:
                return False
        return True

    def series_matches(item: dict) -> bool:
        if campaign_id is not None and item.get("campaign_id") != campaign_id:
            return False
        if location_id is not None and item.get("sampling_point_id") != location_id:
            return False
        if parameter_id is not None and item.get("parameter_id") != parameter_id:
            return False
        if vtype_id is not None and item.get("value_kind_id") != vtype_id:
            return False
        if needle:
            haystack = " ".join([
                item.get("campaign_name") or "",
                item.get("sampling_point_label") or "",
                item.get("parameter_name") or "",
            ]).lower()
            if needle not in haystack:
                return False
        return True

    return (
        [dt for dt in deployment_traces if dt_matches(dt)],
        [s for s in series_list if series_matches(s)],
    )


def _add_channel_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Add a sensor channel to the active plot from a deployment-trace-shaped meta
    dict (``channel_id`` + label fields). Returns True if newly added.

    Shared by the picker and the Provenance panel so both add paths stay in sync.
    """
    ch_id = node["channel_id"]
    active = st.session_state.explore_active_channels
    if ch_id in active:
        return False
    active.append(ch_id)
    st.session_state.explore_channel_meta[ch_id] = node
    _assign_stream_to_plot("ch", ch_id, st.session_state.explore_target_plot)
    _fetch_channel_stats(ch_id, node)
    # Only drop any previously-generated export zip so the user cannot download
    # a stale archive; keep explore_data intact so already-plotted streams stay cached.
    _invalidate_export_cache()
    if rerun:
        st.rerun()
    return True


def _add_series_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Add a lab AnalysisSeries to the active plot from a meta dict
    (``analysis_series_id`` + label fields). Returns True if newly added."""
    s_id = node["analysis_series_id"]
    active = st.session_state.explore_active_series
    if s_id in active:
        return False
    active.append(s_id)
    st.session_state.explore_series_meta[s_id] = node
    _assign_stream_to_plot("s", s_id, st.session_state.explore_target_plot)
    _fetch_series_stats(s_id)
    # Only drop any previously-generated export zip; keep explore_data cached.
    _invalidate_export_cache()
    if rerun:
        st.rerun()
    return True


def _add_node_to_plot(node: dict, *, rerun: bool = True) -> bool:
    """Dispatch a resolved provenance node to the right add-to-plot path."""
    if node.get("kind") == "series":
        return _add_series_to_plot(node, rerun=rerun)
    return _add_channel_to_plot(node, rerun=rerun)


_PICKER_WIDGET_KEYS = (
    "upicker_search",
    "upicker_campaign",
    "upicker_location",
    "upicker_parameter",
    "upicker_equipment",
    "upicker_vtype",
)

_PICKER_APPLIED_KEYS = (
    "picker_search_text",
    "picker_campaign_id",
    "picker_location_id",
    "picker_parameter_id",
    "picker_equipment_id",
    "picker_vtype_id",
)


def _picker_clear() -> None:
    """Reset every picker filter. Deferred one run: the Clear button is drawn
    *after* the form's widgets, so their keys cannot be written now."""
    st.session_state["_picker_clear_pending"] = True


def _render_unified_picker(
    deployment_traces: list[dict],
    series_list: list[dict],
) -> None:
    """Unified sensor + lab picker — search-first, with the rest disclosed.

    Sensor side: Deployment Traces (Channel × EquipmentLocationHistory, already
    filtered by the active time window by the caller). Lab side: AnalysisSeries,
    filtered in-memory. Both appear in one merged results list, distinguished by
    (Equipment) vs (Lab).

    Finding F3: the visible controls are a search box and two facets; Location,
    Equipment and Type sit behind one disclosure. Finding F19: the filters live
    in a form, so they land on "Apply filters" and never rerun the page per
    keystroke. Finding F18: one "Clear filters" resets the lot.
    """
    with st.expander("Add streams", expanded=True):
        # Honour a queued "Clear filters" before any widget is drawn so the
        # selectboxes re-initialise at their default option.
        if st.session_state.pop("_picker_clear_pending", False):
            st.session_state.picker_campaign_id = None
            st.session_state.picker_location_id = None
            st.session_state.picker_parameter_id = None
            st.session_state.picker_equipment_id = None
            st.session_state.picker_vtype_id = None
            st.session_state.picker_search_text = ""
            for wk in _PICKER_WIDGET_KEYS:
                st.session_state.pop(wk, None)

        applied_campaign = st.session_state.picker_campaign_id
        applied_location = st.session_state.picker_location_id
        applied_parameter = st.session_state.picker_parameter_id
        applied_equipment = st.session_state.picker_equipment_id
        applied_vtype = st.session_state.picker_vtype_id
        applied_search = st.session_state.picker_search_text

        campaign_opts, location_opts, parameter_opts, equipment_opts = (
            _build_picker_opts(deployment_traces, series_list)
        )

        def _selectbox_id(
            col,
            label: str,
            opts: dict[str, int | None],
            current: int | None,
            key: str,
            help: str | None = None,
        ) -> int | None:
            labels = list(opts.keys())
            cur_label = next((lbl for lbl, v in opts.items() if v == current), labels[0])
            sel = col.selectbox(
                label, labels, index=labels.index(cur_label), key=key, help=help
            )
            return opts[sel]

        st.markdown(
            '<div class="deau-apparatus">Find a stream</div>',
            unsafe_allow_html=True,
        )
        with st.form("picker_filters", clear_on_submit=False):
            new_search = st.text_input(
                "Search",
                value=applied_search,
                placeholder="location, parameter, equipment or campaign…",
                key="upicker_search",
                label_visibility="collapsed",
                help=(
                    "Free-text filter on the stream list below: a stream is kept when "
                    "the text appears in its campaign, location, parameter or equipment "
                    "name. Applies on top of the facets, when you press Apply."
                ),
            )
            c1, c2 = st.columns(2)
            new_campaign = _selectbox_id(
                c1, "Campaign", campaign_opts, applied_campaign, "upicker_campaign",
                help="Only streams measured under this campaign.",
            )
            new_parameter = _selectbox_id(
                c2, "Parameter", parameter_opts, applied_parameter, "upicker_parameter",
                help="Only streams measuring this parameter.",
            )

            with st.expander("More filters", expanded=any(
                v is not None
                for v in (applied_location, applied_equipment, applied_vtype)
            )):
                c3, c4, c5 = st.columns(3)
                new_location = _selectbox_id(
                    c3, "Location", location_opts, applied_location, "upicker_location",
                    help="Only streams sampled at this sampling location.",
                )
                new_equipment = _selectbox_id(
                    c4, "Equipment", equipment_opts, applied_equipment, "upicker_equipment",
                    help=(
                        "Only sensor channels on this equipment. Lab series have no "
                        "equipment, so picking one hides them."
                    ),
                )
                vtype_labels = list(_VALUE_TYPE_OPTIONS.keys())
                cur_vtype_label = next(
                    (lbl for lbl, v in _VALUE_TYPE_OPTIONS.items() if v == applied_vtype),
                    vtype_labels[0],
                )
                new_vtype = _VALUE_TYPE_OPTIONS[
                    c5.selectbox(
                        "Type", vtype_labels, index=vtype_labels.index(cur_vtype_label),
                        key="upicker_vtype",
                        help=(
                            "Only streams of this value shape. "
                            + describe("Channel", "value_kind_id")
                        ),
                    )
                ]

            submitted = st.form_submit_button("Apply filters", type="primary")

        if submitted:
            st.session_state.picker_search_text = new_search
            st.session_state.picker_campaign_id = new_campaign
            st.session_state.picker_location_id = new_location
            st.session_state.picker_parameter_id = new_parameter
            st.session_state.picker_equipment_id = new_equipment
            st.session_state.picker_vtype_id = new_vtype
            applied_campaign = new_campaign
            applied_location = new_location
            applied_parameter = new_parameter
            applied_equipment = new_equipment
            applied_vtype = new_vtype
            applied_search = new_search
            _invalidate_export_cache()

        st.button(
            "Clear filters",
            key="picker_clear",
            on_click=_picker_clear,
            help="Reset every filter above.",
        )
        st.divider()

        # --- Filter both lists on the *applied* values ---
        filtered_traces, filtered_series = _apply_picker_filters(
            deployment_traces, series_list,
            applied_campaign, applied_location, applied_parameter,
            applied_equipment, applied_vtype, applied_search or "",
        )

        # Build merged option dict: label -> ("channel"|"series", item)
        options: dict[str, tuple[str, dict]] = {}
        for dt in filtered_traces:
            lbl = _deployment_trace_label(dt)
            if lbl not in options:
                options[lbl] = ("channel", dt)
        for s in filtered_series:
            lbl = _series_label(s)
            if lbl not in options:
                options[lbl] = ("series", s)

        sel_kind: str | None = None
        sel_item: dict | None = None

        if not options:
            st.caption("No streams match these filters.")
            st.caption("Nothing was hidden by a load failure — widen the filters and apply again.")
        else:
            st.markdown(
                f'<div class="deau-apparatus">{len(options)} stream(s) match</div>',
                unsafe_allow_html=True,
            )
            sel_label = st.selectbox(
                "Matching streams",
                list(options.keys()),
                key="upicker_trace_select",
                label_visibility="collapsed",
                help=(
                    "The streams left by the filters above. The one picked here is what "
                    "'+ Add to plot' adds to the target plot; (Lab) entries are analysis "
                    "series, the others are sensor channels."
                ),
            )
            sel_kind, sel_item = options[sel_label]

        if st.button(
            "+ Add to plot",
            type="primary",
            disabled=sel_item is None,
            key="upicker_add_btn",
        ):
            if sel_kind == "channel" and sel_item is not None:
                if not _add_channel_to_plot(sel_item):
                    st.info("Channel already in plot.")
            elif sel_kind == "series" and sel_item is not None:
                if not _add_series_to_plot(sel_item):
                    st.info("Series already in plot.")


# ---------------------------------------------------------------------------
# Active series chips row
# ---------------------------------------------------------------------------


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


def _render_stream_row(kind: str, sid: int, label: str, stats: dict | None) -> bool:
    """One stream in the folio: label, span, freshness, and its own gestures.

    Returns True when the user asked to remove it. ``kind`` is "ch" or "s".
    """
    min_str, max_str, (fresh_kind, fresh_label) = _stream_stats_span(stats)
    multi = len(st.session_state.explore_plots) > 1
    with st.container(border=True):
        top = st.columns([5, 2])
        top[0].markdown(label)
        top[1].markdown(
            theme.mark(fresh_kind, fresh_label), unsafe_allow_html=True
        )
        st.markdown(
            f'<div class="deau-apparatus">first {min_str} · last {max_str}</div>',
            unsafe_allow_html=True,
        )
        if multi:
            bcols = st.columns([2, 1, 1])
        else:
            bcols = st.columns([1, 1])
        off = 0
        if multi:
            _plot_move_control(bcols[0], kind, sid)
            off = 1
        if bcols[off].button(
            "Story", key=f"{'insp' if kind == 'ch' else 's_insp'}_{sid}",
            help="Open this stream's lineage and its story",
        ):
            _inspect_stream("channel" if kind == "ch" else "series", sid)
        if bcols[off + 1].button(
            "Remove", key=f"{'rm' if kind == 'ch' else 's_rm'}_{sid}",
            help="Take this stream out of the folio — the readings stay stored",
        ):
            return True
    return False


def _render_active_chips(channel_meta: dict[int, dict]) -> None:
    """The sensor streams in the folio, each with its span and freshness mark."""
    active = st.session_state.explore_active_channels

    if not active and not st.session_state.explore_active_series:
        st.caption("No streams in the folio yet — find one above.")
        return

    to_remove: list[int] = []
    for ch_id in active:
        meta = channel_meta.get(ch_id, {})
        label = _deployment_trace_label(meta) if meta else f"CH-{ch_id}"
        stats = _fetch_channel_stats(ch_id, meta)
        if _render_stream_row("ch", ch_id, label, stats):
            to_remove.append(ch_id)

    for ch_id in to_remove:
        st.session_state.explore_active_channels.remove(ch_id)
        st.session_state.explore_channel_meta.pop(ch_id, None)
        st.session_state.explore_channel_stats.pop(ch_id, None)
        st.session_state.explore_plot_of.pop(_stream_key("ch", ch_id), None)
        _invalidate_data_cache()
        st.rerun()


def _render_series_chips(series_meta: dict[int, dict]) -> None:
    """The lab series in the folio, each with its span and freshness mark."""
    active = st.session_state.explore_active_series
    if not active:
        return

    to_remove: list[int] = []
    for s_id in active:
        meta = series_meta.get(s_id, {})
        label = _series_label(meta) if meta else f"LAB-{s_id}"
        stats = _fetch_series_stats(s_id)
        if _render_stream_row("s", s_id, label, stats):
            to_remove.append(s_id)

    for s_id in to_remove:
        st.session_state.explore_active_series.remove(s_id)
        st.session_state.explore_series_meta.pop(s_id, None)
        st.session_state.explore_series_stats.pop(s_id, None)
        st.session_state.explore_plot_of.pop(_stream_key("s", s_id), None)
        _invalidate_data_cache()
        st.rerun()


# ---------------------------------------------------------------------------
# Provenance panel
# ---------------------------------------------------------------------------


def _inspect_stream(kind: str, stream_id: int) -> None:
    """Push a stream onto the breadcrumb trail and rerun. The trail is independent
    of the active-plot lists (inspecting never requires a stream to be plotted),
    so removing a plotted stream can never desync it."""
    trail = st.session_state.explore_inspect_trail
    if not trail or trail[-1] != (kind, stream_id):
        trail.append((kind, stream_id))
    st.rerun()


def _render_stream_story_panel() -> None:
    """Stream Story — the additive narrative for the currently-inspected stream.

    The provenance DAG and time-series history already live in Explore; this
    panel adds what the stream records, where it has been, its freshness, and
    its annotation log, reusing the shared entity_story components.
    """
    trail = st.session_state.explore_inspect_trail
    if not trail:
        return
    _, stream_id = trail[-1]
    try:
        s = get_stream_story(stream_id)
    except APIError:
        return

    story.inject()
    rec = s["record"]
    title = rec.get("parameter_name") or rec.get("label") or f"Stream {stream_id}"
    with st.expander(f"📖 Stream Story — {title}", expanded=False):
        c1, c2 = st.columns(2)
        with c1:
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
        with c2:
            st.markdown("#### Where it's been")
            locs = s["location_history"]
            if locs:
                for loc in locs:
                    span = str(loc.get("valid_from") or "")[:10]
                    span += f" → {str(loc.get('valid_to'))[:10]}" if loc.get("valid_to") else " → now"
                    eq = f" · {loc['equipment']}" if loc.get("equipment") else ""
                    st.markdown(f"- **{loc.get('location') or '?'}** "
                                f"<span class='deau-stale'>{span}{eq}</span>",
                                unsafe_allow_html=True)
            else:
                st.caption("No location history.")
        st.markdown(f"#### Annotations on this stream · {len(s['annotations'])}")
        story.annotation_feed(s["annotations"])


# ---------------------------------------------------------------------------
# Visualization renderers (unchanged logic, reorganized into functions)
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
    st.dataframe(df_ov, use_container_width=True, hide_index=True)


def _render_scalar_view(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
    suffix: str = "",
) -> None:
    # ``suffix`` namespaces every widget key so this view can be rendered once
    # per plot (multi-plot workspace) without colliding Streamlit keys.
    active_series = active_series or []
    series_meta = series_meta or {}
    scalar_channels = [
        ch
        for ch in active_channels
        if channel_meta.get(ch, {}).get("value_kind_id") in (None, VALUE_TYPE_SCALAR)
    ]
    scalar_series = [
        s
        for s in active_series
        if series_meta.get(s, {}).get("value_kind_id") in (None, VALUE_TYPE_SCALAR)
    ]
    if not scalar_channels and not scalar_series:
        st.info("No scalar streams in the active selection.")
        return

    mode = st.session_state.explore_mode
    if mode == "viz":
        st.caption(
            f"Visualization mode — up to {VIZ_MAX_POINTS} points per sensor series "
            "(LTTB downsampled). Lab points (diamonds) are shown in full."
        )
    else:
        st.caption("Extraction mode — full raw data displayed.")

    option, series_index_map, overlay_rows = build_scalar_echarts_option(
        scalar_channels, channel_meta, mode, scalar_series, series_meta
    )
    # ECharts canvas chart: native dataZoom (slider + scroll/pinch) for zoom.
    # Selection has two paths that both return the same (seriesIndex, dataIndex)
    # shape: click a marker (single point — reliable + discoverable) or use the
    # toolbox brush (rect / polygon / lineX) for multi-select. resolve_brush_selection
    # maps either back to stream/observation identity.
    brush_payload = st_echarts(
        options=option,
        events={"click": CLICK_SELECTED_JS, "brushSelected": BRUSH_SELECTED_JS},
        height="480px",
        key=f"scalar_chart{suffix}",
    )
    sel = resolve_brush_selection(brush_payload, series_index_map)
    sensor_pts = sel["sensor_pts"]
    lab_pts = sel["lab_pts"]
    selected_pts = sensor_pts + lab_pts

    # The selection *is* the target: (anchor kind, Stream_ID) is what Recording
    # writes on, whether the rung it lands on is the series or something upstream.
    streams: list[tuple[str, int]] = [
        ("channel", ch) for ch in sorted({p["id"] for p in sensor_pts})
    ] + [("series", s) for s in dict.fromkeys(p["id"] for p in lab_pts)]
    sensor_sel_ids = [sid for kind, sid in streams if kind == "channel"]
    sel_times = [p["x"] for p in selected_pts if p.get("x")]
    t_start_sel = str(min(sel_times)) if sel_times else None
    t_end_sel = str(max(sel_times)) if sel_times else None
    # One clicked point pins the recording to that exact replicate.
    single_obs_id = selected_pts[0].get("obs_id") if len(selected_pts) == 1 else None

    st.markdown(
        '<div class="deau-seam"></div>'
        '<div class="deau-apparatus">Record from the selection</div>',
        unsafe_allow_html=True,
    )
    if not selected_pts:
        st.caption(
            "Click a point — or use the brush tool (top-right of the chart) to "
            "box / lasso-select several — to choose what a recording is about. "
            "Recordings apply to the selected points, not the view range. "
            "Scroll or drag the bottom slider to zoom."
        )

    st.caption(f"**Selected observations** · {len(selected_pts)}")
    if selected_pts:
        sel_rows = [
            {"Stream": f"CH-{p['id']}", "Kind": "sensor",
             "Timestamp": p["x"], "Value": p["y"], "Observation": p.get("obs_id")}
            for p in sensor_pts
        ] + [
            {"Stream": f"LAB-{p['id']}", "Kind": "lab",
             "Timestamp": p["x"], "Value": p["y"], "Observation": p.get("obs_id")}
            for p in lab_pts
        ]
        st.dataframe(
            pd.DataFrame(sel_rows), use_container_width=True, hide_index=True
        )

        rec_col, qc_col = st.columns(2)
        if rec_col.button(
            "Record what happened", type="primary", key=f"btn_record{suffix}"
        ):
            _recording_dialog(
                streams=streams,
                start_time=t_start_sel,
                end_time=t_end_sel if not single_obs_id else None,
                observation_id=single_obs_id,
            )
        # Rewriting quality codes is an edit, not a claim — its own gesture, and
        # sensor-only (lab values carry no quality flag).
        if sensor_sel_ids and qc_col.button(
            "Rewrite quality codes…", key=f"btn_qc{suffix}"
        ):
            _quality_flag_dialog(
                channel_ids=sensor_sel_ids,
                start_time=t_start_sel,
                end_time=t_end_sel,
            )
    else:
        st.caption("— none —")

    _render_overlay_table(overlay_rows)

    # Bulk export of all active streams lives at the page level (see
    # _render_export_section), not per value-type view.


def _render_vector_view(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
) -> None:
    options = _kind_options(
        VALUE_TYPE_VECTOR, active_channels, channel_meta,
        active_series or [], series_meta or {},
    )
    if not options:
        st.info("No vector streams in the active selection.")
        return

    sel_label = st.selectbox(
        "Select stream to display",
        list(options.keys()),
        key="vec_chan_sel",
        help="Which of the selected vector streams to plot. Vector streams store one array of values per timestamp (e.g. a particle-size distribution).",
    )
    trace = options[sel_label]

    as_3d = st.toggle(
        "Show as 3D surface",
        value=False,
        key="vec_3d",
        help="Plot bin × time × value as a surface instead of a stack of 2D lines.",
    )

    data = _load_trace_data(trace)
    if data is None:
        return

    rows = data.get("data", [])
    if not rows:
        st.info("No data in the selected time range.")
        return

    if as_3d:
        st_echarts(
            options=build_vector_surface_option(data),
            height="520px",
            key="vector_chart_3d",
        )
    else:
        st_echarts(
            options=build_vector_heatmap_option(data),
            height="440px",
            key="vector_chart_2d",
        )

    st.subheader("Slice view")
    slice_type = st.radio(
        "Slice type",
        ["None", "Time slice (value vs bin)", "Bin slice (value vs time)"],
        horizontal=True,
        key="vec_slice_type",
        help="Cut the vector series along one axis: a time slice shows every bin at one timestamp; a bin slice shows one bin over time.",
    )
    if slice_type == "Time slice (value vs bin)":
        timestamps = sorted({str(r.get("timestamp", "")) for r in rows})
        sel_ts = st.select_slider("Timestamp", options=timestamps, key="vec_slice_ts")
        st_echarts(
            options=build_vector_slice_time_option(data, sel_ts),
            height="320px",
            key="vec_slice_time_chart",
        )
    elif slice_type == "Bin slice (value vs time)":
        df_rows = pd.DataFrame(rows)
        bin_label_map = (
            df_rows.drop_duplicates("bin_index")
            .set_index("bin_index")
            .apply(_bin_label, axis=1)
        )
        bin_options = {str(lbl): int(str(idx)) for idx, lbl in sorted(bin_label_map.items())}
        sel_bin_label = st.select_slider("Bin", options=list(bin_options.keys()), key="vec_slice_bin")
        sel_bin_idx = bin_options[sel_bin_label]
        st_echarts(
            options=build_vector_slice_bin_option(data, sel_bin_idx),
            height="320px",
            key="vec_slice_bin_chart",
        )

    if trace[0] == "channel":
        if st.button("Record what happened", key="vec_ann_btn"):
            _recording_dialog(
                streams=[("channel", trace[1])],
                start_time=_local_to_utc_iso(st.session_state.explore_start),
                end_time=_local_to_utc_iso(st.session_state.explore_end, end_of_day=True),
            )



def _render_matrix_view(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
) -> None:
    options = _kind_options(
        VALUE_TYPE_MATRIX, active_channels, channel_meta,
        active_series or [], series_meta or {},
    )
    if not options:
        st.info("No matrix streams in the active selection.")
        return

    sel_label = st.selectbox(
        "Select stream",
        list(options.keys()),
        key="mat_chan_sel",
        help="Which of the selected matrix streams to plot. Matrix streams store a 2D grid of values per timestamp (e.g. a fluorescence EEM).",
    )
    trace = options[sel_label]

    data = _load_trace_data(trace)
    if data is None:
        return
    rows = data.get("data", [])
    if not rows:
        st.info("No data in the selected time range.")
        return

    view_mode = st.radio(
        "View mode",
        [
            "Time slice (heatmap at timestamp)",
            "Row slice (time series)",
            "Column slice (time series)",
        ],
        key="mat_view_mode",
        help="Cut the matrix along one axis: a time slice shows the whole grid at one timestamp; a row or column slice follows a single bin over time.",
        horizontal=True,
    )

    df = pd.DataFrame(rows)
    timestamps = sorted(df["timestamp"].astype(str).unique().tolist())

    if view_mode == "Time slice (heatmap at timestamp)":
        sel_ts = st.select_slider("Timestamp", options=timestamps, key="mat_ts_slider")
        st_echarts(
            options=build_matrix_timeslice_option(data, sel_ts),
            height="440px",
            key="matrix_chart",
        )

    elif view_mode == "Row slice (time series)":
        row_label_map = _matrix_axis_label_map(df, "row")
        row_options = {str(label): idx for idx, label in sorted(row_label_map.items())}
        sel_row_label = st.selectbox(
            "Row bin",
            list(row_options.keys()),
            key="mat_row_sel",
            help="Which row of the matrix to follow over time.",
        )
        sel_row = row_options[sel_row_label]
        st_echarts(
            options=build_matrix_slice_line_option(data, "row", sel_row),
            height="380px",
            key="matrix_row_chart",
        )

    else:
        col_label_map = _matrix_axis_label_map(df, "col")
        col_options = {str(label): idx for idx, label in sorted(col_label_map.items())}
        sel_col_label = st.selectbox(
            "Column bin",
            list(col_options.keys()),
            key="mat_col_sel",
            help="Which column of the matrix to follow over time.",
        )
        sel_col = col_options[sel_col_label]
        st_echarts(
            options=build_matrix_slice_line_option(data, "col", sel_col),
            height="380px",
            key="matrix_col_chart",
        )



def _render_image_view(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
) -> None:
    options = _kind_options(
        VALUE_TYPE_IMAGE, active_channels, channel_meta,
        active_series or [], series_meta or {},
    )
    if not options:
        st.info("No image streams in the active selection.")
        return

    sel_label = st.selectbox(
        "Select image stream",
        list(options.keys()),
        key="img_chan_sel",
        help="Which of the selected image streams to browse. Image streams store one picture per timestamp.",
    )
    trace = options[sel_label]
    is_channel = trace[0] == "channel"
    t_id = trace[1]

    data = _load_trace_data(trace)
    if data is None:
        return
    rows = data.get("data", [])
    if not rows:
        st.info("No images in the selected time range.")
        return

    st.markdown(f"**{len(rows)} image(s)** in range. Click to view full size.")

    # Fetched once and reused by both the timeline (as data URIs, hovered) and the
    # gallery below (raw bytes).
    thumbs: dict[int, bytes] = {}
    for r in rows:
        try:
            thumbs[r["observation_id"]] = get_image_thumbnail(r["observation_id"])
        except APIError:
            pass

    # Same overlay the scalar chart draws: this stream's annotations, its
    # equipment's lifecycle events (sensor channels) and the events filed on the
    # levels it sat in.
    eq_id = channel_meta.get(t_id, {}).get("equipment_id") if is_channel else None
    eq_label = channel_meta.get(t_id, {}).get("equipment_identifier") or f"EQ-{eq_id}"
    option, overlay_rows = build_image_timeline_option(
        rows,
        {obs: thumbnail_data_uri(b) for obs, b in thumbs.items()},
        annotations=(
            _load_annotations(t_id) if is_channel else _load_series_annotations(t_id)
        ),
        events=_load_equipment_events(eq_id) if eq_id is not None else [],
        context_events=_load_context_events(t_id),
        source=f"CH-{t_id}" if is_channel else f"LAB-{t_id}",
        equipment_label=eq_label,
    )
    clicked = st_echarts(
        option,
        events={"click": IMAGE_CLICK_JS},
        height=IMAGE_TIMELINE_HEIGHT,
        key=f"img_timeline_{trace[0]}_{t_id}",
    )
    st.caption(
        "Each tick is one image — hover to preview, click to open it. Dashed lines "
        "and shaded bands are annotations and equipment events."
    )

    # The component replays its last value on every rerun; the click's nonce is what
    # distinguishes a fresh click from that replay (see IMAGE_CLICK_JS).
    if clicked and clicked.get("t") != st.session_state._img_click_t:
        st.session_state._img_click_t = clicked["t"]
        ts_of = {r.get("observation_id"): str(r.get("timestamp", "")) for r in rows}
        st.session_state.explore_image_detail_ch = trace
        st.session_state.explore_image_detail_obs = clicked["obs"]
        st.session_state.explore_image_detail_ts = ts_of.get(clicked["obs"], "")
        st.rerun()

    _render_overlay_table(overlay_rows)

    selected_obs = st.session_state.explore_selected_images

    cols_per_row = 4
    for idx, img_meta in enumerate(rows):
        if idx % cols_per_row == 0:
            cols = st.columns(cols_per_row)
        col_obj = cols[idx % cols_per_row]
        ts_str = str(img_meta.get("timestamp", ""))
        # An image is its Observation: lab replicates of one sample all share the
        # sample-collection timestamp, so a ts key would show one picture N times.
        obs_id = img_meta.get("observation_id")
        wkey = f"{trace[0]}_{t_id}_{obs_id}"
        with col_obj:
            is_checked = st.checkbox(
                "Select",
                value=obs_id in selected_obs,
                key=f"img_sel_{wkey}",
                label_visibility="collapsed",
                help="Tick to include this image in the download.",
            )
            if is_checked and obs_id not in selected_obs:
                selected_obs.append(obs_id)
            elif not is_checked and obs_id in selected_obs:
                selected_obs.remove(obs_id)

            if obs_id in thumbs:
                st.image(thumbs[obs_id], caption=ts_str[:16], use_container_width=True)
            else:
                st.caption(
                    f"[{img_meta.get('image_width', '?')}x{img_meta.get('image_height', '?')}]"
                )
                st.caption(ts_str[:16])

            if st.button("View", key=f"view_{wkey}"):
                st.session_state.explore_image_detail_ch = trace
                st.session_state.explore_image_detail_obs = obs_id
                st.session_state.explore_image_detail_ts = ts_str
                st.rerun()

    if st.session_state.explore_image_detail_ch is not None:
        _image_viewer_dialog(
            trace=st.session_state.explore_image_detail_ch,
            observation_id=st.session_state.explore_image_detail_obs,
            timestamp=st.session_state.explore_image_detail_ts,
        )
        st.session_state.explore_image_detail_ch = None
        st.session_state.explore_image_detail_obs = None
        st.session_state.explore_image_detail_ts = None

    st.divider()
    # Annotations span a time range, so map the selected images back to their times.
    selected_ts = [
        str(r.get("timestamp", "")) for r in rows if r.get("observation_id") in selected_obs
    ]
    if selected_obs:
        st.markdown(f"**{len(selected_obs)} image(s) selected.**")
        if st.button("Record what happened", type="primary"):
            # An image *is* its observation, so a single selected image pins the
            # recording to that exact replicate — co-timed lab replicates would
            # otherwise all be tagged by a shared timestamp.
            single_obs = selected_obs[0] if len(selected_obs) == 1 else None
            _recording_dialog(
                streams=[("channel" if is_channel else "series", t_id)],
                start_time=min(selected_ts) if selected_ts else None,
                end_time=(
                    max(selected_ts) if selected_ts and not single_obs else None
                ),
                observation_id=single_obs,
            )
    else:
        st.caption("Check image thumbnails above to select them for bulk actions.")



# ---------------------------------------------------------------------------
# Dynamic visualization area
# ---------------------------------------------------------------------------


def _render_visualization_area(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
) -> None:
    """Render the visualization area.

    Scalar streams render in a multi-plot workspace — one ECharts chart per plot,
    grouped by each stream's plot assignment (see _streams_in_plot). Vector /
    matrix / image are single-stream pickers, so they render once over all active
    streams (multi-plot adds nothing there)."""
    active_series = active_series or []
    series_meta = series_meta or {}

    if not active_channels and not active_series:
        st.markdown(
            theme.next_action(
                "Add a stream and its readings appear here.",
                "Search for a location, parameter or campaign in the picker on the "
                "left, choose a stream, and add it to the folio. The readings never "
                "leave the database — this only changes what the folio shows.",
                "Pick a stream →",
            ),
            unsafe_allow_html=True,
        )
        return

    def _is_scalar(vt) -> bool:
        return vt in (None, VALUE_TYPE_SCALAR)

    scalar_present = any(
        _is_scalar(channel_meta.get(c, {}).get("value_kind_id")) for c in active_channels
    ) or any(
        _is_scalar(series_meta.get(s, {}).get("value_kind_id")) for s in active_series
    )

    plots = st.session_state.explore_plots

    # --- Scalar multi-plot workspace ---
    if scalar_present or len(plots) > 1:
        _render_plot_badges()
        for plot_id in plots:
            p_chans, p_sers = _streams_in_plot(plot_id, active_channels, active_series)
            with st.container(border=True):
                st.markdown(f"**Plot {plot_id}**")
                _render_scalar_view(
                    p_chans, channel_meta, p_sers, series_meta,
                    suffix=f"_p{plot_id}",
                )

    # --- Non-scalar views (vector / matrix / image), once over all streams ---
    non_scalar = [VALUE_TYPE_VECTOR, VALUE_TYPE_MATRIX, VALUE_TYPE_IMAGE]
    types_present = [
        vt for vt in non_scalar
        if any(channel_meta.get(c, {}).get("value_kind_id") == vt for c in active_channels)
        or any(series_meta.get(s, {}).get("value_kind_id") == vt for s in active_series)
    ]
    if not types_present:
        return

    render_map = {
        VALUE_TYPE_VECTOR: lambda: _render_vector_view(
            active_channels, channel_meta, active_series, series_meta
        ),
        VALUE_TYPE_MATRIX: lambda: _render_matrix_view(
            active_channels, channel_meta, active_series, series_meta
        ),
        VALUE_TYPE_IMAGE: lambda: _render_image_view(
            active_channels, channel_meta, active_series, series_meta,
        ),
    }

    if len(types_present) == 1:
        render_map[types_present[0]]()
        return

    tab_names = [VALUE_TYPE_NAMES[vt] for vt in types_present]
    tabs = st.tabs(tab_names)
    for tab, vt in zip(tabs, types_present):
        with tab:
            render_map[vt]()


# ---------------------------------------------------------------------------
# Bulk export: zip of per-stream CSV (UTC) + pedigree YAML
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
    """Assemble export-entry dicts per active stream (raw UTC data + overlay
    annotations/events + pedigree + full provenance + images) and collect any
    per-stream fetch warnings rather than silently dropping errors."""
    start_iso = _local_to_utc_iso(st.session_state.explore_start)
    end_iso = _local_to_utc_iso(st.session_state.explore_end, end_of_day=True)
    entries: list[dict] = []
    warnings: list[str] = []

    for ch_id in active_channels:
        meta = channel_meta.get(ch_id, {})
        stream_label = f"CH-{ch_id}"
        try:
            data = get_channel_timeseries(ch_id, start=start_iso, end=end_iso)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch timeseries ({exc.message})")
            continue
        try:
            anns = [
                export.overlay_from_annotation(a)
                for a in _raw_annotations(
                    f"/timeseries/{ch_id}/annotations", start_iso, end_iso
                )
            ]
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch annotations ({exc.message})")
            anns = []
        events = []
        eq_id = meta.get("equipment_id")
        if eq_id:
            try:
                events = [
                    export.overlay_from_event(e)
                    for e in get_equipment_events(eq_id, from_dt=start_iso, to_dt=end_iso)
                ]
            except APIError as exc:
                warnings.append(
                    f"{stream_label}: failed to fetch equipment events ({exc.message})"
                )
                events = []
        images = (
            _stream_images(data, warnings=warnings, stream_label=stream_label)
            if meta.get("value_kind_id") == VALUE_TYPE_IMAGE
            else {}
        )
        try:
            pedigree = get_stream_pedigree(ch_id, start=start_iso, end=end_iso)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch pedigree ({exc.message})")
            pedigree = {}
        try:
            provenance = get_stream_provenance(ch_id)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch provenance ({exc.message})")
            provenance = {}
        entries.append({
            "filename": _stream_export_filename("CH", ch_id, meta),
            "stream_id": ch_id,
            "stream_kind": "sensor",
            "value_kind": meta.get("value_kind_id"),
            "data": data or {},
            "annotations": anns,
            "events": events,
            "pedigree": pedigree,
            "provenance": provenance,
            "images": images,
        })

    for s_id in active_series:
        meta = series_meta.get(s_id, {})
        stream_label = f"LAB-{s_id}"
        try:
            data = get_analysis_series_timeseries(s_id, start=start_iso, end=end_iso)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch timeseries ({exc.message})")
            continue
        try:
            anns = [
                export.overlay_from_annotation(a)
                for a in _raw_annotations(
                    f"/analysis-series/{s_id}/annotations", start_iso, end_iso
                )
            ]
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch annotations ({exc.message})")
            anns = []
        images = (
            _stream_images(data, warnings=warnings, stream_label=stream_label)
            if meta.get("value_kind_id") == VALUE_TYPE_IMAGE
            else {}
        )
        try:
            pedigree = get_stream_pedigree(s_id, start=start_iso, end=end_iso)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch pedigree ({exc.message})")
            pedigree = {}
        try:
            provenance = get_stream_provenance(s_id)
        except APIError as exc:
            warnings.append(f"{stream_label}: failed to fetch provenance ({exc.message})")
            provenance = {}
        entries.append({
            "filename": _stream_export_filename("LAB", s_id, meta),
            "stream_id": s_id,
            "stream_kind": "lab",
            "value_kind": meta.get("value_kind_id"),
            "data": data or {},
            "annotations": anns,
            "events": [],  # lab series have no equipment events
            "pedigree": pedigree,
            "provenance": provenance,
            "images": images,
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


def _render_export_section(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    active_series: list[int],
    series_meta: dict[int, dict],
    campaigns: list[dict] | None = None,
) -> None:
    """Two-step export: 'Generate export' builds the zip once into session_state,
    then 'Download zip' serves it (avoids rebuilding on every rerun)."""
    if not active_channels and not active_series:
        _invalidate_export_cache()
        return

    sig = _export_signature(active_channels, active_series)
    if (
        st.session_state.get("explore_export_zip") is not None
        and st.session_state.get("explore_export_signature") != sig
    ):
        _invalidate_export_cache()

    st.markdown('<div class="deau-seam"></div>', unsafe_allow_html=True)
    st.markdown('<div class="deau-apparatus">Export</div>', unsafe_allow_html=True)
    n = len(active_channels) + len(active_series)
    st.caption(
        f"Bundle all {n} active stream(s) as a zip: one CSV per stream "
        "(UTC timestamps, plus annotation & equipment-event columns), a "
        "pedigree + provenance YAML for each, and a manifest.yaml."
    )
    if st.button("Generate export", key="btn_generate_export"):
        with st.spinner("Building export…"):
            extra_warnings: list[str] = []
            try:
                quality_labels = {
                    q["quality_code_id"]: q.get("name") for q in list_quality_codes()
                }
            except APIError as exc:
                quality_labels = {}
                extra_warnings.append(
                    f"Quality code labels unavailable ({exc.message}); raw codes exported."
                )
            entries, warnings = _build_export_entries(
                active_channels, channel_meta, active_series, series_meta
            )
            all_warnings = [*extra_warnings, *warnings]
            if entries:
                export_context, context_warnings = _build_export_context(campaigns)
                all_warnings.extend(context_warnings)
                st.session_state.explore_export_zip = export.build_export_zip(
                    entries, quality_labels, export_context=export_context
                )
                st.session_state.explore_export_count = len(entries)
                st.session_state.explore_export_signature = sig
                st.session_state.explore_export_warnings = all_warnings
            else:
                _invalidate_export_cache()
                st.session_state.explore_export_warnings = all_warnings or [
                    "No streams could be exported."
                ]

    export_warnings = st.session_state.get("explore_export_warnings") or []
    if export_warnings:
        st.warning(
            "Some export data or metadata could not be fetched:\n"
            + "\n".join(f"- {w}" for w in export_warnings)
        )

    blob = st.session_state.get("explore_export_zip")
    if blob:
        st.download_button(
            f"Download zip ({len(blob) // 1024} KB · "
            f"{st.session_state.get('explore_export_count', 0)} stream(s))",
            data=blob,
            file_name="dateaubase_export.zip",
            mime="application/zip",
            key="btn_download_export",
        )


# ---------------------------------------------------------------------------
# Campaign filter: scope the whole explorer (plot + export) to one campaign
# ---------------------------------------------------------------------------


def _apply_campaign_window(campaign_id: int) -> None:
    """Snap the active time range to a campaign's date span. Uses the pending-range
    flag so the date-input widgets pick it up on the next run (they can't be set
    after being drawn)."""
    try:
        campaign = get_campaign(campaign_id)
    except APIError:
        return

    def _to_date(value) -> date | None:
        if not value:
            return None
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None

    start = _to_date(campaign.get("start_date"))
    end = _to_date(campaign.get("end_date")) or date.today()
    if start:
        st.session_state._tstrip_pending = (start, end)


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
        [s for s in series_list if s.get("campaign_id") == campaign_id],
    )


def _render_campaign_filter(campaigns: list[dict], failed: bool = False) -> None:
    """Page-level campaign scope. Selecting a campaign snaps the time window to
    its span and restricts the stream picker to that campaign — so the plot and
    the export both cover only that campaign's data. "All campaigns" clears it."""
    opts: dict[str, int | None] = {"All campaigns (no scope)": None}
    for c in campaigns:
        opts[c.get("name") or str(c.get("campaign_id"))] = c.get("campaign_id")

    current = st.session_state.explore_campaign_filter_id
    labels = list(opts.keys())
    cur_label = next((lbl for lbl, v in opts.items() if v == current), labels[0])

    st.markdown('<div class="deau-apparatus">Campaign scope</div>', unsafe_allow_html=True)
    sel = st.selectbox(
        "Campaign scope",
        labels,
        index=labels.index(cur_label),
        key="explore_campaign_filter_sel",
        label_visibility="collapsed",
        help="Scope the explorer (plot + download) to one campaign: snaps the time "
        "range to the campaign span and limits the picker to its streams.",
    )
    if failed and current is None:
        st.markdown(
            '<div class="deau-apparatus">campaign list unavailable · scope is off</div>',
            unsafe_allow_html=True,
        )
    new_id = opts[sel]
    if new_id != current:
        st.session_state.explore_campaign_filter_id = new_id
        if new_id is not None:
            _apply_campaign_window(new_id)
        _invalidate_data_cache()
        st.rerun()

    if current is not None:
        st.markdown(
            '<div class="deau-apparatus">scoped · the window and the picker are '
            "restricted · exports cover only this span</div>",
            unsafe_allow_html=True,
        )


def _render_page_body(
    deployment_traces: list[dict],
    series_list: list[dict],
    campaigns: list[dict],
    load_error: str | None = None,
    campaigns_failed: bool = False,
) -> None:
    """The folio: runhead, one control panel, then the two working panels.

    The left panel holds the picker and the streams already in the folio; the
    right panel holds the charts and the export. Chart-first (F12): with streams
    already plotted the chart is visible on arrival, not behind six stacked
    blocks. When a provenance trail is active, the whole thing sits in a wider
    left column with the provenance panel as a right-hand sidebar.
    """
    # --- Runhead: the folio's name + Viz/Extract ---
    _render_top_bar()

    # --- An outage must never read as an empty folio (F1) ---
    if load_error:
        st.error(load_error)
        st.caption(
            "This is a load failure, not empty data. Nothing was shown rather than "
            "an empty folio, so a failure can never be mistaken for missing readings."
        )
        if st.button("Retry", key="explore_retry", type="primary"):
            st.rerun()
        return

    # --- Resolve the active streams (meta) before the panels draw ---
    active_channels: list[int] = st.session_state.explore_active_channels
    channel_meta: dict[int, dict] = dict(st.session_state.explore_channel_meta)
    active_series: list[int] = st.session_state.explore_active_series
    series_meta: dict[int, dict] = dict(st.session_state.explore_series_meta)

    missing = [ch for ch in active_channels if ch not in channel_meta]
    if missing:
        dt_by_channel = {dt["channel_id"]: dt for dt in deployment_traces}
        for ch_id in missing:
            rec = dt_by_channel.get(ch_id)
            if rec:
                channel_meta[ch_id] = rec
                st.session_state.explore_channel_meta[ch_id] = rec

    missing_s = [s for s in active_series if s not in series_meta]
    if missing_s:
        by_id = {s["analysis_series_id"]: s for s in series_list}
        for s_id in missing_s:
            rec = by_id.get(s_id)
            if rec:
                series_meta[s_id] = rec
                st.session_state.explore_series_meta[s_id] = rec

    # The time window is derived from the streams' spans, so fetch their stats
    # before the control panel draws (the rows below reuse the same cache).
    for ch_id in active_channels:
        _fetch_channel_stats(ch_id, channel_meta.get(ch_id, {}))
    for s_id in active_series:
        _fetch_series_stats(s_id)

    # --- One control panel: the campaign scope and the single time window ---
    with st.container(border=True):
        scope_col, range_col = st.columns([1, 1.4], gap="large")
        with scope_col:
            _render_campaign_filter(campaigns, failed=campaigns_failed)
        with range_col:
            _render_time_strip(
                channel_meta,
                st.session_state.explore_channel_stats,
                st.session_state.explore_series_stats,
            )

    # --- Two panels: picker + streams (left), charts + export (right) ---
    left, right = st.columns([1.05, 2.6], gap="large")

    with left:
        _render_unified_picker(deployment_traces, series_list)

        n_streams = len(active_channels) + len(active_series)
        st.markdown(
            f'<div class="deau-apparatus" style="margin-top:14px">Streams in the '
            f"folio · {n_streams}</div>",
            unsafe_allow_html=True,
        )
        _render_active_chips(channel_meta)
        _render_series_chips(series_meta)

    # --- Recording dialog (triggered from the image lightbox, which cannot open a
    # dialog from inside a dialog and so hands the request over via session state) ---
    if st.session_state._show_annotation_dialog:
        st.session_state._show_annotation_dialog = False
        _kind, _t_id = st.session_state._ann_trace or ("channel", None)
        if _t_id is not None:
            _recording_dialog(
                streams=[(_kind, _t_id)],
                start_time=st.session_state._ann_start,
                end_time=st.session_state._ann_end,
                observation_id=st.session_state._ann_obs_id,
            )

    with right:
        _render_visualization_area(
            active_channels, channel_meta, active_series, series_meta,
        )
        _render_export_section(
            active_channels, channel_meta, active_series, series_meta,
            campaigns=campaigns,
        )


# ---------------------------------------------------------------------------
# Main page
# ---------------------------------------------------------------------------


def main() -> None:
    _init_state()
    theme.inject_css()

    # --- The lookups the folio needs. A failure of the *stream* lookups must not
    # render as an empty folio (F1): the message is collected and the body shows a
    # real error + retry. The campaign list is non-essential — it only fills the
    # scope control — so its failure degrades that control instead of the folio. ---
    load_error: str | None = None
    campaigns_failed = False

    # Recording resolves its own vocabulary + pedigree per gesture (see
    # _recording_dialog), so the page no longer preloads kinds/equipment lookups.
    try:
        series_list = list_analysis_series_lookup()
    except APIError as exc:
        series_list = []
        load_error = load_error or explain(exc, action="loaded")

    try:
        campaigns = list_campaigns_lookup()
    except APIError:
        campaigns = []
        campaigns_failed = True

    # Deployment traces filtered by the active time window
    from_dt = _local_to_utc_iso(st.session_state.explore_start)
    to_dt = _local_to_utc_iso(st.session_state.explore_end, end_of_day=True)
    try:
        deployment_traces = list_deployment_traces_lookup(from_dt=from_dt, to_dt=to_dt)
    except APIError as exc:
        deployment_traces = []
        load_error = load_error or explain(exc, action="loaded")

    # Page-level campaign scope: restrict the pickable streams to the campaign.
    deployment_traces, series_list = _scope_to_campaign(
        deployment_traces, series_list, st.session_state.explore_campaign_filter_id
    )

    # --- Global page layout: provenance panel as a right-hand sidebar ---
    if st.session_state.explore_inspect_trail and load_error is None:
        body_col, prov_col = st.columns([7, 3])
        with body_col:
            _render_page_body(
                deployment_traces, series_list, campaigns, load_error, campaigns_failed
            )
        with prov_col:
            _render_provenance_panel(_add_node_to_plot, _inspect_stream)
    else:
        _render_page_body(
            deployment_traces, series_list, campaigns, load_error, campaigns_failed
        )

    # Stream Story — additive narrative panel for the inspected stream.
    _render_stream_story_panel()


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
