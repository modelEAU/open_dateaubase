"""ECharts scalar builder + brush-selection resolver for the Data Explorer.

Replaces the Plotly scalar view on the Explore page (issue: plotting UX). Two
pure, unit-testable pieces — no Streamlit, no API — plus a thin glue layer that
explore.py wires to ``st_echarts``:

* ``build_scalar_echarts_option`` — loads the same data the Plotly builder did
  (via explore_data loaders) and returns ``(option, series_index_map,
  overlay_rows)``. ``series_index_map`` lets the resolver translate ECharts
  ``(seriesIndex, dataIndex)`` back to the stream/observation identity the
  annotation workflow needs.
* ``resolve_brush_selection`` — turns the JS ``brushSelected`` payload into the
  ``{"sensor_pts": [...], "lab_pts": [...]}`` shape the annotation/QC/event
  buttons consume (mirrors the old Plotly ``customdata`` contract:
  ``["sensor"|"lab", id, obs_id]``).

The component round-trip itself can't run under AppTest (no browser/JS), so the
glue is intentionally tiny and everything decision-bearing is in these two
functions.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import datetime, timezone
from html import escape

from streamlit_echarts import JsCode

from app import api_client
from app.components import theme
from app.components.moments import moment
from app.components.lttb import lttb, lttb_indices  # noqa: F401
from app.components.explore_data import (
    DEFAULT_QUALITY_COLOR,
    QUALITY_COLORS,
    VIZ_MAX_POINTS,
    _load_annotations,
    _load_context_events,
    _load_equipment_events,
    _load_series_annotations,
    _load_series_timeseries,
    _load_timeseries,
    channel_legend_label,
)

SENSOR_PALETTE = theme.SERIES
# Lab series walk the same order from its far end, so a sensor and a lab series on one
# plot only meet once more than eight are drawn.
LAB_PALETTE = theme.SERIES[::-1]
EVENT_BAND = theme.INK_2

# JS handler registered on the chart. ECharts fires brushSelected with a
# `batch`; each batch entry's `selected` lists the in-brush dataIndex per
# series. We hand the raw (seriesIndex, dataIndex[]) list back to Python and do
# the identity mapping there (resolve_brush_selection).
BRUSH_SELECTED_JS = (
    "function(params){"
    " var b = (params.batch && params.batch[0]) ? params.batch[0].selected : [];"
    " return b.map(function(s){return {seriesIndex: s.seriesIndex, dataIndex: s.dataIndex};});"
    "}"
)

# Click is the reliable, discoverable single-point selector (just click a marker).
# It returns the SAME shape as the brush handler so one resolver handles both.
CLICK_SELECTED_JS = (
    "function(p){"
    " if(p.componentType!=='series'){return null;}"
    " return [{seriesIndex: p.seriesIndex, dataIndex: [p.dataIndex]}];"
    "}"
)


def _qc_color(qc) -> str:
    return QUALITY_COLORS.get(qc, DEFAULT_QUALITY_COLOR)


# Seeded QualityCode dictionary fallback (schema_dictionary/tables/QualityCode.yaml)
# so offline unit tests and API outages still render QC names, symbols, and legend.
_DEFAULT_QUALITY_CODES: dict[int, dict] = {
    1: {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
    2: {"quality_code_id": 2, "name": "Suspect", "is_usable": True},
    3: {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
    4: {"quality_code_id": 4, "name": "BelowLoD", "is_usable": False},
    5: {"quality_code_id": 5, "name": "AboveLoQ", "is_usable": False},
    6: {"quality_code_id": 6, "name": "Outlier", "is_usable": True},
}


def _load_quality_codes() -> dict[int, dict]:
    """Load quality codes from ``/quality-codes``, falling back to seeded defaults."""
    try:
        rows = api_client.list_quality_codes()
        if isinstance(rows, list) and rows:
            loaded: dict[int, dict] = {}
            for row in rows:
                qid = row.get("quality_code_id")
                if qid is not None:
                    loaded[int(qid)] = {
                        "quality_code_id": int(qid),
                        "name": row.get("name") or f"QC-{qid}",
                        "is_usable": bool(row.get("is_usable", True)),
                    }
            if loaded:
                return loaded
    except Exception:
        pass
    return {k: dict(v) for k, v in _DEFAULT_QUALITY_CODES.items()}


def _qc_label(qc, qc_map: dict[int, dict]) -> str:
    if qc is None:
        return "Unflagged"
    info = qc_map.get(qc) or _DEFAULT_QUALITY_CODES.get(qc)
    if info and info.get("name"):
        return str(info["name"])
    return f"QC-{qc}"


def _qc_symbol(qc, qc_map: dict[int, dict], *, is_lab: bool = False) -> str:
    """Return an ECharts marker symbol distinguishing quality & stream kind (WCAG 2.2 SC 1.4.1)."""
    info = qc_map.get(qc) or _DEFAULT_QUALITY_CODES.get(qc)
    name = (info or {}).get("name", "")
    is_usable = True if info is None else bool(info.get("is_usable", True))

    if is_lab:
        return "diamond" if is_usable else "emptyDiamond"

    if qc is None:
        return "circle"
    if not is_usable:
        if name == "BelowLoD":
            return "pin"
        if name == "AboveLoQ":
            return "roundRect"
        return "rect"
    if name == "Outlier":
        return "emptyTriangle"
    if qc != 1:
        return "triangle"
    return "circle"


SCALAR_TOOLTIP_JS = (
    "function(p){"
    " var esc=function(s){"
    "  return String(s==null?'':s)"
    "   .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');"
    " };"
    " var v=(p.data&&p.data.value)?p.data.value:p.value;"
    " var ts=Array.isArray(v)?v[0]:'';"
    " var val=Array.isArray(v)?v[1]:v;"
    " var qc=(p.data&&p.data.qc_label)?p.data.qc_label:'';"
    " var lines=['<b>'+esc(p.seriesName||'')+'</b>'];"
    " if(ts!==''&&ts!=null){lines.push(esc(ts));}"
    " lines.push('Value: '+esc(val==null?'—':val));"
    " if(qc){lines.push('Quality: '+esc(qc));}"
    " return lines.join('<br/>');"
    "}"
)


def _qc_legend_swatch(sym: str, color: str) -> dict:
    """Return an ECharts graphic primitive matching ``sym`` in a 10x10 box."""
    if sym == "circle":
        return {"type": "circle", "shape": {"cx": 5, "cy": 6, "r": 4.5}, "style": {"fill": color}}
    if sym == "triangle":
        return {
            "type": "polygon",
            "shape": {"points": [[5, 1], [10, 11], [0, 11]]},
            "style": {"fill": color},
        }
    if sym == "emptyTriangle":
        return {
            "type": "polygon",
            "shape": {"points": [[5, 2], [9, 10], [1, 10]]},
            "style": {"fill": "none", "stroke": color, "lineWidth": 2},
        }
    if sym == "pin":
        return {
            "type": "polygon",
            "shape": {"points": [[0, 1], [10, 1], [5, 11]]},
            "style": {"fill": color},
        }
    if sym == "roundRect":
        return {
            "type": "rect",
            "shape": {"x": 0.5, "y": 1.5, "width": 9, "height": 9, "r": 3},
            "style": {"fill": color},
        }
    return {
        "type": "rect",
        "shape": {"x": 0.5, "y": 1.5, "width": 9, "height": 9},
        "style": {"fill": color},
    }


def _build_qc_legend_graphic(qc_map: dict[int, dict]) -> dict:
    """Build a compact quality-code legend in ``option['graphic']`` (id: 'qc-legend')."""
    children: list[dict] = []
    x_cursor = 0
    for qid in sorted(qc_map):
        label = _qc_label(qid, qc_map)
        color = _qc_color(qid)
        sym = _qc_symbol(qid, qc_map, is_lab=False)
        children.append(
            {
                "type": "group",
                "left": x_cursor,
                "top": 0,
                "children": [
                    _qc_legend_swatch(sym, color),
                    {
                        "type": "text",
                        "left": 14,
                        "top": 0,
                        "style": {
                            "text": label,
                            "fill": theme.INK_2,
                            "font": f"12px {theme.SANS}",
                        },
                    },
                ],
            }
        )
        x_cursor += 14 + max(len(label) * 7, 32) + 14

    return {
        "type": "group",
        "id": "qc-legend",
        "left": 5,
        "top": 28,
        "children": children,
    }


def annotation_items(annotations: list[dict]) -> list[dict]:
    """Normalize raw AnnotationResponse dicts to the overlay-item shape."""
    return [
        {
            "start": a.get("start_time"),
            "end": a.get("end_time"),
            "category": (a.get("type") or {}).get("name", ""),
            "title": a.get("title"),
            "comment": a.get("comment"),
            "color": (a.get("type") or {}).get("color") or theme.INK_2,
        }
        for a in annotations
    ]


def event_items(events: list[dict]) -> list[dict]:
    """Normalize raw equipment-lifecycle events to the overlay-item shape."""
    return [
        {
            "start": ev.get("start_datetime"),
            "end": ev.get("end_datetime"),
            "category": ev.get("event_type_name", ""),
            "title": ev.get("notes"),
        }
        for ev in events
    ]


def context_event_items(events: list[dict]) -> list[dict]:
    """Normalize events filed on a stream's wider context (sampling point, site,
    campaign, ...) to overlay items, badged with the level they were filed on."""
    return [
        {
            "start": ev.get("start_datetime"),
            "end": ev.get("end_datetime"),
            "category": ev.get("event_kind_name", ""),
            "title": ev.get("notes"),
            "source": f"{ev['context']['name']} · {ev['context']['level']}",
        }
        for ev in events
    ]


def _unseen_context_events(stream_id: int, drawn: set[int]) -> list[dict]:
    """This stream's context events, minus any already drawn for another stream
    (one event can reach several streams but is overlaid once)."""
    fresh = [e for e in _load_context_events(stream_id) if e["event_id"] not in drawn]
    drawn.update(e["event_id"] for e in fresh)
    return fresh


def _series_value_label(data: dict | None, meta: dict) -> str:
    """Y-axis label as 'parameter (unit)'. The loaded time-series payload carries
    both fields reliably; the picker meta (DeploymentTraceLookupItem) has no
    unit, so prefer the data and fall back to meta."""
    data = data or {}
    param = data.get("parameter") or meta.get("parameter_name") or ""
    unit = data.get("unit") or meta.get("unit_name") or ""
    return f"{param} ({unit})" if param and unit else param or unit or "Value"


# Horizontal room (px) each additional right-hand y axis takes.
EXTRA_AXIS_WIDTH = 64


def _value_axis(name: str, index: int) -> dict:
    """The y axis for one unit; the first sits left, further ones stack on the right."""
    axis = {
        "type": "value", "name": name, "scale": True,
        # Render the parameter (unit) as a proper rotated axis title, like the
        # old Plotly yaxis_title — not the tiny default label at the axis top.
        "nameLocation": "middle", "nameGap": 44,
    }
    if index:
        axis.update(
            position="right", offset=(index - 1) * EXTRA_AXIS_WIDTH,
            splitLine={"show": False},
        )
    return axis


HOVER_COMMENT_CHARS = 240

# The chart sits in an iframe, so a tooltip cannot spill past it: keep it inside
# and wrap long comments instead of running them off one edge.
# The formatter hands the item name (prepared HTML) back as-is: a "{b}" template
# would escape it.
_MARK_TOOLTIP = {
    "formatter": JsCode("function(p){return p.name;}").js_code, "confine": True,
    "extraCssText": "max-width:320px;white-space:normal;",
}


def _hover_html(row: dict) -> str:
    """Tooltip body for one overlay row: what it is, where it is filed, when, and
    the comment (truncated). Every free-text field is escaped."""
    head = f"[{row['ref']}] <b>{escape(row['category'] or row['kind'])}</b>"
    if row["title"]:
        head += f" — {escape(row['title'])}"
    when = moment(row["start"]) + (f" → {moment(row['end'])}" if row["end"] else "")
    lines = [head, f"{escape(row['kind'])} · filed on {escape(row['source'])}", escape(when)]
    comment = row["comment"].strip()
    if comment:
        if len(comment) > HOVER_COMMENT_CHARS:
            comment = comment[:HOVER_COMMENT_CHARS].rstrip() + "…"
        lines.append(escape(comment))
    return "<br/>".join(lines)


def _overlay_markers(
    overlay_rows: list[dict],
    spans: list[dict],
    *,
    source: str,
    kind: str,
    items: list[dict],
    color_of,
    band_color: str | None = None,
) -> None:
    """Append annotation/equipment-event records to overlay_rows and collect
    markArea/markLine spans (consumed below to decorate the owning series)."""
    for it in items:
        t_start = it["start"]
        t_end = it["end"] or t_start
        ref = len(overlay_rows) + 1
        color = band_color or color_of(it)
        row = {
            "ref": ref, "kind": kind, "source": it.get("source") or source,
            "category": it.get("category", "") or "",
            "title": it.get("title", "") or "",
            "start": t_start, "end": it["end"] or "",
            "comment": it.get("comment", "") or "",
        }
        overlay_rows.append(row)
        spans.append(
            {"ref": ref, "start": t_start, "end": t_end, "color": color,
             "tip": _hover_html(row)}
        )


def build_scalar_echarts_option(
    active_channels: list[int],
    channel_meta: dict[int, dict],
    mode: str,
    active_series: list[int] | None = None,
    series_meta: dict[int, dict] | None = None,
    quality_codes: dict[int, dict] | None = None,
    *,
    load: Callable[[tuple[str, int]], dict | None] | None = None,
    overlays: bool = True,
) -> tuple[dict, list[dict], list[dict]]:
    """Build the ECharts ``option`` for the scalar view.

    Returns ``(option, series_index_map, overlay_rows)``:
      * ``series_index_map[i]`` describes the i-th ECharts series — its kind
        ("sensor"/"lab"), stream id, and a per-dataIndex list of
        ``{"x","y","obs_id"}`` so a brush dataIndex maps straight to an
        observation.
      * ``overlay_rows`` feeds the annotations & equipment-events summary table.

    ``load`` fetches one trace, ``("channel"|"series", id)``; Explore's cached
    loaders by default. ``overlays=False`` leaves out annotations and events.
    """
    active_series = active_series or []
    series_meta = series_meta or {}
    qc_map = quality_codes if quality_codes is not None else _load_quality_codes()

    echarts_series: list[dict] = []
    series_index_map: list[dict] = []
    overlay_rows: list[dict] = []
    # One y axis per unit: a 0/1 flag must not share the axis of an NTU signal.
    axis_of_unit: dict[str, int] = {}
    axis_labels: list[list[str]] = []
    drawn_eq: set = set()
    drawn_ctx: set[int] = set()

    def _axis_for(data: dict | None, meta: dict) -> int:
        unit = (data or {}).get("unit") or meta.get("unit_name") or ""
        idx = axis_of_unit.setdefault(unit, len(axis_labels))
        if idx == len(axis_labels):
            axis_labels.append([])
        lbl = _series_value_label(data, meta)
        if lbl not in axis_labels[idx]:
            axis_labels[idx].append(lbl)
        return idx

    # --- Sensor channels: line+markers ---
    for idx, ch_id in enumerate(active_channels):
        data = load(("channel", ch_id)) if load else _load_timeseries(ch_id)
        if not data or not data.get("data"):
            continue
        rows = data["data"]
        ts_all = [r.get("timestamp") for r in rows]
        v_all = [r.get("value") for r in rows]
        qc_all = [r.get("quality_code") for r in rows]
        obs_all = [r.get("observation_id") for r in rows]

        if mode == "viz":
            idx_sel = lttb_indices(ts_all, v_all, VIZ_MAX_POINTS)
        else:
            idx_sel = list(range(len(rows)))

        ts_list = [ts_all[i] for i in idx_sel]
        v_list = [v_all[i] for i in idx_sel]
        qc_list = [qc_all[i] for i in idx_sel]
        obs_list = [obs_all[i] for i in idx_sel]

        meta = channel_meta.get(ch_id, {})
        y_idx = _axis_for(data, meta)
        label = channel_legend_label(ch_id, meta)
        color = SENSOR_PALETTE[idx % len(SENSOR_PALETTE)]

        points = [
            {"x": x, "y": y, "obs_id": o} for x, y, o in zip(ts_list, v_list, obs_list)
        ]
        ec_data: list[dict] = []
        for x, y, qc in zip(ts_list, v_list, qc_list):
            sym = _qc_symbol(qc, qc_map, is_lab=False)
            item: dict = {
                "value": [x, y],
                "itemStyle": {"color": _qc_color(qc)},
                "symbol": sym,
                "qc_label": _qc_label(qc, qc_map),
            }
            if sym != "circle":
                item["symbolSize"] = 8
            ec_data.append(item)

        spans: list[dict] = []
        _overlay_markers(
            overlay_rows, spans, source=f"CH-{ch_id}", kind="Annotation",
            items=annotation_items(_load_annotations(ch_id)) if overlays else [],
            color_of=lambda it: it["color"],
        )
        eq_id = meta.get("equipment_id")
        if overlays and eq_id is not None and eq_id not in drawn_eq:
            drawn_eq.add(eq_id)
            eq_label = meta.get("equipment_identifier") or f"EQ-{eq_id}"
            _overlay_markers(
                overlay_rows, spans, source=eq_label, kind="Equipment Event",
                items=event_items(_load_equipment_events(eq_id)),
                color_of=lambda it: EVENT_BAND, band_color=EVENT_BAND,
            )
        _overlay_markers(
            overlay_rows, spans, source=f"CH-{ch_id}", kind="Context Event",
            items=context_event_items(_unseen_context_events(ch_id, drawn_ctx)) if overlays else [],
            color_of=lambda it: EVENT_BAND, band_color=EVENT_BAND,
        )

        # ECharts line series have no brushSelector — the toolbox brush cannot
        # point-select them. So the line is a decorative (non-selectable) layer
        # with its symbols hidden, and a companion scatter draws the markers and
        # is the brushable layer that carries point identity. The two share a
        # legend name so they toggle as one. The decorative line keeps a
        # placeholder map entry so seriesIndex stays 1:1 with series_index_map.
        line = _line_series(label, color, ec_data, spans)
        line["showSymbol"] = False
        line["yAxisIndex"] = y_idx
        echarts_series.append(line)
        series_index_map.append({"kind": "decor"})

        marker = _sensor_marker_series(label, color, ec_data)
        marker["yAxisIndex"] = y_idx
        echarts_series.append(marker)
        series_index_map.append({"kind": "sensor", "id": ch_id, "points": points})

    # --- Lab AnalysisSeries: scatter (diamonds) ---
    for idx, s_id in enumerate(active_series):
        data = load(("series", s_id)) if load else _load_series_timeseries(s_id)
        if not data or not data.get("data"):
            continue
        rows = data["data"]
        ts_list = [r.get("timestamp") for r in rows]
        v_list = [r.get("value") for r in rows]
        qc_list = [r.get("quality_code") for r in rows]
        obs_list = [r.get("observation_id") for r in rows]

        smeta = series_meta.get(s_id, {})
        y_idx = _axis_for(data, smeta)
        label = (
            f"LAB-{s_id}: {smeta.get('name') or smeta.get('parameter_name', '?')} "
            f"@ {smeta.get('sampling_point_label') or 'no location'}"
        )
        outline = LAB_PALETTE[idx % len(LAB_PALETTE)]

        points = [
            {"x": x, "y": y, "obs_id": o} for x, y, o in zip(ts_list, v_list, obs_list)
        ]
        ec_data = [
            {
                "value": [x, y],
                "itemStyle": {"color": _qc_color(qc), "borderColor": outline, "borderWidth": 1.5},
                "symbol": _qc_symbol(qc, qc_map, is_lab=True),
                "qc_label": _qc_label(qc, qc_map),
            }
            for x, y, qc in zip(ts_list, v_list, qc_list)
        ]

        spans = []
        _overlay_markers(
            overlay_rows, spans, source=f"LAB-{s_id}", kind="Annotation",
            items=annotation_items(_load_series_annotations(s_id)) if overlays else [],
            color_of=lambda it: it["color"],
        )
        _overlay_markers(
            overlay_rows, spans, source=f"LAB-{s_id}", kind="Context Event",
            items=context_event_items(_unseen_context_events(s_id, drawn_ctx)) if overlays else [],
            color_of=lambda it: EVENT_BAND, band_color=EVENT_BAND,
        )

        lab = _scatter_series(label, outline, ec_data, spans)
        lab["yAxisIndex"] = y_idx
        echarts_series.append(lab)
        series_index_map.append({"kind": "lab", "id": s_id, "points": points})

    y_axes = [_value_axis(" / ".join(lbls), i) for i, lbls in enumerate(axis_labels)]
    if not y_axes:
        y_axes = [_value_axis("Value", 0)]
    extra_axes = len(y_axes) - 1

    option = {
        "tooltip": {
            "trigger": "item",
            "axisPointer": {"type": "cross"},
            "confine": True,
            "formatter": JsCode(SCALAR_TOOLTIP_JS).js_code,
        },
        # Stops short of the toolbox, which holds the top-right corner.
        "legend": {"top": 0, "left": 0, "right": 140, "type": "scroll"},
        "grid": {
            "left": 40, "right": 24 + EXTRA_AXIS_WIDTH * extra_axes,
            "top": 64, "bottom": 80, "containLabel": True,
        },
        "xAxis": {
            "type": "time", "name": "Time",
            "nameLocation": "middle", "nameGap": 28,
            "axisLabel": {"hideOverlap": True},
        },
        "yAxis": y_axes[0] if extra_axes == 0 else y_axes,
        "dataZoom": [
            {"type": "inside", "xAxisIndex": 0},
            {"type": "slider", "xAxisIndex": 0, "bottom": 8},
        ],
        "toolbox": {"feature": {"brush": {"type": ["rect", "polygon", "lineX", "clear"]}}},
        "brush": {
            "xAxisIndex": 0,
            "throttleType": "debounce",
            "throttleDelay": 300,
            "brushStyle": {"borderColor": theme.ACCENT, "color": "rgba(54,23,199,0.10)"},
        },
        "series": echarts_series,
    }
    _thin_ref_labels(echarts_series, series_index_map)
    if qc_map:
        option["graphic"] = [_build_qc_legend_graphic(qc_map)]
    return option, series_index_map, overlay_rows


# Share of the time axis a [ref] label needs to itself.
_REF_LABEL_ROOM = 0.06


def _thin_ref_labels(echarts_series: list[dict], series_index_map: list[dict]) -> None:
    """Hide the [ref] labels that would print over a neighbour.

    Every line stays, its number is in its tooltip, and the table below the chart
    lists them all.
    """
    lines = [
        (ts, line)
        for s in echarts_series
        for line in s.get("markLine", {}).get("data", [])
        if (ts := _epoch(line["xAxis"])) is not None
    ]
    if not lines:
        return
    lines.sort(key=lambda pair: pair[0])
    drawn = [
        ts
        for smap in series_index_map
        if (points := smap.get("points"))
        for p in (points[0], points[-1])
        if (ts := _epoch(p["x"])) is not None
    ] + [lines[0][0], lines[-1][0]]
    room = (max(drawn) - min(drawn)) * _REF_LABEL_ROOM
    last: float | None = None
    for ts, line in lines:
        if last is not None and ts - last < room:
            line["label"]["show"] = False
        else:
            last = ts


def _epoch(value: object) -> float | None:
    """A stored timestamp in seconds; a value without a zone is read as UTC."""
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)).timestamp()


def _markarea_markline(spans: list[dict]) -> dict:
    """Return markArea + markLine config drawing the [ref]-labelled bands/lines."""
    extra: dict = {}
    if not spans:
        return extra
    # Not silent: hovering a band or line shows its tooltip ({b} is the item name,
    # which carries the prepared HTML).
    extra["markArea"] = {
        "silent": False,
        "tooltip": _MARK_TOOLTIP,
        # The item name is tooltip text; ECharts would otherwise print it on the band.
        "label": {"show": False},
        "data": [
            [
                {"name": s["tip"], "xAxis": s["start"],
                 "itemStyle": {"color": s["color"], "opacity": 0.08}},
                {"name": s["tip"], "xAxis": s["end"]},
            ]
            for s in spans
        ],
    }
    extra["markLine"] = {
        "symbol": "none",
        "tooltip": _MARK_TOOLTIP,
        "data": [
            {
                "name": s["tip"],
                "xAxis": s["start"],
                "lineStyle": {"color": s["color"], "type": "dashed", "width": 1, "opacity": 0.6},
                "label": {"formatter": f"[{s['ref']}]", "color": theme.INK_2},
            }
            for s in spans
        ],
    }
    return extra


def _line_series(name: str, color: str, data: list[dict], spans: list[dict]) -> dict:
    s = {
        "name": name, "type": "line", "showSymbol": True, "symbolSize": 5,
        "lineStyle": {"color": color, "width": 1.5}, "itemStyle": {"color": color},
        "emphasis": {"focus": "series"}, "data": data,
    }
    s.update(_markarea_markline(spans))
    return s


def _sensor_marker_series(name: str, color: str, data: list[dict]) -> dict:
    """Brushable point layer sitting on the decorative sensor line. Same legend
    name as the line so the two toggle together; per-point qc colours ride on
    each data item's itemStyle (data is shared with the line)."""
    return {
        "name": name, "type": "scatter", "symbol": "circle", "symbolSize": 4,
        "itemStyle": {"color": color}, "emphasis": {"focus": "series"},
        "data": data,
    }


