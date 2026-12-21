"""Every complete SQL statement of the application parses and binds on PostgreSQL.

Each statement is translated and prepared, without running, on the scratch
database, so a missing table or column, a type mismatch or a T-SQL-only
construct fails here. Statements assembled at run time are exercised by the
endpoint tests instead.
"""

from __future__ import annotations

import pytest

pytest.importorskip("psycopg")

from api.dialect import translate  # noqa: E402
from tests.sql_literals import sql_literals  # noqa: E402

_STATEMENTS = [literal for literal in sql_literals() if literal.complete]


def _numbered(sql: str) -> str:
    """psycopg's ``%s`` placeholders as PREPARE's ``$1, $2, …``."""
    out: list[str] = []
    n = 0
    i = 0
    while i < len(sql):
        if sql.startswith("%%", i):
            out.append("%")
            i += 2
        elif sql.startswith("%s", i):
            n += 1
            out.append(f"${n}")
            i += 2
        else:
            out.append(sql[i])
            i += 1
    return "".join(out)


def test_the_sweep_finds_the_application_statements():
    assert len(_STATEMENTS) > 300


@pytest.mark.parametrize("literal", _STATEMENTS, ids=[literal.where for literal in _STATEMENTS])
def test_statement_prepares_on_postgres(pg_owner, literal):
    pg_owner.execute("PREPARE portability_probe AS " + _numbered(translate(literal.text, "postgres")))
    pg_owner.execute("DEALLOCATE portability_probe")
