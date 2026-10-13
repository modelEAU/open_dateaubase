"""Accounts are created from invites; open signup is gone."""

from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.endpoints.auth import get_current_user
from api.v1.services.auth_service import hash_invite_token


def _principal(role: str) -> dict:
    return {
        "user_id": 1,
        "email": "alice@example.com",
        "full_name": "Alice",
        "is_active": True,
        "is_verified": True,
        "is_platform_admin": False,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
        "org_id": 4,
        "role": role,
    }


def _client(role: str) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: _principal(role)
    app.dependency_overrides[get_db] = lambda: MagicMock()
    return TestClient(app)


def teardown_function():
    app.dependency_overrides.pop(get_db, None)


def test_signup_is_gone():
    resp = _client("admin").post(
        "/api/v1/auth/signup", json={"email": "a@b.c", "full_name": "A", "password": "password123"}
    )
    assert resp.status_code == 404


def test_member_cannot_create_invites():
    assert _client("member").post("/api/v1/auth/invites", json={"role": "member"}).status_code == 403


def test_invite_tokens_are_stored_hashed():
    digest = hash_invite_token("secret-token")
    assert digest != "secret-token" and len(digest) == 64
    assert digest == hash_invite_token("secret-token")
