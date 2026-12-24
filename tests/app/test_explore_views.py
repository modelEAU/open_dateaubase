"""Explore capabilities that had no test before the page became a work surface: the
vector, matrix and image views, the inspect trail, and the campaign scope of an export.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context, record_graph

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"
STAMPS = ["2026-05-02T00:00:00", "2026-05-03T00:00:00"]

ROWS = {
    2: [{"timestamp": t, "bin_index": b, "nominal_value": 10 * b, "value": float(b), "axis_name": "Diameter",
         "axis_unit": "um"} for t in STAMPS for b in range(3)],
    3: [{"timestamp": t, "row_bin_index": r, "col_bin_index": c, "row_nominal_value": 200 + r,
         "col_nominal_value": 300 + c, "value": float(r + c)} for t in STAMPS for r in range(2) for c in range(3)],
    4: [{"timestamp": t, "observation_id": 501 + i, "image_width": 4, "image_height": 3} for i, t in enumerate(STAMPS)],
}


def _trace(channel: int, kind: int = 1, **more: object) -> dict:
    return {
        "channel_id": channel, "equipment_id": channel, "equipment_identifier": f"EQ{channel}",
        "tag_name": f"TAG-{channel}", "sampling_point_id": 100, "sampling_point_label": "Effluent",
        "parameter_id": 10, "parameter_name": f"P{channel}", "value_kind_id": kind, "campaign_id": 1,
        "campaign_name": "Campaign A", "valid_from": "2026-01-01T00:00:00", "valid_to": None, **more,
    }


def _page(stack: ExitStack, traces: list[dict], active: list[int], rows: list[dict] | None = None):
    patch_empty_context(stack)
    for target, answer in (
        (f"{MOD}.list_analysis_series_lookup", []),
        (f"{MOD}.list_deployment_traces_lookup", traces),
        (f"{MOD}.list_annotation_kinds", []),
        (f"{MOD}.list_event_kinds", []),
        (f"{MOD}.get_channel_stats", {}),
        (f"{MOD}.get_channel_timeseries", {"unit": "mg/L", "parameter": "P", "data": rows or []}),
        (f"{DATA}.get_channel_timeseries", {"unit": "mg/L", "parameter": "P", "data": rows or []}),
    ):
        stack.enter_context(patch(target, return_value=answer))
    charts: dict[str, Any] = {}
    stack.enter_context(
        patch(
            "streamlit.echarts_chart",
            side_effect=lambda spec, *, key, **_: charts.update({key: spec}),
        )
    )
    stack.enter_context(
        patch(
            "streamlit.plotly_chart",
            side_effect=lambda fig, *, key, **_: charts.update({key: fig}),
        )
    )
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_start"] = date(2026, 5, 1)
    at.session_state["explore_end"] = date(2026, 5, 9)
    at.session_state["explore_active_channels"] = active
    return at, charts


def _view(stack: ExitStack, kind: int, name: str):
    at, charts = _page(stack, [_trace(5), _trace(6, kind)], [5, 6], ROWS[kind])
    at.run()
    view = next(c for c in at.segmented_control if name in c.options)
    view.set_value(name).run()
    assert not at.exception
    return at, charts


def test_a_vector_stream_shows_as_heatmap_surface_and_slices():
    import plotly.graph_objects as go

    with ExitStack() as stack:
        at, charts = _view(stack, 2, "Vector")
        assert charts["vector_chart_2d"]["series"]
        at.toggle(key="vec_3d").set_value(True).run()
        fig = charts["vector_chart_3d"]
        assert isinstance(fig, go.Figure)
        assert isinstance(fig.data[0], go.Surface)
        at.radio(key="vec_slice_type").set_value("Time slice (value vs bin)").run()
        assert charts["vec_slice_time_chart"]["series"]
        at.radio(key="vec_slice_type").set_value("Bin slice (value vs time)").run()
        assert charts["vec_slice_bin_chart"]["series"]
        at.button(key="vec_ann_btn").click().run()
        assert at.session_state["explore_panel"] == "Record"
        assert at.session_state["explore_sel"]["key"] == "ch:6"
        assert not at.exception


@pytest.mark.parametrize("mode, chart", [
    ("Time slice (heatmap at timestamp)", "matrix_chart"),
    ("Row slice (time series)", "matrix_row_chart"),
    ("Column slice (time series)", "matrix_col_chart"),
])
def test_a_matrix_stream_shows_at_a_time_and_along_each_axis(mode, chart):
    with ExitStack() as stack:
        at, charts = _view(stack, 3, "Matrix")
        at.radio(key="mat_view_mode").set_value(mode).run()
        assert not at.exception
        assert charts[chart]["series"]


def test_an_image_opens_full_size_and_can_be_recorded_on():
    from app.api_client import APIError

    with ExitStack() as stack:
        stack.enter_context(patch(f"{MOD}.get_image_thumbnail", side_effect=APIError(404, "none")))
        full = stack.enter_context(patch(f"{MOD}.get_image_file", side_effect=APIError(404, "none")))
        at, _ = _view(stack, 4, "Image")
        at.button(key="view_channel_6_502").click().run()
        full.assert_called_with(502)
        at.button(key="img_open_record").click().run()
        assert at.session_state["explore_sel"]["obs"] == 502
        at.button(key="img_close").click().run()
        assert at.session_state["explore_image_open"] is None
        assert not at.exception


def test_the_inspect_trail_steps_back_and_closes():
    node = {"stream_id": 5, "kind": "channel", "label": "P5", "traits": [], "is_derived": False}
    graph = {"root_id": 5, "nodes": [node, {**node, "stream_id": 6, "label": "P6"}], "ancestors": [], "descendants": []}
    with ExitStack() as stack:
        stack.enter_context(patch("app.components.explore_provenance.get_stream_provenance", return_value=graph))
        at, _ = _page(stack, [_trace(5), _trace(6)], [5, 6])
        at.session_state["explore_inspect_trail"] = [("channel", 5), ("channel", 6)]
        at.session_state["explore_panel"] = "Inspect"
        at.run()
        next(b for b in at.button if b.label == "CH-5").click().run()
        assert at.session_state["explore_inspect_trail"] == [("channel", 5)]
        at.button(key="prov_crumb_close").click().run()
        assert at.session_state["explore_inspect_trail"] == []
        assert not at.exception


def test_the_equipment_filter_narrows_the_list_and_an_undeployed_stream_says_so():
    with ExitStack() as stack:
        at, _ = _page(stack, [_trace(5), _trace(6, is_deployed=False)], [])
        at.run()
        assert any("P6" in o and "not deployed" in o for o in at.selectbox(key="upicker_trace_select").options)
        at.selectbox(key="upicker_equipment").set_value("EQ5")
        next(b for b in at.button if b.label == "Apply filters").click().run()
        offered = at.selectbox(key="upicker_trace_select").options
        assert any("P5" in o for o in offered) and not any("P6" in o for o in offered)


def test_the_campaign_scope_reaches_the_export():
    campaign = {"campaign_id": 1, "name": "Campaign A"}
    with ExitStack() as stack:
        at, _ = _page(stack, [_trace(5), _trace(6, campaign_id=2, campaign_name="Campaign B")], [5])
        record_graph(stack)
        stack.enter_context(patch(f"{MOD}.list_campaigns_lookup", return_value=[campaign]))
        stack.enter_context(patch(f"{MOD}.get_stream_provenance", return_value={"nodes": []}))
        stack.enter_context(patch(f"{MOD}._raw_annotations", return_value=[]))
        stack.enter_context(patch(f"{MOD}.get_health", return_value={"schema_version": "2.1.0"}))
        build = stack.enter_context(patch(f"{MOD}.export.build_export_zip", return_value=b"zip"))
        at.session_state["explore_campaign_filter_id"] = 1
        at.run()
        assert not any("P6" in o for o in at.selectbox(key="upicker_trace_select").options)
        at.button(key="btn_generate_export").click().run()
        assert not at.exception
        query = build.call_args.kwargs["export_context"]["query"]
        assert (query["campaign_id"], query["campaign_name"]) == (1, "Campaign A")
