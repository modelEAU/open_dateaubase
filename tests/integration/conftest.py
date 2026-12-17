"""Shared fixtures for database integration tests.

Uses the unified scratch-DB builder and ``api.config.settings`` credentials
shared with ``tests/tenancy/conftest.py``.  Skips only when ``pyodbc`` is
missing, ``DB_HOST`` is unset, or SQL Server is genuinely unreachable — SQL
authentication errors (18456 / SQLSTATE 28000) and schema execution errors fail
loudly.
"""

from __future__ import annotations

import os
import re
import struct
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml

if TYPE_CHECKING:
    import pyodbc
else:
    try:
        import pyodbc
    except ImportError:
        pyodbc = None

PYODBC_AVAILABLE = pyodbc is not None

from api.config import settings

if PYODBC_AVAILABLE:
    from tests.tenancy.conftest import (
        _ensure_mssql_reachable,
        _extract_db_name,
        assert_safe_test_db,
    )
else:
    _SAFE_TEST_DB_RE = re.compile(r"^(test_|scratch_|records_|migration_)[A-Za-z0-9_]+$")
    _LIVE_DB_NAMES = {"dateaubase", "open_dateaubase"}

    def assert_safe_test_db(db_name: str) -> str:  # pragma: no cover - fallback when pyodbc missing
        if (
            not db_name
            or db_name.lower() in _LIVE_DB_NAMES
            or not _SAFE_TEST_DB_RE.match(db_name)
        ):
            raise AssertionError(f"Unsafe non-scratch database {db_name!r}")
        return db_name

    def _extract_db_name(conn_str: str) -> str:  # pragma: no cover
        match = re.search(r"DATABASE=([^;]*);", conn_str, flags=re.IGNORECASE)
        return match.group(1) if match else ""

    def _ensure_mssql_reachable() -> str:  # pragma: no cover
        pytest.skip("pyodbc not installed (install with: uv sync --extra db)")
        return ""


PROJECT_ROOT = Path(__file__).resolve().parents[2]
_INTEGRATION_SKIPPED: list[str] = []


def _schema_version() -> str:
    """Return the active schema_version from schema_dictionary/version.yaml."""
    version_file = PROJECT_ROOT / "schema_dictionary" / "version.yaml"
    data = yaml.safe_load(version_file.read_text(encoding="utf-8"))
    return str(data["schema_version"]).strip()


def _handle_datetimeoffset(dto_value: bytes) -> datetime:
    """Convert SQL Server DATETIMEOFFSET bytes to a timezone-aware Python datetime.

    pyodbc does not natively support DATETIMEOFFSET (ODBC type -155).
    SQL Server sends it as a 20-byte SQL_SS_TIMESTAMPOFFSET_STRUCT:
      year(2s) month(2s) day(2s) hour(2s) minute(2s) second(2s)
      fraction_ns(4u) tz_hour(2s) tz_minute(2s)
    fraction_ns is in nanoseconds; Python datetime has microsecond precision.
    """
    tup = struct.unpack("<6hI2h", dto_value)
    year, month, day, hour, minute, second = tup[:6]
    microsecond = tup[6] // 1000  # nanoseconds -> microseconds
    tz_hour, tz_minute = tup[7], tup[8]
    tz = timezone(timedelta(hours=tz_hour, minutes=tz_minute))
    return datetime(year, month, day, hour, minute, second, microsecond, tz)


def run_sql_file(conn: "pyodbc.Connection", filepath: Path) -> None:
    """Execute a SQL file against the given connection.

    Splits on GO batch separators and executes each batch separately,
    draining result sets as required for MSSQL scripts mixing DDL and DML.
    """
    sql = filepath.read_text(encoding="utf-8-sig")
    batches = re.split(r"^\s*GO\s*$", sql, flags=re.MULTILINE | re.IGNORECASE)

    cursor = conn.cursor()
    try:
        for batch in batches:
            batch = batch.strip()
            if not batch or batch.startswith(":"):
                continue
            cursor.execute(batch)
            while cursor.nextset():
                pass
        if not conn.autocommit:
            conn.commit()
    finally:
        cursor.close()


def get_table_row_count(conn: "pyodbc.Connection", table: str) -> int:
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM [dbo].[{table}]")
    return cursor.fetchone()[0]


def get_table_names(conn: "pyodbc.Connection") -> set[str]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_TYPE = 'BASE TABLE'"
    )
    return {row[0] for row in cursor.fetchall()}


def get_column_type(conn: "pyodbc.Connection", table: str, column: str) -> str:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ? AND COLUMN_NAME = ?",
        table,
        column,
    )
    row = cursor.fetchone()
    return row[0] if row else ""


