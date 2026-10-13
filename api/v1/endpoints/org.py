"""Organizations, their invites and their memberships."""

from __future__ import annotations

import pyodbc
from fastapi import APIRouter, Depends, HTTPException

from api.database import get_connection, get_db, transaction
from ..dependencies import require_org_admin, require_platform_admin
from ..repositories import org_repository
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import InviteIn, InviteOut, OrgIn, OrgOut
from ..schemas.org import MemberOut, RoleIn
from ..services.auth_service import AuthService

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
    except pyodbc.IntegrityError as exc:
        raise HTTPException(status_code=409, detail=f"An organization named {body.name!r} already exists.") from exc
    finally:
        conn.close()
    return {"org_id": org_id, "name": body.name, "invite": invite}


@invites_router.post("", response_model=InviteOut, status_code=201)
def create_invite(body: InviteIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Create a one-time invite into the active organization; the token is shown only once."""
    with transaction(conn) as tx:
        invite = AuthService(AuthRepository(tx)).create_invite(admin["org_id"], body.role, admin["user_id"])
        AuditRepository(tx).log(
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
def list_members(admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Members, guests and admins of the active organization."""
    return org_repository.list_members(conn, admin["org_id"])


@router.patch("/members/{user_id}", response_model=MemberOut)
def change_role(user_id: int, body: RoleIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Change a member's role; the change is audited in the same transaction."""
    with transaction(conn) as tx:
        old = _existing_role(tx, admin, user_id)
        _keep_an_admin(tx, admin["org_id"], old, body.role)
        org_repository.set_role(tx, admin["org_id"], user_id, body.role)
        AuditRepository(tx).log(
            action="ROLE_CHANGE",
            resource_type="Membership",
            user_id=admin["user_id"],
            resource_id=str(user_id),
            details={"from": old, "to": body.role},
        )
    return next(m for m in org_repository.list_members(conn, admin["org_id"]) if m["user_id"] == user_id)


@router.delete("/members/{user_id}", status_code=204)
def remove_member(user_id: int, admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Remove a member from the organization. Their data stays with it."""
    with transaction(conn) as tx:
        old = _existing_role(tx, admin, user_id)
        _keep_an_admin(tx, admin["org_id"], old, None)
        org_repository.remove_member(tx, admin["org_id"], user_id)
        AuditRepository(tx).log(
            action="MEMBER_REMOVE",
            resource_type="Membership",
            user_id=admin["user_id"],
            resource_id=str(user_id),
            details={"role": old},
        )
