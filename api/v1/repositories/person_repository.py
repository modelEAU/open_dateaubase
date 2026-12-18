"""Data access for Person mutations."""

from __future__ import annotations

import pyodbc

_PERSON_COLS = (
    "[FirstName]",
    "[LastName]",
    "[Company]",
    "[PersonRole_ID]",
    "[AssignedFunctions]",
    "[Email]",
    "[Phone]",
    "[Linkedin]",
    "[Website]",
    "[IsActive]",
)
_PERSON_OUTPUT = "inserted.[Person_ID], " + ", ".join(
    f"inserted.{c}" for c in _PERSON_COLS
)


def _row_to_person(row) -> dict:
    return {
        "person_id": row[0],
        "first_name": row[1],
        "last_name": row[2],
        "company": row[3],
        "person_role_id": row[4],
        "assigned_functions": row[5],
        "email": row[6],
        "phone": row[7],
        "linkedin": row[8],
        "website": row[9],
        "is_active": bool(row[10]),
    }


def create_person(conn: pyodbc.Connection, values: tuple) -> dict:
    """Insert a Person row and return the created record."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"INSERT INTO [dbo].[Person] ({', '.join(_PERSON_COLS)})"
            f" OUTPUT {_PERSON_OUTPUT}"
            f" VALUES ({', '.join(['?'] * len(_PERSON_COLS))})",
            *values,
        )
        row = cursor.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return _row_to_person(row)


def update_person(conn: pyodbc.Connection, person_id: int, values: tuple) -> dict | None:
    """Update a Person row and return it, or None if not found."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"UPDATE [dbo].[Person]"
            f" SET {', '.join(f'{c}=?' for c in _PERSON_COLS)}"
            f" OUTPUT {_PERSON_OUTPUT}"
            f" WHERE [Person_ID]=?",
            *values,
            person_id,
        )
        row = cursor.fetchone()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    if row is None:
        return None
    return _row_to_person(row)


def delete_person(conn: pyodbc.Connection, person_id: int) -> bool:
    """Delete a Person row by ID. Returns True if a row was deleted."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "DELETE FROM [dbo].[Person] WHERE [Person_ID]=?",
            person_id,
        )
        deleted = cursor.rowcount > 0
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return deleted
