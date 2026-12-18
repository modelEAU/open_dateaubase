"""Repository for authentication queries."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

import pyodbc

from api.database import stamp_org
from ..display_name import display_name
from ..errors import ConflictError
from . import campaign_repository


def _user_row(row) -> dict:
    return {
        "user_id": row[0],
        "email": row[1],
        "first_name": row[2],
        "last_name": row[3],
        "full_name": display_name(row[2], row[3]),
        "password_hash": row[4],
        "is_active": bool(row[5]),
        "is_verified": bool(row[6]),
        "created_at": row[7],
        "updated_at": row[8],
        "is_platform_admin": bool(row[9]),
        "token_version": row[10],
    }


_USER_COLUMNS = (
    "[UserAccount_ID], [Email], [FirstName], [LastName], [PasswordHash], [IsActive], [IsVerified],"
    " [CreatedAt], [UpdatedAt], [IsPlatformAdmin], [TokenVersion]"
)


class AuthRepository:
    def __init__(self, conn: pyodbc.Connection):
        self.conn = conn

    def get_user_by_email(self, email: str) -> Optional[dict]:
        cursor = self.conn.cursor()
        cursor.execute(f"SELECT {_USER_COLUMNS} FROM dbo.[UserAccount] WHERE [Email] = ?", email)
        row = cursor.fetchone()
        cursor.close()
        return _user_row(row) if row else None

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        cursor = self.conn.cursor()
        cursor.execute(f"SELECT {_USER_COLUMNS} FROM dbo.[UserAccount] WHERE [UserAccount_ID] = ?", user_id)
        row = cursor.fetchone()
        cursor.close()
        return _user_row(row) if row else None

    def enter_org(self, org_id: int) -> None:
        """Stamp this still-unstamped connection with ``org_id``."""
        stamp_org(self.conn, org_id)

    def create_user(self, email: str, first_name: str, last_name: str, password_hash: str) -> dict:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            INSERT INTO dbo.[UserAccount] ([Email], [FirstName], [LastName], [PasswordHash], [IsActive], [IsVerified])
            OUTPUT INSERTED.[UserAccount_ID], INSERTED.[Email], INSERTED.[FirstName], INSERTED.[LastName],
                   INSERTED.[PasswordHash], INSERTED.[IsActive], INSERTED.[IsVerified],
                   INSERTED.[CreatedAt], INSERTED.[UpdatedAt], INSERTED.[IsPlatformAdmin],
                   INSERTED.[TokenVersion]
            VALUES (?, ?, ?, ?, 1, 1)
            """,
            email,
            first_name,
            last_name,
            password_hash,
        )
        row = cursor.fetchone()
        self.conn.commit()
        cursor.close()
        return _user_row(row)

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

    def org_membership(self, user_id: int, org_id: int) -> Optional[dict]:
        """The user's role and person in ``org_id``, or None when not a member."""
        cursor = self.conn.cursor()
        cursor.execute(
            "SELECT [Role], [Person_ID] FROM dbo.[Membership] WHERE [UserAccount_ID] = ? AND [Organization_ID] = ?",
            user_id,
            org_id,
        )
        row = cursor.fetchone()
        cursor.close()
        return {"role": row[0], "person_id": row[1]} if row else None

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

    def join_org(self, user: dict, org_id: int, role: str) -> int:
        """Make the user a member of ``org_id`` and return the person they are there.

        The connection must be stamped with ``org_id``. A login is one person
        per organization: the organization's own person carrying the account's
        e-mail address when there is exactly one and no login holds it yet,
        otherwise a new person made from the account's names. Joining again
        returns the membership's person without writing anything. An address
        held by a person who is another login's, or by two people, is refused:
        which person this is cannot be told.
        """
        cursor = self.conn.cursor()
        row = cursor.execute(
            "SELECT [Person_ID] FROM dbo.[Membership] WHERE [UserAccount_ID] = ? AND [Organization_ID] = ?",
            user["user_id"],
            org_id,
        ).fetchone()
        if row is not None:
            cursor.close()
            return row[0]
        holders = cursor.execute(
            "SELECT p.[Person_ID], m.[Membership_ID] FROM dbo.[Person] p"
            " LEFT JOIN dbo.[Membership] m ON m.[Person_ID] = p.[Person_ID]"
            " WHERE p.[OrgId] = ? AND p.[Email] = ?",
            org_id,
            user["email"],
        ).fetchall()
        if len(holders) > 1 or (holders and holders[0][1] is not None):
            cursor.close()
            raise ConflictError(
                f"This organization already has a person with the e-mail address {user['email']} that "
                "cannot be told to be you. Ask an organization admin to correct its people first."
            )
        try:
            if holders:
                person_id = holders[0][0]
            else:
                person_id = cursor.execute(
                    "INSERT INTO dbo.[Person] ([FirstName], [LastName], [Email], [IsActive])"
                    " OUTPUT INSERTED.[Person_ID] VALUES (?, ?, ?, 1)",
                    user["first_name"],
                    user["last_name"],
                    user["email"],
                ).fetchone()[0]
            cursor.execute(
                "INSERT INTO dbo.[Membership] ([UserAccount_ID], [Organization_ID], [Person_ID], [Role])"
                " VALUES (?, ?, ?, ?)",
                user["user_id"],
                org_id,
                person_id,
                role,
            )
        except pyodbc.IntegrityError as exc:
            raise ConflictError("You are already joining this organization.") from exc
        self.conn.commit()
        cursor.close()
        return person_id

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

    def update_password_hash(self, user_id: int, password_hash: str) -> None:
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE dbo.[UserAccount] SET [PasswordHash] = ?, [UpdatedAt] = SYSUTCDATETIME() "
            "WHERE [UserAccount_ID] = ?",
            password_hash,
            user_id,
        )
        self.conn.commit()
        cursor.close()

    def revoke_tokens(self, user_id: int) -> None:
        """Invalidate every bearer token issued to the account so far."""
        cursor = self.conn.cursor()
        cursor.execute(
            "UPDATE dbo.[UserAccount] SET [TokenVersion] = [TokenVersion] + 1 WHERE [UserAccount_ID] = ?",
            user_id,
        )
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