def column_exists(conn: "pyodbc.Connection", table: str, column: str) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ? AND COLUMN_NAME = ?",
        table,
        column,
    )
    return cursor.fetchone() is not None


class _RollbackConnectionProxy:
    """Connection proxy isolating each test inside a rollback-only transaction.

    ``.commit()`` records a SQL Server savepoint (``SAVE TRANSACTION _test_sp``)
    instead of committing to disk, so ``.rollback()`` rolls back only to the
    latest savepoint while fixture teardown unconditionally rolls back the outer
    transaction.  ``.close()`` is a no-op during the test.
    """

    def __init__(self, conn: "pyodbc.Connection") -> None:
        self._conn = conn
        self._has_savepoint = False

    def __getattr__(self, name: str):
        return getattr(self._conn, name)

    def commit(self) -> None:
        cur = self._conn.cursor()
        try:
            cur.execute(
                "IF @@TRANCOUNT = 0 BEGIN TRANSACTION; SAVE TRANSACTION _test_sp;"
            )
            self._has_savepoint = True
        finally:
            cur.close()

    def rollback(self) -> None:
        if self._has_savepoint:
            cur = self._conn.cursor()
            try:
                cur.execute("ROLLBACK TRANSACTION _test_sp")
                return
            except pyodbc.Error:
                pass
            finally:
                cur.close()
        self._conn.rollback()
        self._has_savepoint = False

    def close(self) -> None:
        """No-op during the test; fixture teardown closes the underlying connection."""


