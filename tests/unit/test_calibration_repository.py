"""Calibration history assembly and event deletion, against a scripted cursor."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast

from api.v1.repositories import calibration_repository, event_repository
from api.v1.schemas.calibration import CalibrationHistoryOut

T1 = datetime(2026, 1, 10, tzinfo=timezone.utc)
T2 = datetime(2026, 2, 10, tzinfo=timezone.utc)
SAMPLED = datetime(2026, 2, 9, 14, 0, tzinfo=timezone.utc)
ANALYSED = datetime(2026, 2, 9, 16, 0, tzinfo=timezone.utc)


class ScriptedCursor:
    """Replays one result set per executed statement and records the statements."""

    def __init__(self, results: list[list[tuple]]) -> None:
        self.results = list(results)
        self.statements: list[tuple[str, tuple]] = []
        self.rowcount = 1
        self._current: list[tuple] = []

    def execute(self, sql: str, *params) -> None:
        self.statements.append((sql, params))
        self._current = self.results.pop(0) if self.results else []

    def fetchall(self) -> list[tuple]:
        return self._current

    def fetchone(self):
        return self._current[0] if self._current else None


class ScriptedConnection:
    def __init__(self, cursor: ScriptedCursor) -> None:
        self._cursor = cursor
        self.commits = 0

    def cursor(self) -> ScriptedCursor:
        return self._cursor

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:  # pragma: no cover - only on failure
        raise AssertionError("unexpected rollback")


def _history_cursor() -> ScriptedCursor:
    return ScriptedCursor(
        [
            [(3, "pH")],  # channel unit
            [  # events, already ordered by the query
                (11, 7, "Validation", T1, None, 4, "Ada", "Lovelace", "buffer check"),
                (12, 1, "Calibration", T2, None, None, None, None, None),
            ],
            [  # readings
                (11, 100, 7.4, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None, None),
                (
                    12, 101, 4.1, 4.0, -170.0, 9, "mV",
                    900, 4.01, 3, "pH", 55, "Standard", "LOT-7", SAMPLED, "Bottle", 8, "Buffer check", 21, ANALYSED,
                ),
            ],
            [(70, 12, 5, 3, "pH", 0.0, 14.0)],  # curve of event 12
            [(1, 1.04), (0, -0.2)],  # its coefficients, as returned
        ]
    )


def test_history_attaches_readings_and_curve_to_their_events_in_order() -> None:
    cursor = _history_cursor()
    result = calibration_repository.get_channel_calibration_history(
        cast(Any, ScriptedConnection(cursor)), 5
    )
    assert result is not None
    history = CalibrationHistoryOut(**result)

    assert (history.channel_id, history.unit_id, history.unit_name) == (5, 3, "pH")
    assert [e.event_id for e in history.events] == [11, 12]
    first, second = history.events
    assert first.event_kind_name == "Validation" and first.performed_by_name == "Ada Lovelace"
    assert first.curve is None
    assert first.readings[0].reference is None
    assert second.curve is not None
    assert [c.power for c in second.curve.coefficients] == [0, 1]

    event_sql = cursor.statements[1][0]
    assert "ORDER BY e.[EventDateTimeStart]" in event_sql
    assert "EventKind_ID] IN (1, 2, 7)" in event_sql


def test_history_resolves_the_reference_observation() -> None:
    result = calibration_repository.get_channel_calibration_history(
        cast(Any, ScriptedConnection(_history_cursor())), 5
    )
    assert result is not None
    reading = CalibrationHistoryOut(**result).events[1].readings[0]

    assert (reading.raw_signal, reading.raw_signal_unit_name) == (-170.0, "mV")
    ref = reading.reference
    assert ref is not None
    assert (ref.observation_id, ref.value, ref.unit_id, ref.unit_name) == (900, 4.01, 3, "pH")
    assert (ref.sample_id, ref.sample_kind_name, ref.sample_identifier) == (55, "Standard", "LOT-7")
    assert (ref.collection_kind_name, ref.sample_datetime) == ("Bottle", SAMPLED)
    assert (ref.procedure_id, ref.procedure_name) == (8, "Buffer check")
    assert (ref.analysis_equipment_id, ref.analysis_datetime) == (21, ANALYSED)


def test_history_time_bounds_are_passed_to_the_query() -> None:
    cursor = ScriptedCursor([[(3, "pH")], [], [], []])
    calibration_repository.get_channel_calibration_history(
        cast(Any, ScriptedConnection(cursor)), 5, start=T1, end=T2
    )
    sql, params = cursor.statements[1]
    assert "[EventDateTimeStart] >= ?" in sql and "[EventDateTimeStart] <= ?" in sql
    assert params == (5, 5, T1.replace(tzinfo=None), T2.replace(tzinfo=None))


def test_history_of_unknown_channel_is_none() -> None:
    assert (
        calibration_repository.get_channel_calibration_history(
            cast(Any, ScriptedConnection(ScriptedCursor([[]]))), 5
        )
        is None
    )


def test_deleting_an_event_removes_its_readings_and_curves_first() -> None:
    cursor = ScriptedCursor([])
    event_repository.delete_event(cast(Any, ScriptedConnection(cursor)), 12)
    statements = [sql for sql, _ in cursor.statements]
    event_delete = next(i for i, s in enumerate(statements) if "DELETE FROM [dbo].[Event]" in s)
    for table in ("CalibrationCurveCoefficient", "CalibrationCurve]", "CalibrationReading"):
        earlier = next(i for i, s in enumerate(statements) if f"DELETE FROM [dbo].[{table}" in s)
        assert earlier < event_delete
