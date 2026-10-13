"""Pydantic schemas for authentication."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    email: str
    full_name: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=8, max_length=255)


class LoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=1, max_length=255)


class SwitchOrgRequest(BaseModel):
    org_id: int


class UserOut(BaseModel):
    user_id: int
    email: str
    full_name: str
    is_active: bool
    is_verified: bool
    is_platform_admin: bool = False
    created_at: datetime
    updated_at: datetime
    org_id: int | None = None
    role: str | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    org_id: int | None = None
