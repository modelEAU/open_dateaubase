"""Repository for an organization's memberships.

Membership is not filtered by row-level security (login reads it before any
organization is active), so every query here names its organization.
"""

from __future__ import annotations

from typing import Optional

import pyodbc


def list_members(conn: pyodbc.Connection, org_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ua.[UserAccount_ID], ua.[Email], ua.[FullName], m.[Role]
        FROM dbo.[Membership] m
        JOIN dbo.[UserAccount] ua ON ua.[UserAccount_ID] = m.[UserAccount_ID]
        WHERE m.[Organization_ID] = ?
        ORDER BY ua.[FullName]
        """,
        org_id,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [{"user_id": r[0], "email": r[1], "full_name": r[2], "role": r[3]} for r in rows]


def member_role(conn: pyodbc.Connection, org_id: int, user_id: int) -> Optional[str]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Role] FROM dbo.[Membership] WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        org_id,
        user_id,
    )
    row = cursor.fetchone()
    cursor.close()
    return row[0] if row else None


def set_role(conn: pyodbc.Connection, org_id: int, user_id: int, role: str) -> None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE dbo.[Membership] SET [Role] = ? WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        role,
        org_id,
        user_id,
    )
    conn.commit()
    cursor.close()


def remove_member(conn: pyodbc.Connection, org_id: int, user_id: int) -> None:
    """Remove the membership and the user's campaign roles; the connection must
    be stamped with ``org_id`` (campaign roles are filtered by row-level security)."""
    cursor = conn.cursor()
    cursor.execute("DELETE FROM dbo.[CampaignMembership] WHERE [UserAccount_ID] = ?", user_id)
    cursor.execute(
        "DELETE FROM dbo.[Membership] WHERE [Organization_ID] = ? AND [UserAccount_ID] = ?",
        org_id,
        user_id,
    )
    conn.commit()
    cursor.close()


def admin_count(conn: pyodbc.Connection, org_id: int) -> int:
    """Admin memberships of ``org_id``, locked until the transaction ends so two
    concurrent demotions can't both see a second admin."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT COUNT(*) FROM dbo.[Membership] WITH (UPDLOCK, HOLDLOCK) "
        "WHERE [Organization_ID] = ? AND [Role] = 'admin'",
        org_id,
    )
    count = cursor.fetchone()[0]
    cursor.close()
    return count
