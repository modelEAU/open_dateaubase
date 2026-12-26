"""Pure-Python payload builders for the vendored uPlot 2D time-series component.

No Streamlit runtime is required to build or validate payloads, so every rule
(series palette, dashed strokes from series 9+, lab diamonds, outage/gap
breaking, multi-unit y-axes, shaded time bands, horizontal reference lines,
and synchronized multi-panel layouts) is unit-tested directly without a browser.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from statistics import median
from typing import Any

from app import api_client
from app.components import theme
from app.components.explore_data import (
    DEFAULT_QUALITY_COLOR,
    QUALITY_COLORS,
    _load_annotations,
    _load_context_events,
    _load_equipment_events,
    _load_series_annotations,
    _load_series_timeseries,
    _load_timeseries,
    channel_legend_label,
)

# Seeded QualityCode dictionary fallback (schema_dictionary/tables/QualityCode.yaml)
# so offline unit tests and API outages still render QC names and shapes.
DEFAULT_QUALITY_CODES: dict[int, dict[str, Any]] = {
    1: {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
    2: {"quality_code_id": 2, "name": "Suspect", "is_usable": True},
    3: {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
    4: {"quality_code_id": 4, "name": "BelowLoD", "is_usable": False},
    5: {"quality_code_id": 5, "name": "AboveLoQ", "is_usable": False},
    6: {"quality_code_id": 6, "name": "Outlier", "is_usable": True},
}

_BAND_TINT_ALPHA = 0.12
EVENT_BAND_COLOR = "rgba(85, 85, 85, 0.10)"
ESTIMATE_BAND_COLOR = "rgba(143, 78, 0, 0.14)"  # theme.FLAG (#8F4E00) at 14%


def series_color(index: int) -> tuple[str, bool]:
    """Return ``(hex_color, dashed)`` for the ``index``-th series (0-based).

    Follows ``DESIGN.md``: ``theme.SERIES`` in order, dashed from series 9+ (index >= 8).
    """
    palette = theme.SERIES
    return palette[index % len(palette)], index >= len(palette)


def parse_epoch(value: object) -> float | None:
    """Convert a timestamp (datetime, ISO-8601 string, or epoch seconds) to UTC epoch seconds.

    Naive datetimes and strings without a zone are treated as UTC.
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _nearby_step(steps: Sequence[float], index: int, side: int) -> float:
    near: list[float] = []
    for k in range(1, 6):
        pos = index + side * k
        if 0 <= pos < len(steps):
            near.append(steps[pos])
    return float(median(near)) if near else 0.0


def detect_gap_breaks(timestamps: Sequence[float]) -> set[int]:
    """Return indices where an outage ends (matching ``workspace/feed.js``).

    A step is classified as an outage when it exceeds 4x the usual interval on
    BOTH sides (median of up to 5 neighbouring steps), so a logging-rate change
    is not mistaken for an outage.
    """
    n = len(timestamps)
    if n < 4:
        return set()
    steps = [timestamps[i] - timestamps[i - 1] for i in range(1, n)]
    breaks: set[int] = set()
    same = 0
    for i, step in enumerate(steps):
        same = same + 1 if i and step == steps[i - 1] else 0
        if same >= 3:
            continue
        usual = max(_nearby_step(steps, i, -1), _nearby_step(steps, i, 1))
        if usual > 0 and step > 4.0 * usual:
            breaks.add(i + 1)
    return breaks


