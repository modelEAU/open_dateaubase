"""Pydantic schemas for organization membership."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

OrgRole = Literal["admin", "member", "guest"]


class MemberOut(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: OrgRole


class RoleIn(BaseModel):
    role: OrgRole


class OwnerIn(BaseModel):
    user_id: int


class OwnerOut(BaseModel):
    equipment_id: int
    owner_user_id: int
