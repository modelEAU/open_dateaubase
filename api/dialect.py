"""Run one SQL text on SQL Server and PostgreSQL.

Queries are written once, in T-SQL quoting: ``[bracket]`` identifiers, ``?``
placeholders and ``N'...'`` literals. On SQL Server the text reaches the driver
unchanged. On PostgreSQL :func:`translate` rewrites only that lexical layer:

- ``[name]`` becomes ``"name"``;
- ``?`` becomes ``%s``, and every literal ``%`` is doubled, since psycopg reads
  ``%`` anywhere in the text;
- ``N'...'`` loses its prefix: PostgreSQL types it ``character``, which ignores
  trailing spaces when compared.

String literals, comments and double-quoted identifiers are never rewritten.
Everything else must already mean the same on both platforms.

What the text cannot say the same way on both platforms goes through a helper:
writes that return values (:meth:`Cursor.insert`, :meth:`Cursor.update`,
:meth:`Cursor.delete`), the current UTC time, the session's user, recursive
common table expressions, table locks and staging tables.

Repositories see :class:`Connection` and :class:`Cursor`, never a driver object,
and a failed statement raises :class:`DatabaseError`, never a driver exception.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any, Literal, Protocol, cast

from sqlalchemy import (
    ColumnElement,
    Executable,
    bindparam,
    column,
    delete,
    exists,
    insert,
    literal,
    literal_column,
    quoted_name,
    select,
    table,
    text,
    update,
)
from sqlalchemy.engine import Connection as SAConnection
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine import Row as SARow
from sqlalchemy.exc import DBAPIError
from sqlalchemy.dialects.mssql.base import MSDialect, MSSQLCompiler
from sqlalchemy.sql.dml import UpdateBase

__all__ = [
    "PLATFORMS",
    "Connection",
    "Cursor",
    "DatabaseError",
    "IntegrityKind",
    "IntegrityViolation",
    "NOW_UTC",
    "Platform",
    "Row",
    "translate",
]

Platform = Literal["mssql", "postgres"]


class _NowUtc:
    def __repr__(self) -> str:
        return "NOW_UTC"


NOW_UTC = _NowUtc()
"""A value for :meth:`Cursor.insert` and :meth:`Cursor.update`: the database's UTC time."""

_NOW_UTC_SQL: dict[str, str] = {
    "mssql": "SYSUTCDATETIME()",
    "postgres": "(statement_timestamp() AT TIME ZONE 'UTC')",
}
_SESSION_USER_SQL: dict[str, str] = {
    "mssql": "CAST(SESSION_CONTEXT(N'UserId') AS int)",
    "postgres": "CAST(NULLIF(current_setting('app.user_id', true), '') AS int)",
}
_STAGING_TYPES: dict[str, dict[str, str]] = {
    "mssql": {"timestamp": "DATETIME2", "float": "FLOAT", "int": "INT", "bigint": "BIGINT"},
    "postgres": {"timestamp": "TIMESTAMP(6)", "float": "DOUBLE PRECISION", "int": "INTEGER", "bigint": "BIGINT"},
}
StagingType = Literal["timestamp", "float", "int", "bigint"]


class Row(Protocol):
    """A fetched row: read by position, by column name as an attribute, or unpacked."""

    def __getitem__(self, index: int | slice) -> Any: ...
    def __iter__(self) -> Iterator[Any]: ...
    def __len__(self) -> int: ...
    def __getattr__(self, name: str) -> Any: ...
PLATFORMS: tuple[Platform, ...] = ("mssql", "postgres")


