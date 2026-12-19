"""The statements Cursor.insert, update and delete send on each platform."""

from __future__ import annotations

from typing import Any, cast

import pytest
from sqlalchemy.dialects.mssql import pyodbc as mssql_pyodbc
from sqlalchemy.dialects.postgresql import psycopg as pg_psycopg
from sqlalchemy.sql import ClauseElement
from sqlalchemy.sql.compiler import SQLCompiler

from api.dialect import NOW_UTC, Connection, Cursor

_DIALECTS = {"mssql": mssql_pyodbc.dialect(paramstyle="qmark"), "postgres": pg_psycopg.dialect()}


def _statement(platform: str, method: str, *args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
    conn = Connection.__new__(Connection)
    conn.platform = platform  # type: ignore[assignment]
    built: list[ClauseElement] = []
    cursor = Cursor(conn)
    cursor._run_core = lambda stmt: built.append(stmt) or cursor  # type: ignore[method-assign]
    getattr(cursor, method)(*args, **kwargs)
    compiled = cast(SQLCompiler, built[0].compile(dialect=_DIALECTS[platform]))
    return " ".join(str(compiled).split()), dict(compiled.params)


def test_insert_returning_uses_output_on_sql_server_and_returning_on_postgres():
    mssql, params = _statement("mssql", "insert", "Site", {"Name": "A"}, returning=["Site_ID"])
    assert mssql == "INSERT INTO [dbo].[Site] ([Name]) OUTPUT inserted.[Site_ID] VALUES (?)"
    assert list(params.values()) == ["A"]

    pg, _ = _statement("postgres", "insert", "Site", {"Name": "A"}, returning=["Site_ID"])
    assert pg == 'INSERT INTO "dbo"."Site" ("Name") VALUES (%(Name)s) RETURNING "dbo"."Site"."Site_ID"'


def test_insert_unless_exists_selects_the_row_only_when_no_match_is_present():
    sql, params = _statement(
        "postgres",
        "insert",
        "ChannelTrait",
        {"Channel_ID": 3, "Trait_ID": 7, "Note": "x"},
        unless_exists=["Channel_ID", "Trait_ID"],
    )
    assert sql.startswith('INSERT INTO "dbo"."ChannelTrait" ("Channel_ID", "Trait_ID", "Note") SELECT ')
    assert sql.endswith(
        'WHERE NOT (EXISTS (SELECT %(param_4)s::INTEGER AS anon_4 FROM "dbo"."ChannelTrait"'
        ' WHERE "dbo"."ChannelTrait"."Channel_ID" = %(Channel_ID_1)s::INTEGER'
        ' AND "dbo"."ChannelTrait"."Trait_ID" = %(Trait_ID_1)s::INTEGER))'
    )
    assert params == {"param_1": 3, "param_2": 7, "param_3": "x", "param_4": 1, "Channel_ID_1": 3, "Trait_ID_1": 7}


@pytest.mark.parametrize(
    ("platform", "now"),
    [("mssql", "SYSUTCDATETIME()"), ("postgres", "(statement_timestamp() AT TIME ZONE 'UTC')")],
)
def test_now_utc_is_the_database_clock_not_a_parameter(platform, now):
    sql, params = _statement(platform, "update", "ServiceToken", {"RevokedAt": NOW_UTC}, {"ServiceToken_ID": 5})
    assert f"[RevokedAt]={now}" in sql.replace('"RevokedAt"', "[RevokedAt]")
    assert list(params.values()) == [5]


def test_update_matches_none_with_is_null_and_appends_the_condition_translated():
    sql, _ = _statement(
        "postgres",
        "update",
        "Invite",
        {"UsedAt": NOW_UTC},
        {"Invite_ID": 1, "UsedAt": None},
        condition="[ExpiresAt] > (statement_timestamp() AT TIME ZONE 'UTC')",
    )
    assert '"dbo"."Invite"."UsedAt" IS NULL' in sql
    assert sql.endswith("""AND "ExpiresAt" > (statement_timestamp() AT TIME ZONE 'UTC')""")


def test_delete_returning_on_sql_server_reads_the_deleted_row():
    sql, params = _statement("mssql", "delete", "Site", {"Site_ID": 4}, returning=["Name"])
    assert sql == "DELETE FROM [dbo].[Site] OUTPUT deleted.[Name] WHERE [dbo].[Site].[Site_ID] = ?"
    assert list(params.values()) == [4]


def test_a_column_named_in_both_values_and_returning_is_declared_once():
    sql, _ = _statement("mssql", "update", "Person", {"Name": "B"}, {"Person_ID": 1}, returning=["Person_ID", "Name"])
    assert "OUTPUT inserted.[Person_ID], inserted.[Name]" in sql


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (
            "mssql",
            [
                "IF OBJECT_ID('tempdb..#stage') IS NOT NULL DROP TABLE [#stage]",
                "CREATE TABLE [#stage] ([At] DATETIME2 NULL, [V] FLOAT NULL)",
            ],
        ),
        (
            "postgres",
            [
                'DROP TABLE IF EXISTS pg_temp."stage"',
                'CREATE TEMPORARY TABLE "stage" ("At" TIMESTAMP(6) NULL, "V" DOUBLE PRECISION NULL)',
            ],
        ),
    ],
)
def test_staging_tables_are_session_private_on_both_platforms(platform, expected):
    from unittest.mock import MagicMock

    from api.dialect import translate

    conn = Connection.__new__(Connection)
    conn.platform = platform  # type: ignore[assignment]
    sent: list[str] = []
    conn.execute = MagicMock(side_effect=lambda sql, *_: sent.append(translate(sql, platform)))  # type: ignore[method-assign]
    name = conn.create_staging_table("stage", {"At": "timestamp", "V": "float"})
    assert sent == expected
    assert name == ("[#stage]" if platform == "mssql" else "[stage]")


def test_select_for_update_locks_the_rows_read_on_both_platforms():
    mssql, params = _statement("mssql", "select_for_update", "Equipment", ["OwnerAccount_ID"], {"Equipment_ID": 3})
    assert mssql == (
        "SELECT [dbo].[Equipment].[OwnerAccount_ID] FROM [dbo].[Equipment] WITH (UPDLOCK, HOLDLOCK)"
        " WHERE [dbo].[Equipment].[Equipment_ID] = ?"
    )
    assert list(params.values()) == [3]

    pg, _ = _statement("postgres", "select_for_update", "Equipment", ["OwnerAccount_ID"], {"Equipment_ID": 3})
    assert pg.endswith('WHERE "dbo"."Equipment"."Equipment_ID" = %(Equipment_ID_1)s::INTEGER FOR UPDATE')
