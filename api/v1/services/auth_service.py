"""Service layer for authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, status

from ...config import settings
from ..repositories.auth_repository import AuthRepository

# ponytail: the global service token acts in the first organization; per-org
# service tokens replace it.
SERVICE_TOKEN_ORG_ID = 1


def active_org_id(authorization: str | None) -> int | None:
    """Return the active organization named by a bearer token, or None.

    Does not authenticate: an invalid token yields None (an unstamped session
    sees no organization data) and ``get_current_user`` rejects it anyway.
    """
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    if settings.service_token and hmac.compare_digest(token, settings.service_token):
        return SERVICE_TOKEN_ORG_ID
    try:
        org = jwt.decode(token, settings.auth_secret, algorithms=["HS256"]).get("org")
    except jwt.InvalidTokenError:
        return None
    return int(org) if org is not None else None


class AuthService:
    """Business logic for signup, login, and token validation."""

    def __init__(self, repo: AuthRepository):
        self.repo = repo
        self.secret = settings.auth_secret
        self.token_ttl_hours = int(os.getenv("APP_AUTH_TOKEN_TTL_HOURS", "24"))

    def signup(self, email: str, full_name: str, password: str) -> dict:
        existing_user = self.repo.get_user_by_email(email)
        if existing_user is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="An account with this email already exists.",
            )

        password_hash = self._hash_password(password)
        user = self.repo.create_user(email=email, full_name=full_name, password_hash=password_hash)
        self.repo.ensure_person(user["email"], user["full_name"])
        token = self._generate_token(user["user_id"], user["email"])

        return {
            "access_token": token,
            "token_type": "bearer",
            "user": user,
        }

    def login(self, email: str, password: str) -> dict:
        user = self.repo.get_user_by_email(email)
        if user is None or not self._verify_password(password, user["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
            )

        if not user["is_active"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account is inactive.",
            )

        # Accounts that predate the signup-time link get their Person here.
        self.repo.ensure_person(user["email"], user["full_name"])
        org_id = self.repo.first_org_id(user["user_id"])
        token = self._generate_token(user["user_id"], user["email"], org_id)

        return {
            "access_token": token,
            "token_type": "bearer",
            "user": self._public_user(user),
        }

    def switch_org(self, user: dict, org_id: int) -> dict:
        """Reissue the user's token with ``org_id`` as the active organization."""
        if not self.repo.is_member(user["user_id"], org_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not a member of this organization.",
            )
        return {
            "access_token": self._generate_token(user["user_id"], user["email"], org_id),
            "token_type": "bearer",
            "user": user,
        }

    def get_current_user_from_token(self, token: str) -> dict:
        payload = self._decode_token(token)

        user_id = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token.",
            )

        user = self.repo.get_user_by_id(int(user_id))
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found.",
            )

        if not user["is_active"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account is inactive.",
            )

        return self._public_user(user)

    def _public_user(self, user: dict) -> dict:
        return {
            "user_id": user["user_id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "is_active": user["is_active"],
            "is_verified": user["is_verified"],
            "created_at": user["created_at"],
            "updated_at": user["updated_at"],
        }

    def _hash_password(self, password: str) -> str:
        iterations = 100_000
        salt = secrets.token_hex(16)
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        digest = base64.urlsafe_b64encode(derived).decode("utf-8")
        return f"pbkdf2_sha256${iterations}${salt}${digest}"

    def _verify_password(self, password: str, stored_hash: str) -> bool:
        try:
            algorithm, iterations_str, salt, expected_digest = stored_hash.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False

            iterations = int(iterations_str)
            derived = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
            )
            actual_digest = base64.urlsafe_b64encode(derived).decode("utf-8")
            return hmac.compare_digest(actual_digest, expected_digest)
        except Exception:
            return False

    def _generate_token(self, user_id: int, email: str, org_id: int | None = None) -> str:
        payload = {
            "sub": str(user_id),
            "email": email,
            "org": org_id,
            "exp": datetime.now(timezone.utc) + timedelta(hours=self.token_ttl_hours),
        }
        return jwt.encode(payload, self.secret, algorithm="HS256")

    def _decode_token(self, token: str) -> dict:
        try:
            return jwt.decode(token, self.secret, algorithms=["HS256"])
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication token has expired.",
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token.",
            ) from exc