def _scatter_series(name: str, outline: str, data: list[dict], spans: list[dict]) -> dict:
    s = {
        "name": name, "type": "scatter", "symbol": "diamond", "symbolSize": 11,
        "itemStyle": {"color": outline}, "emphasis": {"focus": "series"}, "data": data,
    }
    s.update(_markarea_markline(spans))
    return s


def resolve_brush_selection(payload, series_index_map: list[dict]) -> dict:
    """Translate the brushSelected JS payload into the annotation workflow shape.

    ``payload`` is the list of ``{"seriesIndex", "dataIndex": [...]}`` returned
    by BRUSH_SELECTED_JS (or None when nothing is selected / no browser).
    Returns ``{"sensor_pts": [...], "lab_pts": [...]}`` where each point is
    ``{"x","y","obs_id","id"}`` — matching what _render_scalar_view consumed
    from the old Plotly customdata.
    """
    out: dict[str, list[dict]] = {"sensor_pts": [], "lab_pts": []}
    if not payload:
        return out
    for sel in payload:
        si = sel.get("seriesIndex")
        if si is None or si < 0 or si >= len(series_index_map):
            continue
        smap = series_index_map[si]
        if smap["kind"] not in ("sensor", "lab"):
            continue  # decorative line layer — not a selectable identity series
        bucket = "sensor_pts" if smap["kind"] == "sensor" else "lab_pts"
        pts = smap["points"]
        for di in sel.get("dataIndex") or []:
            if 0 <= di < len(pts):
                p = pts[di]
                out[bucket].append(
                    {"x": p["x"], "y": p["y"], "obs_id": p["obs_id"], "id": smap["id"]}
                )
    return out


