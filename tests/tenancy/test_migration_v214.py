"""v2.13.0 -> v2.14.0 migration and rollback on scratch databases."""

from __future__ import annotations

import re

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V2130 = [GEN / f"v2.13.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
V2140 = [GEN / f"v2.14.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
FORWARD = MIG / "v2.13.0_to_v2.14.0_mssql.sql"
ROLLBACK = MIG / "v2.13.0_to_v2.14.0_mssql_rollback.sql"
LAST_32_BIT_ID = 2_147_483_647

SEED = """
INSERT INTO dbo.Organization (Name) VALUES (N'OrgOne'), (N'OrgTwo');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.DataAcquisitionSystem (Name, DataAcquisitionSystemKind_ID) VALUES (N'PLC', 1);
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) VALUES (1, N'Basestation');
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1), (1);
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID, ValueKind_ID)
VALUES (1, 1, N'TSS', 1, 1, 1), (2, 1, N'CAM', 1, 1, 4);
INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID)
VALUES (1, '2026-01-01T00:00:00.25', 1), (1, '2026-01-01T00:01:00', 1), (2, '2026-01-01', 4);
INSERT INTO dbo.Value (Observation_ID, Value, QualityCode) VALUES (1, 1.5, NULL), (2, 2.5, 3);
INSERT INTO dbo.ValueImage (Observation_ID, ImageWidth, ImageHeight, ImageFormat, StoragePath)
VALUES (3, 10, 10, N'PNG', N'a.png');
INSERT INTO dbo.Annotation (Stream_ID, AnnotationKind_ID, StartTime, Observation_ID)
SELECT 1, MIN(AnnotationKind_ID), '2026-01-01', 2 FROM dbo.AnnotationKind;
"""


@pytest.fixture
def seeded(scratch_db):  # noqa: F811
    conn = scratch_db()
    for script in V2130:
        _run(conn, script)
    _run(conn, SEED)
    return conn


def _rows(conn) -> list[tuple]:
    """Every observation the session may see, with what refers to it."""
    return [
        tuple(r)
        for r in conn.cursor()
        .execute(
            "SELECT o.Observation_ID, o.Channel_ID, o.[Timestamp], v.Value, v.QualityCode, i.StoragePath, a.Annotation_ID"
            " FROM dbo.Observation o LEFT JOIN dbo.Value v ON v.Observation_ID = o.Observation_ID"
            " LEFT JOIN dbo.ValueImage i ON i.Observation_ID = o.Observation_ID"
            " LEFT JOIN dbo.Annotation a ON a.Observation_ID = o.Observation_ID ORDER BY o.Observation_ID"
        )
        .fetchall()
    ]


def _one(conn, sql: str):
    return conn.cursor().execute(sql).fetchone()[0]


def test_migration_and_rollback_round_trip(seeded, scratch_db):  # noqa: F811
    before_schema, before_counts, before_rows = _schema(seeded), _counts(seeded, 1), _rows(seeded)
    assert len(before_rows) == 3

    _run(seeded, FORWARD)
    _run(seeded, FORWARD)
    assert _one(seeded, "SELECT COUNT(*) FROM dbo.SchemaVersion WHERE Version = N'2.14.0'") == 1
    assert _one(seeded, "SELECT is_enabled FROM sys.security_policies")
    assert _one(seeded, "SELECT COUNT(*) FROM sys.foreign_keys WHERE is_not_trusted = 1") == 0
    assert _rows(seeded) == before_rows
    fresh = scratch_db()
    for script in V2140:
        _run(fresh, script)
    assert _schema(seeded) == _schema(fresh)

    _run(seeded, ROLLBACK)
    _run(seeded, ROLLBACK)
    assert _one(seeded, "SELECT COUNT(*) FROM dbo.SchemaVersion WHERE Version = N'2.14.0'") == 0
    assert _one(seeded, "SELECT is_enabled FROM sys.security_policies")
    assert _schema(seeded) == before_schema
    assert _counts(seeded, 1) == before_counts
    assert _rows(seeded) == before_rows


def test_observations_continue_past_32_bits(seeded):
    _run(seeded, f"DBCC CHECKIDENT ('dbo.Observation', RESEED, {LAST_32_BIT_ID})")
    insert = "INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID) VALUES (1, '2026-02-01', 1)"
    with pytest.raises(pyodbc.Error, match="[Aa]rithmetic overflow"):
        _run(seeded, insert)

    _run(seeded, FORWARD)
    _run(seeded, insert)
    new = _one(seeded, "SELECT MAX(Observation_ID) FROM dbo.Observation")
    assert new > LAST_32_BIT_ID
    _run(seeded, f"INSERT INTO dbo.Value (Observation_ID, Value) VALUES ({new}, 9.5)")
    assert _rows(seeded)[-1][0] == new and _rows(seeded)[-1][3] == 9.5

    seeded.cursor().execute("EXEC sp_set_session_context N'OrgId', 2")
    assert _rows(seeded) == []
    assert _one(seeded, "SELECT COUNT(*) FROM dbo.Value") == 0


def _run_past_errors(conn, script) -> list[str]:
    """Run every batch whatever happens to the ones before it, as SSMS does."""
    errors = []
    for batch in re.split(r"^GO\s*$", script.read_text(encoding="utf-8"), flags=re.MULTILINE):
        if batch.strip():
            try:
                _run(conn, batch)
            except pyodbc.Error as error:
                errors.append(str(error))
    return errors


def test_a_refused_rollback_changes_nothing(seeded):
    _run(seeded, FORWARD)
    _run(seeded, f"DBCC CHECKIDENT ('dbo.Observation', RESEED, {LAST_32_BIT_ID + 1})")
    before_schema, before_rows = _schema(seeded), _rows(seeded)
    predicates = "SELECT COUNT(*) FROM sys.security_predicates"
    before_predicates = _one(seeded, predicates)

    errors = _run_past_errors(seeded, ROLLBACK)

    assert len(errors) == 1 and "no longer fits in 32 bits" in errors[0]
    assert _one(seeded, "SELECT @@TRANCOUNT") == 0
    assert _one(seeded, "SELECT COUNT(*) FROM dbo.SchemaVersion WHERE Version = N'2.14.0'") == 1
    assert _one(seeded, "SELECT is_enabled FROM sys.security_policies")
    assert _one(seeded, predicates) == before_predicates
    assert _schema(seeded) == before_schema
    assert _rows(seeded) == before_rows


def test_a_failed_migration_changes_nothing(seeded):
    before_schema, before_rows = _schema(seeded), _rows(seeded)
    _run(seeded, "CREATE TABLE dbo.Value_replaced (x INT)")

    assert _run_past_errors(seeded, FORWARD)

    _run(seeded, "DROP TABLE dbo.Value_replaced")
    assert _one(seeded, "SELECT @@TRANCOUNT") == 0
    assert _one(seeded, "SELECT is_enabled FROM sys.security_policies")
    assert _schema(seeded) == before_schema
    assert _rows(seeded) == before_rows


@pytest.mark.parametrize("used", [False, True])
def test_an_empty_table_keeps_its_next_id(scratch_db, used):  # noqa: F811
    conn = scratch_db()
    for script in V2130:
        _run(conn, script)
    if used:
        _run(conn, SEED)
        for table in ("Annotation", "Value", "ValueImage", "Observation"):
            _run(conn, f"DELETE FROM dbo.{table}")
    else:
        _run(conn, SEED.partition("INSERT INTO dbo.Observation")[0])
    _run(conn, FORWARD)
    _run(conn, "INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID) VALUES (1, '2026-02-01', 1)")
    assert _one(conn, "SELECT MAX(Observation_ID) FROM dbo.Observation") == (4 if used else 1)
