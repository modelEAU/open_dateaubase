"""POST /events/context and its repository query.

One query returns the Events filed on any of a stream's contexts (channel, wire,
logger, sampling point, ...), each bounded by when the stream was in that context.
No database: the connection is a MagicMock and we assert on the SQL, its
parameters and the mapped rows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.database import get_db
from api.v1.endpoints.events import events_router
from api.v1.repositories import event_repository
from api.v1.schemas.events import EventContextQuery

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2025, 6, 1, tzinfo=timezone.utc)
W0 = datetime(2024, 12, 1, tzinfo=timezone.utc)
W1 = datetime(2025, 12, 1, tzinfo=timezone.utc)


def _row(event_id: int, **arc: int) -> tuple:
    cols: dict[str, int | None] = {
        "channel_id": None, "equipment_id": None, "signal_interface_id": None,
        "data_acquisition_system_id": None, "sampling_point_id": None,
        "process_unit_id": None, "site_id": None, "campaign_id": None,
    }
    cols.update(arc)
    return (
        event_id, 1, "Maintenance", False, T0, None, None, None, "note",
        *cols.values(),
    )


def _conn(rows):
    conn = MagicMock()
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    conn.cursor.return_value = cursor
    return conn, cursor


class TestGetContextEvents:
    def test_one_query_ors_every_target_and_bounds_each_by_its_span(self):
        conn, cursor = _conn([_row(1, sampling_point_id=7), _row(2, campaign_id=3)])
        targets = [
            {"arc": "sampling_point_id", "id": 7, "valid_from": T0, "valid_to": T1},
            {"arc": "campaign_id", "id": 3},
        ]

        out = event_repository.get_context_events(
            conn, targets, window_start=W0, window_end=W1
        )

        assert [e["event_id"] for e in out] == [1, 2]
        assert out[0]["sampling_point_id"] == 7 and out[1]["campaign_id"] == 3
        cursor.execute.assert_called_once()
        sql, *params = cursor.execute.call_args.args
        assert "e.[SamplingPoint_ID] = ?" in sql and "e.[Campaign_ID] = ?" in sql
        assert " OR " in sql
        # sampling point: id, span hi/lo, window hi/lo; campaign: id, window hi/lo
        assert params == [
            7,
            T1.replace(tzinfo=None),
            T0.replace(tzinfo=None),
            W1.replace(tzinfo=None),
            W0.replace(tzinfo=None),
            3,
            W1.replace(tzinfo=None),
            W0.replace(tzinfo=None),
        ]

    def test_open_ended_target_and_window_add_no_time_predicates(self):
        conn, cursor = _conn([])

        event_repository.get_context_events(
            conn, [{"arc": "site_id", "id": 2}]
        )

        sql, *params = cursor.execute.call_args.args
        assert params == [2]
        assert "EventDateTimeStart] <=" not in sql

    def test_no_targets_runs_no_query(self):
        conn, cursor = _conn([])

        assert event_repository.get_context_events(conn, []) == []
        cursor.execute.assert_not_called()


class TestContextEndpoint:
    @staticmethod
    def _client(conn) -> TestClient:
        app = FastAPI()
        app.include_router(events_router, prefix="/events")
        app.dependency_overrides[get_db] = lambda: conn
        return TestClient(app)

    def test_posts_targets_and_returns_events(self):
        conn, cursor = _conn([_row(5, site_id=2)])

        resp = self._client(conn).post(
            "/events/context",
            json={
                "targets": [{"arc": "site_id", "id": 2}],
                "window_start": W0.isoformat(),
                "window_end": W1.isoformat(),
            },
        )

        assert resp.status_code == 200
        assert [e["event_id"] for e in resp.json()] == [5]
        assert resp.json()[0]["site_id"] == 2

    def test_is_not_swallowed_by_the_event_id_route(self):
        conn, _ = _conn([])

        resp = self._client(conn).post(
            "/events/context", json={"targets": [{"arc": "site_id", "id": 2}]}
        )

        assert resp.status_code == 200

    def test_rejects_an_unknown_arc_and_an_empty_target_list(self):
        client = self._client(_conn([])[0])

        bad_arc = client.post(
            "/events/context", json={"targets": [{"arc": "person_id", "id": 1}]}
        )
        empty = client.post("/events/context", json={"targets": []})

        assert bad_arc.status_code == 422
        assert empty.status_code == 422


def test_query_schema_requires_a_target():
    with pytest.raises(ValidationError):
        EventContextQuery(targets=[])
