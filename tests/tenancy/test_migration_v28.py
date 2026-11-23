"""v2.7.0 -> v2.8.0 migration and rollback on scratch databases.

A v2.7.0 install is migrated and compared with a fresh v2.8.0 install, then
rolled back and compared with its own starting point.
"""

from __future__ import annotations

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V270 = [GEN / "v2.7.0_create_mssql.sql", GEN / "v2.7.0_seed_mssql.sql", GEN / "v2.7.0_security_mssql.sql"]
V280 = [GEN / "v2.8.0_create_mssql.sql", GEN / "v2.8.0_seed_mssql.sql", GEN / "v2.8.0_security_mssql.sql"]
FORWARD = MIG / "v2.7.0_to_v2.8.0_mssql.sql"
ROLLBACK = MIG / "v2.7.0_to_v2.8.0_mssql_rollback.sql"

EXISTING_ROWS = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'Site');
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;
INSERT INTO dbo.Sample (SamplingPoint_ID, SampleKind_ID, SampleDateTimeStart)
    SELECT SamplingPoint_ID, 1, SYSUTCDATETIME() FROM dbo.SamplingPoint;
"""
STANDARD_SAMPLE = """
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Sample (SampleKind_ID, Identifier, SampleDateTimeStart) VALUES (3, N'STD-1', SYSUTCDATETIME());
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def test_migration_and_rollback_round_trip(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, EXISTING_ROWS)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    _run(old, FORWARD)

    cur = old.cursor()
    assert cur.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert cur.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    after_counts = _counts(old, 1)
    for table in ("Site", "SamplingPoint", "Sample"):
        assert after_counts[table] == before_counts[table] > 0
    assert after_counts["SampleCollectionKind"] == before_counts["SampleCollectionKind"] + 1
    assert after_counts["Procedures"] == before_counts["Procedures"] + 1
    assert after_counts["OperationKind"] == before_counts["OperationKind"] + 1
    fresh = _build(scratch_db, V280)
    assert _schema(old) == _schema(fresh)

    _run(old, ROLLBACK)
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


@pytest.mark.parametrize(
    "standards_row",
    [
        STANDARD_SAMPLE,
        "EXEC sp_set_session_context N'OrgId', 1;"
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);"
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID)"
        " SELECT MAX(Stream_ID), N'In situ', 1, 1 FROM dbo.Stream;",
    ],
    ids=["sample", "analysis_series"],
)
def test_rollback_refuses_while_rows_have_no_sampling_point(scratch_db, standards_row):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(db, standards_row)
    before_schema, before_counts = _schema(db), _counts(db, 1)

    with pytest.raises(pyodbc.Error, match="without a sampling point"):
        _run(db, ROLLBACK)
    db.execute("SET NOEXEC OFF")  # left on by the refusal, so the rest of the script is skipped

    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert db.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts


def test_rollback_refuses_while_a_step_uses_the_adjustment_reversal_kind(scratch_db):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(
        db,
        "EXEC sp_set_session_context N'OrgId', 1;"
        "INSERT INTO dbo.ProcessingStep (Name, MethodName, OperationKind_ID)"
        " VALUES (N'undo_adjustments', N'undo_adjustments', 8);",
    )
    before_schema, before_counts = _schema(db), _counts(db, 1)

    with pytest.raises(pyodbc.Error, match="Reconstructed series"):
        _run(db, ROLLBACK)
    db.execute("SET NOEXEC OFF")

    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts


CHANNELS = """
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1), (1), (1);
INSERT INTO dbo.Channel (Stream_ID, TagName)
    SELECT Stream_ID, N'ch-' + CAST(Stream_ID AS NVARCHAR(10)) FROM dbo.Stream;
"""


@pytest.mark.parametrize("scripts", [V280, V270], ids=["fresh_install", "migrated"])
def test_a_source_has_at_most_one_reconstructed_channel(scratch_db, scripts):  # noqa: F811
    db = _build(scratch_db, scripts)
    if scripts is V270:
        _run(db, FORWARD)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(db, CHANNELS)
    ids = [r[0] for r in db.execute("SELECT Stream_ID FROM dbo.Channel ORDER BY Stream_ID").fetchall()]
    source, first, second = ids

    db.execute("UPDATE dbo.Channel SET ReconstructedFrom_ID = ? WHERE Stream_ID = ?", source, first)
    with pytest.raises(pyodbc.IntegrityError):
        db.execute("UPDATE dbo.Channel SET ReconstructedFrom_ID = ? WHERE Stream_ID = ?", source, second)
    db.execute("UPDATE dbo.Channel SET ReconstructedFrom_ID = ? WHERE Stream_ID = ?", first, second)
