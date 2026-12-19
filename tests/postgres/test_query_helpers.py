"""The dialect connection's portable statements, run on PostgreSQL as the application login."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("psycopg")

from api.dialect import NOW_UTC  # noqa: E402
from tools.schema_migrate.render import POSTGRES_APP_ROLE  # noqa: E402


@pytest.fixture
def conn(api_db, pg_owner, sites):
    """An application connection stamped with an organization and a user, plus a probe table."""
    name = f"Probe_{uuid.uuid4().hex[:8]}"
    pg_owner.execute(
        f'CREATE TABLE "dbo"."{name}" ("Probe_ID" int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,'
        ' "Name" varchar(50) NOT NULL, "Kind" int NULL, "Note" varchar(50) NULL, "At" timestamp(6) NULL)'
    )
    pg_owner.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON "dbo"."{name}" TO {POSTGRES_APP_ROLE}')
    connection = api_db.get_connection(next(iter(sites)), user_id=42)
    connection.probe = name
    yield connection
    connection.rollback()
    connection.close()
    pg_owner.execute(f'DROP TABLE "dbo"."{name}"')


def _rows(conn) -> list[tuple]:
    rows = conn.execute(f"SELECT [Name], [Kind], [Note] FROM [dbo].[{conn.probe}] ORDER BY [Probe_ID]").fetchall()
    return [tuple(row) for row in rows]


def test_insert_returns_the_generated_key(conn):
    cursor = conn.cursor()
    first = cursor.insert(conn.probe, {"Name": "a", "Kind": 1}, returning=["Probe_ID"]).fetchone()[0]
    second = cursor.insert(conn.probe, {"Name": "b", "Kind": None}, returning=["Probe_ID", "Name"]).fetchone()
    assert second[0] == first + 1 and second[1] == "b"


def test_insert_unless_exists_adds_one_row_however_often_it_runs(conn):
    cursor = conn.cursor()
    for _ in range(3):
        cursor.insert(conn.probe, {"Name": "a", "Kind": 7, "Note": None}, unless_exists=["Name", "Kind"])
    assert cursor.rowcount == 0
    cursor.insert(conn.probe, {"Name": "a", "Kind": 8, "Note": None}, unless_exists=["Name", "Kind"])
    assert cursor.rowcount == 1
    assert _rows(conn) == [("a", 7, None), ("a", 8, None)]


def test_update_matches_null_stamps_the_clock_and_applies_the_condition(conn):
    cursor = conn.cursor()
    cursor.insert(conn.probe, {"Name": "open", "Kind": 1})
    cursor.insert(conn.probe, {"Name": "kind two", "Kind": 2})
    cursor.insert(conn.probe, {"Name": "noted", "Kind": 1, "Note": "x"})

    stamped = cursor.update(
        conn.probe, {"At": NOW_UTC}, {"Note": None}, returning=["Name", "At"], condition="[Kind] < 2"
    ).fetchall()

    assert [row[0] for row in stamped] == ["open"]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs(stamped[0][1] - now) < timedelta(minutes=1)


def test_delete_returns_the_removed_rows(conn):
    cursor = conn.cursor()
    cursor.insert(conn.probe, {"Name": "a"})
    cursor.insert(conn.probe, {"Name": "b"})
    assert [tuple(r) for r in cursor.delete(conn.probe, {"Name": "a"}, returning=["Name"]).fetchall()] == [("a",)]
    assert _rows(conn) == [("b", None, None)]


def test_session_user_id_reads_the_stamped_user(conn):
    assert conn.execute(f"SELECT {conn.session_user_id}").fetchone()[0] == 42


def test_with_recursive_opens_a_recursive_query(conn):
    sql = (
        f"{conn.with_recursive} [n] ([i]) AS (SELECT 1 UNION ALL SELECT [i] + 1 FROM [n] WHERE [i] < ?)"
        " SELECT COUNT(*) FROM [n]"
    )
    assert conn.execute(sql, 5).fetchone()[0] == 5


@pytest.mark.parametrize("table_name", ["Membership", "Organization"])
def test_the_application_role_can_lock_the_tables_it_checks(conn, table_name):
    reference = conn.locked(table_name)
    conn.execute(f"SELECT COUNT(*) FROM {reference}").fetchone()
    held = conn.execute(
        "SELECT [mode] FROM [pg_locks] WHERE [pid] = pg_backend_pid() AND [relation] = CAST(? AS regclass)",
        f'"dbo"."{table_name}"',
    ).fetchall()
    assert ("ShareRowExclusiveLock",) in [tuple(row) for row in held]


def test_select_for_update_locks_only_the_rows_it_reads(conn):
    cursor = conn.cursor()
    cursor.insert(conn.probe, {"Name": "a", "Kind": 1})
    cursor.insert(conn.probe, {"Name": "b", "Kind": 2})

    row = cursor.select_for_update(conn.probe, ["Kind"], {"Name": "a"}).fetchone()

    assert row[0] == 1
    held = conn.execute(
        "SELECT [mode] FROM [pg_locks] WHERE [pid] = pg_backend_pid() AND [relation] = CAST(? AS regclass)",
        f'"dbo"."{conn.probe}"',
    ).fetchall()
    modes = {r[0] for r in held}
    assert "RowShareLock" in modes
    assert not modes & {"ShareLock", "ShareRowExclusiveLock", "ExclusiveLock", "AccessExclusiveLock"}


def test_a_staging_table_is_replaced_when_created_again(conn):
    stage = conn.create_staging_table("probe_stage", {"At": "timestamp", "V": "float", "N": "int"})
    conn.cursor().executemany(
        f"INSERT INTO {stage} ([At], [V], [N]) VALUES (?, ?, ?)", [(datetime(2026, 1, 1), 1.5, 3)]
    )
    assert conn.execute(f"SELECT [V], [N] FROM {stage}").fetchall()[0][0] == 1.5

    again = conn.create_staging_table("probe_stage", {"At": "timestamp", "V": "float", "N": "int"})
    assert conn.execute(f"SELECT COUNT(*) FROM {again}").fetchone()[0] == 0
