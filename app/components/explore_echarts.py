"""JSON-serializable ECharts option builders for heatmaps, slices, and image timelines.

Pure functions, no Streamlit, no ``JsCode`` — every option dict returned here
passes straight into ``app.components.echarts_render.render_echarts`` (native
``st.echarts_chart`` with ``DESIGN.md`` theming baked in). Scalar 2D time-series
charts use vendored uPlot (``app/components/workspace`` and
``app/components/timeseries_chart``); 3D surfaces use Plotly ``go.Surface``
(``app/components/explore_vector.py``).
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from html import escape
from typing import Any

from app import api_client
from app.components import theme
from app.components.explore_data import (
    DEFAULT_QUALITY_COLOR,
    QUALITY_COLORS,
    VIZ_MAX_POINTS,  # noqa: F401
    _load_context_events,
)
from app.components.lttb import lttb, lttb_indices  # noqa: F401
from app.components.moments import moment

SENSOR_PALETTE = theme.SERIES
LAB_PALETTE = theme.SERIES[::-1]
EVENT_BAND = theme.INK_2

# 1x1 transparent PNG used when an image timeline has a mix of rows with and
# without thumbnails so the pure-string HTML tooltip template never shows a
# broken-image icon.
_TRANSPARENT_PIXEL = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

# Seeded QualityCode dictionary fallback (schema_dictionary/tables/QualityCode.yaml)
# so offline unit tests and API outages still resolve QC names and symbols.
_DEFAULT_QUALITY_CODES: dict[int, dict[str, Any]] = {
    1: {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
    2: {"quality_code_id": 2, "name": "Suspect", "is_usable": True},
    3: {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
    4: {"quality_code_id": 4, "name": "BelowLoD", "is_usable": False},
    5: {"quality_code_id": 5, "name": "AboveLoQ", "is_usable": False},
    6: {"quality_code_id": 6, "name": "Outlier", "is_usable": True},
}


def _qc_color(qc: Any) -> str:
    return QUALITY_COLORS.get(qc, DEFAULT_QUALITY_COLOR)


def _load_quality_codes() -> dict[int, dict[str, Any]]:
    """Load quality codes from ``/quality-codes``, falling back to seeded defaults."""
    try:
        rows = api_client.list_quality_codes()
        if isinstance(rows, list) and rows:
            loaded: dict[int, dict[str, Any]] = {}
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


def _qc_symbol(qc: Any, qc_map: dict[int, dict[str, Any]], *, is_lab: bool = False) -> str:
    """Return a marker symbol distinguishing quality & stream kind (WCAG 2.2 SC 1.4.1)."""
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


HOVER_COMMENT_CHARS = 240

# Pure string template tooltip (JSON-serializable, no JsCode) for markArea/markLine.
_MARK_TOOLTIP = {
    "formatter": "{b}",
    "confine": True,
    "extraCssText": "max-width:320px;white-space:normal;",
}


def _hover_text(row: dict) -> str:
    """Tooltip body for one overlay row: what it is, where it is filed, when, and
    the comment (truncated). Every free-text field is escaped."""
    head = f"[{row['ref']}] {escape(row['category'] or row['kind'])}"
    if row["title"]:
        head += f" — {escape(row['title'])}"
    when = moment(row["start"]) + (f" → {moment(row['end'])}" if row["end"] else "")
    lines = [head, f"{escape(row['kind'])} · filed on {escape(row['source'])}", escape(when)]
    comment = row["comment"].strip()
    if comment:
        if len(comment) > HOVER_COMMENT_CHARS:
            comment = comment[:HOVER_COMMENT_CHARS].rstrip() + "…"
        lines.append(escape(comment))
    return " · ".join(lines)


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
             "tip": _hover_text(row)}
        )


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
    extra["markArea"] = {
        "silent": False,
        "tooltip": _MARK_TOOLTIP,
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


# ---------------------------------------------------------------------------
# Image timeline (native st.echarts_chart with on_select="rerun", zero JsCode)
# ---------------------------------------------------------------------------

IMAGE_TIMELINE_HEIGHT = 290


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

    Uses a pure JSON string tooltip template (``{@[2]}`` expanded by Streamlit's
    native ``st.echarts_chart``) and ``selectedMode: "single"`` for click selection
    — zero ``JsCode`` callbacks.
    """
    has_any_thumb = any(
        thumbnails.get(r["observation_id"])
        for r in rows
        if r.get("observation_id") is not None
    )
    data = []
    for r in rows:
        obs = r.get("observation_id")
        img = thumbnails.get(obs) if obs is not None else None
        label = moment(r.get("timestamp"))
        data.append(
            {
                "name": label,
                "value": [str(r.get("timestamp", "")), 0, img or _TRANSPARENT_PIXEL],
                "img": img,
                "label": label,
                "obs": obs,
            }
        )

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
        "selectedMode": "single",
        "itemStyle": {"color": SENSOR_PALETTE[0]},
        "cursor": "pointer",
        "emphasis": {"itemStyle": {"color": theme.ACCENT, "borderWidth": 0}},
        "select": {"itemStyle": {"color": theme.ACCENT, "borderWidth": 0}},
        "data": data,
    }
    ticks.update(_markarea_markline(spans))

    tooltip_fmt = (
        '<img src="{@[2]}" style="display:block;max-width:180px;max-height:180px;margin-bottom:4px">{b}'
        if has_any_thumb
        else "{b}"
    )

    option = {
        "tooltip": {
            "trigger": "item",
            "confine": True,
            "formatter": tooltip_fmt,
        },
        "grid": {"left": 40, "right": 20, "top": 200 if has_any_thumb else 40, "bottom": 40},
        "xAxis": {"type": "time", "axisLabel": {"hideOverlap": True}},
        "yAxis": {"type": "value", "min": -1, "max": 1, "show": False},
        "series": [ticks],
    }
    return option, overlay_rows


def thumbnail_data_uri(jpeg_bytes: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg_bytes).decode()
