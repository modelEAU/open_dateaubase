"""Data access for API health checks."""

from __future__ import annotations

from api.dialect import Connection


def get_schema_version(conn: Connection) -> str:
    """Return the most recently applied SchemaVersion, or 'unknown' if empty."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT TOP 1 [Version] FROM [dbo].[SchemaVersion] ORDER BY [AppliedDateTime] DESC"
    )
    row = cursor.fetchone()
    return row[0] if row else "unknown"
