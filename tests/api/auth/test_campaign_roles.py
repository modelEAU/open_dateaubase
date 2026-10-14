"""Campaign roles: who reaches a campaign, and what they may do in it."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.dependencies import campaign_role
from api.v1.endpoints.auth import get_current_user


def _principal(role: str | None, user_id: int = 1) -> dict:
    return {
        "user_id": user_id,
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


def _check(minimum: str, org_role: str, found):
    """Run the ``minimum`` campaign guard for a user with ``org_role``; ``found``
    is what the campaign lookup returns (None: no such campaign; a 1-tuple: the
    user's campaign role there, None when they hold none)."""
    with patch("api.v1.dependencies.campaign_repository.collaborator_role", return_value=found):
        return campaign_role(minimum)(7, _principal(org_role), MagicMock())


def test_guest_without_a_role_in_the_campaign_does_not_see_it():
    with pytest.raises(HTTPException) as exc:
        _check("viewer", "guest", (None,))
    assert exc.value.status_code == 404


def test_guest_viewer_cannot_edit():
    with pytest.raises(HTTPException) as exc:
        _check("editor", "guest", ("viewer",))
    assert exc.value.status_code == 403


def test_guest_editor_edits():
    assert _check("editor", "guest", ("editor",))["campaign_role"] == "editor"


def test_member_is_at_least_an_editor_but_not_an_admin():
    assert _check("editor", "member", (None,))["campaign_role"] == "editor"
    with pytest.raises(HTTPException) as exc:
        _check("admin", "member", ("viewer",))
    assert exc.value.status_code == 403


def test_member_holding_the_admin_role_administers():
    assert _check("admin", "member", ("admin",))["campaign_role"] == "admin"


def test_org_admin_administers_every_campaign():
    assert _check("admin", "admin", (None,))["campaign_role"] == "admin"


def test_missing_campaign_is_404_for_everyone():
    with pytest.raises(HTTPException) as exc:
        _check("viewer", "admin", None)
    assert exc.value.status_code == 404


@pytest.fixture
def as_user():
    def _as(principal: dict):
        app.dependency_overrides[get_current_user] = lambda: principal
        app.dependency_overrides[get_db] = lambda: MagicMock()
        return TestClient(app)

    yield _as
    app.dependency_overrides.pop(get_db, None)


def test_guest_lists_only_their_campaigns(as_user):
    with patch("api.v1.endpoints.campaign_access.campaign_repository.list_campaigns", return_value=[]) as listed:
        assert as_user(_principal("guest", user_id=3)).get("/api/v1/campaigns").status_code == 200
    assert listed.call_args.kwargs["collaborator_id"] == 3


def test_member_lists_every_campaign(as_user):
    with patch("api.v1.endpoints.campaign_access.campaign_repository.list_campaigns", return_value=[]) as listed:
        as_user(_principal("member")).get("/api/v1/campaigns")
    assert listed.call_args.kwargs["collaborator_id"] is None


def test_user_without_a_role_in_the_org_is_refused_campaigns(as_user):
    assert as_user(_principal(None)).get("/api/v1/campaigns").status_code == 403


def test_campaign_lookup_routes_still_resolve(as_user):
    # /campaigns/{id} is open to guests; it must not swallow the member-only lookups.
    assert as_user(_principal("guest")).get("/api/v1/campaigns/lookup").status_code == 403
