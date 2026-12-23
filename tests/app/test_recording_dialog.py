"""A recording is routed by what it is about (wayfinder 004/006/007/008).

The interesting assertion is the routing, so assert it directly: about the data, one
Annotation per stream and no Event; about anything else, one Event with exactly that
arc FK set. Driven through the page's Record panel.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from tests.app.explore_context import patch_empty_context, select

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"

_VERDICTS = [
    {"id": 7, "name": "Data Quality", "description": "Suspect data"},
    {"id": 8, "name": "Note", "description": "General commentary"},
]
_CAUSES = [
    {"event_kind_id": 2, "name": "Cleaning", "description": "Physically cleaned"},
    {"event_kind_id": 3, "name": "Calibration", "description": "Adjusted"},
]


def _ped(
    stream_id: int,
    *,
    equipment=(5, "EQ5"),
    sp=(100, "Effluent"),
    pu=(7, "R-210"),
    site=(3, "pilEAU"),
    campaign=(1, "Campaign A"),
    si=(4, "Modbus RTU"),
    das=(2, "SCADA"),
) -> dict:
    return {
        "stream_id": stream_id,
        "kind": "sensor",
        "label": f"CH-{stream_id}",
        "parameter": "TSS",
        "signal_interface": {"id": si[0], "name": si[1]} if si else None,
        "data_acquisition_system": {"id": das[0], "name": das[1]} if das else None,
        "deployments": [{
            "equipment_id": equipment[0] if equipment else None,
            "equipment_identifier": equipment[1] if equipment else None,
            "sampling_location": {"sampling_point_id": sp[0], "name": sp[1]} if sp else None,
            "process_unit": {"process_unit_id": pu[0], "tag": pu[1]} if pu else None,
            "site": {"site_id": site[0], "name": site[1]} if site else None,
            "campaign": {"campaign_id": campaign[0], "name": campaign[1]} if campaign else None,
        }],
    }


_ARC_FKS = {
    "channel_id", "equipment_id", "signal_interface_id", "data_acquisition_system_id",
    "sampling_point_id", "process_unit_id", "site_id", "campaign_id",
}


def _panel(stack: ExitStack, peds: dict[int, dict], end: str | None = "2026-05-03T00:00:00"):
    """The Record panel, with every stream in one plot and a period (or a point) on CH-5."""
    patch_empty_context(stack)
    rows = [{"timestamp": "2026-05-02T00:00:00", "value": 1.0, "quality_code": 1, "observation_id": 501}]
    for target, answer in (
        (f"{MOD}.list_analysis_series_lookup", []),
        (f"{MOD}.list_deployment_traces_lookup", []),
        (f"{MOD}.list_annotation_kinds", _VERDICTS),
        (f"{MOD}.list_event_kinds", _CAUSES),
        (f"{MOD}.get_channel_stats", {}),
        (f"{DATA}.get_channel_timeseries", {"unit": "mg/L", "data": rows}),
    ):
        stack.enter_context(patch(target, return_value=answer))
    stack.enter_context(patch(f"{MOD}.get_stream_pedigree", side_effect=lambda sid, **_: peds[sid]))
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_active_channels"] = list(peds)
    at.session_state["explore_channel_meta"] = {
        i: {"channel_id": i, "parameter_name": f"P{i}", "value_kind_id": 1} for i in peds
    }
    at.session_state["explore_plot_of"] = {f"ch:{i}": 1 for i in peds}
    at.session_state["explore_start"] = date(2026, 5, 1)
    at.session_state["explore_end"] = date(2026, 5, 8)
    select(at, "ch:5", "2026-05-02T00:00:00", end, i=0 if end is None else None)
    return at.run()


def _about(at, words: str):
    """Choose what the recording is about, by a part of its label."""
    box = at.selectbox(key="rec_target")
    return box.select(next(o for o in box.options if words in o)).run()


def test_a_verdict_writes_one_annotation_per_stream_and_no_event():
    with ExitStack() as stack:
        annotate = stack.enter_context(patch(f"{MOD}.create_annotation", return_value={}))
        event = stack.enter_context(patch(f"{MOD}.create_event"))
        at = _panel(stack, {5: _ped(5), 6: _ped(6)})
        _about(at, "All 2 streams in this plot")
        at.pills(key="rec_kind").set_value("Data Quality").run()
        at.button(key="rec_save").click().run()

    assert not at.exception
    assert [c.kwargs["stream_id"] for c in annotate.call_args_list] == [5, 6]
    assert all(c.kwargs["data"]["annotation_type"] == 7 for c in annotate.call_args_list)
    event.assert_not_called()


def test_a_cause_writes_one_event_on_exactly_one_thing():
    with ExitStack() as stack:
        event = stack.enter_context(patch(f"{MOD}.create_event", return_value={}))
        annotate = stack.enter_context(patch(f"{MOD}.create_annotation"))
        at = _panel(stack, {5: _ped(5)})
        _about(at, "EQ5")
        kinds = at.selectbox(key="rec_kind")
        assert kinds.value is None, "no kind is chosen for the user"
        kinds.select("Cleaning — Physically cleaned").run()
        at.button(key="rec_save").click().run()

    assert not at.exception
    event.assert_called_once()
    [payload] = event.call_args.args
    assert payload["equipment_id"] == 5
    assert payload["event_kind_id"] == 2
    assert _ARC_FKS & set(payload) == {"equipment_id"}, "exactly one arc FK"
    annotate.assert_not_called()


def test_something_still_going_has_no_end_and_is_not_a_moment():
    with ExitStack() as stack:
        event = stack.enter_context(patch(f"{MOD}.create_event", return_value={}))
        at = _panel(stack, {5: _ped(5)})
        _about(at, "EQ5")
        at.selectbox(key="rec_kind").select("Cleaning — Physically cleaned").run()
        at.segmented_control(key="rec_when").set_value("Still going").run()
        at.button(key="rec_save").click().run()

    [payload] = event.call_args.args
    assert payload["end_datetime"] is None
    assert payload["is_instantaneous"] is False


def test_a_stream_moved_during_the_period_offers_only_what_did_not_change():
    """Two deployments on different equipment at one sampling point: neither piece of
    equipment can be blamed for the whole period, the sampling point can."""
    before, after = _ped(5), _ped(5, equipment=(6, "EQ6"))
    ped = {**before, "deployments": before["deployments"] + after["deployments"]}
    with ExitStack() as stack:
        at = _panel(stack, {5: ped})

    assert not at.exception
    labels = " || ".join(at.selectbox(key="rec_target").options)
    assert "EQ5" not in labels and "EQ6" not in labels
    assert "where it sits" in labels


def test_the_pin_is_offered_only_for_the_stream_and_a_clicked_point():
    with ExitStack() as stack:
        at = _panel(stack, {5: _ped(5)}, end=None)
        assert "rec_pin" in [c.key for c in at.checkbox]
        _about(at, "EQ5")
        assert "rec_pin" not in [c.key for c in at.checkbox]


def test_a_partial_failure_says_what_was_saved_and_retries_only_the_rest():
    def refuse_6(stream_id, **_):
        if stream_id == 6 and annotate.call_count == 2:
            raise APIError(500, "boom")
        return {}

    with ExitStack() as stack:
        annotate = stack.enter_context(patch(f"{MOD}.create_annotation", side_effect=refuse_6))
        at = _panel(stack, {5: _ped(5), 6: _ped(6)})
        _about(at, "All 2 streams in this plot")
        at.pills(key="rec_kind").set_value("Note").run()
        at.button(key="rec_save").click().run()
        [problem] = at.error
        saved, failed = problem.value.split("Not on:")
        assert "P5" in saved and "P6" in failed
        at.button(key="rec_save").click().run()

    assert not at.exception
    assert [c.kwargs["stream_id"] for c in annotate.call_args_list] == [5, 6, 6]


def test_no_kind_is_chosen_for_you_and_the_chosen_one_is_explained():
    with ExitStack() as stack:
        at = _panel(stack, {5: _ped(5)})
        assert at.session_state["rec_kind"] is None
        assert at.button(key="rec_save").disabled
        at.pills(key="rec_kind").set_value("Data Quality").run()
        assert any("Suspect data" in c.value for c in at.caption)
        assert not at.button(key="rec_save").disabled
