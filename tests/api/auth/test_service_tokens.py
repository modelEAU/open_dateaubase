"""Per-organization service tokens authenticate machine clients."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from api import database
from api.config import settings
from api.main import app

pytestmark = pytest.mark.no_auth_override

TOKEN_ROW = {
    "service_token_id": 3,
    "org_id": 5,
    "label": "importer",
    "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
}


@pytest.fixture
def client():
    seen: dict = {}

    def _db(request: Request):
        seen["org"] = request.state.org_id
        yield MagicMock()

    app.dependency_overrides[database.get_db] = _db
    with TestClient(app) as c:
        yield c, seen
    app.dependency_overrides.clear()


def _me(client, token: str):
    return client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_service_token_acts_as_a_member_of_its_organization(client):
    c, seen = client
    with patch("api.v1.services.auth_service.find_service_token", return_value=TOKEN_ROW) as find:
        resp = _me(c, "opaque-token")

    assert resp.status_code == 200, resp.text
    assert resp.json()["org_id"] == 5
    assert resp.json()["role"] == "member"
    assert resp.json()["is_platform_admin"] is False
    assert seen["org"] == 5
    find.assert_called_once_with("opaque-token")


def test_unknown_or_revoked_token_is_rejected(client):
    c, seen = client
    with patch("api.v1.services.auth_service.find_service_token", return_value=None):
        resp = _me(c, "opaque-token")

    assert resp.status_code == 401
    assert seen.get("org") is None


def test_no_global_token_is_honoured(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(settings, "service_token", "global-secret", raising=False)
    monkeypatch.setenv("API_SERVICE_TOKEN", "global-secret")
    with patch("api.v1.services.auth_service.find_service_token", return_value=None):
        resp = _me(c, "global-secret")

    assert resp.status_code == 401


def test_user_tokens_skip_the_service_token_lookup(client):
    from api.v1.services.auth_service import AuthService

    c, seen = client
    jwt_token = AuthService(MagicMock())._generate_token({"user_id": 1, "email": "a@b.c", "token_version": 0}, 4)
    with patch("api.v1.services.auth_service.find_service_token") as find:
        c.get("/api/v1/sites", headers={"Authorization": f"Bearer {jwt_token}"})

    find.assert_not_called()
    assert seen["org"] == 4
