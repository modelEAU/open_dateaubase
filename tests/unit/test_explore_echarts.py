"""Unit tests for native ECharts option builders, theme merging, Plotly 3D surfaces,
and the static guard banning ``streamlit_echarts`` imports.
"""

from __future__ import annotations

import ast
import json
from typing import Any, cast

import plotly.graph_objects as go

from app.components import explore_echarts as ee
from app.components import explore_vector as ev
from app.components import theme
from tests.paths import REPO_ROOT


class TestImageTimeline:
    """One tick per image on a time axis, thumbnail in the hover tooltip, zero JsCode."""

    def test_replicates_sharing_a_timestamp_stay_separate_ticks(self):
        ts = "2026-07-14T16:00:00"
        opt, _ = ee.build_image_timeline_option(
            [{"timestamp": ts, "observation_id": 501},
             {"timestamp": ts, "observation_id": 502}],
            {501: ee.thumbnail_data_uri(b"one"), 502: ee.thumbnail_data_uri(b"two")},
        )
        pts = opt["series"][0]["data"]
        assert [p["obs"] for p in pts] == [501, 502]
        assert len({p["img"] for p in pts}) == 2
        assert opt["xAxis"]["type"] == "time"
        assert opt["xAxis"]["axisLabel"]["hideOverlap"] is True
        # Pure JSON string template with Streamlit's {@[2]} placeholder (no JsCode)
        assert isinstance(opt["tooltip"]["formatter"], str)
        assert "<img src=" in opt["tooltip"]["formatter"]
        assert "{@[2]}" in opt["tooltip"]["formatter"]
        assert json.dumps(opt)

    def test_missing_thumbnail_degrades_to_a_label_only_tick(self):
        opt, _ = ee.build_image_timeline_option(
            [{"timestamp": "2026-07-14T16:00:00", "observation_id": 7}], {}
        )
        assert opt["series"][0]["data"][0]["img"] is None
        assert opt["tooltip"]["formatter"] == "{b}"

    def test_annotations_and_events_overlay_the_ticks_and_the_table(self):
        opt, rows = ee.build_image_timeline_option(
            [{"timestamp": "2026-07-14T16:00:00", "observation_id": 7}],
            {},
            annotations=[{"start_time": "2026-07-14T15:00:00",
                          "end_time": "2026-07-14T17:00:00",
                          "type": {"name": "Bulking", "color": "#DC2626"},
                          "title": "filaments", "comment": "heavy"}],
            events=[{"start_datetime": "2026-07-14T12:00:00", "end_datetime": None,
                     "event_type_name": "Calibration", "notes": "scope"}],
            source="LAB-22",
            equipment_label="MIC-1",
        )
        ticks = opt["series"][0]
        assert len(ticks["markArea"]["data"]) == 2
        assert len(ticks["markLine"]["data"]) == 2
        assert ticks["markArea"]["tooltip"]["formatter"] == "{b}"
        assert ticks["markLine"]["tooltip"]["formatter"] == "{b}"
        assert ticks["markArea"]["tooltip"]["confine"] is True
        assert {r["kind"] for r in rows} == {"Annotation", "Equipment Event"}
        assert {r["source"] for r in rows} == {"LAB-22", "MIC-1"}
        assert any(r["category"] == "Bulking" for r in rows)
        assert json.dumps(opt)

    def test_ticks_support_native_single_selection(self):
        opt, _ = ee.build_image_timeline_option(
            [{"timestamp": "2026-07-14T16:00:00", "observation_id": 7}], {}
        )
        assert opt["series"][0]["cursor"] == "pointer"
        assert opt["series"][0]["selectedMode"] == "single"

    def test_no_overlays_leaves_the_ticks_undecorated(self):
        opt, rows = ee.build_image_timeline_option(
            [{"timestamp": "2026-07-14T16:00:00", "observation_id": 7}], {}
        )
        assert rows == []
        assert "markArea" not in opt["series"][0]

    def test_context_event_escapes_html_and_truncates_long_comments(self):
        ctx = {
            "event_id": 7,
            "start_datetime": "2026-05-04T00:00:00",
            "end_datetime": None,
            "event_kind_name": "Bypass",
            "notes": "Primary clarifier bypassed <fast>",
            "context": {"name": "Influent", "level": "where it sits"},
        }
        ann = {
            "start_time": "2026-05-02T00:00:00",
            "end_time": None,
            "type": {"name": "Note"},
            "title": "t",
            "comment": "word " * 200,
        }
        opt, _ = ee.build_image_timeline_option(
            [{"timestamp": "2026-05-04T00:00:00", "observation_id": 7}],
            {},
            annotations=[ann],
            context_events=[ctx],
        )
        tips = [d["name"] for d in opt["series"][0]["markLine"]["data"]]
        assert any("Influent · where it sits" in t and "&lt;fast&gt;" in t and "<fast>" not in t for t in tips)
        assert any(len(t) < 600 and "…" in t for t in tips)


