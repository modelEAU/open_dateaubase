"""Repository for audit log queries."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional

from api.dialect import Connection
from open_dateaubase.datetime_utils import to_utc_naive

from ..display_name import display_name


def audit_actor(user: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    """Extract ``(user_id, actor_details)`` from an authenticated principal dict.

    Human accounts populate ``UserAccount_ID``. Service tokens carry
    ``user_id == 0`` (no ``UserAccount`` row), so ``user_id`` is ``None``
    and ``service_token_id`` is recorded in ``details``.
    """
    service_token_id = user.get("service_token_id")
    if service_token_id is not None:
        return None, {"service_token_id": service_token_id}
    uid = user.get("user_id")
    return (int(uid) if uid else None), {}


def audit_actor_kwargs(
    user: dict[str, Any],
    details: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build ``user_id`` and ``details`` keyword arguments for ``AuditRepository.log``."""
    user_id, actor_details = audit_actor(user)
    merged = {**(details or {}), **actor_details} or None
    return {"user_id": user_id, "details": merged}


_FROM = """
            FROM dbo.[AuditLog] al
            LEFT JOIN dbo.[UserAccount] ua
                ON ua.[UserAccount_ID] = al.[UserAccount_ID]
"""


def _where(
    *,
    user_id: Optional[int],
    author: Optional[str],
    action: Optional[str],
    resource_type: Optional[str],
    from_dt: Optional[datetime],
    to_dt: Optional[datetime],
) -> tuple[str, list[Any]]:
    """The WHERE clause and its parameters, over ``_FROM``."""
    filters: list[str] = []
    params: list[Any] = []

    if user_id is not None:
        filters.append("al.[UserAccount_ID] = ?")
        params.append(user_id)
    if author and author.strip():
        needle = re.sub(r"([!%_\[])", r"!\1", author.strip().lower())
        filters.append(
            "(LOWER(CONCAT(ua.[FirstName], N' ', ua.[LastName])) LIKE ? ESCAPE '!'"
            " OR LOWER(ua.[Email]) LIKE ? ESCAPE '!')"
        )
        params += [f"%{needle}%"] * 2
    if action:
        filters.append("al.[Action] = ?")
        params.append(action)
    if resource_type:
        filters.append("al.[ResourceType] = ?")
        params.append(resource_type)
    if from_dt:
        filters.append("al.[Timestamp] >= ?")
        params.append(to_utc_naive(from_dt))
    if to_dt:
        filters.append("al.[Timestamp] <= ?")
        params.append(to_utc_naive(to_dt))

    return (f"WHERE {' AND '.join(filters)}" if filters else ""), params


class AuditRepository:
    def __init__(self, conn: Connection):
        self.conn = conn

    def log(
        self,
        action: str,
        resource_type: str,
        *,
        user_id: Optional[int] = None,
        resource_id: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        """Insert one audit log entry in the session's organization.

        Errors propagate: run it in the same ``transaction`` as the action it
        records, so the action fails when its record cannot be written.
        """
        details_json = json.dumps(details, default=str) if details else None
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO dbo.[AuditLog]
                ([UserAccount_ID], [Action], [ResourceType], [ResourceID], [Details])
            VALUES (?, ?, ?, ?, ?)
            """,
            user_id,
            action,
            resource_type,
            resource_id,
            details_json,
        )
        cursor.close()

    def list_logs(
        self,
        *,
        user_id: Optional[int] = None,
        author: Optional[str] = None,
        action: Optional[str] = None,
        resource_type: Optional[str] = None,
        from_dt: Optional[datetime] = None,
        to_dt: Optional[datetime] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """Entries newest first. ``author`` matches part of a name or an e-mail, in any case."""
        where, params = _where(
            user_id=user_id,
            author=author,
            action=action,
            resource_type=resource_type,
            from_dt=from_dt,
            to_dt=to_dt,
        )
        params += [offset, limit]

        cursor = self.conn.cursor()
        cursor.execute(
            f"""
            SELECT
                al.[AuditLog_ID],
                al.[UserAccount_ID],
                ua.[FirstName],
                ua.[LastName],
                ua.[Email],
                al.[Action],
                al.[ResourceType],
                al.[ResourceID],
                al.[Details],
                al.[Timestamp]
            {_FROM}
            {where}
            ORDER BY al.[Timestamp] DESC, al.[AuditLog_ID] DESC
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
            """,
            *params,
        )
        rows = cursor.fetchall()
        cursor.close()

        return [
            {
                "audit_log_id": r[0],
                "user_id": r[1],
                "full_name": display_name(r[2], r[3]) if r[2] is not None else None,
                "email": r[4],
                "action": r[5],
                "resource_type": r[6],
                "resource_id": r[7],
                "details": json.loads(r[8]) if r[8] else None,
                "timestamp": r[9],
            }
            for r in rows
        ]

    def count_logs(
        self,
        *,
        user_id: Optional[int] = None,
        author: Optional[str] = None,
        action: Optional[str] = None,
        resource_type: Optional[str] = None,
        from_dt: Optional[datetime] = None,
        to_dt: Optional[datetime] = None,
    ) -> int:
        where, params = _where(
            user_id=user_id,
            author=author,
            action=action,
            resource_type=resource_type,
            from_dt=from_dt,
            to_dt=to_dt,
        )
        cursor = self.conn.cursor()
        cursor.execute(f"SELECT COUNT(*) {_FROM} {where}", *params)
        count = cursor.fetchone()[0]
        cursor.close()
        return count
