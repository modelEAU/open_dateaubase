"""Shared FastAPI dependencies.

Import ``audit_repo``, ``current_user`` and the role guards from here so
endpoints don't need to duplicate the dependency wiring.

Row-level security already confines every request to its active organization;
these guards decide what a user may do inside it.
"""

from __future__ import annotations

from typing import Callable

from fastapi import Depends, HTTPException, Request, status

from api.database import get_db
from .endpoints.auth import get_current_user
from .repositories.audit_repository import AuditRepository


def get_audit_repo(conn=Depends(get_db)) -> AuditRepository:
    return AuditRepository(conn)


def require_org_member(user: dict = Depends(get_current_user)) -> dict:
    """Admit org admins and members; refuse guests and users with no role here."""
    if user.get("role") not in ("admin", "member"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This organization's data is open to its admins and members only.",
        )
    return user


def require_org_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an organization admin may do this.",
        )
    return user


def require_platform_admin(user: dict = Depends(get_current_user)) -> dict:
    """Admit platform admins only: they maintain what every organization shares."""
    if not user.get("is_platform_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a platform admin may do this.",
        )
    return user


# Route dependency for writes to tables every organization shares (vocabulary,
# equipment models, watersheds, laboratories, ...).
PLATFORM_ADMIN_ONLY = [Depends(require_platform_admin)]


def owner_or_admin(table: str, key_column: str, path_param: str) -> Callable[..., None]:
    """Guard an edit route: only the row's owner or an org admin may change it.

    A row no one owns is editable by admins only. A row that does not exist (or
    that row-level security hides) is left to the endpoint, which answers 404.
    """

    def check(
        request: Request,
        user: dict = Depends(require_org_member),
        conn=Depends(get_db),
    ) -> None:
        if user["role"] == "admin":
            return
        cursor = conn.cursor()
        row = cursor.execute(
            f"SELECT [OwnerAccount_ID] FROM dbo.[{table}] WHERE [{key_column}] = ?",
            request.path_params[path_param],
        ).fetchone()
        cursor.close()
        if row is not None and row[0] != user["user_id"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Only the {table}'s owner or an organization admin may change it.",
            )

    return check


__all__ = [
    "get_audit_repo",
    "get_current_user",
    "owner_or_admin",
    "PLATFORM_ADMIN_ONLY",
    "require_org_admin",
    "require_org_member",
    "require_platform_admin",
]
