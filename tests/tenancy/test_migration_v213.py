"""v2.12.0 -> v2.13.0 migration and rollback on scratch databases."""

from __future__ import annotations

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V2120 = [GEN / f"v2.12.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
V2130 = [GEN / f"v2.13.0_{part}_mssql.sql" for part in ("create", "seed", "security")]
FORWARD = MIG / "v2.12.0_to_v2.13.0_mssql.sql"
ROLLBACK = MIG / "v2.12.0_to_v2.13.0_mssql_rollback.sql"

SEED_ORG_AND_CAMPAIGN = """
INSERT INTO dbo.Organization (Name) VALUES (N'OrgOne');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Baseline Campaign');
INSERT INTO dbo.DataAcquisitionSystem (Name, DataAcquisitionSystemKind_ID) VALUES (N'PLC', 1);
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) VALUES (1, N'Basestation');
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1), (2), (2);
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID) VALUES (1, 1, N'TSS', 1, 1);
INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID, Campaign_ID)
VALUES (2, N'In a campaign', 1, 1, 1);
INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID, ValueKind_ID)
VALUES (3, N'In none', 1, 1, 2);
INSERT INTO dbo.CampaignChannel (Campaign_ID, Channel_ID) VALUES (1, 1);
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def _has_version(conn) -> bool:
    return (
        conn.cursor()
        .execute("SELECT COUNT(*) FROM dbo.SchemaVersion WHERE Version = N'2.13.0'")
        .fetchone()[0]
        == 1
    )


def test_migration_and_rollback_round_trip(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2120)
    _run(old, SEED_ORG_AND_CAMPAIGN)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    _run(old, FORWARD)
    _run(old, FORWARD)
    assert _has_version(old)
    assert old.cursor().execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert (
        old.cursor()
        .execute("SELECT COUNT(*) FROM sys.foreign_keys WHERE is_not_trusted = 1")
        .fetchone()[0]
        == 0
    )
    assert _schema(old) == _schema(_build(scratch_db, V2130))

    assert [tuple(r) for r in old.cursor().execute(
        "SELECT Campaign_ID, Stream_ID FROM dbo.CampaignStream ORDER BY Stream_ID"
    )] == [(1, 1), (1, 2)]

    # Exercise the 3 new tables under OrgId = 1 before rolling back.
    _run(
        old,
        """
        EXEC sp_set_session_context N'OrgId', 1;
        INSERT INTO dbo.ImportRecipe (Name, TargetKind, Visibility, RecipeJson)
        VALUES (N'Smoke Recipe', N'lab', N'org', N'{"target_kind":"lab"}');
        INSERT INTO dbo.CampaignWorkbook (Campaign_ID, ImportRecipe_ID, Name, TargetKind, RecipeJson, ConfigJson)
        VALUES (1, 1, N'Smoke Workbook', N'lab', N'{"target_kind":"lab"}', N'{"entity_bindings":{}}');
        """,
    )
    assert old.cursor().execute("SELECT COUNT(*) FROM dbo.ImportRecipe").fetchone()[0] == 1
    assert old.cursor().execute("SELECT COUNT(*) FROM dbo.CampaignWorkbook").fetchone()[0] == 1

    _run(old, ROLLBACK)
    _run(old, ROLLBACK)
    assert not _has_version(old)
    assert old.cursor().execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts
    assert [tuple(r) for r in old.cursor().execute(
        "SELECT Stream_ID, Campaign_ID FROM dbo.AnalysisSeries ORDER BY Stream_ID"
    )] == [(2, 1), (3, None)]
