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

Repositories see :class:`Connection` and :class:`Cursor`, never a driver object.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import Any, Literal, Protocol, cast

from sqlalchemy.engine import Connection as SAConnection
from sqlalchemy.engine import CursorResult
from sqlalchemy.engine import Row as SARow
from sqlalchemy.exc import DBAPIError

__all__ = ["PLATFORMS", "Connection", "Cursor", "Platform", "Row", "translate"]

Platform = Literal["mssql", "postgres"]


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

    def fetchone(self) -> Row | None:
        return cast(Row | None, self._require_result().fetchone())

    def fetchall(self) -> list[Row]:
        return cast(list[Row], list(self._require_result().fetchall()))

    def nextset(self) -> bool:
        """Advance to the next result set of a multi-statement batch."""
        result = self._require_result()
        return bool(result.cursor is not None and result.cursor.nextset())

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
        self._sa.commit()

    def rollback(self) -> None:
        self._sa.rollback()

    def close(self) -> None:
        self._sa.close()

    def _run(self, sql: str, params: tuple[Any, ...] | list[tuple[Any, ...]]) -> CursorResult[Any]:
        try:
            return self._sa.exec_driver_sql(translate(sql, self.platform), params)
        except DBAPIError as exc:
            if exc.orig is None:
                raise
            raise exc.orig from exc
