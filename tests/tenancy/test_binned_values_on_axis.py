"""A binned value lies on a bin of the axis its stream or analysis series declares, on SQL Server."""

from __future__ import annotations

import uuid

import pytest

from api.dialect import IntegrityViolation

pytestmark = pytest.mark.tenancy


def _id(conn, sql: str, *params) -> int:
    row = conn.cursor().execute(sql, *params).fetchone()
    assert row is not None
    return row[0]


def _axis(conn, name: str) -> list[int]:
    """An axis of two bins in the session's organization; returns the bin ids."""
    axis = _id(
        conn,
        "INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID) OUTPUT INSERTED.ValueBinningAxis_ID"
        " VALUES (?, 2, 1)",
        f"{name}-{uuid.uuid4().hex[:6]}",
    )
    return [
        _id(
            conn,
            "INSERT INTO dbo.ValueBin (ValueBinningAxis_ID, BinIndex, NominalValue) OUTPUT INSERTED.ValueBin_ID"
            " VALUES (?, ?, ?)",
            axis,
            i,
            float(i),
        )
        for i in range(2)
    ]


def _axis_of(conn, bin_id: int) -> int:
    return _id(conn, "SELECT ValueBinningAxis_ID FROM dbo.ValueBin WHERE ValueBin_ID = ?", bin_id)


def _vector_observation(conn, bins: list[int]) -> tuple[int, int]:
    """A vector channel declaring the axis of ``bins`` as role 0; returns (channel, observation)."""
    tag = uuid.uuid4().hex[:6]
    das = _id(
        conn,
        "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
        f"das-{tag}",
    )
    interface = _id(
        conn,
        "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID"
        " VALUES (?, ?)",
        das,
        f"if-{tag}",
    )
    stream = _id(conn, "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (1)")
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ValueKind_ID)"
        " VALUES (?, ?, ?, 1, 2)",
        stream,
        interface,
        tag,
    )
    cur.execute(
        "INSERT INTO dbo.ChannelAxis (Channel_ID, AxisRole, ValueBinningAxis_ID) VALUES (?, 0, ?)",
        stream,
        _axis_of(conn, bins[0]),
    )
    observation = _id(
        conn,
        "INSERT INTO dbo.Observation (Channel_ID, Timestamp, ValueKind_ID) OUTPUT INSERTED.Observation_ID"
        " VALUES (?, '2026-01-01', 2)",
        stream,
    )
    return stream, observation


def _vector(conn, observation: int, bin_id: int) -> None:
    conn.cursor().execute(
        "INSERT INTO dbo.ValueVector (Observation_ID, ValueBin_ID, Value) VALUES (?, ?, 1.0)", observation, bin_id
    )


def _broken_rule(conn, write) -> str | None:
    try:
        write()
    except IntegrityViolation as exc:
        assert exc.kind == "check"
        return exc.constraint
    finally:
        conn.rollback()
    return None


def _off_axis_rows(conn) -> int:
    return _id(conn, "SELECT COUNT(*) FROM dbo.vw_BinnedValuesOffAxis")


def test_a_value_on_its_streams_axis_is_kept(db):
    bins = _axis(db, "size")
    _, observation = _vector_observation(db, bins)
    _vector(db, observation, bins[1])
    assert _off_axis_rows(db) == 0
    db.rollback()


def test_a_value_on_another_axis_is_refused(db):
    bins, stray = _axis(db, "size"), _axis(db, "other")
    _, observation = _vector_observation(db, bins)
    assert _broken_rule(db, lambda: _vector(db, observation, stray[0])) == "vw_BinnedValuesOffAxis"


def test_a_value_on_another_organizations_bin_is_refused(db):
    cur = db.cursor()
    other = _id(db, "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)", "Other")
    cur.execute("EXEC sp_set_session_context N'OrgId', ?", other)
    foreign = _axis(db, "theirs")
    cur.execute("EXEC sp_set_session_context N'OrgId', 1")
    db.commit()
    _, observation = _vector_observation(db, _axis(db, "ours"))
    assert _broken_rule(db, lambda: _vector(db, observation, foreign[0])) == "vw_BinnedValuesOffAxis"


@pytest.mark.parametrize(
    "change",
    [
        "DELETE FROM dbo.ChannelAxis WHERE Channel_ID = {channel}",
        "UPDATE dbo.ChannelAxis SET ValueBinningAxis_ID = {other_axis} WHERE Channel_ID = {channel}",
        "UPDATE dbo.ValueBin SET ValueBinningAxis_ID = {other_axis}, BinIndex = 9 WHERE ValueBin_ID = {bin}",
    ],
    ids=["axis-removed", "axis-swapped", "bin-moved"],
)
def test_an_axis_in_use_cannot_change_under_its_values(db, change):
    bins, stray = _axis(db, "size"), _axis(db, "other")
    channel, observation = _vector_observation(db, bins)
    _vector(db, observation, bins[0])
    sql = change.format(channel=channel, other_axis=_axis_of(db, stray[0]), bin=bins[0])
    assert _broken_rule(db, lambda: db.cursor().execute(sql)) == "vw_BinnedValuesOffAxis"


def _matrix_observation(conn, *, declare_columns: bool) -> tuple[int, list[int], list[int]]:
    """A matrix channel declaring a row axis, and the column axis when asked; returns (observation, rows, cols)."""
    rows, cols = _axis(conn, "rows"), _axis(conn, "cols")
    channel, observation = _vector_observation(conn, rows)
    cur = conn.cursor()
    cur.execute("UPDATE dbo.Channel SET ValueKind_ID = 3 WHERE Stream_ID = ?", channel)
    cur.execute("UPDATE dbo.Observation SET ValueKind_ID = 3 WHERE Observation_ID = ?", observation)
    if declare_columns:
        cur.execute(
            "INSERT INTO dbo.ChannelAxis (Channel_ID, AxisRole, ValueBinningAxis_ID) VALUES (?, 1, ?)",
            channel,
            _axis_of(conn, cols[0]),
        )
    return observation, rows, cols


_MATRIX = "INSERT INTO dbo.ValueMatrix (Observation_ID, RowValueBin_ID, ColValueBin_ID, Value) VALUES (?, ?, ?, 1.0)"


def test_a_matrix_column_lies_on_the_axis_of_role_one(db):
    observation, rows, cols = _matrix_observation(db, declare_columns=True)
    db.cursor().execute(_MATRIX, observation, rows[0], cols[1])
    assert _off_axis_rows(db) == 0
    db.rollback()


def test_a_matrix_column_without_a_declared_axis_is_refused(db):
    observation, rows, cols = _matrix_observation(db, declare_columns=False)
    write = lambda: db.cursor().execute(_MATRIX, observation, rows[0], cols[0])  # noqa: E731
    assert _broken_rule(db, write) == "vw_BinnedValuesOffAxis"