def translate(sql: str, platform: Platform) -> str:
    """Return ``sql`` as the driver for ``platform`` must receive it."""
    if platform == "mssql":
        return sql
    if platform != "postgres":
        raise ValueError(f"Unknown platform {platform!r}; expected one of {PLATFORMS}.")

    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'" or (ch in "Nn" and sql.startswith("'", i + 1) and not _ident_char(sql, i - 1)):
            start = i + 1 if ch != "'" else i
            end = _end_of_quoted(sql, start, "'")
            out.append(sql[start:end].replace("%", "%%"))
            i = end
        elif ch == '"':
            end = _end_of_quoted(sql, i, '"')
            out.append(sql[i:end].replace("%", "%%"))
            i = end
        elif ch == "[":
            end = _end_of_quoted(sql, i, "]")
            name = sql[i + 1 : end - 1].replace("]]", "]")
            out.append('"' + name.replace('"', '""').replace("%", "%%") + '"')
            i = end
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            end = n if end == -1 else end
            out.append(sql[i:end].replace("%", "%%"))
            i = end
        elif sql.startswith("/*", i):
            end = sql.find("*/", i + 2)
            if end == -1:
                raise ValueError("Unterminated /* comment in SQL text.")
            out.append(sql[i : end + 2].replace("%", "%%"))
            i = end + 2
        elif ch == "?":
            out.append("%s")
            i += 1
        elif ch == "%":
            out.append("%%")
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _ident_char(sql: str, i: int) -> bool:
    return i >= 0 and (sql[i].isalnum() or sql[i] in "_@#$")


def _end_of_quoted(sql: str, start: int, close: str) -> int:
    """Index just past the quoted token opening at ``start``; ``close`` doubled escapes itself."""
    i = start + 1
    while True:
        j = sql.find(close, i)
        if j == -1:
            raise ValueError(f"Unterminated {sql[start]} … {close} in SQL text.")
        if sql.startswith(close * 2, j):
            i = j + 2
            continue
        return j + 1


def _params(args: tuple[Any, ...]) -> tuple[Any, ...]:
    """Parameters as pyodbc reads them: a lone list or tuple is the whole sequence."""
    if len(args) == 1 and isinstance(args[0], (list, tuple, SARow)):
        return tuple(args[0])
    return args


