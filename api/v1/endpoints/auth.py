"""Authentication API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.database import get_connection, get_db, transaction
from ..dependencies import get_auth_repo, get_auth_service, get_current_user
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import AcceptInviteRequest, AuthResponse, LoginRequest, OrgChoice, SwitchOrgRequest, UserOut
from ..services.auth_service import AuthService

router = APIRouter()


@router.post("/invites/accept", response_model=AuthResponse)
def accept_invite(payload: AcceptInviteRequest):
    """Join an organization with a one-time invite and return a bearer token for it.

    Creates the account when the e-mail has none; an existing account gives its
    password. The acceptance is recorded in the organization's audit log in the
    same transaction.
    """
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
