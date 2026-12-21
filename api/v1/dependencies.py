"""Shared FastAPI dependencies.

Import ``audit_repo``, ``current_user`` and the role guards from here so
endpoints don't need to duplicate the dependency wiring.

Row-level security already confines every request to its active organization;
these guards decide what a user may do inside it.
"""

from __future__ import annotations

import os
from typing import Callable

from fastapi import Depends, Header, HTTPException, Request, status

from api.database import get_db
from .repositories import campaign_repository, ownership_repository
from .repositories.audit_repository import AuditRepository
from .repositories.auth_repository import AuthRepository
from .services.auth_service import AuthService, service_principal

CAMPAIGN_ROLES = ("viewer", "editor", "admin")


def get_auth_repo(conn=Depends(get_db, scope="function")) -> AuthRepository:
    return AuthRepository(conn)


def get_auth_service(repo: AuthRepository = Depends(get_auth_repo)) -> AuthService:
    return AuthService(repo)


def get_current_user(
    request: Request,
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

    # Resolved once per request by the middleware, which stamps the session too.
    service_token = getattr(request.state, "service_token", None)
    if service_token is not None:
        return service_principal(service_token)

    return service.get_current_user_from_token(token)


def get_audit_repo(conn=Depends(get_db, scope="function")) -> AuditRepository:
    return AuditRepository(conn)


def get_client_ip(request: Request) -> str:
    """Caller IP recorded with a failed login; proxy headers are trusted only when configured to."""
    if os.getenv("APP_TRUST_PROXY_HEADERS") == "1":
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def require_org_member(user: dict = Depends(get_current_user)) -> dict:
    """Admit org admins and members; refuse guests and users with no role here."""
    if user.get("role") not in ("admin", "member"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This organization's data is open to its admins and members only.",
        )
    return user


def require_org_role(user: dict = Depends(get_current_user)) -> dict:
    """Admit anyone with a role in the active organization, guests included."""
    if user.get("role") not in ("admin", "member", "guest"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You have no role in this organization.",
        )
    return user


def require_org_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an organization admin may do this.",
        )
    return user


def caller_person_id(user: dict = Depends(get_current_user)) -> int | None:
    """The person the caller is in the active organization, to record as the author of what they write.

    None when the caller is no person there: a service token acts for automation,
    and a platform admin who entered an organization without joining it is not one
    of its people.
    """
    return user.get("person_id")


def require_platform_admin(user: dict = Depends(get_current_user)) -> dict:
    """Admit platform admins only: they maintain what every organization shares."""
    if not user.get("is_platform_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a platform admin may do this.",
        )
    return user


# Route dependency for writes to tables every organization shares (vocabulary,
# equipment models, ...).
PLATFORM_ADMIN_ONLY = [Depends(require_platform_admin)]


def ensure_owner_or_admin(
    conn,
    user: dict,
    table: str,
    key_column: str,
    row_id: object,
    *,
    parent: tuple[str, str] | None = None,
    curated: bool = False,
) -> None:
    """Refuse unless ``user`` owns the row or is an org admin.

    A row no one owns is editable by admins only. A row that does not exist (or
    that row-level security hides) is left to the caller, which answers 404.
    When ``parent`` is ``(parent_table, fk_column)``, ownership is resolved from
    that parent table (e.g. ``SamplingPoint`` / ``ProcessUnit`` via ``Site``).
    When ``curated``, a row with no organization is one every organization
    reads and none may change.
    """
    if curated:
        org = ownership_repository.get_row_org(conn, table, key_column, row_id)
        if org is not None and org[0] is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This {table} row is shared by every organization; none may change it.",
            )
    if user["role"] == "admin":
        return
    row = ownership_repository.get_row_owner(conn, table, key_column, row_id, parent=parent)
    if row is not None and row[0] != user["user_id"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Only the {table}'s owner or an organization admin may change it.",
        )


def owner_or_admin(
    table: str,
    key_column: str,
    path_param: str,
    *,
    parent: tuple[str, str] | None = None,
    curated: bool = False,
) -> Callable[..., None]:
    """Guard an edit route with :func:`ensure_owner_or_admin`, the row named by ``path_param``."""

    def check(
        request: Request,
        user: dict = Depends(require_org_member),
        conn=Depends(get_db, scope="function"),
    ) -> None:
        ensure_owner_or_admin(
            conn, user, table, key_column, request.path_params[path_param], parent=parent, curated=curated
        )

    return check


def campaign_role(minimum: str) -> Callable[..., dict]:
    """Guard a campaign route: the user's role in ``campaign_id`` must reach ``minimum``.

    Org admins administer every campaign. Members are at least editors, as they
    may add data anywhere in the organization. Guests hold only the roles they
    were given; a campaign they hold none in does not exist for them.
    Returns the user with ``campaign_role`` set.
    """
    rank = CAMPAIGN_ROLES.index

    def check(campaign_id: int, user: dict = Depends(require_org_role), conn=Depends(get_db, scope="function")) -> dict:
        found = campaign_repository.collaborator_role(conn, campaign_id, user["user_id"])
        role = found[0] if found else None
        if user["role"] == "admin":
            role = "admin"
        elif user["role"] == "member":
            role = max(role or "editor", "editor", key=rank)
        if found is None or role is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Campaign {campaign_id} not found.")
        if rank(role) < rank(minimum):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This needs the {minimum} role in campaign {campaign_id}.",
            )
        return {**user, "campaign_role": role}

    return check


__all__ = [
    "caller_person_id",
    "campaign_role",
    "get_audit_repo",
    "get_auth_repo",
    "get_auth_service",
    "get_client_ip",
    "get_current_user",
    "ensure_owner_or_admin",
    "owner_or_admin",
    "PLATFORM_ADMIN_ONLY",
    "require_org_admin",
    "require_org_member",
    "require_org_role",
    "require_platform_admin",
]