class Cursor:
    """A cursor over one :class:`Connection`, shaped like the DB-API subset queries use."""

    def __init__(self, conn: Connection) -> None:
        self._conn = conn
        self._result: CursorResult[Any] | None = None

    def execute(self, sql: str, *params: Any) -> Cursor:
        self._result = self._conn._run(sql, _params(params))
        return self

    def executemany(self, sql: str, seq_of_params: Iterable[Sequence[Any]]) -> None:
        rows = [tuple(p) for p in seq_of_params]
        if rows:
            self._result = self._conn._run(sql, rows)

    def insert(
        self,
        table_name: str,
        values: Mapping[str, Any],
        returning: Sequence[str] = (),
        unless_exists: Sequence[str] = (),
    ) -> Cursor:
        """Insert one row into ``dbo.<table_name>``; fetch the ``returning`` columns of the new row.

        With ``unless_exists``, the row is inserted only when no row already holds
        its values in those columns; otherwise nothing is inserted or returned.
        """
        target = _table(table_name, [*values, *returning])
        row = {k: self._conn._value(v) for k, v in values.items()}
        if unless_exists:
            existing = select(literal(1)).select_from(target)
            existing = existing.where(*(_equals(target, k, row[k]) for k in unless_exists))
            source = select(*(literal(v) if not isinstance(v, ColumnElement) else v for v in row.values()))
            stmt = insert(target).from_select(list(row), source.where(~exists(existing)))
        else:
            stmt = insert(target).values(row)
        return self._run_returning(stmt, target, returning)

    def update(
        self,
        table_name: str,
        values: Mapping[str, Any],
        where: Mapping[str, Any],
        returning: Sequence[str] = (),
        condition: str | None = None,
    ) -> Cursor:
        """Update the rows of ``dbo.<table_name>`` matching ``where``; fetch their ``returning`` columns.

        ``where`` maps each column to the value it must equal, or to ``None`` for IS NULL.
        ``condition`` adds a predicate without parameters, quoted like any other text
        of this module, such as ``f"[ExpiresAt] > {conn.now_utc}"``.
        A returned column holds its new value, so return only columns the update leaves unchanged
        when the old value is meant.
        """
        target = _table(table_name, [*values, *where, *returning])
        stmt = update(target).values({k: self._conn._value(v) for k, v in values.items()})
        stmt = stmt.where(*(_equals(target, k, self._conn._value(v)) for k, v in where.items()))
        if condition is not None:
            stmt = stmt.where(text(translate(condition, self._conn.platform)))
        return self._run_returning(stmt, target, returning)

    def delete(self, table_name: str, where: Mapping[str, Any], returning: Sequence[str] = ()) -> Cursor:
        """Delete the rows of ``dbo.<table_name>`` matching ``where``; fetch their ``returning`` columns."""
        target = _table(table_name, [*where, *returning])
        stmt = delete(target).where(*(_equals(target, k, self._conn._value(v)) for k, v in where.items()))
        return self._run_returning(stmt, target, returning)

    def select_for_update(self, table_name: str, columns: Sequence[str], where: Mapping[str, Any]) -> Cursor:
        """Read ``columns`` of the rows of ``dbo.<table_name>`` matching ``where``, locked until the transaction ends.

        Only the rows read are locked against other writers, so what was read stays
        current until commit. To keep a check about rows that do not exist yet
        true, lock the table with :meth:`Connection.locked` instead.
        """
        target = _table(table_name, [*columns, *where])
        stmt = select(*(target.c[c] for c in columns))
        stmt = stmt.where(*(_equals(target, k, self._conn._value(v)) for k, v in where.items()))
        stmt = stmt.with_hint(target, "WITH (UPDLOCK, HOLDLOCK)", dialect_name="mssql").with_for_update()
        return self._run_core(stmt)

    def fetchone(self) -> Row | None:
        return cast(Row | None, self._require_result().fetchone())

    def fetchall(self) -> list[Row]:
        return cast(list[Row], list(self._require_result().fetchall()))

    def nextset(self) -> bool:
        """Advance to the next result set of a multi-statement batch."""
        result = self._require_result()
        return bool(result.cursor is not None and result.cursor.nextset())

    @property
    def connection(self) -> Connection:
        """The connection this cursor runs on."""
        return self._conn

    @property
    def rowcount(self) -> int:
        return -1 if self._result is None else self._result.rowcount

    @property
    def description(self) -> list[tuple[str, None, None, None, None, None, None]] | None:
        if self._result is None or not self._result.returns_rows:
            return None
        return [(name, None, None, None, None, None, None) for name in self._result.keys()]

    def close(self) -> None:
        if self._result is not None:
            self._result.close()
            self._result = None

    def _run_returning(self, stmt: UpdateBase, target: Any, returning: Sequence[str]) -> Cursor:
        """Run a write, then make its ``returning`` columns this cursor's rows.

        SQL Server refuses an ``OUTPUT`` clause without ``INTO`` on a table that
        has a trigger, so there the rows go into a table variable and are read
        back from it, all in one batch. Row counts are off so that the rows are
        the batch's only result; the setting ends with the batch, which the
        server runs in a scope of its own because it has parameters.
        """
        if not returning:
            return self._run_core(stmt)
        stmt = stmt.returning(*(target.c[c] for c in returning))
        if self._conn.platform == "postgres":
            return self._run_core(stmt)
        names = ", ".join(f"[{c}]" for c in returning)
        write = stmt.compile(dialect=_OUTPUT_INTO)
        batch = (
            f"SET NOCOUNT ON; DECLARE {_RETURNED} TABLE ({self._conn._column_types(target.name, returning)}); "
            f"{write.string}; SELECT {names} FROM {_RETURNED}"
        )
        params = [bindparam(name, b.effective_value, type_=b.type) for b, name in write.bind_names.items()]
        if not params:
            return self.execute("EXEC sp_executesql ?", batch)
        return self._run_core(text(batch).bindparams(*params))

    def _run_core(self, stmt: Executable) -> Cursor:
        try:
            result = self._conn.sa_connection.execute(stmt.execution_options(preserve_rowcount=True))
            self._result = cast(CursorResult[Any], result)
        except DBAPIError as exc:
            raise _database_error(exc, self._conn.platform) from exc
        return self

    def _require_result(self) -> CursorResult[Any]:
        if self._result is None:
            raise RuntimeError("No statement has been executed on this cursor.")
        return self._result


