"""Rules spanning several rows hold on PostgreSQL: a write that would break one is refused."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import errors  # noqa: E402


@pytest.fixture
def orgs(pg_owner):
    """Two organizations: ``{"a": org_id, "b": org_id}``."""
    tag = uuid.uuid4().hex[:8]
    return {
        key: pg_owner.execute(
            'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"',
            (f"rule-{key}-{tag}",),
        ).fetchone()[0]
        for key in ("a", "b")
    }


def _axis(conn, name: str) -> list[int]:
    """An axis of two bins in the session's organization; returns the bin ids."""
    axis_id = conn.execute(
        'INSERT INTO "dbo"."ValueBinningAxis" ("Name", "NumberOfBins", "Unit_ID") VALUES (%s, 2, 1) '
        'RETURNING "ValueBinningAxis_ID"',
        (name,),
    ).fetchone()[0]
    return [
        conn.execute(
            'INSERT INTO "dbo"."ValueBin" ("ValueBinningAxis_ID", "BinIndex", "NominalValue") VALUES (%s, %s, %s) '
            'RETURNING "ValueBin_ID"',
            (axis_id, i, float(i)),
        ).fetchone()[0]
        for i in range(2)
    ]


def _vector_observation(conn, tag: str, bins: list[int]) -> tuple[int, int]:
    """A vector channel declaring the axis of ``bins`` as role 0; returns (channel, observation)."""
    das_id = conn.execute(
        'INSERT INTO "dbo"."DataAcquisitionSystem" ("Name") VALUES (%s) RETURNING "DataAcquisitionSystem_ID"',
        (f"{tag}-das",),
    ).fetchone()[0]
    interface_id = conn.execute(
        'INSERT INTO "dbo"."SignalInterface" ("DataAcquisitionSystem_ID", "Name") VALUES (%s, %s) '
        'RETURNING "SignalInterface_ID"',
        (das_id, f"{tag}-if"),
    ).fetchone()[0]
    stream_id = conn.execute('INSERT INTO "dbo"."Stream" ("StreamKind_ID") VALUES (1) RETURNING "Stream_ID"').fetchone()[0]
    conn.execute(
        'INSERT INTO "dbo"."Channel" ("Stream_ID", "SignalInterface_ID", "TagName", "ChannelKind_ID", "ValueKind_ID") '
        "VALUES (%s, %s, %s, 1, 2)",
        (stream_id, interface_id, tag),
    )
    axis_id = conn.execute(
        'SELECT "ValueBinningAxis_ID" FROM "dbo"."ValueBin" WHERE "ValueBin_ID" = %s', (bins[0],)
    ).fetchone()[0]
    conn.execute(
        'INSERT INTO "dbo"."ChannelAxis" ("Channel_ID", "AxisRole", "ValueBinningAxis_ID") VALUES (%s, 0, %s)',
        (stream_id, axis_id),
    )
    obs_id = conn.execute(
        'INSERT INTO "dbo"."Observation" ("Channel_ID", "Timestamp", "ValueKind_ID") VALUES (%s, %s, 2) '
        'RETURNING "Observation_ID"',
        (stream_id, dt.datetime(2026, 1, 1)),
    ).fetchone()[0]
    return stream_id, obs_id


def _vector(conn, obs_id: int, bin_id: int) -> None:
    conn.execute('INSERT INTO "dbo"."ValueVector" ("Observation_ID", "ValueBin_ID", "Value") VALUES (%s, %s, 1.0)', (obs_id, bin_id))


def _broken_rule(conn, write) -> str | None:
    try:
        write()
    except errors.CheckViolation as exc:
        return exc.diag.constraint_name
    finally:
        conn.rollback()
    return None


def test_a_value_on_its_streams_axis_is_kept(pg_app, orgs):
    conn = pg_app(orgs["a"])
    bins = _axis(conn, "size")
    _, obs = _vector_observation(conn, "ok", bins)
    _vector(conn, obs, bins[1])
    assert conn.execute('SELECT COUNT(*) FROM "dbo"."vw_BinnedValuesOffAxis"').fetchone()[0] == 0
    conn.rollback()


def test_a_value_on_another_axis_is_refused(pg_app, orgs):
    conn = pg_app(orgs["a"])
    bins, stray = _axis(conn, "size"), _axis(conn, "other")
    _, obs = _vector_observation(conn, "off", bins)
    assert _broken_rule(conn, lambda: _vector(conn, obs, stray[0])) == "vw_BinnedValuesOffAxis"


def test_a_value_on_another_organizations_bin_is_refused(pg_app, orgs):
    theirs = pg_app(orgs["b"])
    foreign = _axis(theirs, "theirs")
    theirs.commit()
    conn = pg_app(orgs["a"])
    _, obs = _vector_observation(conn, "cross", _axis(conn, "ours"))
    assert _broken_rule(conn, lambda: _vector(conn, obs, foreign[0])) == "vw_BinnedValuesOffAxis"


