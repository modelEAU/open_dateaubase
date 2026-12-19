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
INSERT INTO dbo.ProcessingStep (Name, MethodName, MethodParameters, OperationKind_ID)
    VALUES (N'with parameters', N'm', N'{PARAMETERS}', 8), (N'without', NULL, NULL, NULL);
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
