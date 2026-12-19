"""``meteaudata_bridge.record_processing`` writes one step per method run.

A run is a method with its parameters executed at one time. A fake pyodbc cursor
answers the three statements the writer issues: the lookup of the run, the
lineage lookup of the step found, and the inserts.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from open_dateaubase.meteaudata_bridge import ProcessingRunConflict, record_processing
from tests.fake_db import CoreWrites

WHEN = datetime(2026, 1, 1, tzinfo=timezone.utc)
KIND = 5


class FakeCursor(CoreWrites):
    """Existing steps keyed by ID, each with its input stream IDs; new steps get ``next_id``.

    Every existing step is of ``kind`` unless ``kinds`` names another.
    """

    def __init__(
        self,
        existing: dict[int, list[int]] | None = None,
        next_id: int = 50,
        kinds: dict[int, int] | None = None,
    ):
        self.existing = existing or {}
        self.kinds = kinds or {}
        self.next_id = next_id
        self.calls: list[tuple[str, tuple]] = []
        self._result: list[tuple] = []

    def execute(self, sql: str, *params):
        self.calls.append((sql, params))
        if "FROM [dbo].[ProcessingStep]" in sql:
            self._result = [(step_id, self.kinds.get(step_id, KIND)) for step_id in self.existing]
        elif sql.startswith("SELECT [Stream_ID] FROM [dbo].[ProcessingLineage]"):
            self._result = [(s,) for s in self.existing[params[0]]]
        elif "INSERT INTO [dbo].[ProcessingStep]" in sql:
            self._result = [(self.next_id,)]
        else:
            self._result = []
        return self

    def fetchall(self):
        return self._result

    def fetchone(self):
        return self._result[0]

    def inserts(self, table: str) -> list[tuple]:
        return [params for sql, params in self.calls if f"INSERT INTO [dbo].[{table}]" in sql]


class FakeConn:
    def __init__(self, cursor: FakeCursor):
        self._cursor = cursor

    def cursor(self) -> FakeCursor:
        return self._cursor


def _record(cursor: FakeCursor, sources: list[int], params: dict | None = None) -> int:
    return record_processing(
        source_metadata_ids=sources,
        method_name="smoothing",
        method_version=None,
        operation_kind_id=KIND,
        method_parameters={"window": 3} if params is None else params,
        executed_at=WHEN,
        executed_by_person_id=None,
        conn=FakeConn(cursor),
    )


def test_a_repeated_run_on_the_same_inputs_returns_the_existing_step():
    cursor = FakeCursor(existing={7: [10, 11]})

    assert _record(cursor, [11, 10]) == 7
    assert cursor.inserts("ProcessingStep") == []
    assert cursor.inserts("ProcessingLineage") == []


def test_a_new_run_is_a_new_step_with_its_inputs():
    cursor = FakeCursor(next_id=9)

    assert _record(cursor, [10, 11]) == 9
    assert len(cursor.inserts("ProcessingStep")) == 1
    assert cursor.inserts("ProcessingLineage") == [(9, 10), (9, 11)]


def test_the_same_run_on_other_inputs_is_a_conflict():
    cursor = FakeCursor(existing={7: [10, 11, 12]})

    with pytest.raises(ProcessingRunConflict, match="7"):
        _record(cursor, [10, 11])
    assert cursor.inserts("ProcessingStep") == []


def test_the_same_run_recorded_as_another_operation_is_a_conflict():
    cursor = FakeCursor(existing={7: [10]}, kinds={7: KIND + 1})

    with pytest.raises(ProcessingRunConflict, match="7"):
        _record(cursor, [10])
    assert cursor.inserts("ProcessingStep") == []


def test_the_run_is_looked_up_by_its_key_not_by_its_operation():
    cursor = FakeCursor()

    _record(cursor, [10])

    lookup = cursor.calls[0][0]
    for column in ("[MethodName]", "[MethodParameters]", "[ExecutedDateTime]"):
        assert column in lookup
    assert "[OperationKind_ID] =" not in lookup


def test_method_parameters_are_stored_as_json_on_the_step():
    cursor = FakeCursor()

    _record(cursor, [10], {"window": 3, "method": "median"})

    (step_params,) = cursor.inserts("ProcessingStep")
    stored = step_params[5]  # Name, Description, MethodName, MethodVersion, OperationKind_ID, MethodParameters
    assert stored == '{"method": "median", "window": 3}'
    lookup_params = cursor.calls[0][1]
    assert stored in lookup_params


def test_an_input_listed_twice_is_one_lineage_edge():
    cursor = FakeCursor(next_id=3)

    _record(cursor, [10, 11, 10, 11, 10])

    assert cursor.inserts("ProcessingLineage") == [(3, 10), (3, 11)]


def test_an_input_listed_twice_matches_the_step_recorded_with_it_once():
    cursor = FakeCursor(existing={7: [10]})

    assert _record(cursor, [10, 10]) == 7
    assert cursor.inserts("ProcessingStep") == []