# ---------------------------------------------------------------------------
# Generic option builders (vector / matrix heatmaps + slice lines)
# ---------------------------------------------------------------------------

# Approximate Viridis stops for the heatmap visualMap.
VIRIDIS = ["#440154", "#414487", "#2a788e", "#22a884", "#7ad151", "#fde725"]


def pivot_cells(pivot) -> list[list]:
    """Flatten a pandas pivot table into ECharts heatmap ``[x_i, y_i, value]``
    cells, skipping NaN/None gaps. Rows = y (index), columns = x."""
    import pandas as pd

    z = pivot.values
    cells: list[list] = []
    for yi in range(z.shape[0]):
        for xi in range(z.shape[1]):
            v = z[yi][xi]
            if v is None or (isinstance(v, (int, float)) and pd.isna(v)):
                continue
            cells.append([xi, yi, round(float(v), 6)])
    return cells


def heatmap_option(
    x_labels: list[str],
    y_labels: list[str],
    cells: list[list],
    value_label: str = "Value",
    x_name: str = "",
    y_name: str = "",
) -> dict:
    """Generic ECharts heatmap option. ``cells`` = ``[x_index, y_index, value]``."""
    values = [c[2] for c in cells]
    vmin = min(values) if values else 0
    vmax = max(values) if values else 1
    return {
        "tooltip": {"position": "top"},
        "grid": {"height": "68%", "top": "6%", "left": "12%", "right": "14%"},
        "xAxis": {"type": "category", "data": x_labels, "name": x_name, "axisLabel": {"rotate": 45}},
        "yAxis": {"type": "category", "data": y_labels, "name": y_name},
        "visualMap": {
            "min": vmin,
            "max": vmax,
            "calculable": True,
            "orient": "vertical",
            "right": "2%",
            "top": "center",
            "text": [value_label, ""],
            "inRange": {"color": VIRIDIS},
        },
        "series": [
            {
                "type": "heatmap",
                "data": cells,
                "progressive": 2000,
                "emphasis": {"itemStyle": {"borderColor": theme.INK, "borderWidth": 1}},
            }
        ],
    }


