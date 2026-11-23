"""A failed load of context events is reported and not remembered as 'no events'."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from app.api_client import APIError
from app.components import explore_data


def test_a_failed_equipment_event_load_is_not_cached_and_warns():
    state = SimpleNamespace(
        explore_eq_events={}, explore_start=date(2026, 1, 1), explore_end=date(2026, 2, 1)
    )
    events = [{"start_datetime": "2026-01-05T00:00:00+00:00", "end_datetime": None}]
    with (
        patch.object(explore_data.st, "session_state", state),
        patch.object(explore_data.st, "warning") as warning,
        patch.object(
            explore_data, "get_equipment_events", side_effect=[APIError(500, "down"), events]
        ),
    ):
        assert explore_data._load_equipment_events(3) == []
        assert state.explore_eq_events == {}
        warning.assert_called_once()
        assert len(explore_data._load_equipment_events(3)) == 1