class Connection:
    """A pooled database session that runs T-SQL-quoted text on either platform.

    Commit and rollback belong to the unit of work (``api.database``), not to
    the repositories that receive this object.
    """

    def __init__(self, sa_conn: SAConnection, platform: Platform) -> None:
        if platform not in PLATFORMS:
            raise ValueError(f"Unknown platform {platform!r}; expected one of {PLATFORMS}.")
        self._sa = sa_conn
        self.platform: Platform = platform

    @property
    def sa_connection(self) -> SAConnection:
        """The SQLAlchemy connection underneath, for the database layer only."""
        return self._sa

    def cursor(self) -> Cursor:
        return Cursor(self)

    def execute(self, sql: str, *params: Any) -> Cursor:
        return self.cursor().execute(sql, *params)

    def commit(self) -> None:
        try:
            self._sa.commit()
        except DBAPIError as exc:
            raise _database_error(exc, self.platform) from exc

    def rollback(self) -> None:
        self._sa.rollback()

    def close(self) -> None:
        self._sa.close()

    @property
    def now_utc(self) -> str:
        """SQL for the database's current UTC time, read once per statement."""
        return _NOW_UTC_SQL[self.platform]

    @property
    def session_user_id(self) -> str:
        """SQL for the user account stamped on this session, NULL when there is none."""
        return _SESSION_USER_SQL[self.platform]

    @property
    def with_recursive(self) -> str:
        """The keyword that opens a recursive common table expression."""
        return "WITH RECURSIVE" if self.platform == "postgres" else "WITH"

    def locked(self, table_name: str) -> str:
        """Lock ``dbo.<table_name>`` against concurrent writes until the transaction ends.

        Returns the table reference to read it through. A check made through it
        (counting rows, testing that none exist) stays true until commit: SQL Server
        holds update and range locks on what the read touches, PostgreSQL locks the
        whole table against other writers before the read.
        """
        if self.platform == "postgres":
            self.execute(f"LOCK TABLE [dbo].[{table_name}] IN SHARE ROW EXCLUSIVE MODE")
            return f"[dbo].[{table_name}]"
        return f"[dbo].[{table_name}] WITH (UPDLOCK, HOLDLOCK)"

    def create_staging_table(self, name: str, columns: Mapping[str, StagingType]) -> str:
        """Create an empty session-private table for bulk loads; return the name to query it by.

        A table of that name left by an earlier load in the session is replaced.
        """
        types = _STAGING_TYPES[self.platform]
        body = ", ".join(f"[{col}] {types[kind]} NULL" for col, kind in columns.items())
        if self.platform == "postgres":
            self.execute(f"DROP TABLE IF EXISTS pg_temp.[{name}]")
            self.execute(f"CREATE TEMPORARY TABLE [{name}] ({body})")
            return f"[{name}]"
        self.execute(f"IF OBJECT_ID('tempdb..#{name}') IS NOT NULL DROP TABLE [#{name}]")
        self.execute(f"CREATE TABLE [#{name}] ({body})")
        return f"[#{name}]"

    def _column_types(self, table_name: str, columns: Sequence[str]) -> str:
        """Columns of ``dbo.<table_name>`` with their SQL Server types, as a table declaration lists them.

        The database is asked once per session.
        """
        known = self._sa.info.setdefault("column_types", {})
        key = (table_name, *columns)
        if key not in known:
            names = ", ".join(f"[{c}]" for c in columns)
            described = self.execute(
                "SELECT [name], [system_type_name] FROM sys.dm_exec_describe_first_result_set(?, NULL, 0)"
                " ORDER BY [column_ordinal]",
                f"SELECT {names} FROM [dbo].[{table_name}]",
            ).fetchall()
            known[key] = ", ".join(f"[{name}] {type_name}" for name, type_name in described)
        return known[key]

    def _value(self, value: Any) -> Any:
        return literal_column(self.now_utc) if value is NOW_UTC else value

    def _run(self, sql: str, params: tuple[Any, ...] | list[tuple[Any, ...]]) -> CursorResult[Any]:
        try:
            return self._sa.exec_driver_sql(translate(sql, self.platform), params)
        except DBAPIError as exc:
            raise _database_error(exc, self.platform) from exc


