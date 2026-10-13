"""Authentication API endpoints."""

from __future__ import annotations

import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, status

from api.config import settings
from api.database import get_connection, get_db, transaction
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import AuthResponse, LoginRequest, SignupRequest, SwitchOrgRequest, UserOut
from ..services.auth_service import SERVICE_TOKEN_ORG_ID, AuthService

router = APIRouter()

# Identity returned for machine clients authenticating with the service token.
SERVICE_PRINCIPAL = {
    "user_id": 0,
    "email": "service@open-dateaubase",
    "full_name": "Service Account",
    "is_active": True,
    "is_verified": True,
    "is_platform_admin": False,
    "created_at": datetime(1970, 1, 1, tzinfo=timezone.utc),
    "updated_at": datetime(1970, 1, 1, tzinfo=timezone.utc),
    "org_id": SERVICE_TOKEN_ORG_ID,
    "role": "admin",
}


def get_auth_repo(conn=Depends(get_db)):
    return AuthRepository(conn)


def get_auth_service(repo=Depends(get_auth_repo)):
    return AuthService(repo)


def get_current_user(
    authorization: str | None = Header(default=None),
    service: AuthService = Depends(get_auth_service),
):
    """Extract and validate bearer token from Authorization header."""
    if authorization is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header.",
        )

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Authorization header.",
        )

    if settings.service_token and hmac.compare_digest(token, settings.service_token):
        return SERVICE_PRINCIPAL

    return service.get_current_user_from_token(token)


@router.post("/signup", response_model=AuthResponse)
def signup(
    payload: SignupRequest,
    service: AuthService = Depends(get_auth_service),
):
    """Create a new user account and return a bearer token.

    The account belongs to no organization yet, so there is no audit log to
    record it in.
    """
    return service.signup(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, conn=Depends(get_db)):
    """Authenticate a user and return a bearer token for their first organization.

    The login is recorded in that organization's audit log in the same
    transaction; if the record cannot be written, the login fails.
    """
    with transaction(conn) as tx:
        result = AuthService(AuthRepository(tx)).login(email=payload.email, password=payload.password)
        if result["org_id"] is not None:
            user_id = result["user"]["user_id"]
            AuditRepository(tx).log(
                action="LOGIN", resource_type="UserAccount", user_id=user_id, resource_id=str(user_id)
            )
    return result


@router.post("/switch-org", response_model=AuthResponse)
def switch_org(
    payload: SwitchOrgRequest,
    current_user=Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Reissue the bearer token for another organization.

    Members switch into organizations they belong to; a platform admin may enter
    any organization. Either is recorded in the entered organization's audit
    log, and the switch fails if that record cannot be written.
    """
    result = service.switch_org(current_user, payload.org_id)
    user_id = current_user["user_id"]
    # This request's session is fixed to the old organization; the Person and
    # the audit record belong in the new one.
    conn = get_connection(payload.org_id, user_id=user_id)
    try:
        with transaction(conn) as tx:
            AuthRepository(tx).ensure_person(current_user["email"], current_user["full_name"])
            AuditRepository(tx).log(
                action="PLATFORM_ADMIN_ENTRY" if result.pop("platform_admin_entry") else "ORG_SWITCH",
                resource_type="Organization",
                user_id=user_id,
                resource_id=str(payload.org_id),
            )
    finally:
        conn.close()
    return result


@router.get("/me", response_model=UserOut)
def me(current_user=Depends(get_current_user)):
    """Return the currently authenticated user."""
    return current_user
