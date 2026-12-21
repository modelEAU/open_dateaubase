"""Tenancy and access-policy tests for /api/v1/admin/tables against SQL Server."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pyodbc
import pytest
import yaml
from fastapi.testclient import TestClient

from api import database
from api.config import settings
from api.main import app
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships
from tests.tenancy.test_migration import _run

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAFE_DB_RE = re.compile(r"^(test_|scratch_|records_|migration_)[A-Za-z0-9_]+$")

BLOCKED_TABLES = (
    "Organization",
    "Membership",
    "CampaignMembership",
    "ServiceToken",
    "Invite",
    "UserAccount",
    "AuditLog",
    "SchemaVersion",
)


def _dispose_api_engine() -> None:
    if database._engine is not None:
        database._engine.dispose()
        database._engine = None


@pytest.fixture(scope="module")
def odbc_str():
    """Ensure tenancy tests in this module always run against an ephemeral scratch DB."""
    if not settings.db_host:
        pytest.skip("DB_HOST not configured")

    if _SAFE_DB_RE.match(settings.db_name or ""):
        conn_str = database._build_odbc_str()
        try:
            pyodbc.connect(conn_str, timeout=3).close()
        except pyodbc.Error as exc:
            pytest.skip(f"SQL Server unreachable: {exc}")
        yield conn_str
        return

    master_str = re.sub(r"DATABASE=[^;]*;", "DATABASE=master;", database._build_odbc_str(), flags=re.IGNORECASE)
    try:
        master = pyodbc.connect(master_str, autocommit=True, timeout=3)
    except pyodbc.Error as exc:
        pytest.skip(f"SQL Server unreachable: {exc}")

    scratch_name = f"scratch_admin_browse_{uuid.uuid4().hex[:8]}"
    assert _SAFE_DB_RE.match(scratch_name)
    original_db_name = settings.db_name
    created = False
    try:
        master.execute(f"CREATE DATABASE [{scratch_name}]")
        created = True
        scratch_conn_str = re.sub(
            r"DATABASE=[^;]*;", f"DATABASE={scratch_name};", master_str, flags=re.IGNORECASE
        )
        version = yaml.safe_load((_REPO_ROOT / "schema_dictionary" / "version.yaml").read_text(encoding="utf-8"))["schema_version"]
        conn = pyodbc.connect(scratch_conn_str, autocommit=True)
        try:
            for part in ("create", "seed", "security"):
                script = _REPO_ROOT / "sql_generation_scripts" / f"v{version}_{part}_mssql.sql"
                _run(conn, script)
        finally:
            conn.close()

        _dispose_api_engine()
        settings.db_name = scratch_name
        yield scratch_conn_str
    finally:
        _dispose_api_engine()
        settings.db_name = original_db_name
        try:
            if created:
                master.execute(f"ALTER DATABASE [{scratch_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                master.execute(f"DROP DATABASE [{scratch_name}]")
        finally:
            master.close()


def _create_channel(org_id: int, tag: str) -> int:
    conn = database.get_connection(org_id)
    try:
        cur = conn.cursor()
        das_id = cur.execute(
            "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
            f"das-{tag}",
        ).fetchone()[0]
        iface_id = cur.execute(
            "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) "
            "OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
            das_id,
            f"iface-{tag}",
        ).fetchone()[0]
        stream_id = cur.execute(
            "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (1)"
        ).fetchone()[0]
        cur.execute(
            "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID) VALUES (?, ?, ?, 1)",
            stream_id,
            iface_id,
            f"tag-{tag}",
        )
        conn.commit()
        return int(stream_id)
    finally:
        conn.close()


@pytest.fixture
def browse_world(odbc_str, two_orgs):
    """Two orgs with Sites, Channels, org users (admin/member/guest), and a service token."""
    tag = uuid.uuid4().hex[:8]
    (org_a, site_a), (org_b, site_b) = two_orgs["a"], two_orgs["b"]

    channel_a = _create_channel(org_a, f"a-{tag}")
    channel_b = _create_channel(org_b, f"b-{tag}")

    raw = pyodbc.connect(odbc_str, autocommit=True)
    users = {}
    for key, org_id, role in [
        ("admin_a", org_a, "admin"),
        ("member_a", org_a, "member"),
        ("guest_a", org_a, "guest"),
        ("admin_b", org_b, "admin"),
    ]:
        email = f"{key}-{tag}@browse.test"
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) "
            "OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, '')",
            email,
            key,
            "Test",
        ).fetchone()[0]
        add_login(raw, user_id, org_id, role, key, "Test", email)
        users[key] = {"Authorization": f"Bearer {TOKENS._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)}", "id": user_id}

    with TestClient(app) as client:
        tok_resp = client.post(
            "/api/v1/org/service-tokens",
            json={"label": f"browse-svc-{tag}"},
            headers={"Authorization": users["admin_a"]["Authorization"]},
        )
        assert tok_resp.status_code == 201, tok_resp.text
        service_token_header = {"Authorization": f"Bearer {tok_resp.json()['token']}"}

    yield {
        "org_a": org_a,
        "org_b": org_b,
        "site_a": site_a,
        "site_b": site_b,
        "channel_a": channel_a,
        "channel_b": channel_b,
        "admin_a": {"Authorization": users["admin_a"]["Authorization"]},
        "member_a": {"Authorization": users["member_a"]["Authorization"]},
        "guest_a": {"Authorization": users["guest_a"]["Authorization"]},
        "admin_b": {"Authorization": users["admin_b"]["Authorization"]},
        "service_token": service_token_header,
    }

    for org_id in (org_a, org_b):
        conn = database.get_connection(org_id)
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM dbo.Channel")
            cur.execute("DELETE FROM dbo.Stream")
            cur.execute("DELETE FROM dbo.SignalInterface")
            cur.execute("DELETE FROM dbo.DataAcquisitionSystem")
            cur.execute("DELETE FROM dbo.AuditLog")
            conn.commit()
        finally:
            conn.close()

    raw.execute("DELETE FROM dbo.ServiceToken WHERE Organization_ID = ?", org_a)
    user_ids = [u["id"] for u in users.values()]
    remove_memberships(raw, user_ids=user_ids)
    marks = ", ".join("?" * len(user_ids))
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({marks})", *user_ids)
    raw.close()


def test_org_admin_can_list_tables_and_sees_rls_scoped_rows_only(browse_world):
    with TestClient(app) as client:
        listed = client.get("/api/v1/admin/tables", headers=browse_world["admin_a"])
        assert listed.status_code == 200, listed.text
        table_names = {entry["name"] for entry in listed.json()}
        assert {"Site", "Channel", "Parameter"} <= table_names
        assert table_names.isdisjoint(BLOCKED_TABLES)

        sites_a = client.get("/api/v1/admin/tables/Site", headers=browse_world["admin_a"])
        assert sites_a.status_code == 200, sites_a.text
        site_ids_a = {row["Site_ID"] for row in sites_a.json()["rows"]}
        assert browse_world["site_a"] in site_ids_a
        assert browse_world["site_b"] not in site_ids_a
        assert all(row["OrgId"] == browse_world["org_a"] for row in sites_a.json()["rows"])

        channels_a = client.get("/api/v1/admin/tables/Channel", headers=browse_world["admin_a"])
        assert channels_a.status_code == 200, channels_a.text
        channel_ids_a = {row["Stream_ID"] for row in channels_a.json()["rows"]}
        assert browse_world["channel_a"] in channel_ids_a
        assert browse_world["channel_b"] not in channel_ids_a
        assert all(row["OrgId"] == browse_world["org_a"] for row in channels_a.json()["rows"])

        sites_b = client.get("/api/v1/admin/tables/Site", headers=browse_world["admin_b"])
        assert sites_b.status_code == 200, sites_b.text
        site_ids_b = {row["Site_ID"] for row in sites_b.json()["rows"]}
        assert browse_world["site_b"] in site_ids_b
        assert browse_world["site_a"] not in site_ids_b


@pytest.mark.parametrize("actor", ["member_a", "guest_a", "service_token"])
def test_non_admin_callers_are_forbidden_from_admin_tables(browse_world, actor):
    headers = browse_world[actor]
    with TestClient(app) as client:
        assert client.get("/api/v1/admin/tables", headers=headers).status_code == 403
        assert client.get("/api/v1/admin/tables/Site", headers=headers).status_code == 403
        assert client.get("/api/v1/admin/tables/Organization", headers=headers).status_code == 403


@pytest.mark.parametrize("blocked_table", BLOCKED_TABLES)
def test_org_admin_cannot_browse_blocked_tables(browse_world, blocked_table):
    with TestClient(app) as client:
        resp = client.get(f"/api/v1/admin/tables/{blocked_table}", headers=browse_world["admin_a"])
        assert resp.status_code in (403, 404)
