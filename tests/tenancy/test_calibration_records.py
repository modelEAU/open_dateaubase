"""Calibration readings, references and reconstruction runs against a real database.

Each test works in its own channel and event on one scratch database holding
the v2.8.0 schema, so rows left by one test never touch another.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest


pyodbc = pytest.importorskip("pyodbc")

from api.dialect import IntegrityViolation  # noqa: E402
from api.v1.endpoints import calibration as calibration_endpoints  # noqa: E402
from api.v1.endpoints import events as event_endpoints  # noqa: E402
from api.v1.errors import ConflictError  # noqa: E402
from api.v1.repositories import (  # noqa: E402
    calibration_repository,
    event_repository,
    ingestion_repository,
    reconstruction_repository,
)
from api.v1.schemas.calibration import EventRecordIn, EventRecordPatch  # noqa: E402
from api.v1.schemas.events import EventPatch  # noqa: E402

AMMONIUM, MG_PER_L, G_PER_L = 11, 1, 2
CALIBRATION, CLEANING, VALIDATION = 1, 2, 7
START = datetime(2026, 5, 1, 9, 0, tzinfo=timezone.utc)
# A caller with no user account: audit rows record no actor.
CALLER: dict = {}


def _scalar(db, sql: str, *params):
    return db.cursor().execute(sql, *params).fetchone()[0]


def _count(db, table: str) -> int:
    return _scalar(db, f"SELECT COUNT(*) FROM dbo.[{table}]")


@pytest.fixture
def world(db):
    """A channel (ammonium, mg/L), an event on it and two sampling points."""
    cur = db.cursor()
    tag = uuid.uuid4().hex[:6]
    stream = ingestion_repository._insert_stream(cur, ingestion_repository._STREAM_KIND_SENSOR)
    das = cur.execute(
        "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
        f"DAS-{tag}",
    ).fetchone()[0]
    interface = cur.execute(
        "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
        das, f"SI-{tag}",
    ).fetchone()[0]
    cur.execute(
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID) VALUES (?, ?, ?, ?, ?)",
        stream, interface, f"NH4-{tag}", AMMONIUM, MG_PER_L,
    )
    points = [
        cur.execute(
            "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID"
            " SELECT TOP 1 Site_ID, ? FROM dbo.Site",
            f"SP{i}-{tag}",
        ).fetchone()[0]
        for i in (1, 2)
    ]
    db.commit()

    class World:
        channel = stream
        sampling_points = points

        @staticmethod
        def event(kind=CALIBRATION, when=START):
            row = event_repository.insert_event(
                db, {"event_kind_id": kind, "start_datetime": when, "channel_id": stream}
            )
            db.commit()
            return row

    return World


def _meter(point: int, value: float = 98.0, **extra) -> dict:
    return {"parameter_id": AMMONIUM, "unit_id": MG_PER_L, "value": value, "sampling_point_id": point, **extra}


def _bottle(lot: str, value: float = 100.0, date: datetime | None = datetime(2026, 1, 15, tzinfo=timezone.utc), **extra) -> dict:
    return {"parameter_id": AMMONIUM, "unit_id": MG_PER_L, "value": value, "lot": lot,
            "certificate_date": date, **extra}


def _reading(channel: int, reference: dict | None = None, **extra) -> dict:
    return {"channel_id": channel, "as_found_value": 96.0, "as_left_value": 100.0,
            "reference": reference, **extra}


def _reference_rows(db) -> tuple[int, ...]:
    return tuple(_count(db, t) for t in ("Sample", "LabAnalysis", "Observation", "Value", "LabExperiment", "AnalysisSeries"))


# ---------------------------------------------------------------------------
# Meter references belong to their event
# ---------------------------------------------------------------------------


def test_saving_the_same_meter_readings_twice_leaves_the_same_rows(db, world) -> None:
    event = world.event()
    readings = [_reading(world.channel, _meter(world.sampling_points[0]))]
    calibration_repository.replace_readings(db, event, readings)
    first = _reference_rows(db), _count(db, "CalibrationReading")
    calibration_repository.replace_readings(db, event, readings)
    assert (_reference_rows(db), _count(db, "CalibrationReading")) == first


def test_meter_values_at_one_point_are_replicates_in_request_order(db, world) -> None:
    event = world.event()
    point = world.sampling_points[0]
    readings = [_reading(world.channel, _meter(point, 98.0)), _reading(world.channel, _meter(point, 99.0))]
    calibration_repository.replace_readings(db, event, readings)
    rows = db.cursor().execute(
        "SELECT s.Replicate, v.Value FROM dbo.CalibrationReading r"
        " JOIN dbo.Observation o ON o.Observation_ID = r.ReferenceObservation_ID"
        " JOIN dbo.LabAnalysis la ON la.LabAnalysis_ID = o.LabAnalysis_ID"
        " JOIN dbo.Sample s ON s.Sample_ID = la.Sample_ID"
        " JOIN dbo.[Value] v ON v.Observation_ID = o.Observation_ID"
        " WHERE r.Event_ID = ? ORDER BY r.CalibrationReading_ID",
        event["event_id"],
    ).fetchall()
    assert [tuple(r) for r in rows] == [(1, 98.0), (2, 99.0)]


def test_meter_samples_are_field_samples_collected_in_situ(db, world) -> None:
    event = world.event()
    calibration_repository.replace_readings(db, event, [_reading(world.channel, _meter(world.sampling_points[0]))])
    kind, collection = db.cursor().execute(
        "SELECT s.SampleKind_ID, s.SampleCollectionKind_ID FROM dbo.Sample s"
        " JOIN dbo.LabAnalysis la ON la.Sample_ID = s.Sample_ID"
        " JOIN dbo.LabExperiment x ON x.LabExperiment_ID = la.LabExperiment_ID WHERE x.Event_ID = ?",
        event["event_id"],
    ).fetchone()
    assert (kind, collection) == (1, 6)


def test_the_experiment_is_found_by_the_event_link_not_its_name(db, world) -> None:
    event = world.event()
    point = world.sampling_points[0]
    calibration_repository.replace_readings(db, event, [_reading(world.channel, _meter(point))])
    db.cursor().execute("UPDATE dbo.LabExperiment SET Name = N'renamed' WHERE Event_ID = ?", event["event_id"])
    before = _reference_rows(db)
    calibration_repository.replace_readings(db, event, [_reading(world.channel, _meter(point))])
    assert _reference_rows(db) == before


def test_deleting_an_event_removes_its_meter_references_and_keeps_bottles(db, world) -> None:
    event = world.event()
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    baseline = _reference_rows(db)
    calibration_repository.replace_readings(
        db, event,
        [_reading(world.channel, _meter(world.sampling_points[0])), _reading(world.channel, _bottle(lot))],
    )
    assert event_repository.delete_event(db, event["event_id"])
    samples, analyses, observations, values, experiments, series = _reference_rows(db)
    assert (samples, analyses, observations, values) == tuple(b + 1 for b in baseline[:4])
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.Sample WHERE Identifier = ? AND SampleKind_ID = 3", lot) == 1
    assert experiments == baseline[4] + 1  # the bottle's certificate experiment; the event's own is gone
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.LabExperiment WHERE Event_ID IS NOT NULL AND Event_ID = ?", event["event_id"]) == 0
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.CalibrationReading WHERE Event_ID = ?", event["event_id"]) == 0


def test_an_event_whose_references_another_event_uses_cannot_be_deleted(db, world) -> None:
    owner, other = world.event(), world.event(when=datetime(2026, 5, 2, 9, 0))
    calibration_repository.replace_readings(db, owner, [_reading(world.channel, _meter(world.sampling_points[0]))])
    observation = _scalar(db, "SELECT ReferenceObservation_ID FROM dbo.CalibrationReading WHERE Event_ID = ?", owner["event_id"])
    calibration_repository.replace_readings(
        db, other, [{**_reading(world.channel), "reference_observation_id": observation}]
    )
    db.commit()
    with pytest.raises(ConflictError, match="remove that reading first"):
        event_repository.delete_event(db, owner["event_id"])
    db.rollback()
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.Event WHERE Event_ID = ?", owner["event_id"]) == 1


def test_replacing_readings_refuses_while_another_event_uses_their_references(db, world) -> None:
    owner, other = world.event(), world.event(when=datetime(2026, 5, 2, 9, 0))
    meter = [_reading(world.channel, _meter(world.sampling_points[0]))]
    calibration_repository.replace_readings(db, owner, meter)
    observation = _scalar(db, "SELECT ReferenceObservation_ID FROM dbo.CalibrationReading WHERE Event_ID = ?", owner["event_id"])
    calibration_repository.replace_readings(
        db, other, [{**_reading(world.channel), "reference_observation_id": observation}]
    )
    db.commit()
    before = _reference_rows(db), _count(db, "CalibrationReading")
    with pytest.raises(ConflictError, match="remove that reading first"):
        calibration_repository.replace_readings(db, owner, meter)
    db.rollback()
    body = EventRecordPatch(readings=[], curves=[])
    with pytest.raises(ConflictError):
        calibration_endpoints.put_event_record(owner["event_id"], body, user=CALLER, conn=db)
    db.rollback()
    assert (_reference_rows(db), _count(db, "CalibrationReading")) == before


# ---------------------------------------------------------------------------
# Bottles are shared and certified once
# ---------------------------------------------------------------------------


def test_a_lot_is_one_sample_however_many_events_use_it(db, world) -> None:
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    first, second = world.event(), world.event(when=datetime(2026, 5, 3, 9, 0))
    calibration_repository.replace_readings(db, first, [_reading(world.channel, _bottle(lot))])
    calibration_repository.replace_readings(db, second, [_reading(world.channel, _bottle(lot, date=None))])
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.Sample WHERE Identifier = ?", lot) == 1
    refs = db.cursor().execute(
        "SELECT DISTINCT ReferenceObservation_ID FROM dbo.CalibrationReading WHERE Event_ID IN (?, ?)",
        first["event_id"], second["event_id"],
    ).fetchall()
    assert len(refs) == 1


def test_a_bottles_sample_date_is_its_certificate_date(db, world) -> None:
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    calibration_repository.replace_readings(db, world.event(), [_reading(world.channel, _bottle(lot, date=datetime(2025, 12, 1, 8, 30)))])
    assert _scalar(db, "SELECT SampleDateTimeStart FROM dbo.Sample WHERE Identifier = ?", lot) == datetime(2025, 12, 1, 8, 30)


def test_a_new_lot_needs_its_certificate_date(db, world) -> None:
    reading = _reading(world.channel, _bottle(f"L-{uuid.uuid4().hex[:6]}", date=None))
    with pytest.raises(ValueError, match="give its certificate_date"):
        calibration_repository.replace_readings(db, world.event(), [reading])
    db.rollback()


def test_a_known_lot_keeps_its_certified_value_date_and_unit(db, world) -> None:
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    event = world.event()
    calibration_repository.replace_readings(db, event, [_reading(world.channel, _bottle(lot))])
    db.commit()
    for ref, message in [
        (_bottle(lot, value=101.0), "different value or unit"),
        (_bottle(lot, date=datetime(2026, 2, 1)), "one certificate date"),
    ]:
        with pytest.raises(ValueError, match=message):
            calibration_repository.replace_readings(db, event, [_reading(world.channel, ref)])
        db.rollback()


def test_the_database_allows_one_bottle_sample_per_lot(db) -> None:
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    cur = db.cursor()
    insert = (
        "INSERT INTO dbo.Sample (SampleKind_ID, Identifier, SampleDateTimeStart, Replicate)"
        " VALUES (3, ?, SYSUTCDATETIME(), ?)"
    )
    cur.execute(insert, lot, 1)
    with pytest.raises(IntegrityViolation, match="UQ_Sample_MasterStandardLot"):
        cur.execute(insert, lot, 2)
    db.rollback()


# ---------------------------------------------------------------------------
# What a reference may be
# ---------------------------------------------------------------------------


def test_a_reference_must_be_in_the_channels_unit(db, world) -> None:
    with pytest.raises(ValueError, match="channel's unit"):
        calibration_repository.replace_readings(
            db, world.event(), [_reading(world.channel, _meter(world.sampling_points[0], unit_id=G_PER_L))]
        )
    db.rollback()


def test_a_sensor_observation_is_not_a_reference(db, world) -> None:
    cur = db.cursor()
    sensor_obs = cur.execute(
        "INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID) OUTPUT INSERTED.Observation_ID"
        " VALUES (?, SYSUTCDATETIME(), 1)", world.channel,
    ).fetchone()[0]
    with pytest.raises(ValueError, match="not a lab observation"):
        calibration_repository.replace_readings(
            db, world.event(), [{**_reading(world.channel), "reference_observation_id": sensor_obs}]
        )
    db.rollback()


def test_a_failed_save_leaves_no_reference_rows(db, world) -> None:
    lot = f"LOT-{uuid.uuid4().hex[:6]}"
    calibration_repository.replace_readings(db, world.event(), [_reading(world.channel, _bottle(lot))])
    db.commit()
    event = world.event(when=datetime(2026, 5, 4, 9, 0))
    before = _reference_rows(db), _count(db, "CalibrationReading")
    readings = [
        _reading(world.channel, _meter(world.sampling_points[1])),
        _reading(world.channel, _bottle(lot, value=555.0)),
    ]
    with pytest.raises(ValueError):
        calibration_repository.replace_readings(db, event, readings)
    db.rollback()
    assert (_reference_rows(db), _count(db, "CalibrationReading")) == before


# ---------------------------------------------------------------------------
# Event rules
# ---------------------------------------------------------------------------


def test_an_event_with_readings_refuses_a_kind_change(db, world) -> None:
    event = world.event()
    calibration_repository.replace_readings(db, event, [_reading(world.channel, _bottle(f"L-{uuid.uuid4().hex[:6]}"))])
    with pytest.raises(ConflictError):
        event_endpoints.update_event(event["event_id"], EventPatch(event_kind_id=CLEANING), user=CALLER, conn=db)
    event_endpoints.update_event(event["event_id"], EventPatch(notes="fine"), user=CALLER, conn=db)


def test_record_is_all_or_nothing(db, world) -> None:
    before = _count(db, "Event"), _reference_rows(db)
    body = EventRecordIn.model_validate({
        "event": {"event_kind_id": CALIBRATION, "start_datetime": START, "channel_id": world.channel},
        "readings": [
            {"channel_id": world.channel, "as_found_value": 1.0,
             "reference": _meter(world.sampling_points[0])},
            {"channel_id": world.channel, "as_found_value": 1.0,
             "reference": _bottle("L-bad", date=None)},
        ],
    })
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        calibration_endpoints.post_event_record(body, conn=db)
    db.rollback()
    assert (_count(db, "Event"), _reference_rows(db)) == before


def test_record_saves_event_readings_references_and_curve_together(db, world) -> None:
    body = EventRecordIn.model_validate({
        "event": {"event_kind_id": CALIBRATION, "start_datetime": START, "channel_id": world.channel},
        "readings": [{"channel_id": world.channel, "as_found_value": 96.0, "as_left_value": 100.0,
                      "reference": _bottle(f"L-{uuid.uuid4().hex[:6]}")}],
        "curves": [{"channel_id": world.channel, "input_unit_id": MG_PER_L,
                    "coefficients": [{"power": 0, "value": 0.4}, {"power": 1, "value": 1.02}]}],
    })
    out = calibration_endpoints.post_event_record(body, conn=db)
    assert len(out.readings) == 1 and len(out.curves) == 1
    replaced = calibration_endpoints.put_event_record(
        out.event.event_id, EventRecordPatch(readings=[], curves=[]), user=CALLER, conn=db
    )
    assert replaced.readings == [] and replaced.curves == []


# ---------------------------------------------------------------------------
# Constraints
# ---------------------------------------------------------------------------


def test_an_event_has_at_most_one_reference_experiment(db, world) -> None:
    event = world.event()
    cur = db.cursor()
    cur.execute("INSERT INTO dbo.LabExperiment (Name, Event_ID) VALUES (N'a', ?)", event["event_id"])
    with pytest.raises(IntegrityViolation, match="UQ_LabExperiment_Event"):
        cur.execute("INSERT INTO dbo.LabExperiment (Name, Event_ID) VALUES (N'b', ?)", event["event_id"])
    db.rollback()


def test_the_same_event_cannot_be_recorded_twice(db, world) -> None:
    world.event()
    with pytest.raises(IntegrityViolation, match="UQ_Event_Identity"):
        world.event()
    db.rollback()
    world.event(kind=CLEANING)
    world.event(when=datetime(2026, 5, 2, 9, 0))


def test_moving_an_event_onto_another_ones_identity_is_refused_by_the_index(db, world) -> None:
    taken = world.event(kind=CLEANING)
    moved = world.event(kind=CLEANING, when=datetime(2026, 6, 1, 9, 0))
    patch = EventPatch(start_datetime=taken["start_datetime"].replace(tzinfo=timezone.utc))
    with pytest.raises(IntegrityViolation, match="UQ_Event_Identity"):
        event_endpoints.update_event(moved["event_id"], patch, user=CALLER, conn=db)
    db.rollback()
    with pytest.raises(IntegrityViolation, match="UQ_Event_Identity"):
        calibration_endpoints.put_event_record(
            moved["event_id"], EventRecordPatch(event=patch, readings=[], curves=[]), user=CALLER, conn=db
        )
    db.rollback()
    assert _scalar(db, "SELECT EventDateTimeStart FROM dbo.Event WHERE Event_ID = ?", moved["event_id"]) == datetime(2026, 6, 1, 9, 0)


def test_a_duplicate_event_record_leaves_nothing_behind(db, world) -> None:
    body = EventRecordIn.model_validate({
        "event": {"event_kind_id": CALIBRATION, "start_datetime": START, "channel_id": world.channel},
        "readings": [{"channel_id": world.channel, "as_found_value": 1.0,
                      "reference": _meter(world.sampling_points[0])}],
    })
    calibration_endpoints.post_event_record(body, conn=db)
    db.commit()
    before = _count(db, "Event"), _reference_rows(db)
    with pytest.raises(IntegrityViolation, match="UQ_Event_Identity"):
        calibration_endpoints.post_event_record(body, conn=db)
    db.rollback()
    assert (_count(db, "Event"), _reference_rows(db)) == before


# ---------------------------------------------------------------------------
# Reconstruction runs
# ---------------------------------------------------------------------------


def _values(offset: float = 0.0) -> list[dict]:
    return [{"timestamp": datetime(2026, 5, d), "value": d + offset} for d in (1, 2, 3)]


def _person(db, name: str) -> int:
    person_id = _scalar(db, "INSERT INTO dbo.Person (FirstName, LastName) OUTPUT INSERTED.Person_ID VALUES (?, N'Test')", name)
    db.commit()
    return person_id


def _runs(db) -> tuple[int, int]:
    return _count(db, "ProcessingStep"), _count(db, "Channel")


def test_saving_the_same_recipe_twice_is_one_run(db, world) -> None:
    recipe = {"events": [{"event_id": 1, "basis": "reported"}]}
    first = reconstruction_repository.upsert_reconstructed_series(db, world.channel, recipe, _values(), None)
    counts = _runs(db)
    second = reconstruction_repository.upsert_reconstructed_series(db, world.channel, recipe, _values(), None)
    assert (first["status"], second["status"]) == ("created", "unchanged")
    assert second["channel_id"] == first["channel_id"] and second["rows_written"] == 0
    assert _runs(db) == counts


def test_a_changed_history_is_a_new_run_and_the_old_one_stays(db, world) -> None:
    recipe = {"events": [{"event_id": 1, "basis": "reported"}]}
    first = reconstruction_repository.upsert_reconstructed_series(db, world.channel, recipe, _values(), None)
    changed = reconstruction_repository.upsert_reconstructed_series(
        db, world.channel, {"events": [{"event_id": 1, "basis": "estimated"}]}, _values(), None
    )
    assert changed["status"] == "created"
    assert changed["channel_id"] != first["channel_id"]
    assert changed["processing_step_id"] != first["processing_step_id"]
    runs = reconstruction_repository.list_runs(db, world.channel)
    assert [r["channel_id"] for r in runs] == [changed["channel_id"], first["channel_id"]]
    assert _scalar(db, "SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ?", first["channel_id"]) == 3


def test_the_same_parameters_with_other_values_are_a_new_run(db, world) -> None:
    recipe = {"events": []}
    first = reconstruction_repository.upsert_reconstructed_series(db, world.channel, recipe, _values(), None)
    other = reconstruction_repository.upsert_reconstructed_series(db, world.channel, recipe, _values(0.5), None)
    assert other["channel_id"] != first["channel_id"]


def test_the_key_order_of_a_recipe_does_not_make_a_new_run(db, world) -> None:
    first = reconstruction_repository.upsert_reconstructed_series(db, world.channel, {"a": 1, "b": 2}, _values(), None)
    again = reconstruction_repository.upsert_reconstructed_series(db, world.channel, {"b": 2, "a": 1}, _values(), None)
    assert again["status"] == "unchanged" and again["channel_id"] == first["channel_id"]


def test_a_reconstructed_channel_cannot_be_reconstructed(db, world) -> None:
    run = reconstruction_repository.upsert_reconstructed_series(db, world.channel, {"x": 1}, _values(), None)
    with pytest.raises(ValueError, match="itself a reconstruction"):
        reconstruction_repository.upsert_reconstructed_series(db, run["channel_id"], {"x": 1}, _values(), None)
    db.rollback()


def test_the_database_refuses_two_steps_with_one_recipe(db, world) -> None:
    cur = db.cursor()
    insert = (
        "INSERT INTO dbo.ProcessingStep (Name, MethodName, OperationKind_ID, MethodParameters, ExecutedDateTime)"
        " VALUES (N'u', N'undo_adjustments', 8, ?, ?)"
    )
    text = f'{{"unique": "{uuid.uuid4().hex}"}}'
    cur.execute(insert, text, datetime(2026, 1, 1))
    with pytest.raises(IntegrityViolation, match="UQ_ProcessingStep_Reconstruction"):
        cur.execute(insert, text, datetime(2026, 1, 2))
    db.rollback()


def test_the_recipe_hash_is_32_bytes_so_the_index_key_stays_small(db) -> None:
    width = _scalar(
        db,
        "SELECT max_length FROM sys.columns"
        " WHERE object_id = OBJECT_ID(N'dbo.ProcessingStep') AND name = N'MethodParametersHash'",
    )
    assert width == 32


@pytest.mark.parametrize(
    "columns, values",
    [("(Name, OperationKind_ID, MethodParameters, ExecutedDateTime)", "(N'u', 8, N'{}', '2026-01-01')"),
     ("(Name, MethodName, OperationKind_ID, ExecutedDateTime)", "(N'u', N'undo_adjustments', 8, '2026-01-01')")],
    ids=["no_method_name", "no_parameters"],
)
def test_a_reconstruction_step_needs_its_recipe(db, columns, values) -> None:
    with pytest.raises(IntegrityViolation, match="CK_ProcessingStep_ReconstructionRecipe"):
        db.cursor().execute(f"INSERT INTO dbo.ProcessingStep {columns} VALUES {values}")
    db.rollback()


def test_a_run_records_the_person_who_ran_it_and_a_repeat_by_another_changes_nothing(db, world) -> None:
    ada, bo = _person(db, "Ada"), _person(db, "Bo")
    first = reconstruction_repository.upsert_reconstructed_series(db, world.channel, {"x": 1}, _values(), ada)
    again = reconstruction_repository.upsert_reconstructed_series(db, world.channel, {"x": 1}, _values(), bo)
    executor = "SELECT ExecutedByPerson_ID FROM dbo.ProcessingStep WHERE ProcessingStep_ID = ?"
    assert again["status"] == "unchanged"
    assert _scalar(db, executor, first["processing_step_id"]) == ada


def test_server_side_reconstruct_channel_persists_function_info_and_respects_bounds(db, world) -> None:
    from api.v1.repositories import value_repository
    from api.v1.services import reconstruction_service

    # Record calibration adjustment + scalar observations
    calibration_repository.upsert_curve(
        db,
        world.event()["event_id"],
        {
            "channel_id": world.channel,
            "input_unit_id": MG_PER_L,
            "input_min": 0.0,
            "input_max": 100.0,
            "coefficients": [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.0}],
        },
    )
    value_repository.insert_scalar_values(
        db,
        world.channel,
        [
            {"timestamp": datetime(2026, 4, 30, 12, 0, tzinfo=timezone.utc), "value": 5.0},
            {"timestamp": datetime(2026, 5, 2, 12, 0, tzinfo=timezone.utc), "value": 9.5},
            {"timestamp": datetime(2026, 5, 10, 12, 0, tzinfo=timezone.utc), "value": 11.5},
        ],
    )

    out = reconstruction_service.reconstruct_channel(
        db,
        world.channel,
        start=datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 5, 5, 0, 0, tzinfo=timezone.utc),
        executed_by_person_id=None,
    )
    assert out["status"] == "created"
    assert out["rows_written"] == 1
    assert out["left_out"] == 0

    row = db.cursor().execute(
        "SELECT MethodName, MethodVersion, MethodAuthor, MethodReference, RequiresCalibration, OutputSuffix"
        " FROM dbo.ProcessingStep WHERE ProcessingStep_ID = ?",
        out["processing_step_id"],
    ).fetchone()
    assert tuple(row) == (
        "undo_adjustments",
        "2.0.0",
        "modelEAU",
        "https://github.com/modelEAU/open_dateaubase",
        True,
        "RECON",
    )
