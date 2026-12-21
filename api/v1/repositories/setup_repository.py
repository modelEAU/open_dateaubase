"""Data access for first-run install setup."""

from __future__ import annotations

from api.dialect import Connection


def is_uninitialized(conn: Connection) -> bool:
    """Return True if no Organization row exists yet (locking against concurrent setup)."""
    cursor = conn.cursor()
    row = cursor.execute(
        f"SELECT CASE WHEN EXISTS (SELECT 1 FROM {conn.locked('Organization')}) THEN 0 ELSE 1 END"
    ).fetchone()
    cursor.close()
    return row[0] == 1

