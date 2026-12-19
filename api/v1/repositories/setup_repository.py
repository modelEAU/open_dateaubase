"""Data access for first-run install setup."""

from __future__ import annotations

from api.dialect import Connection


def is_uninitialized(conn: Connection) -> bool:
    """Return True if no Organization row exists yet (locking against concurrent setup)."""
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT CASE WHEN EXISTS (SELECT 1 FROM dbo.[Organization] WITH (UPDLOCK, HOLDLOCK)) THEN 0 ELSE 1 END"
    ).fetchone()
    cursor.close()
    return row[0] == 1


def load_demo_sql(conn: Connection, sql_text: str) -> None:
    """Execute the demo seed SQL batch on ``conn``."""
    cursor = conn.cursor()
    cursor.execute(sql_text)
    while cursor.nextset():
        pass
    cursor.close()
