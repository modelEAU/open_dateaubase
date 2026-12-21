"""Explore overlays Events filed on the levels a stream sat in, badged by level.

All API calls mocked. The stream's pedigree names a sampling point, a site and a
campaign; the context-events query returns one Event on the sampling point and one
on the campaign, and both land in the overlay table with their level in plain words.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context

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


def _run(events: list[dict]):
    with ExitStack() as stack:
        patch_empty_context(stack)
        _patches(stack)
        stack.enter_context(patch(f"{DATA}.get_stream_pedigree", return_value=_PEDIGREE))
        query = stack.enter_context(
            patch(f"{DATA}.get_context_events", return_value=events)
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _CHANNEL}
        at.run()
    return at, query


def _overlay(at) -> list[dict]:
    tables = [df.value for df in at.dataframe if "Channel / Equipment" in df.value.columns]
    return tables[0].to_dict("records") if tables else []


def test_sampling_point_and_campaign_events_show_with_their_level_badge():
    at, _ = _run(_EVENTS)

    assert not at.exception
    rows = {r["Title / Notes"]: r for r in _overlay(at)}
    sp = rows["Influent channel bypassed for maintenance"]
    camp = rows["Winter study sampling round"]
    assert sp["Type"] == "Context Event"
    assert sp["Channel / Equipment"] == "Influent · where it sits"
    assert camp["Channel / Equipment"] == "Winter study · why it was there"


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
