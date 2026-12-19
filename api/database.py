"""Database connection management for the open_datEAUbase API.

Connections are served from a process-wide SQLAlchemy ``QueuePool`` rather than
opened per request. ``pool_pre_ping`` validates a pooled connection before
handing it out (SQL Server idle-closes connections), and ``pool_recycle`` caps
connection age. ``get_db()`` yields a raw DBAPI (pyodbc-compatible) connection,
so repository code works on ``conn.cursor()`` directly.

Closing a yielded connection returns it to the pool instead of tearing down the
TCP/auth session, which is what eliminates the ~400ms cold-connect cost that was
paid on every lookup request.

Repositories never commit. The unit of work is the request: ``get_db`` commits
once the endpoint returns and rolls back if it raises. Work outside a request
runs inside ``transaction``.

Each checkout is stamped read-only with the request's organization
(``SESSION_CONTEXT(N'OrgId')``), which row-level security filters on. Each
return to the pool runs ``sp_reset_connection`` to clear the stamp, so a reused
connection never carries another organization's identity. ODBC driver-manager
pooling is off: it hands back connections without resetting session state.
"""

from __future__ import annotations

import time
import urllib.parse
from contextlib import contextmanager
from collections.abc import Generator, Iterator

from typing import cast

import pyodbc
from fastapi import HTTPException, Request
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .config import settings

pyodbc.pooling = False

# Process-wide engine, created lazily on first use (see get_engine).
_engine: Engine | None = None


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
        "Encrypt=no;"
        "TrustServerCertificate=yes;"
        "Connection Timeout=10;"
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
        url = "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(_build_odbc_str())
        _engine = create_engine(
            url,
            pool_pre_ping=True,  # validate a pooled connection before handing it out
            pool_size=5,
            max_overflow=10,
            pool_recycle=1800,  # recycle connections older than 30 min
            pool_timeout=30,
            pool_reset_on_return=None,  # replaced by _reset_session
        )
        event.listen(_engine, "reset", _reset_session)
    return _engine


def _reset_session(dbapi_conn, _record, reset_state) -> None:
    """Clear session state, including the read-only OrgId stamp, before reuse."""
    if reset_state.terminate_only:
        return
    cursor = dbapi_conn.cursor()
    cursor.execute("{call sys.sp_reset_connection}")
    cursor.close()
    dbapi_conn.rollback()


def get_connection(org_id: int | None = None, user_id: int | None = None) -> pyodbc.Connection:
    """Return a pooled raw DBAPI (pyodbc-compatible) connection.

    The connection is stamped read-only with ``org_id``; without one it sees no
    organization-owned rows. ``user_id``, when given, is stamped too and becomes
    the owner of the rows the session creates.

    Raises:
        HTTPException(503): If the DB is unconfigured or unreachable.

    Callers must close the connection (which returns it to the pool).
    """
    _assert_configured()
    try:
        conn = get_engine().raw_connection()
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Cannot connect to database: {exc}",
        ) from exc
    try:
        if org_id is not None:
            stamp_org(conn, org_id)
        if user_id is not None:
            _stamp(conn, "UserId", user_id)
    except BaseException:
        conn.close()
        raise
    return cast(pyodbc.Connection, conn)


def stamp_org(conn, org_id: int) -> None:
    """Fix the session's organization for the rest of its checkout.

    The stamp is read-only: a second call on the same checkout fails.
    """
    _stamp(conn, "OrgId", org_id)


def _stamp(conn, key: str, value: int) -> None:
    cursor = conn.cursor()
    cursor.execute("EXEC sp_set_session_context ?, ?, @read_only = 1", key, value)
    cursor.close()


@contextmanager
def transaction(conn) -> Iterator:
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
def savepoint(conn, name: str) -> Iterator:
    """Undo only this block's writes if it raises, leaving the enclosing unit of work open.

    For a write that may lose a race and be retried: rolling back the whole
    transaction would discard what the request wrote before it.
    """
    if not name.isidentifier():
        raise ValueError(f"Savepoint name must be an identifier, got {name!r}.")
    cursor = conn.cursor()
    # SAVE TRANSACTION does not open an implicit transaction; make sure one is open.
    cursor.execute(f"IF @@TRANCOUNT = 0 BEGIN TRANSACTION; SAVE TRANSACTION [{name}];")
    try:
        yield conn
    except BaseException:
        cursor.execute(f"IF XACT_STATE() = 1 ROLLBACK TRANSACTION [{name}];")
        raise
    finally:
        cursor.close()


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
