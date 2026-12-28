"""Bulk scalar ingest against a real database.

Each test writes into its own channel on one scratch database, so rows left by
one test never touch another.
"""

from __future__ import annotations

import random
import uuid
from datetime import datetime, timedelta, timezone

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api import database  # noqa: E402
from api.v1.repositories import ingestion_repository, value_repository  # noqa: E402

AMMONIUM, MG_PER_L = 11, 1
START = datetime(2026, 3, 1, tzinfo=timezone.utc)


def _new_channel(db) -> int:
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
    return stream


@pytest.fixture
def channel(db) -> int:
    stream = _new_channel(db)
    db.commit()
    return stream


def _stored(db, channel: int) -> dict[datetime, tuple[float, int | None]]:
    rows = db.cursor().execute(
        "SELECT o.[Timestamp], v.[Value], v.[QualityCode] FROM dbo.Observation o"
        " JOIN dbo.Value v ON v.Observation_ID = o.Observation_ID"
        " WHERE o.Channel_ID = ? AND o.ValueKind_ID = 1",
        channel,
    ).fetchall()
    return {r[0].replace(tzinfo=timezone.utc): (r[1], r[2]) for r in rows}


def test_each_value_lands_on_its_own_timestamp(db, channel) -> None:
    # Timestamps arrive out of order; each value encodes its own timestamp.
    offsets = list(range(5000))
    random.Random(7).shuffle(offsets)
    values = [
        {"timestamp": START + timedelta(minutes=m), "value": float(m), "quality_code": 1 + m % 3}
        for m in offsets
    ]

    written = value_repository.insert_scalar_values(db, channel, values)

    stored = _stored(db, channel)
    assert written == len(values) == len(stored)
    for m in offsets:
        assert stored[START + timedelta(minutes=m)] == (float(m), 1 + m % 3)


def test_overlapping_batch_writes_only_new_timestamps(db, channel) -> None:
    first = [{"timestamp": START + timedelta(minutes=m), "value": float(m)} for m in range(10)]
    overlap = [{"timestamp": START + timedelta(minutes=m), "value": -1.0} for m in range(5, 15)]

    assert value_repository.insert_scalar_values(db, channel, first) == 10
    assert value_repository.insert_scalar_values(db, channel, overlap) == 5
    assert value_repository.insert_scalar_values(db, channel, overlap) == 0

    stored = _stored(db, channel)
    assert len(stored) == 15
    assert all(stored[START + timedelta(minutes=m)][0] == float(m) for m in range(10))
    assert all(stored[START + timedelta(minutes=m)][0] == -1.0 for m in range(10, 15))


def test_fractions_of_a_second_are_kept(fresh_org) -> None:
    """Through the API's own engine, whose bulk mode sends datetimes differently."""
    stamps = [START + timedelta(microseconds=250_000 * i + 7) for i in range(8)]
    conn = database.get_connection(fresh_org)
    try:
        channel = _new_channel(conn)
        written = value_repository.insert_scalar_values(
            conn, channel, [{"timestamp": t, "value": float(i)} for i, t in enumerate(stamps)]
        )
        stored = _stored(conn, channel)
    finally:
        conn.rollback()
        conn.close()

    assert written == len(stamps)
    assert {t: v for t, (v, _) in stored.items()} == {t: float(i) for i, t in enumerate(stamps)}


def _new_axis(db, bins: int) -> int:
    cur = db.cursor()
    axis = cur.execute(
        "INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID)"
        " OUTPUT INSERTED.ValueBinningAxis_ID VALUES (?, ?, 1)",
        f"axis-{uuid.uuid4().hex[:6]}", bins,
    ).fetchone()[0]
    for i in range(bins):
        cur.execute(
            "INSERT INTO dbo.ValueBin (ValueBinningAxis_ID, BinIndex, NominalValue) VALUES (?, ?, ?)",
            axis, i, float(i),
        )
    return axis


def _binned_channel(db, value_kind_id: int, *axes: int) -> int:
    channel = _new_channel(db)
    cur = db.cursor()
    cur.execute("UPDATE dbo.Channel SET ValueKind_ID = ? WHERE Stream_ID = ?", value_kind_id, channel)
    for role, axis in enumerate(axes):
        cur.execute(
            "INSERT INTO dbo.ChannelAxis (Channel_ID, AxisRole, ValueBinningAxis_ID) VALUES (?, ?, ?)",
            channel, role, axis,
        )
    return channel


def test_each_spectrum_keeps_its_own_values_and_is_stored_once(db) -> None:
    axis = _new_axis(db, 3)
    channel = _binned_channel(db, 2, axis)
    spectra = [
        {"timestamp": START + timedelta(minutes=m), "bin_values": [m, m + 0.1, m + 0.2, 99.0], "quality_code": 1}
        for m in (2, 0, 1)
    ]
    repeated = {"timestamp": START, "bin_values": [-1.0, -1.0, -1.0], "quality_code": 1}

    # The fourth value has no bin on the axis.
    assert value_repository.insert_vector_values(db, channel, axis, [*spectra, repeated]) == 9
    assert value_repository.insert_vector_values(db, channel, axis, spectra) == 0

    rows = db.cursor().execute(
        "SELECT o.[Timestamp], b.BinIndex, v.[Value] FROM dbo.ValueVector v"
        " JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID"
        " JOIN dbo.ValueBin b ON b.ValueBin_ID = v.ValueBin_ID WHERE o.Channel_ID = ?",
        channel,
    ).fetchall()
    assert {(r[0].replace(tzinfo=timezone.utc), r[1]): r[2] for r in rows} == {
        (START + timedelta(minutes=m), i): m + i / 10 for m in range(3) for i in range(3)
    }
    db.rollback()


def test_a_matrix_cell_lands_on_its_row_and_column(db) -> None:
    row_axis, col_axis = _new_axis(db, 2), _new_axis(db, 3)
    channel = _binned_channel(db, 3, row_axis, col_axis)
    matrix = [[1.0, 2.0, 3.0], [4.0, None, 6.0]]
    observation = {"timestamp": START, "matrix": matrix, "quality_code": None}

    assert value_repository.insert_matrix_values(db, channel, row_axis, col_axis, [observation]) == 6
    assert value_repository.insert_matrix_values(db, channel, row_axis, col_axis, [observation]) == 0

    rows = db.cursor().execute(
        "SELECT r.BinIndex, c.BinIndex, v.[Value] FROM dbo.ValueMatrix v"
        " JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID"
        " JOIN dbo.ValueBin r ON r.ValueBin_ID = v.RowValueBin_ID"
        " JOIN dbo.ValueBin c ON c.ValueBin_ID = v.ColValueBin_ID WHERE o.Channel_ID = ?",
        channel,
    ).fetchall()
    assert {(r[0], r[1]): r[2] for r in rows} == {(i, j): x for i, line in enumerate(matrix) for j, x in enumerate(line)}
    db.rollback()
