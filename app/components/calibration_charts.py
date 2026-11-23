"""ECharts options for the Calibration & Fouling page. Pure: data in, option dict out."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from app.calibration_analysis import (
    Adjustment,
    CurveParameters,
    FoulingPoint,
    LinearFit,
    Pair,
    summarize_errors,
)
from app.components.explore_echarts import SENSOR_PALETTE

ESTIMATE_NOTE = "hollow markers: estimated from readings"
_LIMIT_SD = 1.96


def _iso(when: datetime) -> str:
    return when.isoformat()


def _epoch_ms(when: datetime) -> int:
    return int(when.timestamp() * 1000)


def _hline(value: float, label: str, color: str = "#888") -> dict[str, Any]:
    return {
        "yAxis": value,
        "label": {"formatter": f"{label} {value:.3g}", "position": "insideEndTop"},
        "lineStyle": {"color": color, "type": "dashed"},
    }


def _mark_lines(values: Sequence[tuple[float, str, str]]) -> dict[str, Any]:
    return {"silent": True, "symbol": "none", "data": [_hline(v, lab, c) for v, lab, c in values]}


def _tolerance_lines(tolerance: float | None) -> list[tuple[float, str, str]]:
    if not tolerance:
        return []
    return [(tolerance, "+tol", "#d62728"), (-tolerance, "-tol", "#d62728")]


def error_over_time_option(
    pairs: Sequence[Pair],
    adjustments: Sequence[Adjustment],
    unit: str,
    tolerance: float | None = None,
    error_label: str = "error",
    total_label: str = "total adjustment",
) -> dict[str, Any]:
    """Sensor minus reference per pair, with the running total of adjustments as a step plot
    below (estimated from readings)."""
    lines = [(0.0, "zero", "#888"), *_tolerance_lines(tolerance)]
    return {
        "tooltip": {"trigger": "axis"},
        "title": {"subtext": f"{total_label}, cumulative: estimated from readings", "left": "center"},
        "grid": [
            {"left": 80, "right": 24, "top": 50, "height": "38%"},
            {"left": 80, "right": 24, "top": "64%", "height": "24%"},
        ],
        "xAxis": [
            {"type": "time", "gridIndex": 0, "axisLabel": {"show": False}},
            {"type": "time", "gridIndex": 1},
        ],
        "yAxis": [
            {"type": "value", "gridIndex": 0, "name": f"{error_label} ({unit})", "scale": True},
            {
                "type": "value",
                "gridIndex": 1,
                "name": f"cumulative ({unit}), est.",
                "nameLocation": "middle",
                "nameGap": 50,
                "scale": True,
            },
        ],
        "dataZoom": [{"type": "inside", "xAxisIndex": [0, 1]}],
        "series": [
            {
                "name": error_label.capitalize(),
                "type": "scatter",
                "xAxisIndex": 0,
                "yAxisIndex": 0,
                "symbolSize": 8,
                "data": [[_iso(p.when), p.error] for p in pairs],
                "markLine": _mark_lines(lines),
            },
            {
                "name": f"Cumulative {total_label.removeprefix('total ')}",
                "type": "line",
                "step": "end",
                "xAxisIndex": 1,
                "yAxisIndex": 1,
                "showSymbol": True,
                "data": [[_iso(a.when), a.total] for a in adjustments],
            },
        ],
    }


def sensor_vs_reference_option(
    pairs: Sequence[Pair], unit: str, signal: str, reference_label: str = "reference"
) -> dict[str, Any]:
    """Sensor against reference with the 1:1 line; points coloured by date."""
    values = [v for p in pairs for v in (p.sensor, p.reference)]
    lo, hi = (min(values), max(values)) if values else (0.0, 1.0)
    times = [_epoch_ms(p.when) for p in pairs]
    return {
        "tooltip": {"trigger": "item"},
        "grid": {"left": 60, "right": 70, "top": 30, "bottom": 50},
        "xAxis": {"type": "value", "name": f"{reference_label} ({unit})", "nameLocation": "middle",
                  "nameGap": 28, "scale": True},
        "yAxis": {"type": "value", "name": f"{signal.lower()} ({unit})", "scale": True},
        "visualMap": {
            "dimension": 2,
            "min": min(times, default=0),
            "max": max(times, default=1),
            "right": 0,
            "top": "middle",
            "calculable": False,
            "text": ["later", "earlier"],
            "inRange": {"color": ["#4575b4", "#ffffbf", "#d73027"]},
            "formatter": "{value}",
            "show": bool(pairs),
        },
        "series": [
            {
                "name": "1:1",
                "type": "line",
                "symbol": "none",
                "silent": True,
                "lineStyle": {"color": "#888", "type": "dashed"},
                "data": [[lo, lo], [hi, hi]],
            },
            {
                "name": "Pairs",
                "type": "scatter",
                "symbolSize": 10,
                "data": [[p.reference, p.sensor, t] for p, t in zip(pairs, times)],
            },
        ],
    }


def tukey_option(
    pairs: Sequence[Pair],
    unit: str,
    tolerance: float | None = None,
    reference_label: str = "reference",
    error_label: str = "error",
) -> dict[str, Any]:
    """Error against pair mean, with the mean error and +-1.96 sd limits of agreement."""
    summary = summarize_errors(pairs)
    lines = list(_tolerance_lines(tolerance))
    if summary.mean is not None:
        lines.append((summary.mean, "bias", "#1f77b4"))
        if summary.sd is not None:
            lines += [
                (summary.mean + _LIMIT_SD * summary.sd, "+1.96 sd", "#7f7f7f"),
                (summary.mean - _LIMIT_SD * summary.sd, "-1.96 sd", "#7f7f7f"),
            ]
    return {
        "title": {"subtext": "bias and limits: estimated from readings", "left": "center"},
        "tooltip": {"trigger": "item"},
        "grid": {"left": 60, "right": 24, "top": 50, "bottom": 50},
        "xAxis": {"type": "value", "name": f"mean of sensor and {reference_label} ({unit})",
                  "nameLocation": "middle", "nameGap": 28, "scale": True},
        "yAxis": {"type": "value", "name": f"{error_label} ({unit})", "scale": True},
        "series": [
            {
                "name": "Pairs",
                "type": "scatter",
                "symbolSize": 10,
                "data": [[p.mean, p.error] for p in pairs],
                "markLine": _mark_lines(lines),
            }
        ],
    }


def fouling_option(
    points: Sequence[FoulingPoint], fit: LinearFit | None, unit: str
) -> dict[str, Any]:
    """Drift removed by each cleaning against days since the cleaning before it."""
    series: list[dict[str, Any]] = [
        {
            "name": "Cleanings",
            "type": "scatter",
            "symbolSize": 10,
            "data": [[p.days_since_previous, p.drift] for p in points],
        }
    ]
    subtext = "estimated from readings"
    if fit is not None and points:
        xs = [p.days_since_previous for p in points]
        x0, x1 = min(xs), max(xs)
        series.append(
            {
                "name": "Linear fit",
                "type": "line",
                "symbol": "none",
                "lineStyle": {"color": "#d62728"},
                "data": [[x0, fit.intercept + fit.slope * x0], [x1, fit.intercept + fit.slope * x1]],
            }
        )
        rate = f"{fit.slope:.3g}"
        if fit.se_slope is not None:
            rate += f" +- {fit.se_slope:.2g}"
        subtext = f"drift rate {rate} {unit}/day, estimated from readings"
    return {
        "title": {"subtext": subtext, "left": "center"},
        "tooltip": {"trigger": "item"},
        "grid": {"left": 60, "right": 24, "top": 50, "bottom": 50},
        "xAxis": {"type": "value", "name": "days since previous cleaning",
                  "nameLocation": "middle", "nameGap": 28},
        "yAxis": {
            "type": "value",
            "name": f"fouling bias (before − after) ({unit})",
            "nameTextStyle": {"align": "left"},
            "scale": True,
        },
        "series": series,
    }


def parameters_option(
    histories: Mapping[str, Sequence[CurveParameters]], unit: str
) -> dict[str, Any]:
    """Offset and slope per calibration for each sensor; hollow markers are estimates."""
    series: list[dict[str, Any]] = []
    for index, (name, history) in enumerate(histories.items()):
        color = SENSOR_PALETTE[index % len(SENSOR_PALETTE)]
        for axis, field in ((0, "offset"), (1, "slope")):
            data = []
            for params in history:
                value = getattr(params, field)
                if value is None:
                    continue
                item: dict[str, Any] = {"value": [_iso(params.when), value]}
                if params.estimated:
                    item["itemStyle"] = {"color": "#ffffff", "borderColor": color, "borderWidth": 2}
                data.append(item)
            series.append(
                {
                    "name": name,
                    "type": "line",
                    "xAxisIndex": axis,
                    "yAxisIndex": axis,
                    "symbol": "circle",
                    "symbolSize": 9,
                    "itemStyle": {"color": color},
                    "lineStyle": {"color": color, "width": 1},
                    "data": data,
                }
            )
    return {
        "title": {"subtext": ESTIMATE_NOTE, "left": "center"},
        "tooltip": {"trigger": "axis"},
        "legend": {"data": list(histories), "top": 0, "left": 0},
        "grid": [
            {"left": 60, "right": 24, "top": 50, "height": "34%"},
            {"left": 60, "right": 24, "top": "62%", "height": "26%"},
        ],
        "xAxis": [
            {"type": "time", "gridIndex": 0, "axisLabel": {"show": False}},
            {"type": "time", "gridIndex": 1},
        ],
        "yAxis": [
            {"type": "value", "gridIndex": 0, "name": f"offset ({unit})", "scale": True},
            {"type": "value", "gridIndex": 1, "name": "slope", "scale": True},
        ],
        "dataZoom": [{"type": "inside", "xAxisIndex": [0, 1]}],
        "series": series,
    }


def reconstruction_option(
    recorded: Sequence[Mapping[str, Any]],
    reconstructed: Sequence[Mapping[str, Any]],
    estimated_spans: Sequence[tuple[datetime, datetime]],
    unit: str,
) -> dict[str, Any]:
    """Recorded and reconstructed signal, with the stretches resting on an estimate shaded."""
    shading = [
        [{"xAxis": _iso(start), "itemStyle": {"color": "rgba(255, 165, 0, 0.15)"}},
         {"xAxis": _iso(stop)}]
        for start, stop in estimated_spans
    ]
    lines = (
        ("Recorded", recorded, SENSOR_PALETTE[0]),
        ("Reconstructed", reconstructed, SENSOR_PALETTE[1]),
    )
    series: list[dict[str, Any]] = [
        {
            "name": name,
            "type": "line",
            "showSymbol": False,
            "sampling": "lttb",
            "lineStyle": {"color": color, "width": 1},
            "itemStyle": {"color": color},
            "data": [[row["timestamp"], round(row["value"], 3)] for row in rows],
        }
        for name, rows, color in lines
    ]
    if shading:
        series[0]["markArea"] = {"silent": True, "data": shading}
    return {
        "title": {
            "subtext": "shaded: reconstruction rests on an estimate from readings"
            if shading
            else "",
            "left": "center",
        },
        "tooltip": {"trigger": "axis"},
        "legend": {"data": [name for name, _, _ in lines], "top": 0, "left": 0},
        "grid": {"left": 60, "right": 24, "top": 50, "bottom": 60},
        "xAxis": {"type": "time"},
        "yAxis": {"type": "value", "name": unit, "scale": True},
        "dataZoom": [{"type": "inside"}, {"type": "slider", "height": 18}],
        "series": series,
    }
