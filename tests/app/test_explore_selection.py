"""What a selection on the graph offers: its readings, a recording, a quality rewrite.

The graph itself is a component AppTest cannot drag on, so each test seeds the selection a
drag or a click makes. ``tests/e2e/test_explore_workspace.py`` makes real ones.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context, select

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"


def _meta(ch_id: int, eq: str, param: str) -> dict:
    return {
        "channel_id": ch_id, "equipment_id": ch_id, "equipment_identifier": eq,
        "parameter_id": ch_id, "parameter_name": param, "unit_name": "mg/L",
        "value_kind_id": 1, "sampling_point_label": "Effluent",
        "campaign_name": "Campaign A",
    }


_M5 = _meta(5, "EQ5", "TSS")
_M6 = _meta(6, "EQ6", "COD")


def _ts(ch_id: int, **_kw) -> dict:
    return {
        "channel_id": ch_id, "parameter": "P", "unit": "mg/L", "row_count": 2,
        "data": [
            {"timestamp": "2026-05-02T00:00:00", "value": 10.0, "quality_code": 1,
             "observation_id": ch_id * 100 + 1},
            {"timestamp": "2026-05-03T00:00:00", "value": 12.0, "quality_code": 1,
             "observation_id": ch_id * 100 + 2},
        ],
    }


def _patches(stack: ExitStack) -> None:
    patch_empty_context(stack)
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=[]))
    stack.enter_context(patch(f"{DATA}.get_channel_timeseries", side_effect=_ts))
    stack.enter_context(
        patch(f"{MOD}.get_channel_stats",
              side_effect=lambda cid: {"channel_id": cid,
                                       "min_timestamp": "2026-05-02T00:00:00",
                                       "max_timestamp": "2026-05-03T00:00:00",
                                       "row_count": 2})
    )
    stack.enter_context(patch(f"{DATA}._api_list_annotations_for_channel", return_value=[]))
    stack.enter_context(patch(f"{DATA}.get_equipment_events", return_value=[]))


def _page(stack: ExitStack, *channels: int):
    _patches(stack)
    stack.enter_context(patch(f"{MOD}.list_annotation_kinds", return_value=[{"id": 7, "name": "Anomaly"}]))
    stack.enter_context(patch(f"{MOD}.list_event_kinds", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_quality_codes", return_value=_CODES))
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_active_channels"] = list(channels)
    at.session_state["explore_channel_meta"] = {c: {5: _M5, 6: _M6}[c] for c in channels}
    at.session_state["explore_start"] = date(2026, 5, 1)
    at.session_state["explore_end"] = date(2026, 5, 8)
    return at


_CODES = [
    {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
    {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
]


def test_the_selected_readings_are_listed_in_a_table():
    with ExitStack() as stack:
        at = _page(stack, 5)
        select(at, "ch:5", "2026-05-02T00:00:00", "2026-05-02T12:00:00")
        at.run()

    assert not at.exception
    [table] = [df.value for df in at.dataframe]
    assert table.loc[:, ["Stream", "Observation", "Value"]].to_dict("records") == [
        {"Stream": "CH-5", "Observation": 501, "Value": 10.0}
    ], "only the readings inside the period, and only the selected stream's"


def test_a_recording_goes_to_the_selected_stream_only():
    """Two streams plotted; a point picked on CH-5 is recorded on CH-5 alone, pinned to
    the exact observation."""
    with ExitStack() as stack:
        create = stack.enter_context(
            patch(f"{MOD}.create_annotation", return_value={"annotation_id": 9})
        )
        at = _page(stack, 5, 6)
        select(at, "ch:5", "2026-05-02T00:00:00", i=0)
        at.run()
        assert at.button(key="rec_save").disabled, "no kind is chosen for the user"
        at.pills(key="rec_kind").set_value("Anomaly").run()
        at.button(key="rec_save").click().run()

    assert not at.exception
    create.assert_called_once()
    assert create.call_args.kwargs["stream_id"] == 5
    assert create.call_args.kwargs["data"]["observation_id"] == 501
    assert at.session_state["explore_sel"] is None, "a saved selection is done with"


def _quality_form(stack: ExitStack, *channels: int):
    at = _page(stack, *channels)
    select(at, "ch:5", "2026-05-02T00:00:00", "2026-05-03T00:00:00")
    at.session_state["rec_act"] = "Change quality code"
    return at.run()


def test_quality_codes_are_rewritten_only_once_confirmed():
    with ExitStack() as stack:
        rewrite = stack.enter_context(
            patch(f"{MOD}.bulk_set_quality_code", return_value={"updated_count": 2})
        )
        at = _quality_form(stack, 5)
        at.selectbox(key="qc_sel").select("Rejected (not usable)").run()
        assert at.button(key="btn_apply_qc").disabled
        at.checkbox(key="qc_confirm").check().run()
        at.button(key="btn_apply_qc").click().run()

    assert not at.exception
    rewrite.assert_called_once()
    sent = rewrite.call_args.kwargs
    assert (sent["channel_id"], sent["quality_code_id"]) == (5, 3)
    assert sent["start_time"].startswith("2026-05-02T00:00:00")
    assert sent["end_time"].startswith("2026-05-03T00:00:00")


def test_another_code_asks_for_confirmation_again():
    with ExitStack() as stack:
        at = _quality_form(stack, 5)
        at.selectbox(key="qc_sel").select("Rejected (not usable)").run()
        at.checkbox(key="qc_confirm").check().run()
        at.selectbox(key="qc_sel").select("Accepted (usable)").run()
        assert at.button(key="btn_apply_qc").disabled


def test_a_rewrite_past_the_loaded_window_is_warned_about():
    with ExitStack() as stack:
        at = _page(stack, 5)
        select(at, "ch:5", "2026-05-02T00:00:00", "2026-06-02T00:00:00")
        at.session_state["rec_act"] = "Change quality code"
        at.run()
    assert any("goes past what is loaded" in w.value for w in at.warning)


def test_a_failed_rewrite_names_the_stream():
    from app.api_client import APIError

    with ExitStack() as stack:
        stack.enter_context(patch(f"{MOD}.bulk_set_quality_code", side_effect=APIError(500, "boom")))
        at = _quality_form(stack, 5)
        at.selectbox(key="qc_sel").select("Rejected (not usable)").run()
        at.checkbox(key="qc_confirm").check().run()
        at.button(key="btn_apply_qc").click().run()
    assert any("CH-5" in e.value for e in at.error)
