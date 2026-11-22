"""Reference observations for calibration readings: a standard bottle or a meter value
becomes a Sample, a LabAnalysis and an Observation, filed under a reused series."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import count
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.v1.endpoints import calibration as endpoints
from api.v1.repositories import calibration_repository, ingestion_repository
from api.v1.schemas.calibration import ReferenceObservationIn

START = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)
EVENT = {"event_id": 10, "event_kind_id": 1, "start_datetime": START, "channel_id": 5}


class FakeCursor:
    """Answers by statement text and records every INSERT."""

    def __init__(self, db: "FakeDb") -> None:
        self.db = db
        self._row: tuple | None = None

    def execute(self, sql: str, *params) -> None:
        db = self.db
        self._row = None
        if sql.lstrip().startswith("INSERT"):
            table = sql.split("[dbo].[")[1].split("]")[0]
            db.inserts.append((table, params))
            if "OUTPUT" in sql:
                self._row = (next(db.ids),)
            db.remember(table, params, self._row[0] if self._row else None)
        elif "FROM [dbo].[Parameter]" in sql:
            self._row = ("COD",)
        elif "[Identifier] = ?" in sql:
            sample_id = db.bottles.get(params[0])
            self._row = (sample_id,) if sample_id else None
        elif "JOIN [dbo].[Observation]" in sql:
            self._row = db.certificates.get(params[0])
        elif "FROM [dbo].[AnalysisSeries]" in sql:
            self._row = (db.series_unit_id,)
        elif "FROM [dbo].[LabExperiment]" in sql:
            self._row = (db.experiment_id,) if db.experiment_id else None
        elif "FROM [dbo].[Sample]" in sql:
            self._row = (0,)

    def fetchone(self):
        return self._row


class FakeDb:
    def __init__(self, series_unit_id: int = 3) -> None:
        self.inserts: list[tuple[str, tuple]] = []
        self.ids = count(100)
        self.series_unit_id = series_unit_id
        self.experiment_id: int | None = None
        self.commits = 0
        self.bottles: dict[str, int] = {}
        self.certificates: dict[int, tuple] = {}
        self._analysis: tuple | None = None
        self._observation: int | None = None

    def remember(self, table: str, params: tuple, new_id: int | None) -> None:
        """Keep what a later lookup of the same bottle would find."""
        if table == "Sample" and params[5]:
            self.bottles[params[5]] = new_id
        elif table == "LabAnalysis":
            self._analysis = (new_id, params[1], params[2], params[4])
        elif table == "Observation":
            self._observation = new_id
        elif table == "Value" and self._analysis and self._analysis[3] == calibration_repository.CERTIFICATE_PROCEDURE_ID:
            analysis_id, series_id, sample_id, _ = self._analysis
            self.certificates[sample_id] = (analysis_id, series_id, self._observation, params[1], self.series_unit_id)

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        pass

    def count(self, table: str) -> int:
        return sum(1 for t, _ in self.inserts if t == table)


@pytest.fixture
def series_calls(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def fake(conn, **kw):
        calls.append(kw)
        return 77

    monkeypatch.setattr(ingestion_repository, "find_or_create_analysis_series", fake)
    return calls


def _bottle(**kw) -> dict:
    return {"parameter_id": 2, "unit_id": 3, "value": 50.0, "lot": "L-42", **kw}


def test_new_bottle_creates_one_sample_one_analysis_one_observation(series_calls) -> None:
    db = FakeDb()
    out = calibration_repository.create_reference_observation(db, EVENT, _bottle())
    assert (db.count("Sample"), db.count("LabAnalysis"), db.count("Observation"), db.count("Value")) == (1, 1, 1, 1)
    assert out["analysis_series_id"] == 77 and out["observation_id"] is not None
    assert db.commits == 1


def test_bottle_is_filed_under_the_pointless_standards_series(series_calls) -> None:
    calibration_repository.create_reference_observation(FakeDb(), EVENT, _bottle(laboratory_id=9))
    assert series_calls[0]["sampling_point_id"] is None
    assert series_calls[0]["laboratory_id"] == 9


def test_bottle_value_is_a_manufacturer_certificate(series_calls) -> None:
    db = FakeDb()
    calibration_repository.create_reference_observation(db, EVENT, _bottle())
    sample = next(p for t, p in db.inserts if t == "Sample")
    analysis = next(p for t, p in db.inserts if t == "LabAnalysis")
    assert "L-42" in sample and None in sample  # lot recorded, no sampling point
    assert calibration_repository.CERTIFICATE_PROCEDURE_ID in analysis


def test_same_lot_twice_in_one_event_is_one_sample(series_calls) -> None:
    db = FakeDb()
    first = calibration_repository.create_reference_observation(db, EVENT, _bottle())
    second = calibration_repository.create_reference_observation(db, EVENT, _bottle())
    assert (db.count("Sample"), db.count("LabAnalysis"), db.count("Observation")) == (1, 1, 1)
    assert second == first


def test_same_lot_in_a_later_event_reuses_sample_and_observation(series_calls) -> None:
    db = FakeDb()
    first = calibration_repository.create_reference_observation(db, EVENT, _bottle())
    later = {**EVENT, "event_id": 11, "start_datetime": datetime(2026, 4, 1, tzinfo=timezone.utc)}
    again = calibration_repository.create_reference_observation(db, later, _bottle())
    assert again == first
    assert db.count("Sample") == 1 and db.count("LabExperiment") == 1


@pytest.mark.parametrize("change", [{"value": 51.0}, {"unit_id": 4}])
def test_a_lot_cannot_be_certified_twice_differently(series_calls, change: dict) -> None:
    db = FakeDb()
    calibration_repository.create_reference_observation(db, EVENT, _bottle())
    with pytest.raises(ValueError, match="one certified value"):
        calibration_repository.create_reference_observation(db, EVENT, _bottle(**change))
    assert db.count("Sample") == 1


def test_event_experiment_is_created_once_and_then_reused(series_calls) -> None:
    db = FakeDb()
    calibration_repository.create_reference_observation(db, EVENT, _bottle())
    assert db.count("LabExperiment") == 1
    db.experiment_id = 55
    calibration_repository.create_reference_observation(db, EVENT, _bottle(lot="L-43"))
    assert db.count("LabExperiment") == 1
    assert 55 in next(p for t, p in reversed(db.inserts) if t == "LabAnalysis")


def test_meter_value_is_an_in_situ_sample_at_the_sampling_point(series_calls) -> None:
    db = FakeDb()
    calibration_repository.create_reference_observation(
        db, EVENT, {"parameter_id": 2, "unit_id": 3, "value": 48.0, "sampling_point_id": 7, "equipment_id": 12}
    )
    assert series_calls[0]["sampling_point_id"] == 7
    sample = next(p for t, p in db.inserts if t == "Sample")
    analysis = next(p for t, p in db.inserts if t == "LabAnalysis")
    assert 7 in sample and calibration_repository.IN_SITU_COLLECTION_KIND_ID in sample
    assert 12 in analysis and calibration_repository.CERTIFICATE_PROCEDURE_ID not in analysis


def test_series_in_another_unit_is_refused(series_calls) -> None:
    with pytest.raises(ValueError, match="unit"):
        calibration_repository.create_reference_observation(FakeDb(series_unit_id=9), EVENT, _bottle())


def test_standard_needs_a_lot() -> None:
    with pytest.raises(ValidationError, match="lot"):
        ReferenceObservationIn(parameter_id=2, unit_id=3, value=1.0)


def test_lot_and_sampling_point_are_exclusive() -> None:
    with pytest.raises(ValidationError, match="not both"):
        ReferenceObservationIn(parameter_id=2, unit_id=3, value=1.0, lot="L", sampling_point_id=7)


def test_endpoint_returns_the_new_references(monkeypatch) -> None:
    events = MagicMock()
    events.get_event_by_id.return_value = EVENT
    repo = MagicMock()
    repo.create_reference_observation.return_value = {
        "observation_id": 1, "sample_id": 2, "lab_analysis_id": 3, "analysis_series_id": 4,
    }
    monkeypatch.setattr(endpoints, "event_repository", events)
    monkeypatch.setattr(endpoints, "calibration_repository", repo)
    out = endpoints.create_reference_observation(10, ReferenceObservationIn(**_bottle()), conn=MagicMock())
    assert out["observation_id"] == 1


def test_endpoint_rejects_event_kinds_without_readings(monkeypatch) -> None:
    events = MagicMock()
    events.get_event_by_id.return_value = {**EVENT, "event_kind_id": 3}
    monkeypatch.setattr(endpoints, "event_repository", events)
    with pytest.raises(HTTPException) as exc:
        endpoints.create_reference_observation(10, ReferenceObservationIn(**_bottle()), conn=MagicMock())
    assert exc.value.status_code == 422
