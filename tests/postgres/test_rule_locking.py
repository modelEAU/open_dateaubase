"""Rules kept by must_stay_empty views hold under concurrent writers on PostgreSQL.

Writers the rule never sets against each other run side by side; a write that
could break the rule together with an open transaction waits for it, then
sees its rows.
"""

from __future__ import annotations

import datetime as dt
import threading
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import errors  # noqa: E402

from tests.postgres.conftest import _connect  # noqa: E402

# How long a writer waits on a lock before giving up.
_LOCK_TIMEOUT = "3s"
# How long a blocked writer is left waiting before the other side commits, in seconds.
_WAIT = 1.0


@pytest.fixture
def org(pg_owner) -> int:
    return pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"',
        (f"lock-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]


@pytest.fixture
def connect(pg_app, pg_scratch):
    """Open a connection waiting at most ``_LOCK_TIMEOUT`` on a lock: in the organization, or as the owner."""
    owner_conns = []

    def open_one(org_id: int | None):
        if org_id is None:
            conn = _connect(pg_scratch["dbname"])
            owner_conns.append(conn)
        else:
            conn = pg_app(org_id)
        conn.execute(f"SET lock_timeout = '{_LOCK_TIMEOUT}'")
        conn.commit()
        return conn

    yield open_one
    for conn in owner_conns:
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
        except psycopg.Error as exc:
            self.error = exc

    def waiting(self) -> bool:
        self._thread.join(_WAIT)
        return self._thread.is_alive()

    def result(self) -> Exception | None:
        self._thread.join()
        return self.error


def _refused(error: Exception | None) -> bool:
    """Whether the write was turned away: by the rule, or by waiting too long on a lock."""
    return isinstance(error, (errors.CheckViolation, errors.LockNotAvailable))


def _id(conn, sql: str, params=()) -> int:
    return conn.execute(sql, params).fetchone()[0]


def _axis(conn) -> list[int]:
    """An axis of two bins in the session's organization; returns the bin ids."""
    axis = _id(
        conn,
        'INSERT INTO "dbo"."ValueBinningAxis" ("Name", "NumberOfBins", "Unit_ID") VALUES (%s, 2, 1) '
        'RETURNING "ValueBinningAxis_ID"',
        (f"axis-{uuid.uuid4().hex[:6]}",),
    )
    return [
        _id(
            conn,
            'INSERT INTO "dbo"."ValueBin" ("ValueBinningAxis_ID", "BinIndex", "NominalValue") VALUES (%s, %s, %s) '
            'RETURNING "ValueBin_ID"',
            (axis, i, float(i)),
        )
        for i in range(2)
    ]


def _axis_of(conn, bin_id: int) -> int:
    return _id(conn, 'SELECT "ValueBinningAxis_ID" FROM "dbo"."ValueBin" WHERE "ValueBin_ID" = %s', (bin_id,))


def _vector_channel(conn, axis: int) -> int:
    """A vector channel declaring ``axis`` as role 0; returns its id."""
    tag = uuid.uuid4().hex[:6]
    das = _id(
        conn,
        'INSERT INTO "dbo"."DataAcquisitionSystem" ("Name") VALUES (%s) RETURNING "DataAcquisitionSystem_ID"',
        (f"das-{tag}",),
    )
    interface = _id(
        conn,
        'INSERT INTO "dbo"."SignalInterface" ("DataAcquisitionSystem_ID", "Name") VALUES (%s, %s) '
        'RETURNING "SignalInterface_ID"',
        (das, f"if-{tag}"),
    )
    stream = _id(conn, 'INSERT INTO "dbo"."Stream" ("StreamKind_ID") VALUES (1) RETURNING "Stream_ID"')
    conn.execute(
        'INSERT INTO "dbo"."Channel" ("Stream_ID", "SignalInterface_ID", "TagName", "ChannelKind_ID", "ValueKind_ID") '
        "VALUES (%s, %s, %s, 1, 2)",
        (stream, interface, tag),
    )
    conn.execute(
        'INSERT INTO "dbo"."ChannelAxis" ("Channel_ID", "AxisRole", "ValueBinningAxis_ID") VALUES (%s, 0, %s)',
        (stream, axis),
    )
    return stream


def _import(conn, channel: int, bins: list[int]) -> None:
    """Write one observation of the channel with a value in each bin, leaving the transaction open."""
    observation = _id(
        conn,
        'INSERT INTO "dbo"."Observation" ("Channel_ID", "Timestamp", "ValueKind_ID") VALUES (%s, %s, 2) '
        'RETURNING "Observation_ID"',
        (channel, dt.datetime.now(dt.UTC).replace(tzinfo=None)),
    )
    for bin_id in bins:
        conn.execute(
            'INSERT INTO "dbo"."ValueVector" ("Observation_ID", "ValueBin_ID", "Value") VALUES (%s, %s, 1.0)',
            (observation, bin_id),
        )


def _off_axis_rows(pg_owner) -> int:
    return _id(pg_owner, 'SELECT COUNT(*) FROM "dbo"."vw_BinnedValuesOffAxis"')


@pytest.fixture
def binned(connect, org):
    """Two vector channels sharing one axis, and a second axis: ``(channels, bins, other_axis)``."""
    conn = connect(org)
    bins, other = _axis(conn), _axis(conn)
    axis = _axis_of(conn, bins[0])
    channels = [_vector_channel(conn, axis), _vector_channel(conn, axis)]
    conn.commit()
    return channels, bins, _axis_of(conn, other[0])


def test_imports_on_different_streams_do_not_wait_on_each_other(connect, org, binned, pg_owner):
    channels, bins, _ = binned
    first, second = connect(org), connect(org)
    _import(first, channels[0], bins)
    _import(second, channels[1], bins)
    second.commit()
    first.commit()
    assert _off_axis_rows(pg_owner) == 0


_AXIS_CHANGES = {
    "axis-swapped": 'UPDATE "dbo"."ChannelAxis" SET "ValueBinningAxis_ID" = %(other_axis)s WHERE "Channel_ID" = %(channel)s',
    "axis-removed": 'DELETE FROM "dbo"."ChannelAxis" WHERE "Channel_ID" = %(channel)s',
    "bin-moved": 'UPDATE "dbo"."ValueBin" SET "ValueBinningAxis_ID" = %(other_axis)s, "BinIndex" = 9 '
    'WHERE "ValueBin_ID" = %(bin)s',
}


@pytest.mark.parametrize("change", list(_AXIS_CHANGES))
@pytest.mark.parametrize("first", ["import", "change"])
def test_an_axis_change_and_an_import_on_it_never_both_land(connect, org, binned, pg_owner, change, first):
    channels, bins, other_axis = binned
    params = {"channel": channels[0], "other_axis": other_axis, "bin": bins[0]}
    importer, changer = connect(org), connect(org)

    def write_import():
        _import(importer, channels[0], bins)
        importer.commit()

    def write_change():
        changer.execute(_AXIS_CHANGES[change], params)
        changer.commit()

    if first == "import":
        _import(importer, channels[0], bins)
        late = _Writer(write_change)
        assert late.waiting(), "the axis change went ahead while an import on it was open"
        importer.commit()
    else:
        changer.execute(_AXIS_CHANGES[change], params)
        late = _Writer(write_import)
        assert late.waiting(), "the import went ahead while a change of its axis was open"
        changer.commit()
    assert _refused(late.result())
    assert _off_axis_rows(pg_owner) == 0


@pytest.fixture
def model_and_procedures(pg_owner):
    """An equipment model and two curated procedures: ``(model, [procedure, procedure])``."""
    tag = uuid.uuid4().hex[:8]
    model = _id(
        pg_owner,
        'INSERT INTO "dbo"."EquipmentModel" ("Manufacturer", "EquipmentModel") VALUES (%s, %s) '
        'RETURNING "EquipmentModel_ID"',
        ("maker", f"m-{tag}"),
    )
    procedures = [
        _id(
            pg_owner,
            'INSERT INTO "dbo"."Procedures" ("ProcedureName", "OrgId") VALUES (%s, NULL) RETURNING "Procedure_ID"',
            (f"p-{tag}-{i}",),
        )
        for i in range(2)
    ]
    return model, procedures


_LINK = 'INSERT INTO "dbo"."EquipmentModelHasProcedures" ("EquipmentModel_ID", "Procedure_ID", "OrgId") VALUES (%s, %s, %s)'


def _redundant_links(pg_owner) -> int:
    return _id(pg_owner, 'SELECT COUNT(*) FROM "dbo"."vw_RedundantProcedureLinks"')


def test_links_to_different_procedures_do_not_wait_on_each_other(connect, org, model_and_procedures, pg_owner):
    model, procedures = model_and_procedures
    first, second = connect(org), connect(None)
    first.execute(_LINK, (model, procedures[0], org))
    second.execute(_LINK, (model, procedures[1], None))
    second.commit()
    first.commit()
    assert _redundant_links(pg_owner) == 0


@pytest.mark.parametrize("first", ["organization", "curated"])
def test_an_organization_link_and_the_same_curated_link_never_both_land(
    connect, org, model_and_procedures, pg_owner, first
):
    model, procedures = model_and_procedures
    owners = (org, None) if first == "organization" else (None, org)
    early, later = connect(owners[0]), connect(owners[1])
    early.execute(_LINK, (model, procedures[0], owners[0]))

    def write_later():
        later.execute(_LINK, (model, procedures[0], owners[1]))
        later.commit()

    late = _Writer(write_later)
    assert late.waiting(), "the second link went ahead while the first was open"
    early.commit()
    assert _refused(late.result())
    assert _redundant_links(pg_owner) == 0
