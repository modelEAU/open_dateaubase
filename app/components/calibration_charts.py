"""ECharts options for the Calibration & Fouling page. Pure: data in, option dict out."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from open_dateaubase.calibration.analysis import (
    Adjustment,
    CurveParameters,
    FoulingPoint,
    LinearFit,
    Pair,
    summarize_errors,
)
from app.components import theme

ESTIMATE_NOTE = "hollow markers: estimated from readings"
_Y_NAME_GAP = 52
_Y_GRID_LEFT = 80

# Two-sided 95% Student-t critical values t_{0.975, df} for finite-sample LoA.
_T_CRIT_975: dict[int, float] = {
    1: 12.706205,
    2: 4.302653,
    3: 3.182446,
    4: 2.776445,
    5: 2.570582,
    6: 2.446912,
    7: 2.364624,
    8: 2.306004,
    9: 2.262157,
    10: 2.228139,
    11: 2.200985,
    12: 2.178813,
    13: 2.160369,
    14: 2.144787,
    15: 2.131450,
    16: 2.119905,
    17: 2.109816,
    18: 2.100922,
    19: 2.093024,
    20: 2.085963,
    21: 2.079614,
    22: 2.073873,
    23: 2.068658,
    24: 2.063899,
    25: 2.059539,
    26: 2.055529,
    27: 2.051831,
    28: 2.048407,
    29: 2.045230,
    30: 2.042272,
}


def _t_critical_975(df: int) -> float:
    """Two-sided 95% Student-t quantile t_{0.975, df}, falling back to 1.96 for large df."""
    if df in _T_CRIT_975:
        return _T_CRIT_975[df]
    if df >= 1000:
        return 1.96
    z = 1.959963984540054
    z2 = z * z
    return z + (
        (z * (z2 + 1.0)) / (4.0 * df)
        + (z * (5.0 * z2 * z2 + 16.0 * z2 + 3.0)) / (96.0 * df * df)
        + (z * (3.0 * z2 * z2 * z2 + 19.0 * z2 * z2 + 17.0 * z2 - 15.0)) / (384.0 * df * df * df)
    )


def _y_axis(name: str, **extra: Any) -> dict[str, Any]:
    """A value axis whose title is rotated and kept clear of the tick labels."""
    return {
        "type": "value",
        "name": name,
        "nameLocation": "middle",
        "nameGap": _Y_NAME_GAP,
        "nameTextStyle": {"fontSize": 11},
        "scale": True,
        **extra,
    }


def _iso(when: datetime) -> str:
    return when.isoformat()


def _epoch_ms(when: datetime) -> int:
    return int(when.timestamp() * 1000)


def _hline(value: float, label: str, color: str = theme.INK_2) -> dict[str, Any]:
    return {
        "yAxis": value,
        "label": {"formatter": f"{label} {value:.3g}", "position": "insideEndTop", "color": theme.INK_2},
        "lineStyle": {"color": color, "type": "dashed"},
    }


def _mark_lines(values: Sequence[tuple[float, str, str]]) -> dict[str, Any]:
    return {"silent": True, "symbol": "none", "data": [_hline(v, lab, c) for v, lab, c in values]}


def _tolerance_lines(tolerance: float | None) -> list[tuple[float, str, str]]:
    if not tolerance:
        return []
    return [(tolerance, "+tol", theme.CRITICAL), (-tolerance, "-tol", theme.CRITICAL)]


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
    lines = [(0.0, "zero", theme.INK_2), *_tolerance_lines(tolerance)]
    return {
        "tooltip": {"trigger": "axis"},
        "title": {
            "subtext": f"{total_label}, cumulative: estimated from readings",
            "top": "64%",
            "left": "center",
        },
        "grid": [
            {"left": _Y_GRID_LEFT, "right": 24, "top": 50, "height": "42%"},
            {"left": _Y_GRID_LEFT, "right": 24, "top": "72%", "height": "16%"},
        ],
        "xAxis": [
            {"type": "time", "gridIndex": 0, "axisLabel": {"show": False}},
            {"type": "time", "gridIndex": 1, "axisLabel": {"hideOverlap": True}},
        ],
        "yAxis": [
            _y_axis(f"{error_label} ({unit})", gridIndex=0),
            _y_axis(f"cumulative ({unit}), est.", gridIndex=1),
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
        "grid": {"left": _Y_GRID_LEFT, "right": 70, "top": 30, "bottom": 50},
        "xAxis": {"type": "value", "name": f"{reference_label} ({unit})", "nameLocation": "middle",
                  "nameGap": 28, "scale": True},
        "yAxis": _y_axis(f"{signal.lower()} ({unit})"),
        "visualMap": {
            "dimension": 2,
            "min": min(times, default=0),
            "max": max(times, default=1),
            "right": 0,
            "top": "middle",
            "calculable": False,
            "text": ["later", "earlier"],
            "inRange": {"color": ["#8DB4DB", theme.SERIES[0], "#12365A"]},
            "formatter": "{value}",
            "show": bool(pairs),
        },
        "series": [
            {
                "name": "1:1",
                "type": "line",
                "symbol": "none",
                "silent": True,
                "lineStyle": {"color": theme.INK_2, "type": "dashed"},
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
    """Error against reference value (Krouwer 2008), with bias and finite-sample t LoA."""
    summary = summarize_errors(pairs)
    lines = list(_tolerance_lines(tolerance))
    if summary.mean is not None:
        lines.append((summary.mean, "bias", theme.INK))
        if summary.sd is not None and summary.n >= 3:
            t_crit = _t_critical_975(summary.n - 1)
            lines += [
                (summary.mean + t_crit * summary.sd, f"+{t_crit:.2f} sd", theme.INK_2),
                (summary.mean - t_crit * summary.sd, f"-{t_crit:.2f} sd", theme.INK_2),
            ]
    return {
        "title": {"subtext": "bias and limits: estimated from readings", "left": "center"},
        "tooltip": {"trigger": "item"},
        "grid": {"left": _Y_GRID_LEFT, "right": 24, "top": 50, "bottom": 50},
        "xAxis": {
            "type": "value",
            "name": f"{reference_label} ({unit})",
            "nameLocation": "middle",
            "nameGap": 28,
            "scale": True,
        },
        "yAxis": _y_axis(f"{error_label} ({unit})"),
        "series": [
            {
                "name": "Pairs",
                "type": "scatter",
                "symbolSize": 10,
                "data": [[p.reference, p.error] for p in pairs],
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
        if x0 == x1 and fit.intercept == 0.0:
            x0 = 0.0
        series.append(
            {
                "name": "Linear fit",
                "type": "line",
                "symbol": "none",
                "lineStyle": {"color": theme.SERIES[1]},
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
        "grid": {"left": _Y_GRID_LEFT, "right": 24, "top": 50, "bottom": 50},
        "xAxis": {"type": "value", "name": "days since previous cleaning",
                  "nameLocation": "middle", "nameGap": 28},
        "yAxis": _y_axis(f"fouling bias (before − after) ({unit})"),
        "series": series,
    }


def parameters_option(
    histories: Mapping[str, Sequence[CurveParameters]], unit: str
) -> dict[str, Any]:
    """Offset and correction gain per calibration for each sensor.

    Transfer-curve sensitivities are omitted from the dimensionless correction gain axis,
    hollow markers show estimates from readings, diamonds mark assumed unit gain (1 reading),
    and triangles mark degree >= 2 curves.
    """
    series: list[dict[str, Any]] = []
    has_transfer = False
    transfer_units: list[str] = []
    has_assumed = False
    has_higher_degree = False

    for index, (name, history) in enumerate(histories.items()):
        color = theme.SERIES[index % len(theme.SERIES)]
        for axis, field in ((0, "offset"), (1, "slope")):
            data = []
            for params in history:
                if params.is_transfer:
                    has_transfer = True
                    if params.input_unit_name and params.input_unit_name not in transfer_units:
                        transfer_units.append(params.input_unit_name)
                    if field == "slope":
                        continue
                value = getattr(params, field)
                if value is None:
                    continue
                item: dict[str, Any] = {"value": [_iso(params.when), value]}
                if params.estimated:
                    style: dict[str, Any] = {
                        "color": "#ffffff",
                        "borderColor": color,
                        "borderWidth": 2,
                    }
                    if field == "slope" and params.gain_assumed:
                        style["borderType"] = "dashed"
                    item["itemStyle"] = style
                if field == "slope" and params.gain_assumed:
                    has_assumed = True
                    item["symbol"] = "diamond"
                    item["gainAssumed"] = True
                elif params.degree >= 2:
                    has_higher_degree = True
                    item["symbol"] = "triangle"
                    item["degree"] = params.degree
                elif params.is_transfer:
                    item["symbol"] = "rect"
                    item["isTransfer"] = True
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

    notes = [ESTIMATE_NOTE]
    if has_assumed:
        notes.append("diamonds: assumed gain (1 reading)")
    if has_higher_degree:
        notes.append("triangles: degree ≥ 2 (c0, c1 only)")
    if has_transfer:
        unit_hint = f" ({', '.join(transfer_units)})" if transfer_units else ""
        notes.append(f"transfer-curve sensitivity{unit_hint} omitted from dimensionless gain")

    return {
        "title": {"subtext": " · ".join(notes), "left": "center"},
        "tooltip": {"trigger": "axis"},
        "legend": {"data": list(histories), "top": 0, "left": 0},
        "grid": [
            {"left": _Y_GRID_LEFT, "right": 24, "top": 50, "height": "34%"},
            {"left": _Y_GRID_LEFT, "right": 24, "top": "62%", "height": "26%"},
        ],
        "xAxis": [
            {"type": "time", "gridIndex": 0, "axisLabel": {"show": False}},
            {"type": "time", "gridIndex": 1, "axisLabel": {"hideOverlap": True}},
        ],
        "yAxis": [
            _y_axis(f"offset ({unit})", gridIndex=0),
            _y_axis("correction gain", gridIndex=1),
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
        [{"xAxis": _iso(start), "itemStyle": {"color": "rgba(138, 93, 18, 0.14)"}},
         {"xAxis": _iso(stop)}]
        for start, stop in estimated_spans
    ]
    lines = (
        ("Recorded", recorded, theme.SERIES[0]),
        ("Reconstructed", reconstructed, theme.SERIES[1]),
    )
    series: list[dict[str, Any]] = [
        {
            "name": name,
            "type": "line",
            "showSymbol": False,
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
        "grid": {"left": _Y_GRID_LEFT, "right": 24, "top": 50, "bottom": 60},
        "xAxis": {"type": "time", "axisLabel": {"hideOverlap": True}},
        "yAxis": _y_axis(unit),
        "dataZoom": [{"type": "inside"}, {"type": "slider", "height": 18}],
        "series": series,
    }
