"""Service layer for authentication."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
import uuid
from datetime import datetime
from typing import Any

import jwt

from ...config import settings
from ...database import get_connection
from ..errors import (
    AuthenticationError,
    BadRequestError,
    ConflictError,
    ForbiddenError,
    ValidationError,
)
from ..repositories.auth_repository import AuthRepository

INVITE_TTL_DAYS = 7
PBKDF2_ITERATIONS = 600_000
JWT_ISSUER = "open_dateaubase"
JWT_AUDIENCE = "open_dateaubase-api"


class TokenRevocationStore:
    """Thread-safe in-memory store for revoked JWT IDs and per-user cutoffs.

    In single-worker deployments this registry provides immediate server-side
    revocation on logout and password change with zero schema dependencies.
    In multi-worker deployments a shared backend (e.g., Redis or a database
    revocation table) should back this interface.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._revoked_jtis: dict[str, float] = {}
        self._user_revoked_before: dict[int, float] = {}
        self._user_min_generation: dict[int, int] = {}

    def _prune_expired_jtis(self, now: float) -> None:
        expired = [jti for jti, exp in self._revoked_jtis.items() if exp <= now]
        for jti in expired:
            del self._revoked_jtis[jti]

    def revoke_token(self, jti: str, exp: float | int | datetime | None = None) -> None:
        """Revoke a single JWT by ``jti`` until its expiry timestamp."""
        if not jti:
            return
        now = time.time()
        if isinstance(exp, datetime):
            exp_ts = exp.timestamp()
        elif isinstance(exp, (int, float)):
            exp_ts = float(exp)
        else:
            exp_ts = now + 86_400.0
        with self._lock:
            self._prune_expired_jtis(now)
            if exp_ts > now:
                self._revoked_jtis[jti] = exp_ts

    def revoke_user_tokens(self, user_id: int) -> None:
        """Revoke all previously issued JWTs for ``user_id``."""
        now = time.time()
        with self._lock:
            self._user_revoked_before[user_id] = max(now, self._user_revoked_before.get(user_id, 0.0))
            self._user_min_generation[user_id] = self._user_min_generation.get(user_id, 0) + 1

    def current_generation(self, user_id: int) -> int:
        """Return the current token generation counter for ``user_id``."""
        with self._lock:
            return self._user_min_generation.get(user_id, 0)

    def is_revoked(self, payload: dict[str, Any]) -> bool:
        """Return True if ``payload`` belongs to a revoked token or revoked user generation."""
        now = time.time()
        jti = payload.get("jti")
        sub = payload.get("sub")
        user_id: int | None = None
        if sub is not None:
            try:
                user_id = int(sub)
            except (TypeError, ValueError):
                return True

        with self._lock:
            self._prune_expired_jtis(now)
            if isinstance(jti, str) and jti in self._revoked_jtis:
                return True

            if user_id is not None and user_id in self._user_min_generation:
                min_gen = self._user_min_generation[user_id]
                ver = payload.get("ver")
                if ver is not None:
                    try:
                        if int(ver) < min_gen:
                            return True
                    except (TypeError, ValueError):
                        return True
                else:
                    revoked_before = self._user_revoked_before.get(user_id)
                    iat = payload.get("iat")
                    if revoked_before is not None and (iat is None or float(iat) <= revoked_before):
                        return True
        return False

    def reset(self) -> None:
        """Clear all revocation state (for test isolation)."""
        with self._lock:
            self._revoked_jtis.clear()
            self._user_revoked_before.clear()
            self._user_min_generation.clear()


token_revocation_store = TokenRevocationStore()


def revoke_token(jti: str, exp: float | int | datetime | None = None) -> None:
    """Revoke a single JWT by ``jti``."""
    token_revocation_store.revoke_token(jti, exp)


def revoke_user_tokens(user_id: int) -> None:
    """Revoke all prior JWTs issued to ``user_id``."""
    token_revocation_store.revoke_user_tokens(user_id)


