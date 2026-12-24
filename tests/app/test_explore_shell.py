"""The Explore page around the graph: an outage is not an empty page (F1), the picker's
apply/clear contract (F3/F18/F19), the period control (F40), and each stream's own actions.

These exercise the page's *arrangement*, not its chart builders. The AppTest
harness runs ``explore.main()`` with the API patched, so a failing lookup can be
staged deliberately. The patched harness is a context manager because every
``.run()`` re-executes the page and must stay patched.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import date, datetime, time, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from app.pages import explore
from tests.app.explore_context import patch_empty_context

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"

# 2026-05-01 → 2026-05-08, the span the range presets compute from.
_STATS = {"min_timestamp": "2026-05-01T00:00:00", "max_timestamp": "2026-05-08T00:00:00",
          "row_count": 2}
_TS = {"channel_id": 5, "parameter": "TSS", "unit": "mg/L", "row_count": 0, "data": []}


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


@contextmanager
def _explore(*, traces=None, traces_error: APIError | None = None,
             series=None, campaigns=None, seed: dict | None = None):
    with ExitStack() as stack:
        patch_empty_context(stack)
        stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup",
                                  return_value=series or []))
        stack.enter_context(patch(f"{MOD}.list_campaigns_lookup",
                                  return_value=campaigns or []))
        if traces_error is not None:
            stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup",
                                      side_effect=traces_error))
        else:
            stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup",
                                      return_value=traces or []))
        stack.enter_context(patch(f"{MOD}.get_channel_stats",
                                  side_effect=lambda cid: {"channel_id": cid, **_STATS}))
        stack.enter_context(patch("app.api_client.list_quality_codes",
                                  return_value=[{"quality_code_id": 1, "name": "Accepted",
                                                 "is_usable": True}]))
        # The chart/row paths, so a seeded active stream causes no real HTTP.
        stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=_TS))
        stack.enter_context(patch(f"{DATA}._api_list_annotations_for_channel", return_value=[]))
        stack.enter_context(patch(f"{DATA}.get_equipment_events", return_value=[]))
        stack.enter_context(patch(f"{DATA}.get_stream_pedigree",
                                  return_value={"kind": "sensor", "stream_id": 5, "deployments": []}))
        at = AppTest.from_file(HARNESS)
        for key, value in (seed or {}).items():
            at.session_state[key] = value
        at.run()
        yield at


def _streams(at) -> list[str]:
    """What the picker offers, without its prompt."""
    return at.selectbox(key="upicker_trace_select").options[1:]


def _apply_button(at):
    return next(b for b in at.button if b.label == "Apply filters")


# --- F1: an outage is never an empty page ------------------------------------

def test_a_failed_stream_lookup_shows_an_error_not_an_empty_page():
    with _explore(traces_error=APIError(503, "Cannot reach API")) as at:
        assert not at.exception
        assert any("Nothing was loaded" in e.value for e in at.error), (
            "an outage must be stated, not swallowed"
        )
        # The picker's "no streams match" note must NOT stand in for the outage.
        rendered = " ".join(m.value for m in at.markdown)
        assert "No streams match these filters" not in rendered
        # A retry is offered.
        assert any(b.key == "explore_retry" for b in at.button)


# --- F3/F19/F18: the picker waits for Apply, and clears in one action ---------

def test_picker_filters_do_not_apply_until_the_form_is_submitted():
    with _explore(traces=[_DT5, _DT6]) as at:
        assert not at.exception
        assert len(_streams(at)) == 2

        # A draft search that would exclude EQ5 — running the form without
        # submitting must not filter the results (F19).
        at.text_input(key="upicker_search").set_value("EQ6").run()
        assert len(_streams(at)) == 2, (
            "typing must not rerun-and-filter the page (F19)"
        )

        # Submit the form: now the draft takes effect.
        at.text_input(key="upicker_search").set_value("EQ6")
        _apply_button(at).click().run()
        options = _streams(at)
        assert len(options) == 1 and "EQ6" in options[0]


def test_clear_filters_restores_every_stream():
    with _explore(traces=[_DT5, _DT6]) as at:
        at.text_input(key="upicker_search").set_value("EQ6")
        _apply_button(at).click().run()
        assert len(_streams(at)) == 1

        at.button(key="picker_clear").click().run()
        assert len(_streams(at)) == 2, (
            "Clear filters must reset the whole picker (F18)"
        )


def test_the_picker_shows_the_apply_and_clear_actions():
    with _explore(traces=[_DT5]) as at:
        labels = [b.label for b in at.button]
        assert "Apply filters" in labels
        assert "Clear filters" in labels


# --- One time control, and what it asks for actually loads -------------------

def test_the_period_control_knows_what_the_streams_hold():
    """"All" can only mean the whole record if the control is told how long that is."""
    with _explore(traces=[_DT5], seed={
        "explore_active_channels": [5],
        "explore_channel_meta": {5: _DT5},
    }) as at, patch("app.components.workspace.period") as control:
        at.run()
        span, window, _on_change = control.call_args.args
        utc = [datetime(2026, 5, d, tzinfo=timezone.utc).timestamp() for d in (1, 8)]
        assert span == utc
        assert window == explore_window(at)


def explore_window(at) -> list[float]:
    first, last = at.session_state["explore_start"], at.session_state["explore_end"]
    return [
        datetime.combine(first, time.min, explore._LOCAL_TZ).timestamp(),
        datetime.combine(last, time.max, explore._LOCAL_TZ).timestamp(),
    ]


def test_a_period_outside_what_is_loaded_is_loaded():
    asked = {"a": datetime(2026, 5, 1, 12).timestamp(), "b": datetime(2026, 5, 8, 12).timestamp()}
    state = SimpleNamespace(period=SimpleNamespace(window=asked), explore_window_rev=0)
    with patch.object(explore, "st", SimpleNamespace(session_state=state)):
        explore._on_period()
    assert (state.explore_start, state.explore_end) == (date(2026, 5, 1), date(2026, 5, 8))
    assert state.explore_window_rev == 0, "the graph asked, so it is already on its way there"


def test_a_failed_campaign_list_costs_only_the_campaign_control():
    with _explore(traces=[_DT5]) as at, patch(
        f"{MOD}.list_campaigns_lookup", side_effect=APIError(503, "down")
    ):
        at.run()
        assert not at.exception
        assert at.selectbox(key="explore_campaign_filter_sel").disabled
        assert not at.selectbox(key="upicker_trace_select").disabled


def test_inspecting_a_stream_shows_its_provenance_beside_the_graph():
    graph = {"nodes": [], "ancestors": [], "descendants": []}
    with _explore(traces=[_DT5], seed={
        "explore_active_channels": [5], "explore_channel_meta": {5: _DT5},
    }) as at, patch("app.components.explore_provenance.get_stream_provenance", return_value=graph):
        at.button(key="look_ch_5").click().run()
        assert not at.exception
        assert at.session_state["explore_panel"] == "Inspect"
        assert "Provenance" in [h.value for h in at.subheader]


def test_a_stream_can_be_hidden_and_removed():
    with _explore(traces=[_DT5], seed={
        "explore_active_channels": [5], "explore_channel_meta": {5: _DT5},
    }) as at:
        at.button(key="hide_ch_5").click().run()
        assert at.session_state["explore_hidden"] == {"ch:5"}
        assert at.session_state["explore_active_channels"] == [5]
        at.button(key="rm_ch_5").click().run()
        assert at.session_state["explore_active_channels"] == []
        assert not at.exception
