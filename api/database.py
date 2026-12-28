"""Database connection management for the open_datEAUbase API.

Connections are served from a process-wide SQLAlchemy ``QueuePool`` rather than
opened per request. ``pool_pre_ping`` validates a pooled connection before
handing it out (SQL Server idle-closes connections), and ``pool_recycle`` caps
connection age. ``get_db()`` yields a :class:`api.dialect.Connection`, which
runs the same T-SQL-quoted text on SQL Server (``DB_PLATFORM=mssql``, pyodbc)
and PostgreSQL (``DB_PLATFORM=postgres``, psycopg).

Closing a yielded connection returns it to the pool instead of tearing down the
TCP/auth session, which is what eliminates the ~400ms cold-connect cost that was
paid on every lookup request.

Repositories never commit. The unit of work is the request: ``get_db`` commits
once the endpoint returns and rolls back if it raises. Work outside a request
runs inside ``transaction``.

Each checkout is stamped with the request's organization, which row-level
security filters on: ``SESSION_CONTEXT(N'OrgId')`` (read-only) on SQL Server,
the ``app.org_id`` setting on PostgreSQL. Each return to the pool clears the
stamp (``sp_reset_connection`` / ``DISCARD ALL``), so a reused connection never
carries another organization's identity. ODBC driver-manager pooling is off: it
hands back connections without resetting session state.
"""

from __future__ import annotations

import logging
import time
import urllib.parse
from contextlib import contextmanager
from collections.abc import Generator
from datetime import datetime

from typing import cast

import pyodbc
from fastapi import HTTPException, Request
from sqlalchemy import create_engine, event
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import SQLAlchemyError

from .config import settings
from .dialect import PLATFORMS, Connection, Platform

logger = logging.getLogger(__name__)

pyodbc.pooling = False

# Process-wide engine, created lazily on first use (see get_engine).
_engine: Engine | None = None

# Session keys the stamp writes, per platform.
_PG_SETTINGS = {"OrgId": "app.org_id", "UserId": "app.user_id"}


def platform() -> Platform:
    """The configured database platform."""
    if settings.db_platform not in PLATFORMS:
        raise RuntimeError(f"DB_PLATFORM must be one of {PLATFORMS}, got {settings.db_platform!r}.")
    return cast(Platform, settings.db_platform)


def _build_odbc_str() -> str:
    """Assemble the ODBC connection string from settings.

    Single source of truth for the connection string so network/driver tweaks
    (instance vs port, Encrypt, etc.) live in one place.
    """
    return (
        f"DRIVER={{{settings.db_driver}}};"
        f"SERVER={settings.db_host},{settings.db_port};"
        f"DATABASE={settings.db_name};"
        f"UID={settings.db_user};"
        f"PWD={settings.db_password};"
        f"Encrypt={settings.db_encrypt};"
        f"TrustServerCertificate={settings.db_trust_server_cert};"
        "Connection Timeout=10;"
    )


def _engine_url() -> str | URL:
    if platform() == "mssql":
        return "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(_build_odbc_str())
    return URL.create(
        "postgresql+psycopg",
        username=settings.db_user,
        password=settings.db_password,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
        query={"connect_timeout": "10"},
    )


def _assert_configured() -> None:
    """Raise HTTPException(503) if required DB env vars are missing."""
    if not all([settings.db_host, settings.db_name, settings.db_user, settings.db_password]):
        missing = [
            k
            for k, v in {
                "DB_HOST": settings.db_host,
                "DB_NAME": settings.db_name,
                "DB_USER": settings.db_user,
                "DB_PASSWORD": settings.db_password,
            }.items()
            if not v
        ]
        raise HTTPException(
            status_code=503,
            detail=f"Database not configured. Missing env vars: {', '.join(missing)}",
        )


def get_engine() -> Engine:
    """Return the process-wide SQLAlchemy engine, creating it on first use."""
    global _engine
    if _engine is None:
        _assert_configured()
        if platform() == "mssql":
            driver_options: dict = {"fast_executemany": True}
        else:
            # DISCARD ALL at check-in drops server-side prepared statements, and
            # psycopg notices only the first one per connection: let it prepare none.
            driver_options = {"connect_args": {"prepare_threshold": None}}
        _engine = create_engine(
            _engine_url(),
            pool_pre_ping=True,  # validate a pooled connection before handing it out
            pool_size=5,
            max_overflow=10,
            pool_recycle=1800,  # recycle connections older than 30 min
            pool_timeout=30,
            pool_reset_on_return=None,  # replaced by _reset_session
            **driver_options,
        )
        event.listen(_engine, "reset", _reset_session)
        if platform() == "mssql":
            event.listen(_engine, "before_cursor_execute", _declare_parameter_types)
    return _engine


