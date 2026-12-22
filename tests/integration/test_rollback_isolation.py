"""Each integration test starts from the same scratch database."""

from __future__ import annotations

from .conftest import rollback_only_connection


def _site_count(conn, name: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM [dbo].[Site] WHERE [Name] = ?", name).fetchone()[0]


def test_a_committed_write_does_not_outlive_its_session(integration_scratch_db):
    scratch_conn_str, _, org_id = integration_scratch_db
    name = "Rollback-Isolation-Site"

    with rollback_only_connection(scratch_conn_str, org_id) as conn:
        conn.cursor().insert("Site", {"Name": name})
        conn.commit()
        assert _site_count(conn, name) == 1

    with rollback_only_connection(scratch_conn_str, org_id) as conn:
        assert _site_count(conn, name) == 0


def test_rollback_returns_to_the_last_commit(integration_scratch_db):
    scratch_conn_str, _, org_id = integration_scratch_db

    with rollback_only_connection(scratch_conn_str, org_id) as conn:
        conn.cursor().insert("Site", {"Name": "Kept-Site"})
        conn.commit()
        conn.cursor().insert("Site", {"Name": "Undone-Site"})
        conn.rollback()
        assert _site_count(conn, "Kept-Site") == 1
        assert _site_count(conn, "Undone-Site") == 0
