"""Roles and security audit through the API, against the real database."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.repositories.audit_repository import AuditRepository
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override

PASSWORD = "correct-horse-battery"
TOKENS = AuthService(None)


@pytest.fixture
def org(odbc_str):
    """A fresh organization with an admin, two members, a guest, and a platform
    admin who is not a member. Yields ``(org_id, {name: (user_id, email)})``."""
    tag = uuid.uuid4().hex[:8]
    raw = pyodbc.connect(odbc_str, autocommit=True)
    org_id = raw.execute(
        "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
        f"roles-{tag}",
    ).fetchone()[0]
    people = {}
    for name, role, platform in [
        ("admin", "admin", 0),
        ("alice", "member", 0),
        ("bob", "member", 0),
        ("guest", "guest", 0),
        ("root", None, 1),
    ]:
        email = f"{name}-{tag}@roles.test"
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash, IsPlatformAdmin) "
            "OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, ?, ?)",
            email,
            name.title(),
            "Test",
            TOKENS._hash_password(PASSWORD),
            platform,
        ).fetchone()[0]
        if role:
            add_login(raw, user_id, org_id, role, name.title(), "Test", email)
        people[name] = (user_id, email)
    yield org_id, people
    conn = database.get_connection(org_id)
    cur = conn.cursor()
    for table in ("AuditLog", "Site", "Equipment"):
        cur.execute(f"DELETE FROM dbo.[{table}]")
    conn.commit()
    conn.close()
    ids = [u for u, _ in people.values()]
    marks = ", ".join("?" * len(ids))
    remove_memberships(raw, user_ids=ids)
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({marks})", *ids)
    raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


def _auth(people, name, org_id):
    user_id, email = people[name]
    return {"Authorization": f"Bearer {TOKENS._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)}"}


def _audit_actions(org_id) -> list[tuple[str, int]]:
    conn = database.get_connection(org_id)
    try:
        rows = conn.cursor().execute(
            "SELECT Action, UserAccount_ID FROM dbo.AuditLog ORDER BY AuditLog_ID"
        ).fetchall()
        return [(r[0], r[1]) for r in rows]
    finally:
        conn.close()


def test_member_cannot_edit_another_members_site_but_admin_can(org):
    org_id, people = org
    with TestClient(app) as client:
        created = client.post("/api/v1/sites", json={"name": "Alice's site"}, headers=_auth(people, "alice", org_id))
        assert created.status_code == 201
        site = f"/api/v1/sites/{created.json()['id']}"

        assert client.patch(site, json={"name": "bob was here"}, headers=_auth(people, "bob", org_id)).status_code == 403
        assert client.delete(site, headers=_auth(people, "bob", org_id)).status_code == 403
        assert client.patch(site, json={"name": "renamed"}, headers=_auth(people, "alice", org_id)).status_code == 200
        assert client.delete(site, headers=_auth(people, "admin", org_id)).status_code == 204


def test_new_rows_are_owned_by_their_creator(org):
    org_id, people = org
    with TestClient(app) as client:
        site_id = client.post("/api/v1/sites", json={"name": "mine"}, headers=_auth(people, "alice", org_id)).json()["id"]
    conn = database.get_connection(org_id)
    try:
        owner = conn.cursor().execute("SELECT OwnerAccount_ID FROM dbo.Site WHERE Site_ID = ?", site_id).fetchone()[0]
    finally:
        conn.close()
    assert owner == people["alice"][0]


def test_guest_is_refused_data_routes(org):
    org_id, people = org
    with TestClient(app) as client:
        for path in ("/api/v1/sites", "/api/v1/campaigns/lookup", "/api/v1/equipment"):
            assert client.get(path, headers=_auth(people, "guest", org_id)).status_code == 403


def test_platform_admin_entry_is_audited_in_the_entered_org(org):
    org_id, people = org
    with TestClient(app) as client:
        resp = client.post("/api/v1/auth/switch-org", json={"org_id": org_id}, headers=_auth(people, "root", None))
        assert resp.status_code == 200
        token = resp.json()["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()

    assert me["role"] == "admin" and me["org_id"] == org_id
    assert ("PLATFORM_ADMIN_ENTRY", people["root"][0]) in _audit_actions(org_id)


def test_member_switch_is_audited_as_org_switch(org):
    org_id, people = org
    with TestClient(app) as client:
        resp = client.post("/api/v1/auth/switch-org", json={"org_id": org_id}, headers=_auth(people, "alice", None))
    assert resp.status_code == 200
    assert ("ORG_SWITCH", people["alice"][0]) in _audit_actions(org_id)


def test_failed_audit_write_aborts_the_switch(org):
    org_id, people = org
    with patch.object(AuditRepository, "log", side_effect=RuntimeError("audit down")):
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post("/api/v1/auth/switch-org", json={"org_id": org_id}, headers=_auth(people, "root", None))

    assert resp.status_code == 500
    assert "access_token" not in resp.text
    conn = database.get_connection(org_id)
    try:
        persons = conn.cursor().execute(
            "SELECT COUNT(*) FROM dbo.Person WHERE Email = ?", people["root"][1]
        ).fetchone()[0]
    finally:
        conn.close()
    assert persons == 0


def test_login_is_audited_in_the_users_org(org):
    org_id, people = org
    with TestClient(app) as client:
        resp = client.post("/api/v1/auth/login", json={"email": people["alice"][1], "password": PASSWORD})
    assert resp.status_code == 200 and resp.json()["org_id"] == org_id
    assert ("LOGIN", people["alice"][0]) in _audit_actions(org_id)


def test_failed_audit_write_aborts_the_login(org):
    org_id, people = org
    with patch.object(AuditRepository, "log", side_effect=RuntimeError("audit down")):
        with TestClient(app, raise_server_exceptions=False) as client:
            resp = client.post("/api/v1/auth/login", json={"email": people["alice"][1], "password": PASSWORD})
    assert resp.status_code == 500


def test_role_change_is_applied_and_audited(org):
    org_id, people = org
    bob = people["bob"][0]
    with TestClient(app) as client:
        resp = client.patch(f"/api/v1/org/members/{bob}", json={"role": "guest"}, headers=_auth(people, "admin", org_id))
        assert resp.status_code == 200 and resp.json()["role"] == "guest"
        assert client.get("/api/v1/sites", headers=_auth(people, "bob", org_id)).status_code == 403
    assert ("ROLE_CHANGE", people["admin"][0]) in _audit_actions(org_id)


def test_admin_cannot_change_roles_in_another_org(org, fresh_org):
    org_id, people = org
    with TestClient(app) as client:
        resp = client.patch(
            f"/api/v1/org/members/{people['bob'][0]}", json={"role": "admin"}, headers=_auth(people, "admin", fresh_org)
        )
    assert resp.status_code == 403


def test_admin_hands_equipment_over(org):
    org_id, people = org
    bob = people["bob"][0]
    with TestClient(app) as client:
        created = client.post("/api/v1/equipment", json={"identifier": "probe-1"}, headers=_auth(people, "alice", org_id))
        assert created.status_code == 201
        equipment = f"/api/v1/equipment/{created.json()['equipment_id']}"

        assert client.put(f"{equipment}/owner", json={"user_id": bob}, headers=_auth(people, "alice", org_id)).status_code == 403
        assert client.put(f"{equipment}/owner", json={"user_id": bob}, headers=_auth(people, "admin", org_id)).status_code == 200
        assert client.patch(equipment, json={"identifier": "probe-1b"}, headers=_auth(people, "bob", org_id)).status_code == 200
        assert client.patch(equipment, json={"identifier": "probe-1c"}, headers=_auth(people, "alice", org_id)).status_code == 403
    assert ("OWNER_CHANGE", people["admin"][0]) in _audit_actions(org_id)


def test_the_last_admin_cannot_be_demoted_or_removed(org):
    org_id, people = org
    admin = people["admin"][0]
    with TestClient(app) as client:
        for headers in (_auth(people, "admin", org_id), _auth(people, "root", org_id)):
            demote = client.patch(f"/api/v1/org/members/{admin}", json={"role": "member"}, headers=headers)
            assert demote.status_code == 409 and "last admin" in demote.json()["detail"]
            assert client.delete(f"/api/v1/org/members/{admin}", headers=headers).status_code == 409


def test_an_admin_with_a_co_admin_can_step_down(org):
    org_id, people = org
    admin, alice = people["admin"][0], people["alice"][0]
    with TestClient(app) as client:
        headers = _auth(people, "admin", org_id)
        assert client.patch(f"/api/v1/org/members/{alice}", json={"role": "admin"}, headers=headers).status_code == 200
        assert client.patch(f"/api/v1/org/members/{admin}", json={"role": "member"}, headers=headers).status_code == 200


def test_orgs_lists_memberships_and_every_org_for_a_platform_admin(org):
    org_id, people = org
    with TestClient(app) as client:
        mine = client.get("/api/v1/auth/orgs", headers=_auth(people, "alice", org_id)).json()
        everything = client.get("/api/v1/auth/orgs", headers=_auth(people, "root", org_id)).json()

    assert [(o["org_id"], o["role"]) for o in mine] == [(org_id, "member")]
    entry = next(o for o in everything if o["org_id"] == org_id)
    assert entry["role"] is None and len(everything) > 1


def test_audit_log_is_searched_by_author(org):
    """The author filter reaches every page of the log, by name or e-mail, and combines with the others."""
    org_id, people = org
    conn = database.get_connection(org_id)
    repo = AuditRepository(conn)
    for name in ("alice", "bob", "bob"):
        repo.log("CREATE", "Site", user_id=people[name][0])
    repo.log("CREATE", "Site", details={"service_token_id": 1})
    conn.commit()
    conn.close()

    def search(**params):
        with TestClient(app) as client:
            response = client.get("/api/v1/audit/logs", params=params, headers=_auth(people, "admin", org_id))
        assert response.status_code == 200, response.text
        return response.json()

    page = search(author="ALICE te", limit=1)
    assert (page["total"], page["items"][0]["email"]) == (1, people["alice"][1])
    page = search(author=people["bob"][1], limit=1, offset=1)
    assert (page["total"], len(page["items"])) == (2, 1)
    assert search(author="%")["total"] == 0
    assert search(author="bob", user_id=people["alice"][0])["total"] == 0
    assert search(user_id=people["bob"][0], action="CREATE")["total"] == 2
