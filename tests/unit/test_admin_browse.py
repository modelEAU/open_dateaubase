"""Unit checks for the read-only table browser helpers and allow-list policy."""

from __future__ import annotations

import datetime
import re
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.dependencies import require_org_admin
from api.v1.endpoints.admin_browse import (
    ALLOWED_TABLES,
    _RLS_DOMAIN_TABLES,
    _SHARED_VOCAB_TABLES,
    _browsable_tables,
    _cell,
    read_table,
    router as admin_browse_router,
)
from api.v1.endpoints.auth import get_current_user

REPO_ROOT = Path(__file__).resolve().parents[2]

BLOCKED_TABLES = frozenset(
    {
        "Organization",
        "Membership",
        "CampaignMembership",
        "ServiceToken",
        "Invite",
        "UserAccount",
        "AuditLog",
        "SchemaVersion",
    }
)


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, *_args, **_kwargs):
        return self

    def fetchall(self):
        return self._rows


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return _FakeCursor(self._rows)


class _ExplodingConn:
    def cursor(self):
        raise AssertionError("DB should not be queried for non-allowlisted tables")


def test_browsable_tables_keeps_only_allowlisted_tables():
    conn = _FakeConn(
        [
            ("AuditLog",),
            ("CampaignMembership",),
            ("Equipment",),
            ("Invite",),
            ("Membership",),
            ("Organization",),
            ("Parameter",),
            ("SchemaVersion",),
            ("ServiceToken",),
            ("Site",),
            ("UnexpectedTable",),
            ("UserAccount",),
        ]
    )
    assert _browsable_tables(conn) == ["Equipment", "Parameter", "Site"]


def test_allowlist_partitions_are_disjoint_and_exclude_sensitive_tables():
    assert _RLS_DOMAIN_TABLES.isdisjoint(_SHARED_VOCAB_TABLES)
    assert ALLOWED_TABLES == _RLS_DOMAIN_TABLES | _SHARED_VOCAB_TABLES
    assert len(_RLS_DOMAIN_TABLES) == 56
    assert len(_SHARED_VOCAB_TABLES) == 29
    assert len(ALLOWED_TABLES) == 85
    assert ALLOWED_TABLES.isdisjoint(BLOCKED_TABLES)


def test_allowlist_matches_current_schema_and_rls_scripts():
    version = yaml.safe_load((REPO_ROOT / "schema_dictionary" / "version.yaml").read_text(encoding="utf-8"))["schema_version"]
    create_sql = (REPO_ROOT / "sql_generation_scripts" / f"v{version}_create_mssql.sql").read_text(encoding="utf-8")
    security_sql = (REPO_ROOT / "sql_generation_scripts" / f"v{version}_security_mssql.sql").read_text(encoding="utf-8")

    created_tables = set(re.findall(r"CREATE TABLE \[dbo\]\.\[([^\]]+)\]", create_sql))
    rls_tables = set(re.findall(r"ADD FILTER PREDICATE .*? ON dbo\.\[([^\]]+)\]", security_sql))

    assert BLOCKED_TABLES <= created_tables
    assert ALLOWED_TABLES <= created_tables
    assert ALLOWED_TABLES.isdisjoint(BLOCKED_TABLES)
    assert created_tables - ALLOWED_TABLES == BLOCKED_TABLES

    # Every allow-listed table must be either RLS-covered or explicitly in _SHARED_VOCAB_TABLES.
    assert _RLS_DOMAIN_TABLES <= rls_tables
    assert _SHARED_VOCAB_TABLES.isdisjoint(rls_tables)
    for table in ALLOWED_TABLES:
        assert table in rls_tables or table in _SHARED_VOCAB_TABLES


def test_read_table_rejects_blocked_and_unknown_tables_without_querying_db():
    for table in (*sorted(BLOCKED_TABLES), "NotATable", "Site]; DROP TABLE Site; --"):
        with pytest.raises(HTTPException) as exc_info:
            read_table(table=table, conn=_ExplodingConn())
        assert exc_info.value.status_code == 404


def test_admin_browse_routes_require_org_admin():
    assert any(dep.dependency is require_org_admin for dep in admin_browse_router.dependencies)
    prev_user = app.dependency_overrides.get(get_current_user)
    prev_db = app.dependency_overrides.get(get_db)
    try:
        app.dependency_overrides[get_current_user] = lambda: {
            "user_id": 1,
            "org_id": 1,
            "role": "member",
            "is_platform_admin": False,
        }
        with TestClient(app) as client:
            assert client.get("/api/v1/admin/tables").status_code == 403
            assert client.get("/api/v1/admin/tables/Site").status_code == 403

        app.dependency_overrides[get_current_user] = lambda: {
            "user_id": 1,
            "org_id": 1,
            "role": "admin",
            "is_platform_admin": False,
        }
        app.dependency_overrides[get_db] = lambda: _ExplodingConn()
        with TestClient(app) as client:
            assert client.get("/api/v1/admin/tables/Organization").status_code == 404
    finally:
        if prev_user is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = prev_user
        if prev_db is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev_db


def test_cell_serializes_non_json_types():
    assert _cell(datetime.date(2026, 6, 26)) == "2026-06-26"
    assert _cell(Decimal("1.5")) == 1.5
    assert _cell(b"abc") == "<3 bytes>"
    assert _cell("plain") == "plain"
    assert _cell(None) is None