def hash_token(token: str) -> str:
    """What the database stores for an invite or service token (the token itself is never kept)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _bearer(authorization: str | None) -> str | None:
    scheme, _, token = (authorization or "").partition(" ")
    return token if scheme.lower() == "bearer" and token else None


def _token_claims(authorization: str | None) -> dict:
    """Claims of a user's bearer token; empty when it is missing, invalid, or revoked.

    Does not authenticate: an invalid token yields no claims (an unstamped
    session sees no organization data) and ``get_current_user`` rejects it anyway.
    """
    token = _bearer(authorization)
    if token is None:
        return {}
    try:
        payload = jwt.decode(
            token,
            settings.auth_secret,
            algorithms=["HS256"],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "iss", "aud", "jti", "sub"]},
        )
    except jwt.InvalidTokenError:
        return {}
    if token_revocation_store.is_revoked(payload):
        return {}
    return payload


def find_service_token(token: str) -> dict | None:
    """The unrevoked service token ``token`` names, read on an unstamped connection."""
    conn = get_connection()
    try:
        return AuthRepository(conn).find_service_token(hash_token(token))
    finally:
        conn.close()


def _is_jwt(token: str) -> bool:
    """True when ``token`` is shaped like a JWT (3 dot-separated segments with a JSON header)."""
    if token.count(".") != 2:
        return False
    try:
        jwt.get_unverified_header(token)
        return True
    except jwt.InvalidTokenError:
        return False


def service_token_for(authorization: str | None) -> dict | None:
    """The service token a bearer header carries; None for user tokens (valid, expired, or revoked)."""
    token = _bearer(authorization)
    if token is None or _is_jwt(token):
        return None
    return find_service_token(token)


def service_principal(token: dict) -> dict:
    """The identity a service token acts as: a member of its organization, with no user account."""
    return {
        "user_id": 0,
        "email": "service@open-dateaubase",
        "first_name": None,
        "last_name": None,
        "full_name": token["label"],
        "person_id": None,
        "is_active": True,
        "is_verified": True,
        "is_platform_admin": False,
        "created_at": token["created_at"],
        "updated_at": token["created_at"],
        "org_id": token["org_id"],
        "role": "member",
        "service_token_id": token["service_token_id"],
    }


def active_org_id(authorization: str | None) -> int | None:
    """The active organization a bearer token names, or None."""
    org = _token_claims(authorization).get("org")
    return int(org) if org is not None else None


def active_user_id(authorization: str | None) -> int | None:
    """The user account a user's bearer token names, or None."""
    sub = _token_claims(authorization).get("sub")
    return int(sub) if sub is not None else None


