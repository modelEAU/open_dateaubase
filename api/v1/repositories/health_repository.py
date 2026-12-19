"""Data access for API health checks."""

from __future__ import annotations

from api.dialect import Connection


def get_schema_version(conn: Connection) -> str:
    """Return the most recently applied SchemaVersion, or 'unknown' if empty."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Version] FROM [dbo].[SchemaVersion] ORDER BY [AppliedDateTime] DESC"
        " OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY"
    )
    row = cursor.fetchone()
    return row[0] if row else "unknown"