def line_option(
    x: list,
    y: list,
    x_name: str = "",
    y_name: str = "Value",
    name: str | None = None,
) -> dict:
    """Generic ECharts line option (value vs a categorical/time axis)."""
    return {
        "tooltip": {"trigger": "axis"},
        "grid": {"left": "10%", "right": "5%", "bottom": "14%"},
        "xAxis": {
            "type": "category",
            "data": [str(v) for v in x],
            "name": x_name,
            "axisLabel": {"rotate": 45},
        },
        "yAxis": {"type": "value", "name": y_name},
        "series": [
            {
                "type": "line",
                "name": name or y_name,
                "data": [None if v is None else float(v) for v in y],
                "showSymbol": True,
            }
        ],
    }


def surface_option(
    x_labels: list[str],
    y_labels: list[str],
    cells: list[list],
    zmin: float,
    zmax: float,
    value_label: str = "Value",
    x_name: str = "",
    y_name: str = "",
) -> dict:
    """Generic echarts-gl 3D surface. ``cells`` = ``[x_index, y_index, z_value]``.

    Requires the echarts-gl bundle (shipped with streamlit-echarts 0.4.0 — the
    'surface' series + grid3D are registered there).
    """
    return {
        "tooltip": {},
        "visualMap": {
            "show": True,
            "dimension": 2,
            "min": zmin,
            "max": zmax,
            "calculable": True,
            "right": "2%",
            "top": "center",
            "text": [value_label, ""],
            "inRange": {"color": VIRIDIS},
        },
        "xAxis3D": {"type": "category", "data": x_labels, "name": x_name},
        "yAxis3D": {"type": "category", "data": y_labels, "name": y_name},
        "zAxis3D": {"type": "value", "name": value_label},
        "grid3D": {
            "boxWidth": 100,
            "boxDepth": 80,
            "viewControl": {"autoRotate": False},
        },
        "series": [
            {"type": "surface", "data": cells, "shading": "color", "wireframe": {"show": False}}
        ],
    }


