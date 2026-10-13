"""Membership administration for the active organization (org admins only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.database import get_db, transaction
from ..dependencies import require_org_admin
from ..repositories import org_repository
from ..repositories.audit_repository import AuditRepository
from ..schemas.org import MemberOut, RoleIn

router = APIRouter()


def _existing_role(conn, admin: dict, user_id: int) -> str:
    role = org_repository.member_role(conn, admin["org_id"], user_id)
    if role is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} is not a member of this organization.")
    return role


@router.get("/members", response_model=list[MemberOut])
def list_members(admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Members, guests and admins of the active organization."""
    return org_repository.list_members(conn, admin["org_id"])


@router.patch("/members/{user_id}", response_model=MemberOut)
def change_role(user_id: int, body: RoleIn, admin: dict = Depends(require_org_admin), conn=Depends(get_db)):
    """Change a member's role; the change is audited in the same transaction."""
    with transaction(conn) as tx:
        old = _existing_role(tx, admin, user_id)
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
        org_repository.remove_member(tx, admin["org_id"], user_id)
        AuditRepository(tx).log(
            action="MEMBER_REMOVE",
            resource_type="Membership",
            user_id=admin["user_id"],
            resource_id=str(user_id),
            details={"role": old},
        )
