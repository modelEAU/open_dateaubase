"""Explore overlays Events filed on the levels a stream sat in, badged by level.

All API calls mocked. The stream's pedigree names a sampling point, a site and a
campaign; the context-events query returns one Event on the sampling point and one
on the campaign, and both reach the graph with their level in plain words.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context, record_graph

from tests.app.test_explore_lab import (
    _CHANNEL,
    DATA,
    HARNESS,
    _patches,
)

_PEDIGREE = {
    "stream_id": 5, "kind": "sensor", "label": "Turb-A", "parameter": "TSS",
    "signal_interface": {"id": 11, "name": "Wire 1"},
    "data_acquisition_system": {"id": 12, "name": "Logger 1"},
    "deployments": [{
        "valid_from": "2026-05-01T00:00:00", "valid_to": None,
        "equipment_id": 5, "equipment_identifier": "EQ5",
        "sampling_location": {"sampling_point_id": 100, "name": "Influent"},
        "process_unit": None,
        "site": {"site_id": 2, "name": "Pilot Plant"},
        "campaign": {"campaign_id": 7, "name": "Winter study"},
    }],
}


def _event(event_id: int, notes: str, **arc: int) -> dict:
    return {
        "event_id": event_id, "event_kind_id": 1, "event_kind_name": "Maintenance",
        "is_instantaneous": False, "notes": notes,
        "start_datetime": "2026-05-03T00:00:00", "end_datetime": "2026-05-04T00:00:00",
        **arc,
    }


_EVENTS = [
    _event(1, "Influent channel bypassed for maintenance", sampling_point_id=100),
    _event(2, "Winter study sampling round", campaign_id=7),
]


def _run(events: list[dict], channels: tuple[int, ...] = (5,)):
    with ExitStack() as stack:
        patch_empty_context(stack)
        _patches(stack)
        graph = record_graph(stack)
        stack.enter_context(patch(f"{DATA}.get_stream_pedigree", return_value=_PEDIGREE))
        query = stack.enter_context(
            patch(f"{DATA}.get_context_events", return_value=events)
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = list(channels)
        at.session_state["explore_channel_meta"] = {c: {**_CHANNEL, "channel_id": c} for c in channels}
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.run()
    assert not at.exception
    return graph["notes"], query


def test_sampling_point_and_campaign_events_show_with_their_level():
    notes, _ = _run(_EVENTS)

    shown = {n["title"]: (n["kind"], n["on"]) for n in notes}
    assert shown == {
        "Influent channel bypassed for maintenance": ("Maintenance", "Influent (where it sits)"),
        "Winter study sampling round": ("Maintenance", "Winter study (why it was there)"),
    }


def test_an_event_reaching_two_streams_is_drawn_once():
    notes, _ = _run(_EVENTS, channels=(5, 6))
    assert sorted(n["id"] for n in notes) == ["e1", "e2"]


def test_a_past_moment_is_left_out_but_something_still_going_is_not():
    """The API returns both for any later window, because neither has an end."""
    past = {**_event(3, "over"), "start_datetime": "2020-01-01T00:00:00", "end_datetime": None}
    notes, _ = _run([
        {**past, "is_instantaneous": True, "sampling_point_id": 100},
        {**past, "event_id": 4, "is_instantaneous": False, "sampling_point_id": 100},
    ])
    assert [(n["id"], n["open"]) for n in notes] == [("e4", True)]


def test_one_query_covers_every_context_bounded_by_its_segment():
    _, query = _run(_EVENTS)

    query.assert_called_once()
    targets = query.call_args.args[0]
    by_arc = {t["arc"]: t for t in targets}
    assert set(by_arc) == {
        "channel_id", "signal_interface_id", "data_acquisition_system_id",
        "sampling_point_id", "site_id", "campaign_id",
    }
    assert by_arc["sampling_point_id"]["valid_from"] == "2026-05-01T00:00:00"
    assert "valid_from" not in by_arc["channel_id"]


def test_an_event_reaching_two_streams_is_overlaid_once():
    from app.components import explore_echarts as ee

    with patch.object(ee, "_load_context_events") as load:
        load.return_value = [{**_EVENTS[0], "context": {"name": "Influent", "level": "where it sits"}}]
        drawn: set[int] = set()
        first = ee._unseen_context_events(5, drawn)
        second = ee._unseen_context_events(6, drawn)

    assert [e["event_id"] for e in first] == [1]
    assert second == []


def test_events_come_from_the_equipment_on_the_channel_at_the_time():
    """A channel outlives its probe. After a swap the old probe's events say nothing about
    the readings on screen, and the new one's are what the user has just recorded."""
    rows = [
        {**_CHANNEL, "equipment_id": 1, "equipment_identifier": "Old", "sampling_point_label": "Influent",
         "valid_from": "2025-01-01T00:00:00Z", "valid_to": "2026-01-01T00:00:00Z"},
        {**_CHANNEL, "equipment_id": 2, "equipment_identifier": "New", "sampling_point_label": "Effluent",
         "valid_from": "2026-01-01T00:00:00Z", "valid_to": None},
    ]
    with ExitStack() as stack:
        patch_empty_context(stack)
        _patches(stack)
        graph = record_graph(stack)
        stack.enter_context(patch("app.pages.explore.list_deployment_traces_lookup", return_value=rows))
        stack.enter_context(patch(
            f"{DATA}.get_equipment_events", side_effect=lambda i, **_: [_event(i, f"on {i}", equipment_id=i)]
        ))
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.run()
    assert not at.exception
    assert [(n["title"], n["on"]) for n in graph["notes"]] == [("on 2", "New")]
    assert graph["canvas"]["series"][0]["loc"] == "Effluent", "where it is now, not where it began"
