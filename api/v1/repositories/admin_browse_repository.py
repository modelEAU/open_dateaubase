"""Data access for the read-only generic table browser."""

from __future__ import annotations

from api.dialect import Connection, Row


def list_browsable_tables(
    conn: Connection, allowed_tables: frozenset[str]
) -> list[str]:
    """Return base tables in dbo filtered to ``allowed_tables``."""
    cur = conn.cursor()
    cur.execute(
        "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
        " WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = 'dbo'"
        " ORDER BY TABLE_NAME"
    )
    return [r[0] for r in cur.fetchall() if r[0] in allowed_tables]


def read_table(
    conn: Connection, table: str, limit: int
) -> tuple[list[str], list[Row]]:
    """Return ``(columns, rows)`` for the first ``limit`` rows of ``[dbo].[table]``."""
    cur = conn.cursor()
    cur.execute(
        f"SELECT * FROM [dbo].[{table}] ORDER BY (SELECT NULL) OFFSET 0 ROWS FETCH NEXT ? ROWS ONLY",
        limit,
    )
    columns = [d[0] for d in cur.description]
    rows = cur.fetchall()
    return columns, rows
