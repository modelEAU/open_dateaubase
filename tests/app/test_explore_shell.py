"""The Explore shell: error-not-empty (F1), the picker's apply/clear contract
(F3/F18/F19), and the single range control (F40).

These exercise the page's *arrangement*, not its chart builders. The AppTest
harness runs ``explore.main()`` with the API patched, so a failing lookup can be
staged deliberately. The patched harness is a context manager because every
``.run()`` re-executes the page and must stay patched.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError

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


def _apply_button(at):
    return next(b for b in at.button if b.label == "Apply filters")


# --- F1: an outage is never an empty folio -----------------------------------

def test_a_failed_stream_lookup_shows_an_error_not_an_empty_folio():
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
        assert len(at.selectbox(key="upicker_trace_select").options) == 2

        # A draft search that would exclude EQ5 — running the form without
        # submitting must not filter the results (F19).
        at.text_input(key="upicker_search").set_value("EQ6").run()
        assert len(at.selectbox(key="upicker_trace_select").options) == 2, (
            "typing must not rerun-and-filter the page (F19)"
        )

        # Submit the form: now the draft takes effect.
        at.text_input(key="upicker_search").set_value("EQ6")
        _apply_button(at).click().run()
        options = at.selectbox(key="upicker_trace_select").options
        assert len(options) == 1 and "EQ6" in options[0]


def test_clear_filters_restores_every_stream():
    with _explore(traces=[_DT5, _DT6]) as at:
        at.text_input(key="upicker_search").set_value("EQ6")
        _apply_button(at).click().run()
        assert len(at.selectbox(key="upicker_trace_select").options) == 1

        at.button(key="picker_clear").click().run()
        assert len(at.selectbox(key="upicker_trace_select").options) == 2, (
            "Clear filters must reset the whole picker (F18)"
        )


def test_the_picker_shows_the_apply_and_clear_actions():
    with _explore(traces=[_DT5]) as at:
        labels = [b.label for b in at.button]
        assert "Apply filters" in labels
        assert "Clear filters" in labels


# --- F40: one range control, and the presets actually move the window ---------

def test_range_is_a_single_preset_control():
    with _explore(traces=[_DT5]) as at:
        preset = at.segmented_control(key="explore_range_preset")
        assert set(preset.options) >= {"Last 7 days", "Last 30 days", "All data", "Custom"}


def test_all_data_preset_spans_the_loaded_streams():
    with _explore(traces=[_DT5], seed={
        "explore_active_channels": [5],
        "explore_channel_meta": {5: _DT5},
    }) as at:
        at.session_state["explore_start"] = date(2026, 6, 1)
        at.session_state["explore_end"] = date(2026, 6, 2)
        at.segmented_control(key="explore_range_preset").set_value("All data").run()

        assert at.session_state["explore_start"] == date(2026, 5, 1)
        assert at.session_state["explore_end"] == date(2026, 5, 8)
        assert not at.exception


def test_inspecting_a_stream_keeps_the_picker_and_chart_widths():
    def shares(at):
        return [round(col.weight, 3) for col in at.main.columns]

    graph = {"nodes": [], "ancestors": [], "descendants": []}
    with _explore() as at, patch(
        "app.components.explore_provenance.get_stream_provenance", return_value=graph
    ):
        before = shares(at)
        at.session_state["explore_inspect_trail"] = [("channel", 5)]
        at.run()
        assert not at.exception
        assert "Provenance" in [h.value for h in at.subheader]
        assert shares(at)[: len(before)] == before
