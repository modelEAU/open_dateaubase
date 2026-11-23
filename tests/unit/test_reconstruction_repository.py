"""A channel has one reconstructed series, written whole or not at all.

The database is a small stand-in that holds the steps, derived channels and
values the repository reads and writes.
"""

from __future__ import annotations

import json
from datetime import datetime

import pyodbc
import pytest

from api.v1.errors import EntityNotFoundError
from api.v1.repositories import ingestion_repository, reconstruction_repository, value_repository

T = [datetime(2026, 1, day) for day in (1, 2, 3)]


class Db:
    """Steps, derived channels and their values, plus the connection's commit log."""

    def __init__(self) -> None:
        self.steps: dict[int, str] = {}
        self.channels: dict[int, int] = {}  # derived channel -> step
        self.values: dict[int, list[tuple[datetime, float]]] = {}
        self.links: dict[int, tuple[int, str]] = {}  # channel -> (source, tag suffix)
        self.commits = 0
        self.rollbacks = 0
        self.statements: list[str] = []
        self._rows: list[tuple] = []

    def cursor(self) -> "Db":
        return self

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def execute(self, sql: str, *params) -> None:
        self.statements.append(sql.split()[0])
        if sql.lstrip().startswith("SELECT 1 FROM [dbo].[Channel]"):
            self._rows = [(1,)] if params[0] == 25 else []
        elif "SELECT c.[Stream_ID]" in sql:
            self._rows = [
                (channel, step, self.steps[step]) for channel, step in self.channels.items()
            ][:1]
        elif "SELECT o.[Timestamp]" in sql:
            self._rows = list(self.values.get(params[0], []))
        elif sql.lstrip().startswith("UPDATE [dbo].[Channel]"):
            self.links[params[2]] = (params[0], params[1])
        elif sql.lstrip().startswith("UPDATE [dbo].[ProcessingStep]"):
            self.steps[params[2]] = params[0]
        elif sql.lstrip().startswith("DELETE v FROM"):
            self.values[params[0]] = []

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


@pytest.fixture
def db(monkeypatch) -> Db:
    db = Db()

    def record_processing(*, conn, method_parameters, **_):
        step = len(db.steps) + 1
        db.steps[step] = json.dumps(method_parameters)
        return step

    def find_or_create_derived_metadata(conn, *, source_channel_id, produced_by_step_id):
        channel = 100 + len(db.channels)
        db.channels[channel] = produced_by_step_id
        db.values[channel] = []
        return channel

    def insert_scalar_values(conn, channel_id, values):
        db.values[channel_id] = [(v["timestamp"], v["value"]) for v in values]
        return len(values)

    monkeypatch.setattr(reconstruction_repository, "record_processing", record_processing)
    monkeypatch.setattr(ingestion_repository, "find_or_create_derived_metadata", find_or_create_derived_metadata)
    monkeypatch.setattr(value_repository, "insert_scalar_values", insert_scalar_values)
    return db


def _values(*numbers: float) -> list[dict]:
    return [{"timestamp": t, "value": n} for t, n in zip(T, numbers)]


PARAMS = {"adjustments": [{"event_id": 4, "basis": "reported"}]}


def _save(db: Db, params=PARAMS, values=None):
    return reconstruction_repository.upsert_reconstructed_series(
        db, 25, params, values or _values(1.0, 2.0, 3.0)
    )


def test_saving_twice_yields_one_channel_and_one_step(db):
    first = _save(db)
    seen = len(db.statements)
    second = _save(db)

    assert first["status"] == "created"
    assert second["status"] == "unchanged"
    assert second["channel_id"] == first["channel_id"]
    assert len(db.channels) == 1 and len(db.steps) == 1
    assert {"UPDATE", "DELETE", "INSERT"}.isdisjoint(db.statements[seen:])


def test_saving_after_the_history_changed_updates_the_series_in_place(db):
    first = _save(db)
    changed = {"adjustments": [{"event_id": 4, "basis": "reported"}, {"event_id": 9, "basis": "estimated"}]}

    second = _save(db, changed, _values(1.5, 2.5, 3.5))

    assert second["status"] == "updated"
    assert second["channel_id"] == first["channel_id"]
    assert second["processing_step_id"] == first["processing_step_id"]
    assert len(db.channels) == 1 and len(db.steps) == 1
    assert json.loads(db.steps[first["processing_step_id"]]) == changed
    assert [v for _, v in db.values[first["channel_id"]]] == [1.5, 2.5, 3.5]


def test_the_same_parameters_with_different_values_still_replace_the_values(db):
    first = _save(db)
    second = _save(db, PARAMS, _values(1.0, 2.0, 9.0))
    assert second["status"] == "updated"
    assert [v for _, v in db.values[first["channel_id"]]] == [1.0, 2.0, 9.0]


def test_the_series_is_linked_to_its_source_and_named_as_reconstructed(db):
    saved = _save(db)
    assert db.links[saved["channel_id"]] == (25, "::reconstructed")


def test_a_concurrent_first_save_is_replaced_not_duplicated(db, monkeypatch):
    insert = value_repository.insert_scalar_values
    calls = []

    def lose_the_race(conn, channel_id, values):
        calls.append(channel_id)
        if len(calls) == 1:
            raise pyodbc.IntegrityError("UQ_Channel_ReconstructedFrom")
        return insert(conn, channel_id, values)

    monkeypatch.setattr(value_repository, "insert_scalar_values", lose_the_race)

    saved = _save(db)

    assert saved["status"] == "updated"
    assert len(db.channels) == 1 and len(db.steps) == 1


def test_a_failure_part_way_leaves_nothing_committed(db, monkeypatch):
    def fail(conn, channel_id, values):
        raise RuntimeError("disk full")

    monkeypatch.setattr(value_repository, "insert_scalar_values", fail)

    with pytest.raises(RuntimeError, match="disk full"):
        _save(db)

    assert db.commits == 0
    assert db.rollbacks == 1


def test_the_whole_write_is_one_commit(db):
    _save(db)
    assert db.commits == 1


def test_an_unknown_channel_is_not_found(db):
    with pytest.raises(EntityNotFoundError):
        reconstruction_repository.upsert_reconstructed_series(db, 99, PARAMS, _values(1.0))
    assert not db.steps


def test_a_series_without_values_is_refused():
    from pydantic import ValidationError

    from api.v1.schemas.reconstruction import ReconstructedSeriesIn

    with pytest.raises(ValidationError):
        ReconstructedSeriesIn(method_parameters={}, values=[])
