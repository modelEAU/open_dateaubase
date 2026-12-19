"""v2.10.0 -> v2.11.0 migration and rollback on scratch databases."""

from __future__ import annotations

import hashlib

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V2100 = [GEN / "v2.10.0_create_mssql.sql", GEN / "v2.10.0_seed_mssql.sql", GEN / "v2.10.0_security_mssql.sql"]
V2110 = [GEN / "v2.11.0_create_mssql.sql", GEN / "v2.11.0_seed_mssql.sql", GEN / "v2.11.0_security_mssql.sql"]
FORWARD = MIG / "v2.10.0_to_v2.11.0_mssql.sql"
ROLLBACK = MIG / "v2.10.0_to_v2.11.0_mssql_rollback.sql"

PARAMETERS = '{"unit": "µg/L", "label": "Ω-é 漢"}'
STEPS = f"""
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.ProcessingStep (Name, MethodName, MethodParameters, OperationKind_ID, ExecutedDateTime)
    VALUES (N'with parameters', N'm', N'{PARAMETERS}', 8, '2026-01-01'), (N'without', NULL, NULL, NULL, '2026-01-01');
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def _hashes(conn) -> list:
    cur = conn.cursor()
    cur.execute("EXEC sp_set_session_context N'OrgId', 1")
    return [row[0] for row in cur.execute("SELECT MethodParametersHash FROM dbo.ProcessingStep ORDER BY ProcessingStep_ID")]


def _hash_definition(conn) -> str:
    return conn.cursor().execute(
        "SELECT definition FROM sys.computed_columns"
        " WHERE object_id = OBJECT_ID('dbo.ProcessingStep') AND name = 'MethodParametersHash'"
    ).fetchone()[0]


def test_parameters_hash_becomes_utf8_and_rolls_back(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, STEPS)
    before_schema, before_counts = _schema(old), _counts(old, 1)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-16-le")).digest(), None]

    _run(old, FORWARD)
    fresh = _build(scratch_db, V2110)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-8")).digest(), None]
    assert _hash_definition(old) == _hash_definition(fresh)
    assert _schema(old) == _schema(fresh)

    _run(old, FORWARD)
    assert _hashes(old)[0] == hashlib.sha256(PARAMETERS.encode("utf-8")).digest()

    _run(old, ROLLBACK)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-16-le")).digest(), None]
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def _version(conn) -> str:
    return conn.cursor().execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0]


def test_a_step_without_an_execution_time_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, STEPS + "INSERT INTO dbo.ProcessingStep (Name) VALUES (N'untimed');")
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"ExecutedDateTime.*\b3\b"):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_names_that_break_a_new_key_are_numbered(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.Organization (Name) VALUES (N'Other');
        INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Survey'), (1, N'Survey'), (1, N'Survey');
        INSERT INTO dbo.LabExperiment (Name, ExperimentDateTime) VALUES (N'Run', '2026-01-01'), (N'Run', '2026-01-01'), (N'Run', '2026-01-02');
        INSERT INTO dbo.Laboratory (Name) VALUES (N'Lab'), (N'Lab');
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Survey');
        """,
    )

    _run(old, FORWARD)

    cur = old.cursor()
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    campaigns = cur.execute("SELECT OrgId, Name FROM dbo.Campaign ORDER BY Campaign_ID").fetchall()
    sessions = cur.execute("SELECT Name, ExperimentDateTime FROM dbo.LabExperiment ORDER BY LabExperiment_ID").fetchall()
    labs = cur.execute("SELECT Name FROM dbo.Laboratory ORDER BY Laboratory_ID").fetchall()
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")
    assert [tuple(r) for r in campaigns] == [(1, "Survey"), (1, "Survey (2)"), (1, "Survey (3)"), (2, "Survey")]
    assert [r[0] for r in sessions] == ["Run", "Run (2)", "Run"]
    assert [r[0] for r in labs] == ["Lab", "Lab (2)"]
