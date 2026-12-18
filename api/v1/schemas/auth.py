"""Pydantic schemas for authentication."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .campaigns import CampaignRole
from .common import UtcDatetimeOut
from .org import OrgRole


class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=255)


class SwitchOrgRequest(BaseModel):
    org_id: int


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=255)
    new_password: str = Field(min_length=8, max_length=255)


class UserOut(BaseModel):
    user_id: int
    email: str
    first_name: str | None = None
    last_name: str | None = None
    full_name: str
    is_active: bool
    is_verified: bool
    is_platform_admin: bool = False
    created_at: UtcDatetimeOut
    updated_at: UtcDatetimeOut
    org_id: int | None = None
    role: str | None = None
    person_id: int | None = Field(
        default=None, description="The person this login is in the active organization; none for a platform admin who is not a member."
    )


class OrgChoice(BaseModel):
    org_id: int
    name: str
    role: str | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    org_id: int | None = None


class InviteIn(BaseModel):
    role: OrgRole = "member"


class InviteOut(BaseModel):
    """A new invite. ``token`` is shown only here; the database keeps its hash."""

    invite_id: int
    org_id: int
    role: OrgRole
    token: str
    expires_at: UtcDatetimeOut
    campaign_id: int | None = None
    campaign_role: CampaignRole | None = None


class AcceptInviteRequest(BaseModel):
    """Accept an invite as a new account (give ``first_name`` and ``last_name``) or as
    an existing account (its e-mail and password)."""

    token: str
    email: str
    password: str = Field(min_length=8, max_length=255)
    first_name: str | None = Field(default=None, min_length=1, max_length=255)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)


class OrgIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class OrgOut(BaseModel):
    """A new organization and the invite for its first admin."""

    org_id: int
    name: str
    invite: InviteOut


class SetupIn(BaseModel):
    """A new install's setup code, its first platform admin and first organization."""

    code: str
    email: str
    first_name: str = Field(min_length=1, max_length=255)
    last_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=255)
    org_name: str = Field(min_length=1, max_length=255)
    load_demo: bool = False


class SetupStatus(BaseModel):
    needed: bool
