"""The API's connection layer on PostgreSQL: T-SQL-quoted text, tenancy stamp, pool reset, savepoints, errors."""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("psycopg")

from api import database  # noqa: E402
from api.config import settings  # noqa: E402
from api.dialect import DatabaseError, IntegrityViolation  # noqa: E402


@pytest.fixture
def api_db(pg_scratch, monkeypatch):
    """Point ``api.database`` at the scratch database as the application login."""
    for attr, value in {
        "db_platform": "postgres",
        "db_host": pg_scratch["host"],
        "db_port": pg_scratch["port"],
        "db_name": pg_scratch["dbname"],
        "db_user": pg_scratch["user"],
        "db_password": pg_scratch["password"],
    }.items():
        monkeypatch.setattr(settings, attr, value)
    monkeypatch.setattr(database, "_engine", None)
    yield database
    if database._engine is not None:
        database._engine.dispose()


@pytest.fixture
def sites(pg_owner):
    """One site in each of two organizations: ``{org_id: site_name}``."""
    tag = uuid.uuid4().hex[:8]
    out: dict[int, str] = {}
    for key in ("a", "b"):
        org_id = pg_owner.execute(
            'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"', (f"cl-{key}-{tag}",)
        ).fetchone()[0]
        name = f"site-{key}-{tag}"
        pg_owner.execute('INSERT INTO "dbo"."Site" ("Name", "OrgId") VALUES (%s, %s)', (name, org_id))
        out[org_id] = name
    yield out
    pg_owner.execute('DELETE FROM "dbo"."Site" WHERE "OrgId" = ANY(%s)', (list(out),))
    pg_owner.execute('DELETE FROM "dbo"."Organization" WHERE "Organization_ID" = ANY(%s)', (list(out),))


def _site_names(conn) -> list[str]:
    rows = conn.execute("SELECT s.[Name] FROM [dbo].[Site] s WHERE s.[Name] LIKE ? ORDER BY s.[Name]", "site-%").fetchall()
    return [row[0] for row in rows]


def test_a_stamped_checkout_sees_only_its_organization(api_db, sites):
    for org_id, name in sites.items():
        conn = api_db.get_connection(org_id)
        try:
            assert _site_names(conn) == [name]
        finally:
            conn.close()


def test_a_connection_returned_to_the_pool_carries_no_stamp(api_db, sites):
    org_id = next(iter(sites))
    conn = api_db.get_connection(org_id, user_id=7)
    pid = conn.execute("SELECT pg_backend_pid()").fetchone()[0]
    conn.close()

    reused = api_db.get_connection()
    try:
        assert reused.execute("SELECT pg_backend_pid()").fetchone()[0] == pid
        stamp = reused.execute("SELECT current_setting(?, true), current_setting(?, true)", "app.org_id", "app.user_id")
        assert tuple(stamp.fetchone()) in {(None, None), ("", "")}
        assert _site_names(reused) == []
    finally:
        reused.close()


def test_the_organization_cannot_be_restamped(api_db, sites):
    first, second = list(sites)
    conn = api_db.get_connection(first)
    try:
        with pytest.raises(RuntimeError, match="app.org_id is already set"):
            api_db.stamp_org(conn, second)
        assert _site_names(conn) == [sites[first]]
    finally:
        conn.close()


def test_the_stamp_survives_a_rolled_back_unit_of_work(api_db, sites):
    org_id = next(iter(sites))
    conn = api_db.get_connection(org_id)
    try:
        conn.rollback()
        assert _site_names(conn) == [sites[org_id]]
    finally:
        conn.close()


def test_a_savepoint_undoes_only_its_own_block(api_db, sites, pg_owner):
    org_id = next(iter(sites))
    tag = uuid.uuid4().hex[:8]
    conn = api_db.get_connection(org_id)
    try:
        conn.execute("INSERT INTO [dbo].[Site] ([Name]) VALUES (?)", f"kept-{tag}")
        with pytest.raises(ZeroDivisionError):
            with api_db.savepoint(conn):
                conn.execute("INSERT INTO [dbo].[Site] ([Name]) VALUES (?)", f"undone-{tag}")
                raise ZeroDivisionError
        conn.commit()
    finally:
        conn.close()
    names = {
        row[0]
        for row in pg_owner.execute('SELECT "Name" FROM "dbo"."Site" WHERE "Name" LIKE %s', (f"%-{tag}",)).fetchall()
    }
    pg_owner.execute('DELETE FROM "dbo"."Site" WHERE "Name" LIKE %s', (f"%-{tag}",))
    assert names == {f"kept-{tag}"}


_CONSTRAINED = (
    "CREATE TEMP TABLE [p] ([id] int PRIMARY KEY);"
    "CREATE TEMP TABLE [t] ([u] int NOT NULL CONSTRAINT [uq_t_u] UNIQUE,"
    " [p] int CONSTRAINT [fk_t_p] REFERENCES [p] ([id]), [c] int CONSTRAINT [ck_t_c] CHECK ([c] > 0));"
    "INSERT INTO [p] VALUES (1); INSERT INTO [t] ([u]) VALUES (1)"
)


@pytest.mark.parametrize(
    ("statement", "kind", "constraint"),
    [
        ("INSERT INTO [t] ([u]) VALUES (1)", "unique", "uq_t_u"),
        ("INSERT INTO [t] ([u], [p]) VALUES (2, 9)", "foreign_key", "fk_t_p"),
        ("INSERT INTO [t] ([u], [c]) VALUES (3, -1)", "check", "ck_t_c"),
        ("INSERT INTO [t] ([u]) VALUES (NULL)", "not_null", None),
    ],
)
def test_integrity_violations_are_classified(api_db, statement, kind, constraint):
    conn = api_db.get_connection()
    try:
        conn.execute(_CONSTRAINED)
        with pytest.raises(IntegrityViolation) as raised:
            conn.execute(statement)
        assert (raised.value.kind, raised.value.constraint) == (kind, constraint)
    finally:
        conn.rollback()
        conn.close()


def test_other_errors_are_database_errors(api_db):
    conn = api_db.get_connection()
    try:
        with pytest.raises(DatabaseError) as raised:
            conn.execute("SELECT 1 / 0")
        assert not isinstance(raised.value, IntegrityViolation)
        assert "division by zero" in str(raised.value)
    finally:
        conn.rollback()
        conn.close()
