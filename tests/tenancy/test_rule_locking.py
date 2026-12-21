"""Rules kept by must_stay_empty views hold under concurrent writers on SQL Server.

Writers the rule never sets against each other run side by side; a write that
could break the rule together with an open transaction waits for it, then
sees its rows.
"""

from __future__ import annotations

import threading
import uuid

import pytest

pyodbc = pytest.importorskip("pyodbc")

pytestmark = pytest.mark.tenancy

# How long a writer waits on a lock before giving up, in milliseconds.
_LOCK_TIMEOUT_MS = 3000
# How long a blocked writer is left waiting before the other side commits, in seconds.
_WAIT = 1.0
# Errors that turn a write away: the rule (THROW 51001), a lock wait timeout, a deadlock victim.
_REFUSALS = ("51001", "1222", "1205")


@pytest.fixture
def org(odbc_str) -> int:
    """An organization of its own; what it comes to hold stays in the scratch database."""
    conn = pyodbc.connect(odbc_str, autocommit=True)
    try:
        return _id(
            conn,
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"lock-{uuid.uuid4().hex[:8]}",
        )
    finally:
        conn.close()


@pytest.fixture
def connect(odbc_str, org):
    """Open a connection in the organization waiting at most ``_LOCK_TIMEOUT_MS`` on a lock."""
    opened = []

    def open_one():
        conn = pyodbc.connect(odbc_str, autocommit=False)
        opened.append(conn)
        conn.execute(f"SET LOCK_TIMEOUT {_LOCK_TIMEOUT_MS}")
        conn.execute("EXEC sp_set_session_context N'OrgId', ?, @read_only = 1", org)
        conn.commit()
        return conn

    yield open_one
    for conn in opened:
        conn.rollback()
        conn.close()


class _Writer:
    """Run a write on its own thread and keep what came of it."""

    def __init__(self, write):
        self.error: Exception | None = None
        self._thread = threading.Thread(target=self._run, args=(write,))
        self._thread.start()

    def _run(self, write) -> None:
        try:
            write()
        except pyodbc.Error as exc:
            self.error = exc

    def waiting(self) -> bool:
        self._thread.join(_WAIT)
        return self._thread.is_alive()

    def result(self) -> Exception | None:
        self._thread.join()
        return self.error


def _refused(error: Exception | None) -> bool:
    """Whether the write was turned away: by the rule, or by waiting too long on a lock."""
    return error is not None and any(code in str(error) for code in _REFUSALS)


def _id(conn, sql: str, *params) -> int:
    return conn.execute(sql, *params).fetchone()[0]


def _axis(conn) -> list[int]:
    """An axis of two bins in the session's organization; returns the bin ids."""
    axis = _id(
        conn,
        "INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID) OUTPUT INSERTED.ValueBinningAxis_ID"
        " VALUES (?, 2, 1)",
        f"axis-{uuid.uuid4().hex[:6]}",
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


def _vector_channel(conn, axis: int) -> int:
    """A vector channel declaring ``axis`` as role 0; returns its id."""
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
    conn.execute(
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ValueKind_ID)"
        " VALUES (?, ?, ?, 1, 2)",
        stream,
        interface,
        tag,
    )
    conn.execute(
        "INSERT INTO dbo.ChannelAxis (Channel_ID, AxisRole, ValueBinningAxis_ID) VALUES (?, 0, ?)", stream, axis
    )
    return stream


def _import(conn, channel: int, bins: list[int]) -> None:
    """Write one observation of the channel with a value in each bin, leaving the transaction open."""
    observation = _id(
        conn,
        "INSERT INTO dbo.Observation (Channel_ID, Timestamp, ValueKind_ID) OUTPUT INSERTED.Observation_ID"
        " VALUES (?, SYSUTCDATETIME(), 2)",
        channel,
    )
    for bin_id in bins:
        conn.execute(
            "INSERT INTO dbo.ValueVector (Observation_ID, ValueBin_ID, Value) VALUES (?, ?, 1.0)", observation, bin_id
        )


def _off_axis_rows(conn) -> int:
    count = _id(conn, "SELECT COUNT(*) FROM dbo.vw_BinnedValuesOffAxis")
    conn.commit()
    return count


@pytest.fixture
def binned(connect):
    """Two vector channels sharing one axis, and a second axis: ``(channels, bins, other_axis)``."""
    conn = connect()
    bins, other = _axis(conn), _axis(conn)
    axis = _axis_of(conn, bins[0])
    channels = [_vector_channel(conn, axis), _vector_channel(conn, axis)]
    conn.commit()
    return channels, bins, _axis_of(conn, other[0])


def test_imports_on_different_streams_do_not_wait_on_each_other(connect, binned):
    channels, bins, _ = binned
    first, second = connect(), connect()
    _import(first, channels[0], bins)

    def write_second():
        _import(second, channels[1], bins)
        second.commit()

    late = _Writer(write_second)
    waited = late.waiting()
    first.commit()
    error = late.result()
    assert not waited, f"an import waited on an open import of another stream on the same axis ({error})"
    assert error is None
    assert _off_axis_rows(connect()) == 0


_AXIS_CHANGES = {
    "axis-swapped": (
        "UPDATE dbo.ChannelAxis SET ValueBinningAxis_ID = ? WHERE Channel_ID = ?",
        ("other_axis", "channel"),
    ),
    "axis-removed": ("DELETE FROM dbo.ChannelAxis WHERE Channel_ID = ?", ("channel",)),
    "bin-moved": (
        "UPDATE dbo.ValueBin SET ValueBinningAxis_ID = ?, BinIndex = 9 WHERE ValueBin_ID = ?",
        ("other_axis", "bin"),
    ),
}


@pytest.mark.parametrize("change", list(_AXIS_CHANGES))
@pytest.mark.parametrize("first", ["import", "change"])
def test_an_axis_change_and_an_import_on_it_never_both_land(connect, binned, change, first):
    channels, bins, other_axis = binned
    values = {"channel": channels[0], "other_axis": other_axis, "bin": bins[0]}
    sql, names = _AXIS_CHANGES[change]
    params = [values[name] for name in names]
    importer, changer = connect(), connect()

    def write_import():
        _import(importer, channels[0], bins)
        importer.commit()

    def write_change():
        changer.execute(sql, *params)
        changer.commit()

    if first == "import":
        _import(importer, channels[0], bins)
        late = _Writer(write_change)
        assert late.waiting(), "the axis change went ahead while an import on it was open"
        importer.commit()
    else:
        changer.execute(sql, *params)
        late = _Writer(write_import)
        assert late.waiting(), "the import went ahead while a change of its axis was open"
        changer.commit()
    assert _refused(late.result())
    assert _off_axis_rows(connect()) == 0
