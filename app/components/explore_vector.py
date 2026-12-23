"""Vector value-type chart builders for the Explore and Campaign Data pages.

Pure data -> spec/figure helpers: a 2D ECharts heatmap, a 3D Plotly WebGL
surface over (time × bin × value), and the two orthogonal slice line charts.
No Streamlit state or API access — callers load the data and pass it in.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from app.components import theme
from app.components.explore_echarts import (
    heatmap_option,
    line_option,
    pivot_cells,
)


def _bin_label(row: dict) -> float:
    """Return a numeric label for a bin row.

    Priority: nominal_value → midpoint of (lower_bound + upper_bound) / 2 → bin_index.
    """
    nv = row.get("nominal_value")
    if nv is not None:
        return nv
    lb = row.get("lower_bound")
    ub = row.get("upper_bound")
    if lb is not None and ub is not None:
        return (lb + ub) / 2
    return row["bin_index"]


def _vector_value_label(data: dict) -> str:
    param = data.get("parameter") or ""
    unit = data.get("unit") or ""
    return f"{param} ({unit})" if param and unit else param or unit or "Value"


def _bin_axis_label(data: dict) -> str:
    """Label for the bin axis: the binning axis name and its unit (e.g.
    "Particle size (nm)"), falling back to a generic "Bin"."""
    first = (data.get("data") or [{}])[0]
    name = first.get("axis_name")
    unit = first.get("axis_unit")
    if name and unit:
        return f"{name} ({unit})"
    return name or unit or "Bin"


def _vector_pivot(data: dict):
    """Return a (bin_label × time) pivot of the vector data, or None if empty."""
    rows = data.get("data", [])
    if not rows:
        return None
    df = pd.DataFrame(rows)
    if df.empty or "bin_index" not in df.columns:
        return None
    bin_label_map = (
        df.drop_duplicates("bin_index").set_index("bin_index").apply(_bin_label, axis=1)
    )
    assert isinstance(bin_label_map, pd.Series)
    label_dict = bin_label_map.to_dict()
    df["bin_label"] = pd.Series(df["bin_index"]).map(label_dict)
    return df.pivot_table(
        index="bin_label", columns="timestamp", values="value", aggfunc="first"
    )


def build_vector_heatmap_option(data: dict) -> dict:
    """ECharts 2D heatmap (time × bin) for vector data."""
    pivot = _vector_pivot(data)
    if pivot is None:
        return {}
    x = [str(c) for c in pivot.columns.tolist()]
    y = [str(v) for v in pivot.index.tolist()]
    return heatmap_option(x, y, pivot_cells(pivot), _vector_value_label(data), "Time", _bin_axis_label(data))


def build_vector_surface_figure(data: dict) -> go.Figure:
    """Plotly 3D WebGL surface (time × bin × value) styled with ``DESIGN.md`` tokens."""
    pivot = _vector_pivot(data)
    if pivot is None:
        fig = go.Figure()
        fig.update_layout(
            paper_bgcolor=theme.CANVAS,
            plot_bgcolor=theme.CANVAS,
            font={"family": theme.SANS, "color": theme.INK, "size": 12},
            margin={"l": 0, "r": 0, "t": 12, "b": 0},
        )
        return fig

    x = [str(c) for c in pivot.columns.tolist()]
    y = [float(v) if isinstance(v, (int, float)) else str(v) for v in pivot.index.tolist()]
    z = [
        [None if pd.isna(val) else round(float(val), 6) for val in row]
        for row in pivot.values
    ]
    value_label = _vector_value_label(data)
    bin_label = _bin_axis_label(data)

    axis_style = {
        "backgroundcolor": theme.CANVAS,
        "gridcolor": theme.SEAM,
        "linecolor": theme.BORDER,
        "zerolinecolor": theme.BORDER,
        "showbackground": True,
        "title": {"font": {"family": theme.SANS, "color": theme.INK_2, "size": 12}},
        "tickfont": {"family": theme.SANS, "color": theme.INK_2, "size": 11},
    }

    fig = go.Figure(
        data=[
            go.Surface(
                x=x,
                y=y,
                z=z,
                colorscale="Viridis",
                colorbar={
                    "title": {
                        "text": value_label,
                        "font": {"family": theme.SANS, "color": theme.INK_2, "size": 12},
                    },
                    "tickfont": {"family": theme.SANS, "color": theme.INK_2, "size": 11},
                    "outlinecolor": theme.SEAM,
                    "outlinewidth": 1,
                },
                hovertemplate=(
                    "Time: %{x}<br>"
                    f"{bin_label}: %{{y}}<br>"
                    f"{value_label}: %{{z}}<extra></extra>"
                ),
            )
        ]
    )
    fig.update_layout(
        height=520,
        paper_bgcolor=theme.CANVAS,
        plot_bgcolor=theme.CANVAS,
        font={"family": theme.SANS, "color": theme.INK, "size": 12},
        margin={"l": 0, "r": 0, "t": 12, "b": 0},
        scene={
            "bgcolor": theme.CANVAS,
            "xaxis": {**axis_style, "title": {**axis_style["title"], "text": "Time"}},
            "yaxis": {**axis_style, "title": {**axis_style["title"], "text": bin_label}},
            "zaxis": {**axis_style, "title": {**axis_style["title"], "text": value_label}},
        },
    )
    return fig


def build_vector_slice_time_option(data: dict, timestamp: str) -> dict:
    """ECharts line: value vs bin label at a fixed timestamp."""
    rows = data.get("data", [])
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    bin_label_map = (
        df.drop_duplicates("bin_index").set_index("bin_index").apply(_bin_label, axis=1)
    )
    assert isinstance(bin_label_map, pd.Series)
    label_dict = bin_label_map.to_dict()
    df["bin_label"] = pd.Series(df["bin_index"]).map(label_dict)
    filtered = df[df["timestamp"].astype(str) == timestamp]
    assert isinstance(filtered, pd.DataFrame)
    slice_df = filtered.sort_values("bin_label")
    return line_option(
        slice_df["bin_label"].tolist(), slice_df["value"].tolist(),
        _bin_axis_label(data), _vector_value_label(data),
    )


def build_vector_slice_bin_option(data: dict, bin_idx: int) -> dict:
    """ECharts line: value vs time at a fixed bin."""
    rows = data.get("data", [])
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    filtered = df[df["bin_index"] == bin_idx]
    assert isinstance(filtered, pd.DataFrame)
    slice_df = filtered.sort_values("timestamp")
    return line_option(
        slice_df["timestamp"].astype(str).tolist(),
        slice_df["value"].tolist(),
        "Time",
        _vector_value_label(data),
    )