class TestApplyEchartsTheme:
    """theme.apply_echarts_theme bakes DESIGN.md tokens cleanly into option dicts."""

    def test_bakes_design_tokens_without_mutating_input(self):
        raw = {
            "tooltip": {"trigger": "axis"},
            "legend": {"top": 0},
            "title": {"subtext": "note"},
            "xAxis": {"type": "time", "axisLabel": {"hideOverlap": True}},
            "yAxis": {"type": "value", "name": "mg/L"},
            "dataZoom": [{"type": "inside"}, {"type": "slider"}],
            "visualMap": {"min": 0, "max": 10},
            "series": [{"type": "line", "data": [[0, 1]]}],
        }
        themed = theme.apply_echarts_theme(raw)
        # Input untouched
        assert "color" not in raw
        assert "backgroundColor" not in raw
        # Tokens applied
        assert themed["color"] == list(theme.SERIES)
        assert themed["backgroundColor"] == theme.CANVAS
        assert themed["textStyle"]["fontFamily"] == theme.SANS
        assert themed["textStyle"]["color"] == theme.INK
        assert themed["tooltip"]["backgroundColor"] == theme.CANVAS
        assert themed["tooltip"]["borderColor"] == theme.BORDER
        assert themed["tooltip"]["trigger"] == "axis"
        assert themed["legend"]["textStyle"]["color"] == theme.INK
        assert themed["title"]["subtextStyle"]["color"] == theme.INK_2
        assert themed["xAxis"]["axisLabel"]["color"] == theme.INK_2
        assert themed["xAxis"]["axisLabel"]["hideOverlap"] is True
        assert themed["yAxis"]["splitLine"]["lineStyle"]["color"] == theme.SEAM
        assert themed["visualMap"]["textStyle"]["color"] == theme.INK_2
        assert themed["dataZoom"][0] == {"type": "inside"}
        assert themed["dataZoom"][1]["borderColor"] == theme.SEAM
        # Must be pure JSON-serializable (no JsCode)
        serialized = json.dumps(themed)
        assert "--x_x--0_0--" not in serialized

    def test_handles_list_axes_and_caller_overrides(self):
        raw = {
            "backgroundColor": theme.SURFACE,
            "xAxis": [{"type": "category", "data": ["A"]}, {"type": "value"}],
            "yAxis": [{"type": "value", "splitLine": {"show": False}}],
        }
        themed = theme.apply_echarts_theme(raw)
        assert themed["backgroundColor"] == theme.SURFACE
        assert themed["xAxis"][0]["axisLine"]["lineStyle"]["color"] == theme.BORDER
        assert themed["xAxis"][1]["splitLine"]["show"] is True
        assert themed["yAxis"][0]["splitLine"]["show"] is False


class TestVectorSurfaceFigure:
    """Plotly go.Surface builder for 3D vector surfaces."""

    def test_builds_styled_plotly_surface_with_axes_and_values(self):
        vector = {
            "parameter": "PSD",
            "unit": "%",
            "data": [
                {"timestamp": "2026-05-01T00:00:00", "bin_index": 0, "nominal_value": 10.0,
                 "value": 1.5, "axis_name": "Diameter", "axis_unit": "um"},
                {"timestamp": "2026-05-01T00:00:00", "bin_index": 1, "nominal_value": 20.0,
                 "value": 2.5, "axis_name": "Diameter", "axis_unit": "um"},
                {"timestamp": "2026-05-02T00:00:00", "bin_index": 0, "nominal_value": 10.0,
                 "value": 3.5, "axis_name": "Diameter", "axis_unit": "um"},
                {"timestamp": "2026-05-02T00:00:00", "bin_index": 1, "nominal_value": 20.0,
                 "value": 4.5, "axis_name": "Diameter", "axis_unit": "um"},
            ],
        }
        figure = ev.build_vector_surface_figure(vector)
        assert isinstance(figure, go.Figure)
        fig = cast(Any, figure)  # plotly's stubs cannot type trace access
        assert len(fig.data) == 1
        assert isinstance(fig.data[0], go.Surface)
        trace = cast(Any, fig.data[0])
        assert list(trace.x) == ["2026-05-01T00:00:00", "2026-05-02T00:00:00"]
        assert list(trace.y) == [10.0, 20.0]
        assert [list(row) for row in trace.z] == [[1.5, 3.5], [2.5, 4.5]]
        assert fig.layout.paper_bgcolor == theme.CANVAS
        assert fig.layout.plot_bgcolor == theme.CANVAS
        assert fig.layout.scene.xaxis.title.text == "Time"
        assert fig.layout.scene.yaxis.title.text == "Diameter (um)"
        assert fig.layout.scene.zaxis.title.text == "PSD (%)"
        assert trace.colorbar.title.text == "PSD (%)"

    def test_empty_vector_returns_empty_figure(self):
        figure = ev.build_vector_surface_figure({"data": []})
        assert isinstance(figure, go.Figure)
        fig = cast(Any, figure)  # plotly's stubs cannot type trace access
        assert len(fig.data) == 0
        assert fig.layout.paper_bgcolor == theme.CANVAS


def test_no_streamlit_echarts_imports_anywhere():
    """Static regression guard: streamlit_echarts must not be imported in app/, src/, or tests/."""
    offenders: list[str] = []
    for folder in ("app", "src", "tests"):
        for path in sorted((REPO_ROOT / folder).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "streamlit_echarts" or alias.name.startswith("streamlit_echarts."):
                            offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    if node.module == "streamlit_echarts" or node.module.startswith("streamlit_echarts."):
                        offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    assert offenders == [], f"Forbidden streamlit_echarts import found: {offenders}"
