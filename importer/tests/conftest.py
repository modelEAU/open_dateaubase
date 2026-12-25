"""Shared pytest configuration and live-DB isolation guards for importer tests."""

from __future__ import annotations

import re
import socket
import sys
import time
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SCRATCH_DB_RE = re.compile(r"^(test_|scratch_)[A-Za-z0-9_]+$")
_LIVE_DB_NAMES = {"dateaubase", "open_dateaubase"}


def assert_scratch_db_name(db_name: str) -> str:
    """Refuse to run importer DB tests against a persistent/live database."""
    if (
        not db_name
        or db_name.lower() in _LIVE_DB_NAMES
        or not _SCRATCH_DB_RE.match(db_name)
    ):
        raise AssertionError(
            f"Refusing to run importer DB tests against non-scratch database {db_name!r}; "
            "expected prefix test_ or scratch_."
        )
    return db_name


def _master_odbc_str() -> tuple[str, str, int]:
    """Return (master_conn_str, host, port) from api.config.settings."""
    if str(_PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(_PROJECT_ROOT))
    from api.config import settings

    conn_str = (
        f"DRIVER={{{settings.db_driver}}};"
        f"SERVER={settings.db_host},{settings.db_port};"
        "DATABASE=master;"
        f"UID={settings.db_user};"
        f"PWD={settings.db_password};"
        "Encrypt=no;"
        "TrustServerCertificate=yes;"
        "Connection Timeout=3;"
    )
    return conn_str, settings.db_host, int(settings.db_port)


def ensure_mssql_reachable(timeout: float = 3.0) -> None:
    """Skip if SQL Server / ODBC driver is unavailable; fail loudly on SQL auth errors."""
    try:
        import pyodbc
    except ImportError as exc:
        pytest.skip(f"pyodbc unavailable: {exc}")

    master_conn_str, host, port = _master_odbc_str()
    if not host:
        pytest.skip("SQL Server not configured (DB_HOST unset)")

    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        pytest.skip(f"SQL Server unreachable at {host}:{port}: {exc}")

    try:
        pyodbc.connect(master_conn_str, timeout=int(timeout), autocommit=True).close()
    except pyodbc.Error as exc:
        sqlstate = str(exc.args[0]) if exc.args else ""
        msg = str(exc)
        if sqlstate == "28000" or "18456" in msg or "Login failed" in msg:
            raise
        pytest.skip(f"SQL Server/ODBC unavailable: {exc}")


@pytest.fixture(scope="session")
def mssql_available() -> None:
    """Ensure SQL Server is reachable before running @pytest.mark.db tests."""
    ensure_mssql_reachable(timeout=3.0)


@pytest.fixture(
    params=["UTC", "America/Montreal"],
    ids=["machine-in-UTC", "machine-in-Montreal"],
)
def machine_tz(request, monkeypatch):
    """Run the test with the machine's own clock set to a zone, then put it back."""
    if not hasattr(time, "tzset"):
        pytest.skip("the machine's timezone cannot be changed on this platform")
    monkeypatch.setenv("TZ", request.param)
    time.tzset()
    yield request.param
    monkeypatch.undo()
    time.tzset()
