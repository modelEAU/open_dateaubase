"""A login is one person per organization it joins, through the API, against the real database."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from tests.tenancy.test_invites import PASSWORD, TOKENS, _auth, _invite, people, raw  # noqa: F401

pytestmark = pytest.mark.no_auth_override


def _accept(client, token: str, email: str, names: tuple[str, str] | None = None):
    first, last = names or (None, None)
    body = {"token": token, "email": email, "password": PASSWORD, "first_name": first, "last_name": last}
    return client.post("/api/v1/auth/invites/accept", json=body)


def _persons(org_id: int, email: str) -> list[tuple]:
    conn = database.get_connection(org_id)
    try:
        return [
            tuple(r)
            for r in conn.cursor()
            .execute("SELECT Person_ID, FirstName, LastName FROM dbo.Person WHERE Email = ?", email)
            .fetchall()
        ]
    finally:
        conn.close()


def _membership_person(raw_conn, email: str, org_id: int) -> int | None:
    row = raw_conn.execute(
        "SELECT m.Person_ID FROM dbo.Membership m JOIN dbo.UserAccount ua ON ua.UserAccount_ID = m.UserAccount_ID"
        " WHERE ua.Email = ? AND m.Organization_ID = ?",
        email,
        org_id,
    ).fetchone()
    return row[0] if row else None


def test_a_new_login_is_a_new_person_named_as_asked(people, raw):  # noqa: F811
    admin = people.account("admin")
    org_id = people.org(admin[0])
    email = f"newbie-{people.tag}@invites.test"
    with TestClient(app) as client:
        resp = _accept(client, _invite(client, admin, org_id), email, ("New", "Bie"))
        assert resp.status_code == 200, resp.text
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {resp.json()['access_token']}"}).json()

    (person,) = _persons(org_id, email)
    assert person[1:] == ("New", "Bie")
    assert _membership_person(raw, email, org_id) == person[0] == me["person_id"]
    assert (me["first_name"], me["last_name"], me["full_name"]) == ("New", "Bie", "New Bie")


def test_a_new_account_needs_first_and_last_name(people, raw):  # noqa: F811
    admin = people.account("admin")
    org_id = people.org(admin[0])
    email = f"nameless-{people.tag}@invites.test"
    with TestClient(app) as client:
        token = _invite(client, admin, org_id)
        assert _accept(client, token, email, ("Only", "")).status_code == 422
        assert _accept(client, token, email).status_code == 422
        assert _accept(client, token, email, ("Both", "Names")).status_code == 200  # the invite was not spent
    assert raw.execute("SELECT COUNT(*) FROM dbo.UserAccount WHERE Email = ?", email).fetchone()[0] == 1


def test_the_organizations_own_person_is_linked_not_copied(people, raw):  # noqa: F811
    admin = people.account("admin")
    org_id = people.org(admin[0])
    email = f"known-{people.tag}@invites.test"
    conn = database.get_connection(org_id)
    conn.cursor().execute(
        "INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Kay', N'Known', ?)", email
    )
    conn.commit()
    conn.close()
    with TestClient(app) as client:
        resp = _accept(client, _invite(client, admin, org_id), email, ("Kay", "Typo"))
        assert resp.status_code == 200, resp.text

    (person,) = _persons(org_id, email)
    assert person[1:] == ("Kay", "Known")
    assert _membership_person(raw, email, org_id) == person[0]


def test_an_address_held_by_another_logins_person_is_refused_and_the_invite_kept(people, raw):  # noqa: F811
    admin = people.account("admin")
    org_id = people.org(admin[0])
    # the admin's own person carries the admin's address
    with TestClient(app) as client:
        token = _invite(client, admin, org_id)
        # an account with the admin's person's address cannot be told apart from the admin
        clash = people.account("clash")
        conn = database.get_connection(org_id)
        conn.cursor().execute("UPDATE dbo.Person SET Email = ? WHERE Email = ?", clash[1], admin[1])
        conn.commit()
        conn.close()
        resp = client.post(
            "/api/v1/auth/invites/accept", json={"token": token, "email": clash[1], "password": PASSWORD}
        )
        assert resp.status_code == 409, resp.text
        assert clash[1] in resp.json()["detail"]
        assert _membership_person(raw, clash[1], org_id) is None
        # still unspent: the same invite works once the address is free again
        conn = database.get_connection(org_id)
        conn.cursor().execute("UPDATE dbo.Person SET Email = ? WHERE Email = ?", admin[1], clash[1])
        conn.commit()
        conn.close()
        assert (
            client.post(
                "/api/v1/auth/invites/accept", json={"token": token, "email": clash[1], "password": PASSWORD}
            ).status_code
            == 200
        )
    assert len(_persons(org_id, clash[1])) == 1


def test_joining_a_second_organization_makes_a_second_person_and_rejoining_adds_none(people, raw):  # noqa: F811
    admin_a, admin_b = people.account("admin-a"), people.account("admin-b")
    org_a, org_b = people.org(admin_a[0]), people.org(admin_b[0])
    user_id, email = people.account("traveller")
    with TestClient(app) as client:
        for org_id, admin in ((org_a, admin_a), (org_b, admin_b)):
            resp = client.post(
                "/api/v1/auth/invites/accept",
                json={"token": _invite(client, admin, org_id), "email": email, "password": PASSWORD},
            )
            assert resp.status_code == 200, resp.text
        again = client.post(
            "/api/v1/auth/invites/accept",
            json={"token": _invite(client, admin_a, org_a), "email": email, "password": PASSWORD},
        )
        assert again.status_code == 409
    one, other = _persons(org_a, email), _persons(org_b, email)
    assert len(one) == len(other) == 1 and one[0][0] != other[0][0]
    assert {_membership_person(raw, email, org_a), _membership_person(raw, email, org_b)} == {one[0][0], other[0][0]}


def test_a_returning_member_gets_their_old_person_back(people, raw):  # noqa: F811
    admin = people.account("admin")
    org_id = people.org(admin[0])
    user_id, email = people.account("returner")
    with TestClient(app) as client:
        join = lambda: client.post(  # noqa: E731
            "/api/v1/auth/invites/accept",
            json={"token": _invite(client, admin, org_id), "email": email, "password": PASSWORD},
        )
        assert join().status_code == 200
        (first,) = _persons(org_id, email)
        assert client.delete(f"/api/v1/org/members/{user_id}", headers=_auth(admin[0], admin[1], org_id)).status_code == 204
        assert join().status_code == 200
    assert _persons(org_id, email) == [first]
    assert _membership_person(raw, email, org_id) == first[0]


def test_a_platform_admin_entering_an_organization_gets_no_person_there(people, raw):  # noqa: F811
    root = people.account("root", platform_admin=True)
    org_id = people.org(people.account("admin")[0])
    with TestClient(app) as client:
        entered = client.post("/api/v1/auth/switch-org", json={"org_id": org_id}, headers=_auth(root[0], root[1], None))
        assert entered.status_code == 200, entered.text
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {entered.json()['access_token']}"})
    assert me.json()["person_id"] is None
    assert _persons(org_id, root[1]) == []
