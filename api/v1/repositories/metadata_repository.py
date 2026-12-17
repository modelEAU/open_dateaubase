"""Data access for Parameter resources."""

from __future__ import annotations

import pyodbc


def get_parameters_lookup(conn: pyodbc.Connection) -> list[dict]:
    """Return all parameters for dropdowns (id + name + value kind)."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Parameter_ID], [Parameter], [ValueKind_ID]"
        " FROM [dbo].[Parameter] ORDER BY [Parameter]"
    )
    return [
        {"parameter_id": row[0], "parameter_name": row[1], "value_kind_id": row[2]}
        for row in cursor.fetchall()
    ]


def list_parameters(conn: pyodbc.Connection) -> list[dict]:
    """Return all parameters (full rows)."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Parameter_ID], [Parameter], [Description], [Ontology_IRI]"
        " FROM [dbo].[Parameter] ORDER BY [Parameter_ID]"
    )
    return [
        {
            "parameter_id": row[0],
            "parameter_name": row[1],
            "description": row[2],
            "ontology_iri": row[3],
        }
        for row in cursor.fetchall()
    ]


def get_parameter_by_id(conn: pyodbc.Connection, param_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Parameter_ID], [Parameter], [Description], [Ontology_IRI]"
        " FROM [dbo].[Parameter] WHERE [Parameter_ID]=?",
        param_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "parameter_id": row[0],
        "parameter_name": row[1],
        "description": row[2],
        "ontology_iri": row[3],
    }


def get_parameter_by_name(conn: pyodbc.Connection, name: str) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Parameter_ID], [Parameter], [Description], [Ontology_IRI], [ValueKind_ID]"
        " FROM [dbo].[Parameter] WHERE [Parameter]=?",
        name,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "parameter_id": row[0],
        "parameter_name": row[1],
        "description": row[2],
        "ontology_iri": row[3],
        "value_kind_id": row[4],
    }


def insert_parameter(conn: pyodbc.Connection, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO [dbo].[Parameter] ([Parameter], [Description], [Ontology_IRI]) VALUES (?, ?, ?)",
        data.get("parameter"),
        data.get("description"),
        data.get("ontology_iri"),
    )
    cursor.execute("SELECT @@IDENTITY")
    _row = cursor.fetchone()
    assert _row is not None
    new_id = int(_row[0])
    conn.commit()
    return get_parameter_by_id(conn, new_id)


def update_parameter(conn: pyodbc.Connection, param_id: int, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[Parameter]"
        " SET [Parameter]=?, [Description]=?, [Ontology_IRI]=?"
        " WHERE [Parameter_ID]=?",
        data.get("parameter"),
        data.get("description"),
        data.get("ontology_iri"),
        param_id,
    )
    conn.commit()
    return get_parameter_by_id(conn, param_id)


def delete_parameter(conn: pyodbc.Connection, param_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[Parameter] WHERE [Parameter_ID]=?", param_id)
    conn.commit()
    return cursor.rowcount > 0