_DBO = quoted_name("dbo", quote=True)

# The table variable a SQL Server write puts its returned rows in.
_RETURNED = "@returned"


class _OutputIntoCompiler(MSSQLCompiler):
    def returning_clause(self, *args: Any, **kwargs: Any) -> str:
        return f"{super().returning_clause(*args, **kwargs)} INTO {_RETURNED}"


class _OutputIntoDialect(MSDialect):
    statement_compiler = _OutputIntoCompiler


# Compiles a SQL Server write whose OUTPUT clause puts its rows into _RETURNED,
# with named parameters so the text keeps the write's typed bind parameters.
_OUTPUT_INTO = _OutputIntoDialect(paramstyle="named")


def _table(name: str, columns: Iterable[str]) -> Any:
    return table(name, *(column(c) for c in dict.fromkeys(columns)), schema=_DBO)


def _equals(target: Any, name: str, value: Any) -> Any:
    col = target.c[name]
    return col.is_(None) if value is None else col == value


IntegrityKind = Literal["unique", "foreign_key", "check", "not_null"]


class DatabaseError(Exception):
    """The database refused a statement; the message is the database's own."""


class IntegrityViolation(DatabaseError):
    """A write broke a uniqueness, reference, check or not-null rule.

    ``constraint`` names the rule when the database reports one; a not-null
    violation has none.
    """

    def __init__(self, message: str, kind: IntegrityKind, constraint: str | None) -> None:
        super().__init__(message)
        self.kind: IntegrityKind = kind
        self.constraint = constraint


# PostgreSQL SQLSTATEs of the integrity violations a schema constraint raises.
_PG_INTEGRITY: dict[str, IntegrityKind] = {
    "23505": "unique",
    "23503": "foreign_key",
    "23514": "check",
    "23P01": "check",
    "23502": "not_null",
}

# SQL Server reports the native error number after the message, as "(2627) (SQLExecDirectW)".
_MSSQL_NATIVE_ERROR = re.compile(r"\((\d+)\) \(SQL\w*\)")
_MSSQL_CONSTRAINT = re.compile(r"(?:constraint|unique index|rule) ['\"]([^'\"]+)['\"]")

# The error number a trigger raises when a write breaks a schema rule (a view
# kept empty, or periods kept apart); it names the broken rule.
_MSSQL_RULE_ERROR = 51001


def _mssql_kind(native: int, message: str) -> IntegrityKind | None:
    if native in (2601, 2627):
        return "unique"
    if native == _MSSQL_RULE_ERROR:
        return "check"
    if native == 515:
        return "not_null"
    if native == 547:
        # A key from a table to itself reads "FOREIGN KEY SAME TABLE constraint".
        if "FOREIGN KEY" in message or "REFERENCE constraint" in message:
            return "foreign_key"
        if "CHECK constraint" in message:
            return "check"
    return None


def _driver_message(orig: BaseException) -> str:
    """The database's message: pyodbc carries it after the SQLSTATE, psycopg alone."""
    args = orig.args
    if len(args) == 2 and all(isinstance(a, str) for a in args):
        return args[1]
    return str(orig)


def _database_error(exc: DBAPIError, platform: Platform) -> DatabaseError:
    """The driver's error as a :class:`DatabaseError`, classified when it is an integrity violation.

    PostgreSQL reports the kind and constraint as fields of the error. SQL Server
    reports them only in the message text, so they are read from it.
    """
    orig = exc.orig
    message = _driver_message(orig) if orig is not None else str(exc)
    if platform == "postgres":
        kind = _PG_INTEGRITY.get(getattr(orig, "sqlstate", None) or "")
        if kind is not None:
            diag = getattr(orig, "diag", None)
            return IntegrityViolation(message, kind, getattr(diag, "constraint_name", None))
        return DatabaseError(message)
    match = _MSSQL_NATIVE_ERROR.search(message)
    kind = _mssql_kind(int(match.group(1)), message) if match else None
    if kind is not None:
        name = _MSSQL_CONSTRAINT.search(message)
        return IntegrityViolation(message, kind, name.group(1) if name else None)
    return DatabaseError(message)
