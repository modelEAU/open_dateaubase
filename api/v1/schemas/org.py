"""Pydantic schemas for organization membership."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from .common import UtcDatetimeOut

OrgRole = Literal["admin", "member", "guest"]


class MemberOut(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: OrgRole


class MemberLookupOut(BaseModel):
    user_id: int
    full_name: str
    role: OrgRole


class RoleIn(BaseModel):
    role: OrgRole


class OwnerIn(BaseModel):
    user_id: int


class OwnerOut(BaseModel):
    equipment_id: int
    owner_user_id: int


class ServiceTokenIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)


class ServiceTokenOut(BaseModel):
    service_token_id: int
    label: str
    created_at: UtcDatetimeOut
    revoked_at: Optional[UtcDatetimeOut] = None


class ServiceTokenCreated(ServiceTokenOut):
    token: str = Field(description="The bearer token; shown only once.")
