"""Invites into a campaign: accepting one grants the campaign role too."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from api.v1.errors import ConflictError
from api.v1.services.auth_service import AuthService

CAMPAIGN_INVITE = {"invite_id": 1, "org_id": 4, "role": "guest", "campaign_id": 7, "campaign_role": "editor"}


def _repo(invite: dict, user: dict | None = None, member: bool = False) -> MagicMock:
    repo = MagicMock()
    repo.consume_invite.return_value = invite
    repo.get_user_by_email.return_value = user
    repo.create_user.return_value = {
        "user_id": 9,
        "email": "gus@example.com",
        "first_name": "Gus",
        "last_name": "Gray",
        "full_name": "Gus Gray",
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
    }
    repo.is_member.return_value = member
    return repo


def _existing(svc: AuthService) -> dict:
    return {
        "user_id": 5,
        "email": "bob@example.com",
        "first_name": "Bob",
        "last_name": "Brown",
        "full_name": "Bob Brown",
        "password_hash": svc._hash_password("pw"),
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
    }


def test_new_account_joins_as_guest_with_the_campaign_role():
    repo = _repo(CAMPAIGN_INVITE)

    AuthService(repo).accept_invite("t", "gus@example.com", "password123", "Gus", "Gray")

    repo.join_org.assert_called_once_with(repo.create_user.return_value, 4, "guest")
    repo.add_campaign_role.assert_called_once_with(7, 9, "editor")
    calls = [c[0] for c in repo.method_calls]
    assert calls.index("enter_org") < calls.index("add_campaign_role")


def test_existing_member_keeps_their_org_role_and_gains_the_campaign_role():
    repo = _repo(CAMPAIGN_INVITE, member=True)
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _existing(svc)

    svc.accept_invite("t", "bob@example.com", "pw", None, None)

    repo.join_org.assert_not_called()
    repo.add_campaign_role.assert_called_once_with(7, 5, "editor")


def test_existing_member_is_refused_an_organization_invite():
    repo = _repo({"invite_id": 1, "org_id": 4, "role": "member", "campaign_id": None, "campaign_role": None}, member=True)
    svc = AuthService(repo)
    repo.get_user_by_email.return_value = _existing(svc)

    with pytest.raises(ConflictError):
        svc.accept_invite("t", "bob@example.com", "pw", None, None)

    repo.add_campaign_role.assert_not_called()
