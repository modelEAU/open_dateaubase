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
