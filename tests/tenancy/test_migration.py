"""v2.6.0 -> v2.7.0 migration and rollback on scratch databases.

A v2.6.0 install is migrated and compared with a fresh v2.7.0 install, then
rolled back and compared with its own starting point.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from api.dialect import Connection

pyodbc = pytest.importorskip("pyodbc")

from tests.scratch_databases import connection_string, create_copy, drop  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
GEN = ROOT / "sql_generation_scripts"
MIG = ROOT / "migrations"

V260 = [GEN / "v2.6.0_create_mssql.sql", GEN / "v2.6.0_seed_mssql.sql"]
V270 = [GEN / "v2.7.0_create_mssql.sql", GEN / "v2.7.0_seed_mssql.sql", GEN / "v2.7.0_security_mssql.sql"]
LEGACY_ROWS = """
INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) VALUES
    (N'first@example.com', N'First', N'x'), (N'second@example.com', N'Second', N'x');
INSERT INTO dbo.Site (Name) VALUES (N'Legacy site');
INSERT INTO dbo.Dataset (Name) VALUES (N'Legacy dataset');
"""

SCHEMA_QUERIES = {
    "columns": """SELECT c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH, c.IS_NULLABLE, d.definition
        FROM INFORMATION_SCHEMA.COLUMNS c
        LEFT JOIN sys.columns sc ON sc.object_id = OBJECT_ID('dbo.' + c.TABLE_NAME) AND sc.name = c.COLUMN_NAME
        LEFT JOIN sys.default_constraints d ON d.object_id = sc.default_object_id
        WHERE c.TABLE_SCHEMA = 'dbo'""",
    "identities": """SELECT OBJECT_NAME(object_id), name FROM sys.identity_columns
        WHERE OBJECTPROPERTY(object_id, 'IsUserTable') = 1""",
    "constraints": """SELECT OBJECT_NAME(parent_object_id), name, type FROM sys.objects
        WHERE type IN ('PK', 'UQ', 'F', 'C') AND SCHEMA_NAME(schema_id) = 'dbo'""",
    "checks": "SELECT name, definition FROM sys.check_constraints",
    "indexes": """SELECT OBJECT_NAME(object_id), name, is_unique FROM sys.indexes
        WHERE name IS NOT NULL AND is_primary_key = 0 AND is_unique_constraint = 0
          AND OBJECTPROPERTY(object_id, 'IsUserTable') = 1""",
    "modules": "SELECT OBJECT_NAME(object_id), definition FROM sys.sql_modules",
    "predicates": """SELECT OBJECT_NAME(target_object_id), predicate_type_desc, operation_desc, predicate_definition
        FROM sys.security_predicates""",
    "roles": """SELECT r.name, dp.class_desc, dp.permission_name, dp.state_desc, SCHEMA_NAME(dp.major_id)
        FROM sys.database_principals r
        LEFT JOIN sys.database_permissions dp ON dp.grantee_principal_id = r.principal_id
        WHERE r.type = 'R' AND r.is_fixed_role = 0 AND r.name <> 'public'""",
}


def as_repository_connection(raw) -> Connection:
    """``raw`` as the connection repositories take, on the same session and transaction."""
    engine = create_engine("mssql+pyodbc://", creator=lambda: raw, poolclass=StaticPool)
    return Connection(engine.connect(), "mssql")


def _run(conn, path_or_sql) -> None:
    text = path_or_sql.read_text(encoding="utf-8-sig") if isinstance(path_or_sql, Path) else path_or_sql
    cur = conn.cursor()
    for batch in re.split(r"^\s*GO\s*$", text, flags=re.M | re.I):
        if batch.strip():
            cur.execute(batch)
            while cur.nextset():
                pass


def _schema(conn) -> dict[str, set]:
    cur = conn.cursor()
    return {k: {tuple(map(str, r)) for r in cur.execute(q).fetchall()} for k, q in SCHEMA_QUERIES.items()}


def _counts(conn, org: int | None = None) -> dict[str, int]:
    cur = conn.cursor()
    if org is not None:
        cur.execute("EXEC sp_set_session_context N'OrgId', ?", org)
    tables = [r[0] for r in cur.execute("SELECT name FROM sys.tables").fetchall()]
    return {t: cur.execute(f"SELECT COUNT(*) FROM dbo.[{t}]").fetchone()[0] for t in tables}


@pytest.fixture
def scratch_db(master_odbc_str):
    """Connect to a new database on which ``scripts`` ran; drop it afterwards.

    Automatic statistics are off: inside a migration's transaction they wait, until they
    time out, for schema locks the migration itself holds.
    """
    made = []

    def make(scripts):
        def prepare(template):
            raw = pyodbc.connect(connection_string(master_odbc_str, template), autocommit=True)
            try:
                raw.execute(f"ALTER DATABASE [{template}] SET AUTO_CREATE_STATISTICS OFF, AUTO_UPDATE_STATISTICS OFF")
                for script in scripts:
                    _run(raw, script)
            finally:
                raw.close()

        name = f"migration_{uuid.uuid4().hex[:8]}"
        create_copy(master_odbc_str, name, " ".join(script.name for script in scripts), prepare)
        conn = pyodbc.connect(connection_string(master_odbc_str, name), autocommit=True)
        made.append((name, conn))
        return conn

    yield make
    for name, conn in made:
        if not conn.closed:
            conn.close()  # SINGLE_USER takes 3 s to disconnect a session that is still open
        drop(master_odbc_str, name)


def test_migration_and_rollback_round_trip(scratch_db):
    old = scratch_db(V260)
    _run(old, LEGACY_ROWS)
    before_schema, before_counts = _schema(old), _counts(old)

    _run(old, MIG / "v2.6.0_to_v2.7.0_mssql.sql")

    cur = old.cursor()
    org, name = cur.execute("SELECT Organization_ID, Name FROM dbo.Organization").fetchone()
    assert name == "modelEAU"
    assert cur.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    roles = cur.execute(
        "SELECT m.Role, u.IsPlatformAdmin FROM dbo.Membership m JOIN dbo.UserAccount u "
        "ON u.UserAccount_ID = m.UserAccount_ID ORDER BY u.UserAccount_ID"
    ).fetchall()
    assert [tuple(r) for r in roles] == [("admin", True), ("member", False)]

    mine, theirs = _counts(old, org), _counts(old, org + 1)
    assert {t: n for t, n in mine.items() if t in before_counts and n != before_counts[t]} == {"SchemaVersion": 2}
    assert theirs["Site"] == theirs["Dataset"] == theirs["Observation"] == 0
    assert mine["Site"] > 0

    fresh = scratch_db(V270)
    assert _schema(old) == _schema(fresh)

    _run(old, MIG / "v2.6.0_to_v2.7.0_mssql_rollback.sql")
    assert _schema(old) == before_schema
    assert _counts(old) == before_counts


def test_rollback_refuses_once_a_second_organization_exists(scratch_db):
    db = scratch_db(V260)
    _run(db, MIG / "v2.6.0_to_v2.7.0_mssql.sql")
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Second');")

    with pytest.raises(pyodbc.Error, match="More than one organization"):
        _run(db, MIG / "v2.6.0_to_v2.7.0_mssql_rollback.sql")
    db.execute("SET NOEXEC OFF")  # left on by the refusal, so the rest of the script is skipped
    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.7.0"
