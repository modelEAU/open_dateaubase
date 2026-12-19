"""The SQL text the driver receives on each platform."""

from __future__ import annotations

import pytest

from api.dialect import _params, translate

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
