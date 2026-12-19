"""SQL written outside the database layer runs on SQL Server and on PostgreSQL alike.

The text is T-SQL quoted (``[name]``, ``?``) and translated per platform, so it
may only use what both platforms read the same way. Anything else goes through
the dialect connection: its ``insert``, ``update`` and ``delete`` builders,
``now_utc``, ``session_user_id``, ``with_recursive``, ``locked`` and
``create_staging_table``.
"""

from __future__ import annotations

import re

import pytest

from tests.sql_literals import sql_literals

_SQL_SERVER_ONLY: dict[str, re.Pattern[str]] = {
    "TOP": re.compile(r"\bTOP\s*\(?\s*[\d?]", re.IGNORECASE),
    "OUTPUT clause": re.compile(r"\bOUTPUT\s+(INSERTED|DELETED)\b", re.IGNORECASE),
    "@@ variable": re.compile(r"@@\w+"),
    "SCOPE_IDENTITY": re.compile(r"\bSCOPE_IDENTITY\s*\(", re.IGNORECASE),
    "SQL Server clock": re.compile(r"\b(SYSUTCDATETIME|SYSDATETIME|GETDATE|GETUTCDATE)\s*\(", re.IGNORECASE),
    "ISNULL": re.compile(r"\bISNULL\s*\(", re.IGNORECASE),
    "IIF": re.compile(r"\bIIF\s*\(", re.IGNORECASE),
    "session context": re.compile(r"\b(SESSION_CONTEXT|sp_set_session_context)\b", re.IGNORECASE),
    "NVARCHAR": re.compile(r"\bNVARCHAR\b", re.IGNORECASE),
    "date function": re.compile(r"\b(CONVERT|DATEADD|DATEDIFF|DATEPART|DATENAME|EOMONTH)\s*\(", re.IGNORECASE),
    "temporary table": re.compile(r"(\[#|\b(FROM|INTO|JOIN|TABLE)\s+#)", re.IGNORECASE),
    "table hint": re.compile(r"\bWITH\s*\(\s*(UPDLOCK|HOLDLOCK|NOLOCK|ROWLOCK|TABLOCK)", re.IGNORECASE),
    "IF EXISTS": re.compile(r"\bIF\s+(NOT\s+)?EXISTS\b", re.IGNORECASE),
    "string +": re.compile(r"'\s*\+|\+\s*N?'"),
    "unquoted mixed-case name": re.compile(r"(?<![\[\w])(?=[A-Za-z_]*[a-z])(?=[A-Za-z_]*[A-Z])[A-Za-z_]\w*(?![\w\]])"),
}


@pytest.mark.parametrize(
    ("name", "sample"),
    [
        ("TOP", "SELECT TOP 1 [a] FROM [t]"),
        ("OUTPUT clause", "INSERT INTO [t] ([a]) OUTPUT INSERTED.[id] VALUES (?)"),
        ("@@ variable", "SELECT @@ROWCOUNT"),
        ("SCOPE_IDENTITY", "SELECT SCOPE_IDENTITY()"),
        ("SQL Server clock", "UPDATE [t] SET [at] = SYSUTCDATETIME()"),
        ("ISNULL", "SELECT ISNULL([a], 0) FROM [t]"),
        ("IIF", "SELECT IIF([a] > 0, 1, 0) FROM [t]"),
        ("session context", "SELECT SESSION_CONTEXT(N'UserId')"),
        ("NVARCHAR", "SELECT CAST([a] AS NVARCHAR(20)) FROM [t]"),
        ("date function", "SELECT CONVERT(varchar, [at], 126) FROM [t]"),
        ("temporary table", "INSERT INTO #stage ([a]) VALUES (?)"),
        ("table hint", "SELECT [a] FROM [t] WITH (UPDLOCK, HOLDLOCK)"),
        ("IF EXISTS", "IF NOT EXISTS (SELECT 1 FROM [t]) INSERT INTO [t] DEFAULT VALUES"),
        ("string +", "SELECT [a] + ' ' + [b] FROM [t]"),
        ("unquoted mixed-case name", "SELECT s.Name FROM [dbo].[Site] s"),
    ],
)
def test_each_rule_recognises_its_construct(name, sample):
    assert _SQL_SERVER_ONLY[name].search(sample)


def test_portable_text_passes_every_rule():
    sample = (
        "SELECT s.[Name], COALESCE(s.[Note], CONCAT([a], ' ', [b])) FROM [dbo].[Site] s"
        " WHERE s.[Site_ID] = ? ORDER BY s.[Name] OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY"
    )
    assert [name for name, rule in _SQL_SERVER_ONLY.items() if rule.search(sample)] == []


def _without_literals(sql: str) -> str:
    """The text with quoted strings and comments blanked, so their words are not read as SQL."""
    return re.sub(r"--[^\n]*", "", re.sub(r"'(?:[^']|'')*'", "''", sql))


def test_application_sql_uses_only_what_both_platforms_read():
    found = []
    for literal in sql_literals():
        text = literal.text
        for name, rule in _SQL_SERVER_ONLY.items():
            target = text if name == "string +" else _without_literals(text)
            if rule.search(target):
                found.append(f"{literal.where}: {name}")
    assert found == []