def _clean_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def prepare_series_points(
    timestamps: Sequence[object],
    values: Sequence[object],
    *,
    break_gaps: bool = True,
    markers: Sequence[dict[str, Any] | None] | None = None,
) -> tuple[list[float], list[float | None], list[dict[str, Any] | None] | None]:
    """Sort readings by time, normalize missing values to ``None``, and split outages.

    When ``break_gaps`` is True, a ``(midpoint, None)`` break point is inserted
    inside every detected outage so uPlot never draws a line across a gap.
    """
    rows: list[tuple[float, int, float | None, dict[str, Any] | None]] = []
    for idx, (raw_t, raw_v) in enumerate(zip(timestamps, values)):
        ep = parse_epoch(raw_t)
        if ep is None:
            continue
        m = markers[idx] if markers is not None and idx < len(markers) else None
        rows.append((ep, idx, _clean_float(raw_v), m))

    rows.sort(key=lambda r: (r[0], r[1]))
    raw_ts = [r[0] for r in rows]
    breaks = detect_gap_breaks(raw_ts) if break_gaps else set()

    out_t: list[float] = []
    out_v: list[float | None] = []
    out_m: list[dict[str, Any] | None] | None = [] if markers is not None else None

    for i, (ep, _idx, val, m) in enumerate(rows):
        if i in breaks and i > 0:
            out_t.append((rows[i - 1][0] + ep) / 2.0)
            out_v.append(None)
            if out_m is not None:
                out_m.append(None)
        out_t.append(ep)
        out_v.append(val)
        if out_m is not None:
            out_m.append(m)

    return out_t, out_v, out_m


def _rgba(hex_color: str, alpha: float = _BAND_TINT_ALPHA) -> str:
    s = hex_color.strip()
    if s.startswith("rgba(") or s.startswith("rgb("):
        return s
    if s.startswith("#") and len(s) == 7:
        try:
            r = int(s[1:3], 16)
            g = int(s[3:5], 16)
            b = int(s[5:7], 16)
            return f"rgba({r}, {g}, {b}, {alpha})"
        except ValueError:
            pass
    return EVENT_BAND_COLOR


