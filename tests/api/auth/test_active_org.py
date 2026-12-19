"""The access token carries the active organization, and the DB session follows it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from api import database
from api.config import settings
from api.main import app
from api.v1.endpoints.auth import get_auth_repo, get_current_user
from api.v1.errors import ForbiddenError
from api.v1.services.auth_service import AuthService, JWT_AUDIENCE, JWT_ISSUER, active_org_id


def _user(**kwargs) -> dict:
    return {
        "user_id": 1,
        "email": "alice@example.com",
        "first_name": "Alice",
        "last_name": "Liddell",
        "full_name": "Alice Liddell",
        "password_hash": "",
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
        **kwargs,
    }


def _claims(token: str) -> dict:
    return jwt.decode(
        token,
        settings.auth_secret,
        algorithms=["HS256"],
        issuer=JWT_ISSUER,
        audience=JWT_AUDIENCE,
    )


def test_login_token_carries_first_membership_org():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _user(password_hash=svc._hash_password("pw"))
    repo.first_org_id.return_value = 7

    token = svc.login("alice@example.com", "pw")["access_token"]

    assert _claims(token)["org"] == 7
    repo.first_org_id.assert_called_once_with(1)


def test_login_returns_the_role_and_person_of_the_org_it_enters():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _user(password_hash=svc._hash_password("pw"))
    repo.first_org_id.return_value = 7
    repo.org_membership.return_value = {"role": "member", "person_id": 42}

    user = svc.login("alice@example.com", "pw")["user"]

    assert (user["org_id"], user["role"], user["person_id"]) == (7, "member", 42)
    repo.org_membership.assert_called_once_with(1, 7)


def test_switch_org_returns_the_role_in_the_org_switched_to():
    repo = MagicMock()
    repo.is_member.return_value = True
    repo.get_user_by_id.return_value = _user()
    repo.org_membership.return_value = {"role": "viewer", "person_id": 5}

    user = AuthService(repo).switch_org({**_user(), "org_id": 1, "role": "admin"}, 9)["user"]

    assert (user["org_id"], user["role"], user["person_id"]) == (9, "viewer", 5)


def test_switch_org_refuses_non_member():
    repo = MagicMock()
    repo.is_member.return_value = False

    with pytest.raises(ForbiddenError):
        AuthService(repo).switch_org(_user(), 9)

    repo.is_member.assert_called_once_with(1, 9)


def test_switch_org_reissues_token_for_member():
    repo = MagicMock()
    repo.is_member.return_value = True
    repo.get_user_by_id.return_value = _user()

    token = AuthService(repo).switch_org(_user(), 9)["access_token"]

    assert _claims(token)["org"] == 9


@pytest.fixture
def client_with_repo():
    repo = MagicMock()
    app.dependency_overrides[get_auth_repo] = lambda: repo
    app.dependency_overrides[get_current_user] = lambda: {**_user(user_id=0), "org_id": 1, "role": "admin"}
    with TestClient(app) as c:
        yield c, repo
    app.dependency_overrides.pop(get_auth_repo, None)


def test_switch_org_endpoint_refuses_non_member(client_with_repo):
    client, repo = client_with_repo
    repo.is_member.return_value = False

    resp = client.post("/api/v1/auth/switch-org", json={"org_id": 9})

    assert resp.status_code == 403


def test_active_org_id_reads_claim_and_rejects_bad_tokens():
    token = AuthService(MagicMock())._generate_token({"user_id": 1, "email": "a@b.c", "token_version": 0}, 5)
    assert active_org_id(f"Bearer {token}") == 5
    assert active_org_id("Bearer not-a-jwt") is None
    assert active_org_id(None) is None


def test_get_db_stamps_the_request_org():
    request = SimpleNamespace(state=SimpleNamespace(org_id=5, db_connect_ms=0.0))
    with patch.object(database, "get_connection") as get_connection:
        gen = database.get_db(cast(Request, request))
        next(gen)
        gen.close()

    get_connection.assert_called_once_with(5, user_id=None)


def test_middleware_puts_token_org_on_request_state():
    seen = {}

    def _capture(request: Request):
        seen["org"] = request.state.org_id
        yield MagicMock()

    token = AuthService(MagicMock())._generate_token({"user_id": 1, "email": "a@b.c", "token_version": 0}, 3)
    app.dependency_overrides[database.get_db] = _capture
    try:
        with TestClient(app) as c:
            c.get("/api/v1/sites", headers={"Authorization": f"Bearer {token}"})
    finally:
        app.dependency_overrides.pop(database.get_db, None)

    assert seen["org"] == 3


def test_login_enters_the_org_and_writes_no_person():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _user(password_hash=svc._hash_password("pw"))
    repo.first_org_id.return_value = 7

    svc.login("alice@example.com", "pw")

    repo.enter_org.assert_called_once_with(7)
    repo.join_org.assert_not_called()


def test_login_without_membership_enters_no_org():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _user(password_hash=svc._hash_password("pw"))
    repo.first_org_id.return_value = None

    svc.login("alice@example.com", "pw")

    repo.join_org.assert_not_called()
    repo.enter_org.assert_not_called()


def test_switching_org_writes_no_person(client_with_repo):
    """A person comes with joining; entering an organization, as a platform admin too, adds none."""
    client, repo = client_with_repo
    repo.is_member.return_value = True
    repo.get_user_by_id.return_value = _user(user_id=0)
    repo.org_membership.return_value = {"role": "member", "person_id": 4}
    person_repo = MagicMock()

    with (
        patch("api.v1.endpoints.auth.get_connection") as get_connection,
        patch("api.v1.endpoints.auth.AuthRepository", return_value=person_repo),
    ):
        resp = client.post("/api/v1/auth/switch-org", json={"org_id": 9})

    assert resp.status_code == 200
    get_connection.assert_called_once_with(9, user_id=0)
    assert person_repo.mock_calls == []
    get_connection.return_value.close.assert_called_once()


def _orgs_as(client_with_repo, principal):
    client, repo = client_with_repo
    repo.list_orgs.return_value = [{"org_id": 1, "name": "modelEAU", "role": "admin"}]
    repo.org_name.return_value = "modelEAU"
    app.dependency_overrides[get_current_user] = lambda: principal
    try:
        resp = client.get("/api/v1/auth/orgs")
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    return resp, repo


def test_orgs_lists_the_users_memberships(client_with_repo):
    resp, repo = _orgs_as(client_with_repo, {**_user(), "is_platform_admin": False, "org_id": 1, "role": "admin"})

    assert resp.status_code == 200
    assert resp.json() == [{"org_id": 1, "name": "modelEAU", "role": "admin"}]
    repo.list_orgs.assert_called_once_with(1, every_org=False)


def test_orgs_lists_every_org_for_a_platform_admin(client_with_repo):
    _, repo = _orgs_as(client_with_repo, {**_user(), "is_platform_admin": True, "org_id": 1, "role": "admin"})

    repo.list_orgs.assert_called_once_with(1, every_org=True)


def test_orgs_for_a_service_token_is_only_its_own(client_with_repo):
    principal = {**_user(user_id=0), "is_platform_admin": False, "org_id": 1, "role": "member", "service_token_id": 5}
    resp, repo = _orgs_as(client_with_repo, principal)

    assert [o["org_id"] for o in resp.json()] == [1]
    repo.list_orgs.assert_not_called()
    repo.org_name.assert_called_once_with(1)


def test_login_names_the_person_the_user_is_in_the_entered_org():
    repo = MagicMock()
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _user(password_hash=svc._hash_password("pw"))
    repo.first_org_id.return_value = 7
    repo.org_membership.return_value = {"role": "member", "person_id": 12}

    result = svc.login("alice@example.com", "pw")

    assert result["user"]["person_id"] == 12
