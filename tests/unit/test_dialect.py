"""The SQL text the driver receives on each platform."""

from __future__ import annotations

from unittest.mock import MagicMock

import pyodbc
import pytest
from sqlalchemy.exc import DBAPIError

from api.dialect import Connection, DatabaseError, IntegrityViolation, _params, translate

SQL = (
    "SELECT s.[Site_ID], N'50% [x] ?' AS [Odd]]Name], \"Quoted\" -- note ? [y] 5%\n"
    "FROM [dbo].[Site] s /* ? [z] % */ WHERE s.[Name] LIKE ? AND s.[Code] = 'it''s ?'"
)


def test_sql_server_receives_the_text_unchanged():
    assert translate(SQL, "mssql") is SQL


def test_postgres_rewrites_quoting_and_placeholders_outside_literals_and_comments():
    assert translate(SQL, "postgres") == (
        "SELECT s.\"Site_ID\", '50%% [x] ?' AS \"Odd]Name\", \"Quoted\" -- note ? [y] 5%%\n"
        "FROM \"dbo\".\"Site\" s /* ? [z] %% */ WHERE s.\"Name\" LIKE %s AND s.\"Code\" = 'it''s ?'"
    )


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("SELECT 10 % 3", "SELECT 10 %% 3"),
        ("WHERE [Name] = N'a'", "WHERE \"Name\" = 'a'"),
        ("WHERE [Name] IN(N'a',n'b')", "WHERE \"Name\" IN('a','b')"),
        ("SELECT [MaxN]+'x'", "SELECT \"MaxN\"+'x'"),
        ("SELECT COLUMN'x'", "SELECT COLUMN'x'"),
        ('SELECT [a"b]', 'SELECT "a""b"'),
    ],
)
def test_postgres_translation_cases(sql, expected):
    assert translate(sql, "postgres") == expected


@pytest.mark.parametrize("sql", ["SELECT 'open", "SELECT [open", "SELECT /* open"])
def test_unterminated_tokens_are_rejected(sql):
    with pytest.raises(ValueError, match="Unterminated"):
        translate(sql, "postgres")


def test_unknown_platform_is_rejected():
    with pytest.raises(ValueError, match="Unknown platform"):
        translate("SELECT 1", "oracle")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), ()),
        ((1, "a"), (1, "a")),
        (([1, "a"],), (1, "a")),
        (((1, "a"),), (1, "a")),
        (("ab",), ("ab",)),
    ],
)
def test_parameters_follow_pyodbc(args, expected):
    assert _params(args) == expected


def _failing(platform, orig):
    sa = MagicMock()
    sa.exec_driver_sql.side_effect = DBAPIError("statement", None, orig)
    return Connection(sa, platform)


@pytest.mark.parametrize(
    ("message", "kind", "constraint"),
    [
        (
            "[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Violation of UNIQUE KEY constraint 'UQ_T_U'. Cannot insert duplicate key in object "
            "'dbo.T'. The duplicate key value is (1). (2627) (SQLExecDirectW)",
            "unique",
            "UQ_T_U",
        ),
        (
            "[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Cannot insert duplicate key row in object 'dbo.T' with unique index 'UX_T_C'. "
            "The duplicate key value is (5). (2601) (SQLExecDirectW)",
            "unique",
            "UX_T_C",
        ),
        (
            '[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The INSERT statement conflicted with the FOREIGN KEY constraint "FK_T_P". The conflict '
            "occurred in database \"db\", table \"dbo.P\", column 'Id'. (547) (SQLExecDirectW)",
            "foreign_key",
            "FK_T_P",
        ),
        (
            '[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The UPDATE statement conflicted with the FOREIGN KEY SAME TABLE constraint "FK_T_T". '
            "The conflict occurred in database \"db\", table \"dbo.T\". (547) (SQLExecDirectW)",
            "foreign_key",
            "FK_T_T",
        ),
        (
            '[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The DELETE statement conflicted with the REFERENCE constraint "FK_T_P". The conflict '
            "occurred in database \"db\", table \"dbo.T\", column 'P'. (547) (SQLExecDirectW)",
            "foreign_key",
            "FK_T_P",
        ),
        (
            '[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The INSERT statement conflicted with the CHECK constraint "CK_T_C". The conflict '
            "occurred in database \"db\", table \"dbo.T\", column 'C'. (547) (SQLExecDirectW)",
            "check",
            "CK_T_C",
        ),
        (
            "[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Cannot insert the value NULL into column 'U', table 'db.dbo.T'; column does not "
            "allow nulls. INSERT fails. (515) (SQLExecDirectW)",
            "not_null",
            None,
        ),
        (
            '[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The rule "vw_BinnedValuesOffAxis" was broken: A binned value\'s bin must '
            "lie on the axis its stream declares for that role. (51001) (SQLExecDirectW)",
            "check",
            "vw_BinnedValuesOffAxis",
        ),
    ],
)
def test_sql_server_integrity_errors_are_classified(message, kind, constraint):
    conn = _failing("mssql", pyodbc.IntegrityError("23000", "[23000] " + message))
    with pytest.raises(IntegrityViolation) as raised:
        conn.execute("INSERT ...")
    assert (raised.value.kind, raised.value.constraint) == (kind, constraint)
    assert message in str(raised.value)


def test_other_sql_server_errors_are_database_errors():
    message = (
        "[42000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]The attempted operation failed because the target object 'db.dbo.T' has a block "
        "predicate that conflicts with this operation. (33504) (SQLExecDirectW)"
    )
    conn = _failing("mssql", pyodbc.ProgrammingError("42000", message))
    with pytest.raises(DatabaseError) as raised:
        conn.execute("INSERT ...")
    assert not isinstance(raised.value, IntegrityViolation)
    assert "block predicate" in str(raised.value)


@pytest.mark.parametrize(
    ("sqlstate", "kind"),
    [("23505", "unique"), ("23503", "foreign_key"), ("23514", "check"), ("23P01", "check"), ("23502", "not_null")],
)
def test_postgres_integrity_errors_are_classified(sqlstate, kind):
    class PgError(Exception):
        pass

    orig = PgError("violates EX_T_NoOverlap")
    orig.sqlstate = sqlstate  # type: ignore[attr-defined]
    orig.diag = MagicMock(constraint_name="EX_T_NoOverlap")  # type: ignore[attr-defined]
    with pytest.raises(IntegrityViolation) as raised:
        _failing("postgres", orig).execute("INSERT ...")
    assert (raised.value.kind, raised.value.constraint) == (kind, "EX_T_NoOverlap")
