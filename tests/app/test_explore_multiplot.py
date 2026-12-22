"""Several plots in one graph.

Streams stay in the canonical active_* lists; a thin layer says which plot each is
drawn in. A new stream lands beside one like it, or in a plot of its own, and can be
moved to any other.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context, record_graph

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"


def _trace(ch_id: int, eq: str, param: str) -> dict:
    return {
        "equipment_location_history_id": ch_id,
        "channel_id": ch_id, "equipment_id": ch_id, "equipment_identifier": eq,
        "sampling_point_id": 100, "sampling_point_label": "Effluent",
        "parameter_id": ch_id, "parameter_name": param,
        "value_kind_id": 1, "campaign_id": 1, "campaign_name": "Campaign A",
        "valid_from": "2026-01-01T00:00:00", "valid_to": None,
    }


_DT5 = _trace(5, "EQ5", "TSS")
_DT6 = _trace(6, "EQ6", "COD")
_TS = {"channel_id": 0, "parameter": "P", "unit": "mg/L", "row_count": 1,
       "data": [{"timestamp": "2026-05-02T00:00:00", "value": 1.0, "quality_code": 1}]}
_STATS = {"min_timestamp": "2026-05-01T00:00:00", "max_timestamp": "2026-05-08T00:00:00",
          "row_count": 1}


def _patches(stack: ExitStack) -> None:
    patch_empty_context(stack)
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=[]))
    stack.enter_context(
        patch(f"{MOD}.list_deployment_traces_lookup", return_value=[_DT5, _DT6])
    )
    stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=_TS))
    stack.enter_context(
        patch(f"{MOD}.get_channel_stats", side_effect=lambda cid: {"channel_id": cid, **_STATS})
    )


def _page(stack: ExitStack, traces: list[dict], plots: dict[str, int] | None = None):
    _patches(stack)
    stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=traces))
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_start"] = date(2026, 5, 1)
    at.session_state["explore_end"] = date(2026, 5, 8)
    if plots:
        at.session_state["explore_active_channels"] = [t["channel_id"] for t in traces]
        at.session_state["explore_channel_meta"] = {t["channel_id"]: t for t in traces}
        at.session_state["explore_plot_of"] = plots
    return at.run()


def _pick(at, equipment: str) -> None:
    box = at.selectbox(key="upicker_trace_select")
    box.select_index(next(i for i, o in enumerate(box.options) if equipment in o)).run()


def test_a_new_stream_gets_its_own_plot_unless_one_like_it_is_there():
    """Two probes for one parameter at one place are there to be compared."""
    twin = {**_trace(7, "EQ7", "TSS"), "parameter_id": 5}
    with ExitStack() as stack:
        at = _page(stack, [_DT5, _DT6, twin])
        for equipment in ("EQ5", "EQ6", "EQ7"):
            _pick(at, equipment)
        assert at.session_state["explore_plot_of"] == {"ch:5": 1, "ch:6": 2, "ch:7": 1}
        assert not at.exception


def test_a_stream_moves_to_another_plot_and_back_to_its_own():
    with ExitStack() as stack:
        at = _page(stack, [_DT5, _DT6], {"ch:5": 1, "ch:6": 2})
        at.selectbox(key="move_ch_6").select("With TSS").run()
        assert at.session_state["explore_plot_of"] == {"ch:5": 1, "ch:6": 1}

        at.selectbox(key="move_ch_6").select("Its own plot").run()
        assert at.session_state["explore_plot_of"] == {"ch:5": 1, "ch:6": 2}
        assert not at.exception


def test_a_plot_goes_when_its_last_stream_leaves_and_no_stream_is_lost():
    """Plots are not made or deleted by hand: moving the last stream out removes one."""
    with ExitStack() as stack:
        graph = record_graph(stack)
        at = _page(stack, [_DT5, _DT6], {"ch:5": 1, "ch:6": 2})
        assert {s["pane"] for s in graph["canvas"]["series"]} == {1, 2}
        at.selectbox(key="move_ch_6").select("With TSS").run()
        assert [(s["key"], s["pane"]) for s in graph["canvas"]["series"]] == [("ch:5", 1), ("ch:6", 1)]
        assert not at.exception


def test_streams_that_read_the_same_are_told_apart():
    """A dropdown hands back the chosen text, so two equal choices would both mean the
    first: the second stream could never be plotted, nor the second plot chosen."""
    twin = {**_trace(7, "EQ5", "TSS"), "tag_name": None}
    away = {**_trace(8, "EQ8", "TSS"), "sampling_point_label": "Influent"}
    with ExitStack() as stack:
        at = _page(stack, [_DT5, twin])
        _pick(at, "CH-7")
        assert at.session_state["explore_active_channels"] == [7]
    with ExitStack() as stack:
        at = _page(stack, [_DT5, away, _DT6], {"ch:5": 1, "ch:8": 2, "ch:6": 3})
        at.selectbox(key="move_ch_6").select("With TSS, Influent").run()
        assert at.session_state["explore_plot_of"]["ch:6"] == 2
