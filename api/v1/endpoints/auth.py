"""Authentication API endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Header, Request

from api.database import get_connection, get_db, transaction
from ..dependencies import get_auth_repo, get_auth_service, get_client_ip, get_current_user
from ..errors import AuthenticationError, ForbiddenError
from ..rate_limit import auth_rate_limiter
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import (
    AcceptInviteRequest,
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    OrgChoice,
    SwitchOrgRequest,
    UserOut,
)
from ..services.auth_service import AuthService, _bearer

logger = logging.getLogger(__name__)
router = APIRouter()


def _record_failed_login(conn, *, email: str, reason: str, client_ip: str) -> None:
    """Best-effort audit record for a failed login attempt (never logs passwords)."""
    logger.warning("Failed login attempt for email=%s ip=%s", email, client_ip)
    try:
        repo = AuthRepository(conn)
        user = repo.get_user_by_email(email)
        user_id = user.get("user_id") if isinstance(user, dict) else None
        org_id = repo.first_org_id(user_id) if user_id is not None else None
        if org_id is not None:
            repo.enter_org(org_id)
            AuditRepository(conn).log(
                action="LOGIN_FAILED",
                resource_type="UserAccount",
                user_id=user_id,
                resource_id=str(user_id),
                details={"email": email, "reason": reason, "ip": client_ip},
            )
    except Exception:
        logger.warning("Could not write LOGIN_FAILED audit entry for %s", email, exc_info=True)


@router.post("/invites/accept", response_model=AuthResponse)
def accept_invite(payload: AcceptInviteRequest, request: Request):
    """Join an organization with a one-time invite and return a bearer token for it.

    Creates the account when the e-mail has none; an existing account gives its
    password. The acceptance is recorded in the organization's audit log in the
    same transaction.
    """
    auth_rate_limiter.enforce("invite_accept", ip=get_client_ip(request), account=payload.email)
    # The invite names the organization, so the session is stamped only once
    # the invite is read.
    conn = get_connection()
    try:
        with transaction(conn) as tx:
            result = AuthService(AuthRepository(tx)).accept_invite(
                token=payload.token,
                email=payload.email,
                password=payload.password,
                first_name=payload.first_name,
                last_name=payload.last_name,
            )
            AuditRepository(tx).log(
                action="INVITE_ACCEPT",
                resource_type="Invite",
                user_id=result["user"]["user_id"],
                resource_id=str(result.pop("invite_id")),
            )
    finally:
        conn.close()
    return result


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, conn=Depends(get_db)):
    """Authenticate a user and return a bearer token for their first organization.

    The login is recorded in that organization's audit log in the same
    transaction; if the record cannot be written, the login fails.
    """
    client_ip = get_client_ip(request)
    auth_rate_limiter.enforce("login", ip=client_ip, account=payload.email)
    try:
        with transaction(conn) as tx:
            result = AuthService(AuthRepository(tx)).login(email=payload.email, password=payload.password)
            if result["org_id"] is not None:
                user_id = result["user"]["user_id"]
                AuditRepository(tx).log(
                    action="LOGIN", resource_type="UserAccount", user_id=user_id, resource_id=str(user_id)
                )
    except (AuthenticationError, ForbiddenError) as exc:
        _record_failed_login(conn, email=payload.email, reason=str(exc), client_ip=client_ip)
        raise
    return result


@router.post("/logout")
def logout(
    authorization: str | None = Header(default=None),
    current_user=Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
    conn=Depends(get_db),
):
    """Revoke the caller's current JWT immediately and record the logout event."""
    token = _bearer(authorization)
    if current_user.get("service_token_id") is None and token is not None:
        service.logout(token)
    if current_user.get("org_id") is not None:
        with transaction(conn) as tx:
            AuditRepository(tx).log(
                action="LOGOUT",
                resource_type="UserAccount",
                user_id=current_user["user_id"],
                resource_id=str(current_user["user_id"]),
            )
    return {"status": "logged_out"}


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user=Depends(get_current_user),
    conn=Depends(get_db),
):
    """Update the authenticated user's password and revoke all previously issued JWTs."""
    if current_user.get("service_token_id") is not None:
        raise ForbiddenError("Service tokens cannot change passwords.")
    with transaction(conn) as tx:
        AuthService(AuthRepository(tx)).change_password(
            user_id=current_user["user_id"],
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
        if current_user.get("org_id") is not None:
            AuditRepository(tx).log(
                action="PASSWORD_CHANGE",
                resource_type="UserAccount",
                user_id=current_user["user_id"],
                resource_id=str(current_user["user_id"]),
            )
    return {"status": "password_changed"}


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
    # This request's session is fixed to the old organization; the audit record
    # belongs in the new one.
    conn = get_connection(payload.org_id, user_id=user_id)
    try:
        with transaction(conn) as tx:
            AuditRepository(tx).log(
                action="PLATFORM_ADMIN_ENTRY" if result.pop("platform_admin_entry") else "ORG_SWITCH",
                resource_type="Organization",
                user_id=user_id,
                resource_id=str(payload.org_id),
            )
    finally:
        conn.close()
    return result


@router.get("/orgs", response_model=list[OrgChoice])
def orgs(current_user=Depends(get_current_user), repo: AuthRepository = Depends(get_auth_repo)):
    """Organizations the caller can switch into; a platform admin may enter any."""
    if current_user.get("service_token_id") is not None:
        org_id = current_user["org_id"]
        return [{"org_id": org_id, "name": repo.org_name(org_id), "role": current_user["role"]}]
    return repo.list_orgs(current_user["user_id"], every_org=bool(current_user.get("is_platform_admin")))


@router.get("/me", response_model=UserOut)
def me(current_user=Depends(get_current_user)):
    """Return the currently authenticated user."""
    return current_user