def _declare_parameter_types(_conn, cursor, _statement, parameters, _context, executemany) -> None:
    """Tell the driver the types it would otherwise choose badly.

    A bulk write's datetimes go as datetime2(7): ``fast_executemany`` asks the
    server for each column's type, the server cannot describe a temporary table,
    and pyodbc then sends whole seconds.

    A single statement's texts go as nvarchar(4000): pyodbc declares each at its
    own length, and the server compiles a new plan for every length it meets.
    """
    if not parameters:
        return
    if executemany:
        timestamp = (pyodbc.SQL_TYPE_TIMESTAMP, 27, 7)
        sizes = [timestamp if any(isinstance(v, datetime) for v in column) else None for column in zip(*parameters)]
    else:
        text = (pyodbc.SQL_WVARCHAR, _MAX_TEXT, 0)
        sizes = [text if isinstance(v, str) and len(v.encode("utf-16-le")) <= 2 * _MAX_TEXT else None for v in parameters]
    if any(sizes):
        cursor.setinputsizes(sizes)


# The longest text, in UTF-16 units, that is not an nvarchar(max).
_MAX_TEXT = 4000


def _reset_session(dbapi_conn, _record, reset_state) -> None:
    """Clear session state, including the OrgId stamp, before reuse."""
    if reset_state.terminate_only:
        return
    if platform() == "mssql":
        cursor = dbapi_conn.cursor()
        cursor.execute("{call sys.sp_reset_connection}")
        cursor.close()
        dbapi_conn.rollback()
        return
    # DISCARD ALL refuses to run inside a transaction block.
    dbapi_conn.rollback()
    cursor = dbapi_conn.cursor()
    dbapi_conn.autocommit = True
    try:
        cursor.execute("DISCARD ALL")
    finally:
        cursor.close()
        dbapi_conn.autocommit = False


def get_connection(org_id: int | None = None, user_id: int | None = None) -> Connection:
    """Return a pooled connection.

    The connection is stamped with ``org_id``; without one it sees no
    organization-owned rows. ``user_id``, when given, is stamped too and becomes
    the owner of the rows the session creates.

    Raises:
        HTTPException(503): If the DB is unconfigured or unreachable.

    Callers must close the connection (which returns it to the pool).
    """
    _assert_configured()
    try:
        conn = Connection(get_engine().connect(), platform())
    except SQLAlchemyError as exc:
        logger.exception("Cannot connect to the database")
        raise HTTPException(status_code=503, detail="Database unavailable.") from exc
    try:
        if org_id is not None:
            stamp_org(conn, org_id)
        if user_id is not None:
            _stamp(conn, "UserId", user_id)
        # A PostgreSQL setting made in a transaction is undone if it rolls back.
        conn.commit()
    except BaseException:
        conn.close()
        raise
    return conn


def stamp_org(conn: Connection, org_id: int) -> None:
    """Fix the session's organization for the rest of its checkout.

    The stamp is read-only: a second call on the same checkout fails.
    """
    _stamp(conn, "OrgId", org_id)


def _stamp(conn: Connection, key: str, value: int) -> None:
    cursor = conn.cursor()
    if conn.platform == "mssql":
        cursor.execute("EXEC sp_set_session_context ?, ?, @read_only = 1", key, value)
    else:
        name = _PG_SETTINGS[key]
        current = cursor.execute("SELECT current_setting(?, true)", name).fetchone()
        if current is not None and current[0]:
            raise RuntimeError(f"{name} is already set on this connection; it cannot be changed.")
        cursor.execute("SELECT set_config(?, ?, false)", name, str(value))
    cursor.close()


@contextmanager
def transaction(conn: Connection) -> Generator[Connection]:
    """Run work on a connection no request owns as one all-or-nothing write.

    Commits once when the block ends, or rolls everything back if it raises.
    """
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


@contextmanager
def savepoint(conn: Connection) -> Generator[Connection]:
    """Undo only this block's writes if it raises, leaving the enclosing unit of work open.

    For a write that may lose a race and be retried: rolling back the whole
    transaction would discard what the request wrote before it.
    """
    with conn.sa_connection.begin_nested():
        yield conn


def get_db(request: Request = cast(Request, None)) -> Generator:
    """FastAPI dependency: yield a pooled connection, then return it to the pool.

    Records the time spent acquiring the connection on ``request.state``
    (``db_connect_ms``) so the request-timing middleware can log it. This is high
    on a genuine cold connect and ~0 when a connection is reused from the pool,
    which is exactly the signal we use to confirm pooling is working.

    The connection is stamped with the active organization and the user the
    request's token names (``request.state.org_id`` / ``request.state.user_id``).

    The request is the unit of work: everything it wrote commits once the
    endpoint returns, or rolls back if it raises. Depend on it with
    ``scope="function"`` so the commit runs before the response is sent and a
    failed commit reaches the client as an error.
    """
    start = time.perf_counter()
    state = request.state if request is not None else None
    conn = get_connection(getattr(state, "org_id", None), user_id=getattr(state, "user_id", None))
    connect_ms = round((time.perf_counter() - start) * 1000, 1)
    if request is not None:
        prior = getattr(request.state, "db_connect_ms", 0.0) or 0.0
        request.state.db_connect_ms = round(prior + connect_ms, 1)
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()
    finally:
        conn.close()