@pytest.mark.parametrize(
    "change",
    [
        'DELETE FROM "dbo"."ChannelAxis" WHERE "Channel_ID" = %(channel)s',
        'UPDATE "dbo"."ChannelAxis" SET "ValueBinningAxis_ID" = %(other_axis)s WHERE "Channel_ID" = %(channel)s',
        'UPDATE "dbo"."ValueBin" SET "ValueBinningAxis_ID" = %(other_axis)s, "BinIndex" = 9 WHERE "ValueBin_ID" = %(bin)s',
    ],
)
def test_an_axis_in_use_cannot_change_under_its_values(pg_app, orgs, change):
    conn = pg_app(orgs["a"])
    bins, stray = _axis(conn, "size"), _axis(conn, "other")
    channel, obs = _vector_observation(conn, "moved", bins)
    _vector(conn, obs, bins[0])
    other_axis = conn.execute(
        'SELECT "ValueBinningAxis_ID" FROM "dbo"."ValueBin" WHERE "ValueBin_ID" = %s', (stray[0],)
    ).fetchone()[0]
    params = {"channel": channel, "other_axis": other_axis, "bin": bins[0]}
    assert _broken_rule(conn, lambda: conn.execute(change, params)) == "vw_BinnedValuesOffAxis"


_MATRIX = 'INSERT INTO "dbo"."ValueMatrix" ("Observation_ID", "RowValueBin_ID", "ColValueBin_ID", "Value") VALUES (%s, %s, %s, 1.0)'


def _matrix_observation(conn, *, declare_columns: bool) -> tuple[int, list[int], list[int]]:
    """A matrix channel declaring a row axis, and the column axis when asked; returns (observation, rows, cols)."""
    rows, cols = _axis(conn, "rows"), _axis(conn, "cols")
    channel, obs = _vector_observation(conn, "matrix", rows)
    conn.execute('UPDATE "dbo"."Channel" SET "ValueKind_ID" = 3 WHERE "Stream_ID" = %s', (channel,))
    conn.execute('UPDATE "dbo"."Observation" SET "ValueKind_ID" = 3 WHERE "Observation_ID" = %s', (obs,))
    if declare_columns:
        conn.execute(
            'INSERT INTO "dbo"."ChannelAxis" ("Channel_ID", "AxisRole", "ValueBinningAxis_ID") '
            'SELECT %s, 1, "ValueBinningAxis_ID" FROM "dbo"."ValueBin" WHERE "ValueBin_ID" = %s',
            (channel, cols[0]),
        )
    return obs, rows, cols


def test_a_matrix_column_lies_on_the_axis_of_role_one(pg_app, orgs):
    conn = pg_app(orgs["a"])
    obs, rows, cols = _matrix_observation(conn, declare_columns=True)
    conn.execute(_MATRIX, (obs, rows[0], cols[1]))
    conn.rollback()


def test_a_matrix_column_without_a_declared_axis_is_refused(pg_app, orgs):
    conn = pg_app(orgs["a"])
    obs, rows, cols = _matrix_observation(conn, declare_columns=False)
    assert _broken_rule(conn, lambda: conn.execute(_MATRIX, (obs, rows[0], cols[0]))) == "vw_BinnedValuesOffAxis"


@pytest.fixture
def model_and_procedure(pg_owner):
    tag = uuid.uuid4().hex[:8]
    model = pg_owner.execute(
        'INSERT INTO "dbo"."EquipmentModel" ("Manufacturer", "EquipmentModel") VALUES (%s, %s) RETURNING "EquipmentModel_ID"',
        ("maker", f"m-{tag}"),
    ).fetchone()[0]
    procedure = pg_owner.execute(
        'INSERT INTO "dbo"."Procedures" ("ProcedureName", "OrgId") VALUES (%s, NULL) RETURNING "Procedure_ID"', (f"p-{tag}",)
    ).fetchone()[0]
    return model, procedure


_LINK = 'INSERT INTO "dbo"."EquipmentModelHasProcedures" ("EquipmentModel_ID", "Procedure_ID", "OrgId") VALUES (%s, %s, %s)'


def test_an_organization_cannot_repeat_a_curated_link(pg_owner, pg_app, orgs, model_and_procedure):
    model, procedure = model_and_procedure
    pg_owner.execute(_LINK, (model, procedure, None))
    conn = pg_app(orgs["a"])
    write = lambda: conn.execute(_LINK, (model, procedure, orgs["a"]))  # noqa: E731
    assert _broken_rule(conn, write) == "vw_RedundantProcedureLinks"


def test_a_link_organizations_already_make_cannot_be_curated(pg_owner, pg_app, orgs, model_and_procedure):
    model, procedure = model_and_procedure
    conn = pg_app(orgs["a"])
    conn.execute(_LINK, (model, procedure, orgs["a"]))
    conn.commit()
    with pytest.raises(errors.CheckViolation) as refused:
        pg_owner.execute(_LINK, (model, procedure, None))
    assert refused.value.diag.constraint_name == "vw_RedundantProcedureLinks"
