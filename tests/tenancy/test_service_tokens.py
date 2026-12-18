"""Per-organization service tokens through the API, against the real database."""

from __future__ import annotations

import uuid

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)


@pytest.fixture
def admin(odbc_str, two_orgs):
    """An admin of org ``a``; tokens, audit rows and the account are cleaned up afterwards."""
    raw = pyodbc.connect(odbc_str, autocommit=True)
    email = f"token-admin-{uuid.uuid4().hex[:8]}@tokens.test"
    user_id = raw.execute(
        "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, '')",
        email,
        "Token",
        "Admin",
    ).fetchone()[0]
    org_a = two_orgs["a"][0]
    add_login(raw, user_id, org_a, "admin", "Token", "Admin", email)
    yield {"Authorization": f"Bearer {TOKENS._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_a)}"}
    conn = database.get_connection(org_a)
    conn.cursor().execute("DELETE FROM dbo.AuditLog")
    conn.commit()
    conn.close()
    raw.execute("DELETE FROM dbo.ServiceToken WHERE Organization_ID = ?", org_a)
    remove_memberships(raw, user_ids=[user_id])
    raw.execute("DELETE FROM dbo.UserAccount WHERE UserAccount_ID = ?", user_id)
    raw.close()


def _audit_actions(org_id: int) -> list[str]:
    conn = database.get_connection(org_id)
    try:
        return [r[0] for r in conn.cursor().execute("SELECT Action FROM dbo.AuditLog").fetchall()]
    finally:
        conn.close()


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_token_is_confined_to_its_organization(two_orgs, admin):
    (_, site_a), (_, site_b) = two_orgs["a"], two_orgs["b"]
    with TestClient(app) as client:
        created = client.post("/api/v1/org/service-tokens", json={"label": "importer"}, headers=admin)
        assert created.status_code == 201, created.text
        token = _bearer(created.json()["token"])

        assert client.get(f"/api/v1/sites/{site_a}", headers=token).status_code == 200
        assert client.get(f"/api/v1/sites/{site_b}", headers=token).status_code == 404
        assert client.patch(f"/api/v1/sites/{site_b}", json={"name": "x"}, headers=token).status_code == 404
        assert client.get("/api/v1/auth/me", headers=token).json()["role"] == "member"

        listed = client.get("/api/v1/org/service-tokens", headers=admin).json()
        assert [t["label"] for t in listed] == ["importer"]
        assert "token" not in listed[0]


def test_revoked_token_is_rejected(two_orgs, admin):
    org_a = two_orgs["a"][0]
    with TestClient(app) as client:
        created = client.post("/api/v1/org/service-tokens", json={"label": "script"}, headers=admin).json()
        token = _bearer(created["token"])
        assert client.get("/api/v1/sites", headers=token).status_code == 200

        resp = client.delete(f"/api/v1/org/service-tokens/{created['service_token_id']}", headers=admin)
        assert resp.status_code == 204

        assert client.get("/api/v1/sites", headers=token).status_code == 401
    assert {"SERVICE_TOKEN_CREATE", "SERVICE_TOKEN_REVOKE"} <= set(_audit_actions(org_a))


def test_token_cannot_manage_the_organization(two_orgs, admin):
    with TestClient(app) as client:
        token = _bearer(client.post("/api/v1/org/service-tokens", json={"label": "x"}, headers=admin).json()["token"])

        assert client.post("/api/v1/auth/invites", json={"role": "member"}, headers=token).status_code == 403
        assert client.post("/api/v1/org/service-tokens", json={"label": "y"}, headers=token).status_code == 403


def test_another_organization_cannot_revoke_the_token(two_orgs, admin, odbc_str):
    org_b = two_orgs["b"][0]
    raw = pyodbc.connect(odbc_str, autocommit=True)
    email = f"other-admin-{uuid.uuid4().hex[:8]}@tokens.test"
    other = raw.execute(
        "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, '')",
        email,
        "Other",
        "Admin",
    ).fetchone()[0]
    add_login(raw, other, org_b, "admin", "Other", "Admin", email)
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/org/service-tokens", json={"label": "a"}, headers=admin).json()
            other_admin = _bearer(TOKENS._generate_token({"user_id": other, "email": email, "token_version": 0}, org_b))

            resp = client.delete(f"/api/v1/org/service-tokens/{created['service_token_id']}", headers=other_admin)
            assert resp.status_code == 404
            assert client.get("/api/v1/sites", headers=_bearer(created["token"])).status_code == 200
    finally:
        remove_memberships(raw, user_ids=[other])
        raw.execute("DELETE FROM dbo.UserAccount WHERE UserAccount_ID = ?", other)
        raw.close()
