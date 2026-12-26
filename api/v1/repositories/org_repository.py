"""Repository for an organization's memberships and service tokens.

Neither is filtered by row-level security (both are read before any
organization is active), so every query here names its organization.
"""

from __future__ import annotations

from typing import Optional

from api.dialect import NOW_UTC, Connection
from ..display_name import display_name


def list_members(conn: Connection, org_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ua.[UserAccount_ID], ua.[Email], ua.[FirstName], ua.[LastName], m.[Role]
        FROM dbo.[Membership] m
        JOIN dbo.[UserAccount] ua ON ua.[UserAccount_ID] = m.[UserAccount_ID]
        WHERE m.[Organization_ID] = ?
        ORDER BY ua.[LastName], ua.[FirstName]
        """,
        org_id,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [{"user_id": r[0], "email": r[1], "full_name": display_name(r[2], r[3]), "role": r[4]} for r in rows]


def list_members_lookup(conn: Connection, org_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ua.[UserAccount_ID], ua.[FirstName], ua.[LastName], m.[Role]
        FROM dbo.[Membership] m
        JOIN dbo.[UserAccount] ua ON ua.[UserAccount_ID] = m.[UserAccount_ID]
        WHERE m.[Organization_ID] = ?
        ORDER BY ua.[LastName], ua.[FirstName]
        """,
        org_id,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [{"user_id": r[0], "full_name": display_name(r[1], r[2]), "role": r[3]} for r in rows]


def member_role(conn: Connection, org_id: int, user_id: int) -> Optional[str]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Role] FROM dbo.[Membership] WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        org_id,
        user_id,
    )
    row = cursor.fetchone()
    cursor.close()
    return row[0] if row else None


def set_role(conn: Connection, org_id: int, user_id: int, role: str) -> None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE dbo.[Membership] SET [Role] = ? WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        role,
        org_id,
        user_id,
    )
    cursor.close()


def remove_member(conn: Connection, org_id: int, user_id: int) -> None:
    """Remove the membership and the user's campaign roles; the connection must
    be stamped with ``org_id`` (campaign roles are filtered by row-level security)."""
    cursor = conn.cursor()
    cursor.execute("DELETE FROM dbo.[CampaignMembership] WHERE [UserAccount_ID] = ?", user_id)
    cursor.execute(
        "DELETE FROM dbo.[Membership] WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        org_id,
        user_id,
    )
    cursor.close()


def admin_count(conn: Connection, org_id: int) -> int:
    """Admin memberships of ``org_id``, locked until the transaction ends so two
    concurrent demotions can't both see a second admin."""
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT COUNT(*) FROM {conn.locked('Membership')} WHERE [Organization_ID] = ? AND [Role] = 'admin'",
        org_id,
    )
    count = cursor.fetchone()[0]
    cursor.close()
    return count


def create_service_token(conn: Connection, org_id: int, label: str, token_hash: str, created_by: int) -> dict:
    cursor = conn.cursor()
    row = cursor.insert(
        "ServiceToken",
        {
            "Organization_ID": org_id,
            "Label": label,
            "TokenHash": token_hash,
            "CreatedByAccount_ID": created_by,
        },
        returning=["ServiceToken_ID", "CreatedAt"],
    ).fetchone()
    cursor.close()
    return {"service_token_id": row[0], "label": label, "created_at": row[1], "revoked_at": None}


def list_service_tokens(conn: Connection, org_id: int) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT [ServiceToken_ID], [Label], [CreatedAt], [RevokedAt] FROM dbo.[ServiceToken] "
        "WHERE [Organization_ID] = ? ORDER BY [CreatedAt]",
        org_id,
    ).fetchall()
    cursor.close()
    return [{"service_token_id": r[0], "label": r[1], "created_at": r[2], "revoked_at": r[3]} for r in rows]


def revoke_service_token(conn: Connection, org_id: int, token_id: int) -> bool:
    """Revoke an unrevoked token of ``org_id``; False when there is none."""
    cursor = conn.cursor()
    cursor.update(
        "ServiceToken",
        {"RevokedAt": NOW_UTC},
        {"ServiceToken_ID": token_id, "Organization_ID": org_id, "RevokedAt": None},
    )
    revoked = cursor.rowcount == 1
    cursor.close()
    return revoked
