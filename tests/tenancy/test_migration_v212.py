"""v2.11.0 -> v2.12.0 migration and rollback on scratch databases."""

from __future__ import annotations

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V2110 = [GEN / f"v2.11.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
V2120 = [GEN / f"v2.12.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
FORWARD = MIG / "v2.11.0_to_v2.12.0_mssql.sql"
ROLLBACK = MIG / "v2.11.0_to_v2.12.0_mssql_rollback.sql"

TWO_SITES = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'North'), (N'South');
INSERT INTO dbo.ProcessUnit (Site_ID, Tag, Name) VALUES (1, N'A', N'Line'), (2, N'A', N'Line');
INSERT INTO dbo.ProcessUnit (Site_ID, Tag, Name, Parent_ID) VALUES (1, N'B', N'Tank', 1);
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint, ProcessUnit_ID) VALUES (1, N'Inlet', 3), (2, N'Outlet', NULL);
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def _has_version(conn) -> bool:
    return conn.cursor().execute("SELECT COUNT(*) FROM dbo.SchemaVersion WHERE Version = N'2.12.0'").fetchone()[0] == 1


def test_migration_and_rollback_round_trip(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2110)
    _run(old, TWO_SITES)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    _run(old, FORWARD)
    _run(old, FORWARD)
    assert _has_version(old)
    assert old.cursor().execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert old.cursor().execute("SELECT COUNT(*) FROM sys.foreign_keys WHERE is_not_trusted = 1").fetchone()[0] == 0
    assert _schema(old) == _schema(_build(scratch_db, V2120))
    with pytest.raises(pyodbc.Error, match="FK_SamplingPoint_ProcessUnitSite"):
        _run(old, "UPDATE dbo.SamplingPoint SET ProcessUnit_ID = 1 WHERE SamplingPoint = N'Outlet'")

    _run(old, ROLLBACK)
    _run(old, ROLLBACK)
    assert not _has_version(old)
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def test_a_unit_of_another_site_stops_the_migration_and_is_named(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2110)
    _run(
        old,
        TWO_SITES
        + """
        UPDATE dbo.SamplingPoint SET ProcessUnit_ID = 1 WHERE SamplingPoint = N'Outlet';
        UPDATE dbo.ProcessUnit SET Parent_ID = 1 WHERE ProcessUnit_ID = 2;
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match="SamplingPoint 2, ProcessUnit 2"):
        _run(old, FORWARD)

    assert not _has_version(old)
    assert _schema(old) == before
    assert old.cursor().execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
