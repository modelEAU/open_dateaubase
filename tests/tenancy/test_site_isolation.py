"""Row-level security keeps each organization's Sites to itself."""

from __future__ import annotations

import pyodbc
import pytest

from api import database
from api.dialect import DatabaseError


def _site_ids(conn) -> set[int]:
    return {r[0] for r in conn.cursor().execute("SELECT Site_ID FROM dbo.Site").fetchall()}


def test_org_cannot_read_update_delete_or_insert_other_org_sites(two_orgs):
    (org_a, site_a), (org_b, site_b) = two_orgs["a"], two_orgs["b"]
    conn = database.get_connection(org_a)
    try:
        cur = conn.cursor()
        seen = _site_ids(conn)
        assert site_a in seen and site_b not in seen

        assert cur.execute("UPDATE dbo.Site SET Name = 'x' WHERE Site_ID = ?", site_b).rowcount == 0
        assert cur.execute("DELETE FROM dbo.Site WHERE Site_ID = ?", site_b).rowcount == 0

        with pytest.raises(DatabaseError):
            cur.execute("INSERT INTO dbo.Site (Name, OrgId) VALUES ('intruder', ?)", org_b)
        conn.rollback()
        with pytest.raises(DatabaseError):
            cur.execute("UPDATE dbo.Site SET OrgId = ? WHERE Site_ID = ?", org_b, site_a)
        conn.rollback()

        new_org = cur.execute(
            "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.OrgId VALUES ('own')"
        ).fetchone()[0]
        assert new_org == org_a
        conn.rollback()
    finally:
        conn.close()


def test_pooled_connection_reused_across_orgs_sees_only_current_org(two_orgs):
    (org_a, site_a), (org_b, site_b) = two_orgs["a"], two_orgs["b"]
    database.get_engine().dispose()

    conn = database.get_connection(org_a)
    spid = conn.cursor().execute("SELECT @@SPID").fetchone()[0]
    assert site_a in _site_ids(conn) and site_b not in _site_ids(conn)
    conn.close()

    conn = database.get_connection(org_b)
    assert conn.cursor().execute("SELECT @@SPID").fetchone()[0] == spid
    assert site_b in _site_ids(conn) and site_a not in _site_ids(conn)
    conn.close()

    conn = database.get_connection(None)
    assert conn.cursor().execute("SELECT @@SPID").fetchone()[0] == spid
    assert _site_ids(conn) == set()
    conn.close()


def test_stamp_cannot_change_mid_request(two_orgs):
    (org_a, _), (org_b, _) = two_orgs["a"], two_orgs["b"]
    conn = database.get_connection(org_a)
    try:
        with pytest.raises(DatabaseError):
            conn.cursor().execute("EXEC sp_set_session_context N'OrgId', ?", org_b)
        with pytest.raises(DatabaseError):
            conn.cursor().execute("EXEC sp_set_session_context N'OrgId', NULL")
        with pytest.raises(DatabaseError):
            conn.cursor().execute("EXEC sys.sp_reset_connection")
        assert conn.cursor().execute(
            "SELECT CAST(SESSION_CONTEXT(N'OrgId') AS int)"
        ).fetchone()[0] == org_a
    finally:
        conn.close()


def test_raw_pyodbc_reconnect_comes_back_unstamped(odbc_str):
    conn = pyodbc.connect(odbc_str)
    conn.cursor().execute("EXEC sp_set_session_context N'OrgId', 1, @read_only = 1")
    conn.close()

    conn = pyodbc.connect(odbc_str)
    try:
        assert conn.cursor().execute("SELECT CAST(SESSION_CONTEXT(N'OrgId') AS int)").fetchone()[0] is None
    finally:
        conn.close()
