"""Organizations, their invites, memberships and service tokens."""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, HTTPException

from api.dialect import IntegrityViolation
from api.database import get_connection, get_db, transaction
from ..dependencies import require_org_admin, require_org_member, require_platform_admin
from ..repositories import org_repository
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import InviteIn, InviteOut, OrgIn, OrgOut
from ..schemas.org import MemberLookupOut, MemberOut, RoleIn, ServiceTokenCreated, ServiceTokenIn, ServiceTokenOut
from ..services.auth_service import AuthService, hash_token

router = APIRouter()
invites_router = APIRouter()
orgs_router = APIRouter()


@orgs_router.post("", response_model=OrgOut, status_code=201)
def create_org(body: OrgIn, root: dict = Depends(require_platform_admin)):
    """Create an organization and an invite for its first admin (platform admins only)."""
    conn = get_connection()
    try:
        with transaction(conn) as tx:
            repo = AuthRepository(tx)
            org_id = repo.create_org(body.name)
            repo.enter_org(org_id)
            invite = AuthService(repo).create_invite(org_id, "admin", root["user_id"])
            AuditRepository(tx).log(
                action="ORG_CREATE",
                resource_type="Organization",
                user_id=root["user_id"],
                resource_id=str(org_id),
                details={"name": body.name, "invite_id": invite["invite_id"]},
            )
    except IntegrityViolation as exc:
        if exc.kind != "unique":
            raise
        raise HTTPException(status_code=409, detail=f"An organization named {body.name!r} already exists.") from exc
    finally:
        conn.close()
    return {"org_id": org_id, "name": body.name, "invite": invite}


@invites_router.post("", response_model=InviteOut, status_code=201)
def create_invite(body: InviteIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Create a one-time invite into the active organization; the token is shown only once."""
    invite = AuthService(AuthRepository(conn)).create_invite(admin["org_id"], body.role, admin["user_id"])
    AuditRepository(conn).log(
        action="INVITE_CREATE",
        resource_type="Invite",
        user_id=admin["user_id"],
        resource_id=str(invite["invite_id"]),
        details={"role": body.role},
    )
    return invite


def _existing_role(conn, admin: dict, user_id: int) -> str:
    role = org_repository.member_role(conn, admin["org_id"], user_id)
    if role is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} is not a member of this organization.")
    return role


def _keep_an_admin(conn, org_id: int, old_role: str, new_role: str | None) -> None:
    """Refuse to leave the organization without an admin membership.

    Platform admins don't count: an organization must be able to run itself.
    """
    if old_role == "admin" and new_role != "admin" and org_repository.admin_count(conn, org_id) <= 1:
        raise HTTPException(
            status_code=409,
            detail="This is the organization's last admin; make another member admin first.",
        )


@router.get("/members", response_model=list[MemberOut])
def list_members(admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Members, guests and admins of the active organization."""
    return org_repository.list_members(conn, admin["org_id"])


@router.get("/members/lookup", response_model=list[MemberLookupOut])
def list_members_lookup(user: dict = Depends(require_org_member), conn=Depends(get_db, scope="function")):
    """Read-only member names and roles of the active organization for collaborator pickers."""
    return org_repository.list_members_lookup(conn, user["org_id"])


@router.patch("/members/{user_id}", response_model=MemberOut)
def change_role(user_id: int, body: RoleIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Change a member's role; the change is audited in the same transaction."""
    old = _existing_role(conn, admin, user_id)
    _keep_an_admin(conn, admin["org_id"], old, body.role)
    org_repository.set_role(conn, admin["org_id"], user_id, body.role)
    AuditRepository(conn).log(
        action="ROLE_CHANGE",
        resource_type="Membership",
        user_id=admin["user_id"],
        resource_id=str(user_id),
        details={"from": old, "to": body.role},
    )
    return next(m for m in org_repository.list_members(conn, admin["org_id"]) if m["user_id"] == user_id)


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: int, admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Remove a member from the organization. Their data stays with it."""
    old = _existing_role(conn, admin, user_id)
    _keep_an_admin(conn, admin["org_id"], old, None)
    org_repository.remove_member(conn, admin["org_id"], user_id)
    AuditRepository(conn).log(
        action="MEMBER_REMOVE",
        resource_type="Membership",
        user_id=admin["user_id"],
        resource_id=str(user_id),
        details={"role": old},
    )


@router.get("/service-tokens", response_model=list[ServiceTokenOut])
def list_service_tokens(admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """The active organization's service tokens, revoked ones included."""
    return org_repository.list_service_tokens(conn, admin["org_id"])


@router.post("/service-tokens", response_model=ServiceTokenCreated, status_code=201)
def create_service_token(body: ServiceTokenIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Create a token that acts as a member of the active organization; it is shown only once."""
    token = secrets.token_urlsafe(32)
    created = org_repository.create_service_token(conn, admin["org_id"], body.label, hash_token(token), admin["user_id"])
    AuditRepository(conn).log(
        action="SERVICE_TOKEN_CREATE",
        resource_type="ServiceToken",
        user_id=admin["user_id"],
        resource_id=str(created["service_token_id"]),
        details={"label": body.label},
    )
    return {**created, "token": token}


@router.delete("/service-tokens/{token_id}", status_code=204)
def revoke_service_token(token_id: int, admin: dict = Depends(require_org_admin), conn=Depends(get_db, scope="function")):
    """Revoke a token; requests carrying it are refused from then on."""
    if not org_repository.revoke_service_token(conn, admin["org_id"], token_id):
        raise HTTPException(status_code=404, detail=f"No active service token {token_id} in this organization.")
    AuditRepository(conn).log(
        action="SERVICE_TOKEN_REVOKE",
        resource_type="ServiceToken",
        user_id=admin["user_id"],
        resource_id=str(token_id),
    )
