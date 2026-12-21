"""Data access for row-level ownership checks."""

from __future__ import annotations

from api.dialect import Connection


def get_row_owner(
    conn: Connection,
    table: str,
    key_column: str,
    row_id: object,
    *,
    parent: tuple[str, str] | None = None,
) -> tuple[int | None] | None:
    """Return ``(owner_account_id,)`` for ``row_id`` in ``table``, or None if missing.

    When ``parent`` is ``(parent_table, fk_column)``, reads ``OwnerAccount_ID``
    from ``parent_table`` joined via ``fk_column`` (used for child tables such
    as ``SamplingPoint`` and ``ProcessUnit`` that inherit ownership from ``Site``).
    """
    cursor = conn.cursor()
    if parent is None:
        sql = f"SELECT [OwnerAccount_ID] FROM dbo.[{table}] WHERE [{key_column}] = ?"
    else:
        parent_table, fk_column = parent
        sql = (
            f"SELECT p.[OwnerAccount_ID] "
            f"FROM dbo.[{table}] c "
            f"JOIN dbo.[{parent_table}] p ON p.[{fk_column}] = c.[{fk_column}] "
            f"WHERE c.[{key_column}] = ?"
        )
    row = cursor.execute(sql, row_id).fetchone()
    cursor.close()
    return (row[0],) if row is not None else None


def get_row_org(conn: Connection, table: str, key_column: str, row_id: object) -> tuple[int | None] | None:
    """Return ``(org_id,)`` for ``row_id`` in ``table``, or None if missing or hidden."""
    cursor = conn.cursor()
    row = cursor.execute(f"SELECT [OrgId] FROM dbo.[{table}] WHERE [{key_column}] = ?", row_id).fetchone()
    cursor.close()
    return (row[0],) if row is not None else None
