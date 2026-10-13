"""Authentication API endpoints."""

from __future__ import annotations

import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, status

from api.config import settings
from api.database import get_connection, get_db
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import AuthResponse, LoginRequest, SignupRequest, SwitchOrgRequest, UserOut
from ..services.auth_service import AuthService

router = APIRouter()

# Identity returned for machine clients authenticating with the service token.
SERVICE_PRINCIPAL = {
    "user_id": 0,
    "email": "service@open-dateaubase",
    "full_name": "Service Account",
    "is_active": True,
    "is_verified": True,
    "created_at": datetime(1970, 1, 1, tzinfo=timezone.utc),
    "updated_at": datetime(1970, 1, 1, tzinfo=timezone.utc),
}


def get_audit_repo(conn=Depends(get_db)) -> AuditRepository:
    return AuditRepository(conn)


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
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    """Create a new user account and return a bearer token."""
    result = service.signup(
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
    )
    audit_repo.log(
        action="SIGNUP",
        resource_type="UserAccount",
        user_id=result["user"]["user_id"],
        resource_id=str(result["user"]["user_id"]),
        details={"email": result["user"]["email"], "full_name": result["user"]["full_name"]},
    )
    return result


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    service: AuthService = Depends(get_auth_service),
    audit_repo: AuditRepository = Depends(get_audit_repo),
):
    """Authenticate a user and return a bearer token."""
    result = service.login(
        email=payload.email,
        password=payload.password,
    )
    audit_repo.log(
        action="LOGIN",
        resource_type="UserAccount",
        user_id=result["user"]["user_id"],
        resource_id=str(result["user"]["user_id"]),
    )
    return result


@router.post("/switch-org", response_model=AuthResponse)
def switch_org(
    payload: SwitchOrgRequest,
    current_user=Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """Reissue the bearer token with another organization the user belongs to."""
    result = service.switch_org(current_user, payload.org_id)
    # This request's session is fixed to the old organization; the Person
    # belongs in the new one.
    conn = get_connection(payload.org_id)
    try:
        AuthRepository(conn).ensure_person(current_user["email"], current_user["full_name"])
    finally:
        conn.close()
    return result


@router.get("/me", response_model=UserOut)
def me(current_user=Depends(get_current_user)):
    """Return the currently authenticated user."""
    return current_user