def _normalize_bands(bands: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for band in bands or ():
        start = parse_epoch(band.get("start"))
        end = parse_epoch(band.get("end"))
        if start is None:
            continue
        if end is None or end < start:
            end = start
        color = str(band.get("color") or EVENT_BAND_COLOR)
        out.append(
            {
                "start": start,
                "end": end,
                "color": _rgba(color),
                "label": str(band.get("label") or ""),
            }
        )
    return out


def _normalize_hlines(hlines: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in hlines or ():
        val = _clean_float(line.get("value"))
        if val is None:
            continue
        out.append(
            {
                "value": val,
                "label": str(line.get("label") or ""),
                "color": str(line.get("color") or theme.INK_2),
                "dash": list(line.get("dash") or [4, 3]),
                "scale": str(line.get("scale") or "y"),
            }
        )
    return out


def _build_panel(panel_spec: Mapping[str, Any], *, color_start: int = 0) -> tuple[dict[str, Any], int]:
    """Normalize one panel spec into the JSON payload schema."""
    raw_series: Sequence[Mapping[str, Any]] = panel_spec.get("series") or ()
    unit_to_scale: dict[str, str] = {}
    scale_labels: dict[str, list[str]] = {}
    scale_units: dict[str, str] = {}
    scale_colors: dict[str, str] = {}
    built_series: list[dict[str, Any]] = []
    next_color = color_start

    for s in raw_series:
        kind = str(s.get("kind") or "sensor")
        default_style = "scatter" if kind == "lab" else "line"
        style = str(s.get("style") or default_style)
        default_break = style == "line" and kind == "sensor"
        break_gaps = bool(s.get("break_gaps", default_break))

        if "color" in s and s["color"]:
            color = str(s["color"])
            dash = bool(s.get("dash", False))
        else:
            color, dash = series_color(next_color)
            if "dash" in s:
                dash = bool(s["dash"])
            next_color += 1

        unit = str(s.get("unit") or "")
        axis_label = str(s.get("axis_label") or s.get("y_label") or unit or "Value")
        explicit_scale = s.get("scale")
        if explicit_scale:
            scale = str(explicit_scale)
        else:
            if unit not in unit_to_scale:
                idx = len(unit_to_scale)
                unit_to_scale[unit] = "y" if idx == 0 else f"y{idx}"
            scale = unit_to_scale[unit]

        if scale not in scale_labels:
            scale_labels[scale] = []
            scale_units[scale] = unit
            scale_colors[scale] = color
        if axis_label and axis_label not in scale_labels[scale]:
            scale_labels[scale].append(axis_label)

        raw_t = (s.get("timestamps") if "timestamps" in s else s.get("t")) or ()
        raw_v = (s.get("values") if "values" in s else s.get("v")) or ()
        raw_markers = s.get("markers")
        t_list, v_list, m_list = prepare_series_points(
            raw_t,
            raw_v,
            break_gaps=break_gaps,
            markers=raw_markers,
        )

        entry: dict[str, Any] = {
            "name": str(s.get("name") or "Series"),
            "kind": kind,
            "style": style,
            "color": color,
            "dash": dash,
            "unit": unit,
            "scale": scale,
            "t": t_list,
            "v": v_list,
            "show_points": bool(s.get("show_points", kind == "lab" or style == "scatter")),
        }
        if m_list is not None:
            entry["markers"] = m_list
        built_series.append(entry)

    y_axes: list[dict[str, Any]] = []
    if panel_spec.get("y_axes"):
        for ax in panel_spec["y_axes"]:
            y_axes.append(
                {
                    "scale": str(ax.get("scale") or "y"),
                    "label": str(ax.get("label") or "Value"),
                    "unit": str(ax.get("unit") or ""),
                    "side": str(ax.get("side") or ("left" if ax.get("scale", "y") == "y" else "right")),
                    "color": ax.get("color"),
                }
            )
    else:
        for i, (scale, labels) in enumerate(scale_labels.items()):
            y_axes.append(
                {
                    "scale": scale,
                    "label": " / ".join(labels) if labels else "Value",
                    "unit": scale_units[scale],
                    "side": "left" if i == 0 else "right",
                    "color": scale_colors[scale] if len(scale_labels) > 1 else None,
                }
            )
    if not y_axes:
        default_y = str(panel_spec.get("y_label") or "Value")
        y_axes.append({"scale": "y", "label": default_y, "unit": "", "side": "left", "color": None})

    panel = {
        "title": str(panel_spec.get("title") or ""),
        "height_weight": float(panel_spec.get("height_weight", 1.0)),
        "y_axes": y_axes,
        "bands": _normalize_bands(panel_spec.get("bands")),
        "hlines": _normalize_hlines(panel_spec.get("hlines")),
        "series": built_series,
    }
    return panel, next_color


def _collect_legend(panels: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    legend: list[dict[str, Any]] = []
    for panel in panels:
        for s in panel.get("series") or ():
            name = s["name"]
            if name in seen:
                continue
            seen.add(name)
            legend.append(
                {
                    "name": name,
                    "color": s["color"],
                    "dash": bool(s["dash"]),
                    "kind": s["kind"],
                    "style": s["style"],
                }
            )
    return legend


def build_timeseries_payload(
    series_specs: Sequence[Mapping[str, Any]],
    *,
    bands: Sequence[Mapping[str, Any]] | None = None,
    hlines: Sequence[Mapping[str, Any]] | None = None,
    subtitle: str = "",
    panel_title: str = "",
    y_label: str | None = None,
) -> dict[str, Any]:
    """Build a single-panel vendored uPlot time-series payload."""
    panel, _ = _build_panel(
        {
            "title": panel_title,
            "y_label": y_label or "Value",
            "series": series_specs,
            "bands": bands or [],
            "hlines": hlines or [],
        }
    )
    return {
        "subtitle": subtitle,
        "legend": _collect_legend([panel]),
        "panels": [panel],
    }


def build_multipanel_payload(
    panels: Sequence[Mapping[str, Any]],
    *,
    subtitle: str = "",
) -> dict[str, Any]:
    """Build a synchronized multi-panel vendored uPlot time-series payload."""
    built_panels: list[dict[str, Any]] = []
    color_idx = 0
    for spec in panels:
        panel, color_idx = _build_panel(spec, color_start=color_idx)
        built_panels.append(panel)
    return {
        "subtitle": subtitle,
        "legend": _collect_legend(built_panels),
        "panels": built_panels,
    }


# ---------------------------------------------------------------------------
# Scalar campaign / multi-stream payload builder (replaces build_scalar_echarts_option)
# ---------------------------------------------------------------------------


def _load_quality_codes() -> dict[int, dict[str, Any]]:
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
    return {k: dict(v) for k, v in DEFAULT_QUALITY_CODES.items()}


def _qc_marker(
    qc: Any,
    qc_map: Mapping[int, Mapping[str, Any]],
    *,
    is_lab: bool = False,
) -> dict[str, Any] | None:
    """Return a non-colour + colour marker spec for a reading's quality code."""
    if qc is None:
        return None
    info = qc_map.get(qc) or DEFAULT_QUALITY_CODES.get(qc)
    name = str((info or {}).get("name") or f"QC-{qc}")
    is_usable = True if info is None else bool(info.get("is_usable", True))
    color = QUALITY_COLORS.get(qc, DEFAULT_QUALITY_COLOR)

    if is_lab:
        return {
            "symbol": "diamond",
            "hollow": not is_usable,
            "color": color if qc != 1 else None,
            "note": f"Quality: {name}",
        }
    if qc == 1:
        return {"note": f"Quality: {name}"}

    if not is_usable:
        symbol = "square" if name not in ("BelowLoD", "AboveLoQ") else "triangle"
    elif name == "Outlier":
        symbol = "triangle"
    else:
        symbol = "triangle"

    return {
        "symbol": symbol,
        "hollow": name == "Outlier",
        "color": color,
        "note": f"Quality: {name}",
    }


def _series_axis_label(data: Mapping[str, Any] | None, meta: Mapping[str, Any]) -> str:
    data = data or {}
    param = data.get("parameter") or meta.get("parameter_name") or ""
    unit = data.get("unit") or meta.get("unit_name") or ""
    return f"{param} ({unit})" if param and unit else str(param or unit or "Value")


def _unseen_context_events(stream_id: int, drawn: set[int]) -> list[dict[str, Any]]:
    fresh = [e for e in _load_context_events(stream_id) if e["event_id"] not in drawn]
    drawn.update(e["event_id"] for e in fresh)
    return fresh


def build_scalar_timeseries_payload(
    active_channels: Sequence[int],
    channel_meta: Mapping[int, Mapping[str, Any]],
    active_series: Sequence[int] | None = None,
    series_meta: Mapping[int, Mapping[str, Any]] | None = None,
    *,
    load: Callable[[tuple[str, int]], dict[str, Any] | None] | None = None,
    overlays: bool = True,
    quality_codes: Mapping[int, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a vendored uPlot payload for scalar sensor channels + lab series.

    Drop-in replacement for the legacy ECharts scalar builder on Campaign Story
    and Campaign Data. Preserves ``explore_data`` loader caching when ``load``
    is omitted, applies ``theme.SERIES`` in order (dashed from series 9+),
    renders lab series as diamonds, splits outages without bridging gaps, and
    creates separate left/right y-axes per unit.
    """
    active_series = active_series or ()
    series_meta = series_meta or {}
    qc_map = quality_codes if quality_codes is not None else _load_quality_codes()

    specs: list[dict[str, Any]] = []
    bands: list[dict[str, Any]] = []
    drawn_eq: set[Any] = set()
    drawn_ctx: set[int] = set()
    palette_idx = 0

    for ch_id in active_channels:
        data = load(("channel", ch_id)) if load else _load_timeseries(ch_id)
        if not data or not data.get("data"):
            continue
        rows = data["data"]
        meta = channel_meta.get(ch_id, {})
        color, dash = series_color(palette_idx)
        palette_idx += 1

        unit = str(data.get("unit") or meta.get("unit_name") or "")
        markers = [_qc_marker(r.get("quality_code"), qc_map, is_lab=False) for r in rows]
        specs.append(
            {
                "name": channel_legend_label(ch_id, dict(meta)),
                "kind": "sensor",
                "style": "line",
                "color": color,
                "dash": dash,
                "unit": unit,
                "axis_label": _series_axis_label(data, meta),
                "timestamps": [r.get("timestamp") for r in rows],
                "values": [r.get("value") for r in rows],
                "break_gaps": True,
                "show_points": False,
                "markers": markers,
            }
        )

        if overlays:
            for ann in _load_annotations(ch_id):
                kind_name = (ann.get("type") or {}).get("name") or "Annotation"
                title = ann.get("title") or ""
                bands.append(
                    {
                        "start": ann.get("start_time"),
                        "end": ann.get("end_time") or ann.get("start_time"),
                        "color": (ann.get("type") or {}).get("color") or theme.INK_2,
                        "label": f"{kind_name}: {title}" if title else kind_name,
                    }
                )
            eq_id = meta.get("equipment_id")
            if eq_id is not None and eq_id not in drawn_eq:
                drawn_eq.add(eq_id)
                for ev in _load_equipment_events(eq_id):
                    bands.append(
                        {
                            "start": ev.get("start_datetime"),
                            "end": ev.get("end_datetime") or ev.get("start_datetime"),
                            "color": EVENT_BAND_COLOR,
                            "label": str(ev.get("event_type_name") or "Equipment event"),
                        }
                    )
            for ev in _unseen_context_events(ch_id, drawn_ctx):
                bands.append(
                    {
                        "start": ev.get("start_datetime"),
                        "end": ev.get("end_datetime") or ev.get("start_datetime"),
                        "color": EVENT_BAND_COLOR,
                        "label": str(ev.get("event_kind_name") or "Context event"),
                    }
                )

    for s_id in active_series:
        data = load(("series", s_id)) if load else _load_series_timeseries(s_id)
        if not data or not data.get("data"):
            continue
        rows = data["data"]
        smeta = series_meta.get(s_id, {})
        color, dash = series_color(palette_idx)
        palette_idx += 1

        unit = str(data.get("unit") or smeta.get("unit_name") or "")
        label = (
            f"LAB-{s_id}: {smeta.get('name') or smeta.get('parameter_name', '?')} "
            f"@ {smeta.get('sampling_point_label') or 'no location'}"
        )
        markers = [_qc_marker(r.get("quality_code"), qc_map, is_lab=True) for r in rows]
        specs.append(
            {
                "name": label,
                "kind": "lab",
                "style": "scatter",
                "color": color,
                "dash": dash,
                "unit": unit,
                "axis_label": _series_axis_label(data, smeta),
                "timestamps": [r.get("timestamp") for r in rows],
                "values": [r.get("value") for r in rows],
                "break_gaps": False,
                "show_points": True,
                "markers": markers,
            }
        )

        if overlays:
            for ann in _load_series_annotations(s_id):
                kind_name = (ann.get("type") or {}).get("name") or "Annotation"
                title = ann.get("title") or ""
                bands.append(
                    {
                        "start": ann.get("start_time"),
                        "end": ann.get("end_time") or ann.get("start_time"),
                        "color": (ann.get("type") or {}).get("color") or theme.INK_2,
                        "label": f"{kind_name}: {title}" if title else kind_name,
                    }
                )
            for ev in _unseen_context_events(s_id, drawn_ctx):
                bands.append(
                    {
                        "start": ev.get("start_datetime"),
                        "end": ev.get("end_datetime") or ev.get("start_datetime"),
                        "color": EVENT_BAND_COLOR,
                        "label": str(ev.get("event_kind_name") or "Context event"),
                    }
                )

    return build_timeseries_payload(specs, bands=bands)
