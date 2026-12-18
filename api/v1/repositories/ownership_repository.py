"""Data access for row-level ownership checks."""

from __future__ import annotations

import pyodbc


def get_row_owner(
    conn: pyodbc.Connection,
    table: str,
    key_column: str,
    row_id: object,
) -> tuple[int | None] | None:
    """Return ``(owner_account_id,)`` for ``row_id`` in ``table``, or None if missing."""
    cursor = conn.cursor()
    row = cursor.execute(
        f"SELECT [OwnerAccount_ID] FROM dbo.[{table}] WHERE [{key_column}] = ?",
        row_id,
    ).fetchone()
    cursor.close()
    return (row[0],) if row is not None else None