# ---------------------------------------------------------------------------
# Pytest hooks (auto-marking & no-skip regression guard)
# ---------------------------------------------------------------------------


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Ensure every test under tests/integration/ carries the ``db`` marker."""
    for item in items:
        if "tests/integration/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.db)


def pytest_sessionstart(session: pytest.Session) -> None:
    _INTEGRATION_SKIPPED.clear()


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped and "tests/integration/" in report.nodeid.replace("\\", "/"):
        _INTEGRATION_SKIPPED.append(report.nodeid)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    require_no_skip = os.getenv("INTEGRATION_REQUIRE_NO_SKIP") == "1" or (
        os.getenv("CI", "").lower() == "true" and bool(settings.db_host)
    )
    if require_no_skip and _INTEGRATION_SKIPPED:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        sys.stderr.write(
            f"\nERROR: {len(_INTEGRATION_SKIPPED)} test(s) in tests/integration/ "
            f"were skipped while INTEGRATION_REQUIRE_NO_SKIP/CI is active: "
            f"{_INTEGRATION_SKIPPED[:5]}\n"
        )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def integration_scratch_db():
    """Session-scoped scratch DB built dynamically from schema_dictionary/version.yaml."""
    if not PYODBC_AVAILABLE:
        pytest.skip("pyodbc not installed (install with: uv sync --extra db)")

    master_str = _ensure_mssql_reachable()
    ver = _schema_version()
    scratch_name = assert_safe_test_db(f"scratch_integration_{uuid.uuid4().hex[:8]}")

    master_conn = pyodbc.connect(master_str, timeout=10, autocommit=True)
    created = False
    try:
        master_conn.execute(f"CREATE DATABASE [{scratch_name}]")
        created = True
        scratch_conn_str = re.sub(
            r"DATABASE=[^;]*;",
            f"DATABASE={scratch_name};",
            master_str,
            flags=re.IGNORECASE,
        )
        assert_safe_test_db(_extract_db_name(scratch_conn_str))

        setup_conn = pyodbc.connect(scratch_conn_str, timeout=30, autocommit=True)
        try:
            for part in ("create", "seed", "security"):
                script = (
                    PROJECT_ROOT
                    / "sql_generation_scripts"
                    / f"v{ver}_{part}_mssql.sql"
                )
                run_sql_file(setup_conn, script)
            cur = setup_conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO [dbo].[Organization] ([Name])"
                    " OUTPUT INSERTED.[Organization_ID]"
                    " VALUES (N'IntegrationTestOrg')"
                )
                org_id = int(cur.fetchone()[0])
            finally:
                cur.close()
        finally:
            setup_conn.close()

        yield scratch_conn_str, scratch_name, org_id
    finally:
        try:
            if created:
                master_conn.execute(
                    f"ALTER DATABASE [{scratch_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
                )
                master_conn.execute(f"DROP DATABASE [{scratch_name}]")
        finally:
            master_conn.close()


@pytest.fixture()
def db_conn(integration_scratch_db):
    """Function-scoped rollback-isolated connection to the session scratch DB."""
    scratch_conn_str, db_name, org_id = integration_scratch_db
    assert_safe_test_db(db_name)
    assert_safe_test_db(_extract_db_name(scratch_conn_str))

    raw_conn = pyodbc.connect(scratch_conn_str, timeout=10, autocommit=False)
    raw_conn.add_output_converter(-155, _handle_datetimeoffset)
    try:
        cur = raw_conn.cursor()
        try:
            cur.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)
        finally:
            cur.close()
        proxy = _RollbackConnectionProxy(raw_conn)
        proxy.commit()
        yield proxy, db_name
    finally:
        try:
            raw_conn.rollback()
        finally:
            raw_conn.close()


@pytest.fixture()
def db_at_v200(db_conn):
    """Seeded scratch DB at the active schema version with per-test rollback."""
    return db_conn


@pytest.fixture()
def fresh_db():
    """Create a uniquely-named empty scratch database, yield it, then drop it."""
    if not PYODBC_AVAILABLE:
        pytest.skip("pyodbc not installed (install with: uv sync --extra db)")

    master_str = _ensure_mssql_reachable()
    db_name = assert_safe_test_db(f"test_{uuid.uuid4().hex[:8]}")

    master_conn = pyodbc.connect(master_str, timeout=10, autocommit=True)
    created = False
    conn = None
    try:
        master_conn.execute(f"CREATE DATABASE [{db_name}]")
        created = True
        db_str = re.sub(
            r"DATABASE=[^;]*;",
            f"DATABASE={db_name};",
            master_str,
            flags=re.IGNORECASE,
        )
        assert_safe_test_db(_extract_db_name(db_str))
        conn = pyodbc.connect(db_str, timeout=10, autocommit=True)
        conn.add_output_converter(-155, _handle_datetimeoffset)
        yield conn, db_name
    finally:
        if conn is not None:
            conn.close()
        try:
            if created:
                master_conn.execute(
                    f"ALTER DATABASE [{db_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
                )
                master_conn.execute(f"DROP DATABASE [{db_name}]")
        finally:
            master_conn.close()


# ---------------------------------------------------------------------------
# Shared test helpers
# ---------------------------------------------------------------------------


def make_signal_interface(conn, das_id: int, name: str) -> int:
    """Create or retrieve a SignalInterface. Returns SignalInterface_ID."""
    from api.v1.repositories.signal_interface_repository import (
        find_or_create_signal_interface,
    )

    si_id, _ = find_or_create_signal_interface(conn, das_id, name)
    return si_id


def make_signal_interface_port(
    conn, si_id: int, port_identifier: str
) -> int:
    """Create or retrieve a SignalInterfacePort. Returns SignalInterfacePort_ID."""
    from api.v1.repositories.signal_interface_repository import (
        find_or_create_signal_interface_port,
    )

    port_id, _ = find_or_create_signal_interface_port(conn, si_id, port_identifier)
    return port_id


def make_channel(
    conn,
    si_id: int,
    tag_name: str,
    parameter_id: int,
    **kwargs,
) -> int:
    """Create or retrieve a Channel. Returns Stream_ID."""
    from api.v1.repositories.ingestion_repository import (
        find_or_create_sensor_metadata,
    )

    return find_or_create_sensor_metadata(
        conn,
        signal_interface_id=si_id,
        tag_name=tag_name,
        parameter_id=parameter_id,
        **kwargs,
    )


def open_wiring(
    conn,
    equipment_id: int,
    si_id: int,
    port_id: int | None = None,
    valid_from=None,
):
    """Open an EquipmentWiringHistory row. Returns EquipmentWiringHistory_ID."""
    if valid_from is None:
        valid_from = datetime.now(timezone.utc)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO [dbo].[EquipmentWiringHistory]"
        "    ([Equipment_ID], [SignalInterface_ID], [SignalInterfacePort_ID], [ValidFrom])"
        " OUTPUT INSERTED.[EquipmentWiringHistory_ID]"
        " VALUES (?, ?, ?, ?)",
        equipment_id,
        si_id,
        port_id,
        valid_from,
    )
    new_id = cursor.fetchone()[0]
    conn.commit()
    return new_id


def open_location(
    conn,
    equipment_id: int,
    sampling_point_id: int,
    valid_from=None,
):
    """Open an EquipmentLocationHistory row. Returns EquipmentLocationHistory_ID."""
    if valid_from is None:
        valid_from = datetime.now(timezone.utc)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO [dbo].[EquipmentLocationHistory]"
        "    ([Equipment_ID], [SamplingPoint_ID], [ValidFrom])"
        " OUTPUT INSERTED.[EquipmentLocationHistory_ID]"
        " VALUES (?, ?, ?)",
        equipment_id,
        sampling_point_id,
        valid_from,
    )
    new_id = cursor.fetchone()[0]
    conn.commit()
    return new_id
