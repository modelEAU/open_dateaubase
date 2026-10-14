"""Repository for authentication queries."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pyodbc

from api.database import stamp_org
from . import campaign_repository


class AuthRepository:
    def __init__(self, conn: pyodbc.Connection):
        self.conn = conn

    def get_user_by_email(self, email: str) -> Optional[dict]:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT
                [UserAccount_ID],
                [Email],
                [FullName],
                [PasswordHash],
                [IsActive],
                [IsVerified],
                [CreatedAt],
                [UpdatedAt],
                [IsPlatformAdmin]
            FROM dbo.[UserAccount]
            WHERE [Email] = ?
            """,
            email,
        )
        row = cursor.fetchone()
        cursor.close()

        if not row:
            return None

        return {
            "user_id": row[0],
            "email": row[1],
            "full_name": row[2],
            "password_hash": row[3],
            "is_active": bool(row[4]),
            "is_verified": bool(row[5]),
            "created_at": row[6],
            "updated_at": row[7],
            "is_platform_admin": bool(row[8]),
        }

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            SELECT
                [UserAccount_ID],
                [Email],
                [FullName],
                [PasswordHash],
                [IsActive],
                [IsVerified],
                [CreatedAt],
                [UpdatedAt],
                [IsPlatformAdmin]
            FROM dbo.[UserAccount]
            WHERE [UserAccount_ID] = ?
            """,
            user_id,
        )
        row = cursor.fetchone()
        cursor.close()

        if not row:
            return None

        return {
            "user_id": row[0],
            "email": row[1],
            "full_name": row[2],
            "password_hash": row[3],
            "is_active": bool(row[4]),
            "is_verified": bool(row[5]),
            "created_at": row[6],
            "updated_at": row[7],
            "is_platform_admin": bool(row[8]),
        }

    def enter_org(self, org_id: int) -> None:
        """Stamp this still-unstamped connection with ``org_id``."""
        stamp_org(self.conn, org_id)

    def ensure_person(self, email: str, full_name: str) -> None:
        """Give the account a Person row if no person already carries its e-mail.

        Records name a Person; accounts name an e-mail. The two are joined on the
        address, so an account with no Person can never be named as an author.
        Persons belong to an organization: the connection must be stamped.
        """
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT TOP 1 [Person_ID] FROM dbo.[Person] WHERE [Email] = ?",
            email,
        )
        if cursor.fetchone() is not None:
            cursor.close()
            return

        first, _, last = (full_name or "").strip().partition(" ")
        cursor.execute(
            "INSERT INTO dbo.[Person] ([FirstName], [LastName], [Email], [IsActive])"
            " VALUES (?, ?, ?, 1)",
            first or email,
            last or None,
            email,
        )
        self.conn.commit()
        cursor.close()

    def create_user(self, email: str, full_name: str, password_hash: str) -> dict:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO dbo.[UserAccount] (
                [Email],
                [FullName],
                [PasswordHash],
                [IsActive],
                [IsVerified]
            )
            OUTPUT
                INSERTED.[UserAccount_ID],
                INSERTED.[Email],
                INSERTED.[FullName],
                INSERTED.[IsActive],
                INSERTED.[IsVerified],
                INSERTED.[CreatedAt],
                INSERTED.[UpdatedAt]
            VALUES (?, ?, ?, 1, 1)
            """,
            email,
            full_name,
            password_hash,
        )
        row = cursor.fetchone()
        self.conn.commit()
        cursor.close()

        return {
            "user_id": row[0],
            "email": row[1],
            "full_name": row[2],
            "is_active": bool(row[3]),
            "is_verified": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
        }

    def first_org_id(self, user_id: int) -> Optional[int]:
        """The organization a fresh login lands in: the user's earliest membership."""
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT TOP 1 [Organization_ID] FROM dbo.[Membership] "
            "WHERE [UserAccount_ID] = ? ORDER BY [Membership_ID]",
            user_id,
        )
        row = cursor.fetchone()
        cursor.close()
        return row[0] if row else None

    def org_role(self, user_id: int, org_id: int) -> Optional[str]:
        """The user's role in ``org_id``, or None when not a member."""
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT [Role] FROM dbo.[Membership] WHERE [UserAccount_ID] = ? AND [Organization_ID] = ?",
            user_id,
            org_id,
        )
        row = cursor.fetchone()
        cursor.close()
        return row[0] if row else None

    def is_member(self, user_id: int, org_id: int) -> bool:
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT 1 FROM dbo.[Membership] WHERE [UserAccount_ID] = ? AND [Organization_ID] = ?",
            user_id,
            org_id,
        )
        row = cursor.fetchone()
        cursor.close()
        return row is not None

    def add_membership(self, user_id: int, org_id: int, role: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "INSERT INTO dbo.[Membership] ([UserAccount_ID], [Organization_ID], [Role]) VALUES (?, ?, ?)",
            user_id,
            org_id,
            role,
        )
        self.conn.commit()
        cursor.close()

    def list_orgs(self, user_id: int, every_org: bool = False) -> list[dict]:
        """Organizations the user can enter, with their role there (None where not a member)."""
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT o.[Organization_ID], o.[Name], m.[Role] FROM dbo.[Organization] o "
            "LEFT JOIN dbo.[Membership] m ON m.[Organization_ID] = o.[Organization_ID] "
            "AND m.[UserAccount_ID] = ? "
            "WHERE m.[Membership_ID] IS NOT NULL OR ? = 1 ORDER BY o.[Name]",
            user_id,
            1 if every_org else 0,
        )
        rows = [{"org_id": r[0], "name": r[1], "role": r[2]} for r in cursor.fetchall()]
        cursor.close()
        return rows

    def org_name(self, org_id: int) -> Optional[str]:
        cursor = self.conn.cursor()
        row = cursor.execute(
            "SELECT [Name] FROM dbo.[Organization] WHERE [Organization_ID] = ?", org_id
        ).fetchone()
        cursor.close()
        return row[0] if row else None

    def grant_platform_admin(self, user_id: int) -> None:
        cursor = self.conn.cursor()
        cursor.execute("UPDATE dbo.[UserAccount] SET [IsPlatformAdmin] = 1 WHERE [UserAccount_ID] = ?", user_id)
        self.conn.commit()
        cursor.close()

    def create_org(self, name: str) -> int:
        cursor = self.conn.cursor()
        row = cursor.execute(
            "INSERT INTO dbo.[Organization] ([Name]) OUTPUT INSERTED.[Organization_ID] VALUES (?)",
            name,
        ).fetchone()
        self.conn.commit()
        cursor.close()
        return row[0]

    def create_invite(
        self,
        org_id: int,
        role: str,
        token_hash: str,
        created_by: int,
        ttl_days: int,
        campaign_id: int | None = None,
        campaign_role: str | None = None,
    ) -> tuple[int, datetime]:
        """Store an invite; returns its id and UTC expiry."""
        cursor = self.conn.cursor()
        row = cursor.execute(
            """
            INSERT INTO dbo.[Invite]
                ([Organization_ID], [Role], [TokenHash], [ExpiresAt], [CreatedByAccount_ID], [Campaign_ID], [CampaignRole])
            OUTPUT INSERTED.[Invite_ID], INSERTED.[ExpiresAt]
            VALUES (?, ?, ?, DATEADD(day, ?, SYSUTCDATETIME()), ?, ?, ?)
            """,
            org_id,
            role,
            token_hash,
            ttl_days,
            created_by,
            campaign_id,
            campaign_role,
        ).fetchone()
        self.conn.commit()
        cursor.close()
        return row[0], row[1]

    def consume_invite(self, token_hash: str) -> Optional[dict]:
        """Mark an unused, unexpired invite accepted and return it; None otherwise.

        A single UPDATE, so two concurrent accepts can't both succeed.
        """
        cursor = self.conn.cursor()
        row = cursor.execute(
            """
            UPDATE dbo.[Invite] SET [AcceptedAt] = SYSUTCDATETIME()
            OUTPUT INSERTED.[Invite_ID], INSERTED.[Organization_ID], INSERTED.[Role],
                   INSERTED.[Campaign_ID], INSERTED.[CampaignRole]
            WHERE [TokenHash] = ? AND [AcceptedAt] IS NULL AND [ExpiresAt] > SYSUTCDATETIME()
            """,
            token_hash,
        ).fetchone()
        self.conn.commit()
        cursor.close()
        if row is None:
            return None
        return {"invite_id": row[0], "org_id": row[1], "role": row[2], "campaign_id": row[3], "campaign_role": row[4]}

    def find_service_token(self, token_hash: str) -> Optional[dict]:
        cursor = self.conn.cursor()
        row = cursor.execute(
            "SELECT [ServiceToken_ID], [Organization_ID], [Label], [CreatedAt] FROM dbo.[ServiceToken] "
            "WHERE [TokenHash] = ? AND [RevokedAt] IS NULL",
            token_hash,
        ).fetchone()
        cursor.close()
        if row is None:
            return None
        return {"service_token_id": row[0], "org_id": row[1], "label": row[2], "created_at": row[3]}

    def set_invite_acceptor(self, invite_id: int, user_id: int) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE dbo.[Invite] SET [AcceptedByAccount_ID] = ? WHERE [Invite_ID] = ?",
            user_id,
            invite_id,
        )
        self.conn.commit()
        cursor.close()

    def add_campaign_role(self, campaign_id: int, user_id: int, role: str) -> None:
        """Give the user ``role`` in the campaign; the connection must be stamped."""
        campaign_repository.set_collaborator(self.conn, campaign_id, user_id, role)