# --- image timeline ---------------------------------------------------------

IMAGE_TOOLTIP_JS = (
    "function(p){"
    " var img = p.data.img ? '<img src=\"' + p.data.img +"
    " '\" style=\"display:block;max-width:180px;max-height:180px;margin-bottom:4px\">' : '';"
    " return img + p.data.label;"
    "}"
)


IMAGE_TIMELINE_HEIGHT = "290px"

# Clicking a tick opens that image's lightbox. The component replays its last
# return value on every rerun, so the handler stamps each click with a nonce —
# without it, re-clicking the tick you just closed would look like no event, and
# the dialog would never reopen.
IMAGE_CLICK_JS = (
    "function(p){"
    " if(p.componentType!=='series'){return null;}"
    " return {obs: p.data.obs, t: Date.now()};"
    "}"
)


def build_image_timeline_option(
    rows: list[dict],
    thumbnails: dict[int, str],
    annotations: list[dict] | None = None,
    events: list[dict] | None = None,
    source: str = "",
    equipment_label: str = "",
    context_events: list[dict] | None = None,
) -> tuple[dict, list[dict]]:
    """One vertical tick per image on a time axis; hovering shows the thumbnail.

    ``thumbnails`` maps observation id -> data URI (see ``thumbnail_data_uri``).
    Replicates of one lab sample share a timestamp, so ticks are keyed on the
    observation id and simply overlap when they were collected together.

    ``annotations``/``events`` are the raw API dicts for this stream (and its
    equipment); they are drawn as the same [ref]-labelled bands/lines the scalar
    chart uses, and returned as ``overlay_rows`` for the summary table.
    """
    data = [
        {
            "value": [str(r.get("timestamp", "")), 0],
            "img": thumbnails.get(r["observation_id"]) if r.get("observation_id") is not None else None,
            "label": moment(r.get("timestamp")),
            "obs": r.get("observation_id"),
        }
        for r in rows
    ]

    overlay_rows: list[dict] = []
    spans: list[dict] = []
    _overlay_markers(
        overlay_rows, spans, source=source or "stream", kind="Annotation",
        items=annotation_items(annotations or []),
        color_of=lambda it: it["color"],
    )
    _overlay_markers(
        overlay_rows, spans, source=equipment_label or "equipment", kind="Equipment Event",
        items=event_items(events or []),
        color_of=lambda it: EVENT_BAND, band_color=EVENT_BAND,
    )
    _overlay_markers(
        overlay_rows, spans, source=source or "stream", kind="Context Event",
        items=context_event_items(context_events or []),
        color_of=lambda it: EVENT_BAND, band_color=EVENT_BAND,
    )

    ticks = {
        "type": "scatter",
        "symbol": "rect",
        "symbolSize": [3, 44],
        "itemStyle": {"color": SENSOR_PALETTE[0]},
        "cursor": "pointer",
        "emphasis": {"itemStyle": {"color": theme.ACCENT, "borderWidth": 0}},
        "data": data,
    }
    ticks.update(_markarea_markline(spans))

    option = {
        "tooltip": {
            "trigger": "item",
            # The chart lives in a fixed-height iframe, so the tooltip cannot overflow
            # it: confine keeps the thumbnail inside, and the tall top margin is the
            # room it needs (see IMAGE_TIMELINE_HEIGHT).
            "confine": True,
            "formatter": JsCode(IMAGE_TOOLTIP_JS).js_code,
        },
        "grid": {"left": 40, "right": 20, "top": 200, "bottom": 40},
        "xAxis": {"type": "time", "axisLabel": {"hideOverlap": True}},
        "yAxis": {"type": "value", "min": -1, "max": 1, "show": False},
        "series": [ticks],
    }
    return option, overlay_rows


def thumbnail_data_uri(jpeg_bytes: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode()