class AuthService:
    """Business logic for invites, login, password management, and token validation."""

    def __init__(self, repo: Any):
        self.repo: AuthRepository = repo
        self.secret = settings.auth_secret
        self.token_ttl_hours = int(os.getenv("APP_AUTH_TOKEN_TTL_HOURS", str(settings.auth_token_ttl_hours)))

    def login(self, email: str, password: str) -> dict:
        user = self.repo.get_user_by_email(email)
        if user is None or not self._verify_password(password, user["password_hash"]):
            raise AuthenticationError("Invalid email or password.")

        if not user["is_active"]:
            raise ForbiddenError("This account is inactive.")

        if self._needs_rehash(user["password_hash"]):
            self.repo.update_password_hash(user["user_id"], self._hash_password(password))

        org_id = self.repo.first_org_id(user["user_id"])
        person_id = None
        if org_id is not None:
            self.repo.enter_org(org_id)
            person_id = self.repo.org_membership(user["user_id"], org_id)["person_id"]
        token = self._generate_token(user["user_id"], user["email"], org_id)

        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {**self._public_user(user), "person_id": person_id},
            "org_id": org_id,
        }

    def logout(self, token: str) -> None:
        """Revoke the caller's JWT immediately by ``jti``."""
        payload = self._decode_token(token)
        revoke_token(payload["jti"], payload.get("exp"))

    def change_password(self, user_id: int, current_password: str, new_password: str) -> None:
        """Verify ``current_password``, store the upgraded hash, and revoke all prior JWTs."""
        user = self.repo.get_user_by_id(user_id)
        if user is None:
            raise AuthenticationError("User not found.")
        if not user["is_active"]:
            raise ForbiddenError("This account is inactive.")
        if not self._verify_password(current_password, user["password_hash"]):
            raise AuthenticationError("Current password is incorrect.")

        self.repo.update_password_hash(user_id, self._hash_password(new_password))
        revoke_user_tokens(user_id)

    def switch_org(self, user: dict, org_id: int) -> dict:
        """Reissue the user's token with ``org_id`` as the active organization.

        A platform admin may enter an organization they are not a member of;
        ``platform_admin_entry`` tells the caller to record that entry.
        """
        member = self.repo.is_member(user["user_id"], org_id)
        if not member and not user.get("is_platform_admin"):
            raise ForbiddenError("You are not a member of this organization.")
        return {
            "access_token": self._generate_token(user["user_id"], user["email"], org_id),
            "token_type": "bearer",
            "user": user,
            "org_id": org_id,
            "platform_admin_entry": not member,
        }

    def create_invite(
        self,
        org_id: int,
        role: str,
        created_by: int,
        campaign_id: int | None = None,
        campaign_role: str | None = None,
    ) -> dict:
        """A one-time invite into ``org_id``; with ``campaign_id`` it also grants
        ``campaign_role`` in that campaign."""
        token = secrets.token_urlsafe(32)
        invite_id, expires_at = self.repo.create_invite(
            org_id, role, hash_token(token), created_by, INVITE_TTL_DAYS, campaign_id, campaign_role
        )
        return {
            "invite_id": invite_id,
            "org_id": org_id,
            "role": role,
            "token": token,
            "expires_at": expires_at,
            "campaign_id": campaign_id,
            "campaign_role": campaign_role,
        }

    def accept_invite(
        self, token: str, email: str, password: str, first_name: str | None, last_name: str | None
    ) -> dict:
        """Join the invite's organization, creating the account if the e-mail has none.

        An existing account proves itself with its password. A campaign invite
        also grants its campaign role; an existing member accepting one keeps
        their organization role. Run inside a transaction on an unstamped
        connection: a refused accept must leave the invite unused. ``invite_id``
        in the result names the invite for the audit.
        """
        invite = self.repo.consume_invite(hash_token(token))
        if invite is None:
            raise BadRequestError("This invite is invalid, already used or expired.")
        org_id = invite["org_id"]

        user = self.repo.get_user_by_email(email)
        member = False
        if user is None:
            if not (first_name and last_name):
                raise ValidationError(
                    "A first name and a last name are required to create an account."
                )
            user = self.repo.create_user(
                email=email, first_name=first_name, last_name=last_name, password_hash=self._hash_password(password)
            )
        elif not self._verify_password(password, user["password_hash"]):
            raise AuthenticationError("Invalid email or password.")
        elif not user["is_active"]:
            raise ForbiddenError("This account is inactive.")
        else:
            if self.repo.is_member(user["user_id"], org_id):
                if invite.get("campaign_id") is None:
                    raise ConflictError("You are already a member of this organization.")
                member = True
            if self._needs_rehash(user["password_hash"]):
                self.repo.update_password_hash(user["user_id"], self._hash_password(password))

        self.repo.enter_org(org_id)
        person_id = self.repo.org_membership(user["user_id"], org_id)["person_id"] if member else None
        if not member:
            person_id = self.repo.join_org(user, org_id, invite["role"])
        self.repo.set_invite_acceptor(invite["invite_id"], user["user_id"])
        if invite.get("campaign_id") is not None:
            self.repo.add_campaign_role(invite["campaign_id"], user["user_id"], invite["campaign_role"])
        return {
            "access_token": self._generate_token(user["user_id"], user["email"], org_id),
            "token_type": "bearer",
            "user": {**self._public_user(user), "person_id": person_id},
            "org_id": org_id,
            "invite_id": invite["invite_id"],
        }

    def set_up(self, email: str, first_name: str, last_name: str, password: str, org_name: str) -> dict:
        """Create a new install's first organization and its admin, a platform admin.

        Run inside a transaction on an unstamped connection; the connection ends
        stamped with the new organization.
        """
        org_id = self.repo.create_org(org_name)
        user = self.repo.create_user(
            email=email, first_name=first_name, last_name=last_name, password_hash=self._hash_password(password)
        )
        self.repo.grant_platform_admin(user["user_id"])
        self.repo.enter_org(org_id)
        person_id = self.repo.join_org(user, org_id, "admin")
        return {
            "access_token": self._generate_token(user["user_id"], user["email"], org_id),
            "token_type": "bearer",
            "user": {**self._public_user({**user, "is_platform_admin": True}), "person_id": person_id},
            "org_id": org_id,
        }

    def get_current_user_from_token(self, token: str) -> dict:
        payload = self._decode_token(token)

        user_id = payload.get("sub")
        if user_id is None:
            raise AuthenticationError("Invalid authentication token.")

        user = self.repo.get_user_by_id(int(user_id))
        if user is None:
            raise AuthenticationError("User not found.")

        if not user["is_active"]:
            raise ForbiddenError("This account is inactive.")

        public = self._public_user(user)
        org = payload.get("org")
        org_id = int(org) if org is not None else None
        role = person_id = None
        if org_id is not None:
            membership = self.repo.org_membership(public["user_id"], org_id)
            if membership:
                role, person_id = membership["role"], membership["person_id"]
            if public["is_platform_admin"]:
                role = "admin"
        return {**public, "org_id": org_id, "role": role, "person_id": person_id}

    def _public_user(self, user: dict) -> dict:
        return {
            "user_id": user["user_id"],
            "email": user["email"],
            "first_name": user["first_name"],
            "last_name": user["last_name"],
            "full_name": user["full_name"],
            "is_active": user["is_active"],
            "is_verified": user["is_verified"],
            "is_platform_admin": bool(user.get("is_platform_admin", False)),
            "created_at": user["created_at"],
            "updated_at": user["updated_at"],
        }

    def _hash_password(self, password: str, *, iterations: int = PBKDF2_ITERATIONS) -> str:
        salt = secrets.token_hex(16)
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            salt.encode("utf-8"),
            iterations,
        )
        digest = base64.urlsafe_b64encode(derived).decode("utf-8")
        return f"pbkdf2_sha256${iterations}${salt}${digest}"

    def _needs_rehash(self, stored_hash: str) -> bool:
        try:
            algorithm, iterations_str, *_ = stored_hash.split("$", 3)
            return algorithm != "pbkdf2_sha256" or int(iterations_str) < PBKDF2_ITERATIONS
        except Exception:
            return True

    def _verify_password(self, password: str, stored_hash: str) -> bool:
        try:
            algorithm, iterations_str, salt, expected_digest = stored_hash.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False

            iterations = int(iterations_str)
            if iterations <= 0:
                return False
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
        now_ts = time.time()
        payload = {
            "sub": str(user_id),
            "email": email,
            "org": org_id,
            "jti": uuid.uuid4().hex,
            "iat": now_ts,
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
            "ver": token_revocation_store.current_generation(user_id),
            "exp": now_ts + float(self.token_ttl_hours) * 3600.0,
        }
        return jwt.encode(payload, self.secret, algorithm="HS256")

    def _decode_token(self, token: str) -> dict:
        try:
            payload = jwt.decode(
                token,
                self.secret,
                algorithms=["HS256"],
                issuer=JWT_ISSUER,
                audience=JWT_AUDIENCE,
                options={"require": ["exp", "iat", "iss", "aud", "jti", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationError("Authentication token has expired.") from exc
        except jwt.InvalidTokenError as exc:
            raise AuthenticationError("Invalid authentication token.") from exc

        if token_revocation_store.is_revoked(payload):
            raise AuthenticationError("Authentication token has been revoked.")
        return payload
