"""Invites and organization creation through the API, against the real database."""

from __future__ import annotations

import uuid

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.services.auth_service import AuthService, hash_token
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override

PASSWORD = "correct-horse-battery"
TOKENS = AuthService(None)


@pytest.fixture
def raw(odbc_str):
    conn = pyodbc.connect(odbc_str, autocommit=True)
    yield conn
    conn.close()


@pytest.fixture
def people(raw):
    """Accounts created by a test, by e-mail; cleaned up with their orgs afterwards."""
    tag = uuid.uuid4().hex[:8]
    orgs: list[int] = []

    def account(name: str, *, platform_admin: bool = False) -> tuple[int, str]:
        email = f"{name}-{tag}@invites.test"
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash, IsPlatformAdmin) "
            "OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, ?, ?)",
            email,
            name.title(),
            "Test",
            TOKENS._hash_password(PASSWORD),
            int(platform_admin),
        ).fetchone()[0]
        return user_id, email

    def org(admin_id: int | None = None) -> int:
        org_id = raw.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"invites-{uuid.uuid4().hex[:8]}",
        ).fetchone()[0]
        orgs.append(org_id)
        if admin_id is not None:
            add_login(raw, admin_id, org_id, "admin", "Admin", "Test", raw.execute(
                "SELECT Email FROM dbo.UserAccount WHERE UserAccount_ID = ?", admin_id
            ).fetchone()[0])
        return org_id

    ns = type("People", (), {"account": staticmethod(account), "org": staticmethod(org), "tag": tag, "orgs": orgs})
    yield ns

    accounts = f"%-{tag}@invites.test"
    named = raw.execute("SELECT Organization_ID FROM dbo.Organization WHERE Name LIKE ?", f"%{tag}%").fetchall()
    for org_id in set(orgs) | {r[0] for r in named}:
        remove_memberships(raw, org_id=org_id)
        conn = database.get_connection(org_id)
        cur = conn.cursor()
        for table in ("AuditLog", "Person"):
            cur.execute(f"DELETE FROM dbo.[{table}]")
        conn.commit()
        conn.close()
        raw.execute("DELETE FROM dbo.Invite WHERE Organization_ID = ?", org_id)
        raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.execute("DELETE FROM dbo.UserAccount WHERE Email LIKE ?", accounts)


def _auth(user_id: int, email: str, org_id: int | None) -> dict:
    return {"Authorization": f"Bearer {TOKENS._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)}"}


def _audit_actions(org_id: int) -> list[str]:
    conn = database.get_connection(org_id)
    try:
        return [r[0] for r in conn.cursor().execute("SELECT Action FROM dbo.AuditLog").fetchall()]
    finally:
        conn.close()


def _invite(client, admin: tuple[int, str], org_id: int, role: str = "member") -> str:
    resp = client.post("/api/v1/auth/invites", json={"role": role}, headers=_auth(admin[0], admin[1], org_id))
    assert resp.status_code == 201, resp.text
    return resp.json()["token"]


def test_invite_creates_an_account_once(people, raw):
    admin = people.account("admin")
    org_id = people.org(admin[0])
    email = f"newbie-{people.tag}@invites.test"
    with TestClient(app) as client:
        token = _invite(client, admin, org_id)
        body = {"token": token, "email": email, "first_name": "New", "last_name": "Bie", "password": PASSWORD}

        accepted = client.post("/api/v1/auth/invites/accept", json=body)
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["org_id"] == org_id
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {accepted.json()['access_token']}"})
        assert me.json()["role"] == "member"

        assert client.post("/api/v1/auth/invites/accept", json=body).status_code == 400
    assert raw.execute("SELECT COUNT(*) FROM dbo.UserAccount WHERE Email = ?", email).fetchone()[0] == 1
    assert {"INVITE_CREATE", "INVITE_ACCEPT"} <= set(_audit_actions(org_id))


def test_expired_invite_is_rejected(people, raw):
    admin = people.account("admin")
    org_id = people.org(admin[0])
    raw.execute(
        "INSERT INTO dbo.Invite (Organization_ID, Role, TokenHash, ExpiresAt, CreatedByAccount_ID) "
        "VALUES (?, 'member', ?, DATEADD(minute, -1, SYSUTCDATETIME()), ?)",
        org_id,
        hash_token("stale"),
        admin[0],
    )
    body = {"token": "stale", "email": f"late-{people.tag}@invites.test", "first_name": "Late", "last_name": "Comer", "password": PASSWORD}
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/invites/accept", json=body).status_code == 400


def test_existing_user_joins_without_a_second_account(people, raw):
    admin = people.account("admin")
    org_id = people.org(admin[0])
    user_id, email = people.account("veteran")
    with TestClient(app) as client:
        token = _invite(client, admin, org_id, role="guest")
        wrong = client.post("/api/v1/auth/invites/accept", json={"token": token, "email": email, "password": "wrong-password"})
        assert wrong.status_code == 401
        resp = client.post("/api/v1/auth/invites/accept", json={"token": token, "email": email, "password": PASSWORD})
        assert resp.status_code == 200, resp.text
    assert raw.execute("SELECT COUNT(*) FROM dbo.UserAccount WHERE Email = ?", email).fetchone()[0] == 1
    role = raw.execute(
        "SELECT Role FROM dbo.Membership WHERE UserAccount_ID = ? AND Organization_ID = ?", user_id, org_id
    ).fetchone()[0]
    assert role == "guest"


def test_member_cannot_invite(people, raw):
    admin = people.account("admin")
    org_id = people.org(admin[0])
    member = people.account("member")
    add_login(raw, member[0], org_id, "member", "Member", "Test", member[1])
    with TestClient(app) as client:
        resp = client.post("/api/v1/auth/invites", json={"role": "member"}, headers=_auth(member[0], member[1], org_id))
    assert resp.status_code == 403


def test_platform_admin_creates_an_org_and_its_first_admin(people, raw):
    root = people.account("root", platform_admin=True)
    admin = people.account("founder")
    name = f"neworg-{people.tag}"
    with TestClient(app) as client:
        assert client.post("/api/v1/orgs", json={"name": name}, headers=_auth(admin[0], admin[1], None)).status_code == 403
        resp = client.post("/api/v1/orgs", json={"name": name}, headers=_auth(root[0], root[1], None))
        assert resp.status_code == 201, resp.text
        org_id = resp.json()["org_id"]
        people.orgs.append(org_id)
        assert resp.json()["invite"]["role"] == "admin"

        joined = client.post(
            "/api/v1/auth/invites/accept",
            json={"token": resp.json()["invite"]["token"], "email": admin[1], "password": PASSWORD},
        )
        assert joined.status_code == 200, joined.text
    assert {"ORG_CREATE", "INVITE_ACCEPT"} <= set(_audit_actions(org_id))
    role = raw.execute(
        "SELECT Role FROM dbo.Membership WHERE UserAccount_ID = ? AND Organization_ID = ?", admin[0], org_id
    ).fetchone()[0]
    assert role == "admin"


def test_org_admin_cannot_write_shared_vocabulary(people):
    admin = people.account("admin")
    org_id = people.org(admin[0])
    with TestClient(app) as client:
        assert client.get("/api/v1/quality-codes", headers=_auth(admin[0], admin[1], org_id)).status_code == 200
        resp = client.post("/api/v1/quality-codes", json={"name": "nope"}, headers=_auth(admin[0], admin[1], org_id))
    assert resp.status_code == 403
