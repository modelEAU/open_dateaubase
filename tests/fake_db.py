"""A mock database connection for unit tests that records SQL Server text.

Every statement a repository sends reaches ``cursor.execute`` as the SQL Server
text that would run. This holds for raw SQL and for the statements built by
``Cursor.insert``, ``Cursor.update`` and ``Cursor.delete``, so a test can check
any write through ``cursor.execute.call_args_list``. ``cursor.execute`` returns
the cursor, as a DB-API cursor does, unless the test gives it another
``side_effect``.
"""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import MagicMock

from sqlalchemy.dialects.mssql import pyodbc as mssql_pyodbc
from sqlalchemy.sql import ClauseElement
from sqlalchemy.sql.compiler import SQLCompiler

from api.dialect import Connection, Cursor

_MSSQL = mssql_pyodbc.dialect(paramstyle="qmark")


def fake_connection() -> MagicMock:
    """A mock connection that speaks SQL Server and hands out one recording cursor."""
    real = Connection.__new__(Connection)
    real.platform = "mssql"
    conn = MagicMock()
    conn.platform = real.platform
    conn.now_utc = real.now_utc
    conn.session_user_id = real.session_user_id
    conn.with_recursive = real.with_recursive
    conn.locked.side_effect = real.locked
    conn._value.side_effect = real._value
    conn._column_types.side_effect = lambda table, columns: ", ".join(f"[{c}] int" for c in columns)
    conn.create_staging_table.side_effect = lambda name, columns: Connection.create_staging_table(conn, name, columns)
    conn.cursor.return_value = recording_cursor(conn)
    return conn


def recording_cursor(conn: MagicMock | None = None) -> MagicMock:
    """A mock cursor on ``conn`` whose insert, update, delete and select_for_update arrive at ``execute`` as SQL."""
    if conn is None:
        conn = fake_connection()
        return conn.cursor.return_value
    cursor = MagicMock()
    cursor.execute.return_value = cursor
    cursor.connection = conn
    for method in ("insert", "update", "delete", "select_for_update"):
        getattr(cursor, method).side_effect = _as_execute(cursor, method)
    return cursor


class CoreWrites:
    """Gives a hand-written fake cursor the dialect cursor's insert, update, delete and select_for_update.

    Each one reaches the fake's own ``execute`` as SQL Server text.
    """

    def execute(self, sql: str, *params: Any) -> Any:  # pragma: no cover - the fake defines it
        raise NotImplementedError

    @property
    def connection(self) -> MagicMock:
        return _SPEAKER

    def insert(self, *args: Any, **kwargs: Any) -> Any:
        return self.execute(*mssql_statement("insert", *args, **kwargs))

    def update(self, *args: Any, **kwargs: Any) -> Any:
        return self.execute(*mssql_statement("update", *args, **kwargs))

    def delete(self, *args: Any, **kwargs: Any) -> Any:
        return self.execute(*mssql_statement("delete", *args, **kwargs))

    def select_for_update(self, *args: Any, **kwargs: Any) -> Any:
        return self.execute(*mssql_statement("select_for_update", *args, **kwargs))


def mssql_statement(method: str, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
    """The SQL Server text and parameters of ``Cursor.<method>(*args, **kwargs)``."""
    built: list[ClauseElement] = []
    builder = Cursor(_SPEAKER)
    builder._run_core = lambda stmt: built.append(stmt) or builder  # type: ignore[method-assign]
    getattr(builder, method)(*args, **kwargs)
    compiled = cast(SQLCompiler, built[0].compile(dialect=_MSSQL))
    return (str(compiled), *(compiled.params[name] for name in compiled.positiontup or ()))


def _as_execute(cursor: MagicMock, method: str):
    def run(*args: Any, **kwargs: Any) -> Any:
        return cursor.execute(*mssql_statement(method, *args, **kwargs))

    return run


_SPEAKER = fake_connection()
