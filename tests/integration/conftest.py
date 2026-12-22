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
import sys
import urllib.parse
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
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

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from api.config import settings
from api.database import stamp_org
from api.dialect import Connection

if TYPE_CHECKING:
    from sqlalchemy.engine import Connection as SAConnection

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


class _RollbackOnlyConnection(Connection):
    """A repository connection whose work is never written to disk.

    ``commit()`` keeps what the test wrote so far by opening a fresh savepoint;
    ``rollback()`` returns to the last one. Teardown rolls back the outer
    transaction, so each test starts from the same scratch database.
    """

    def __init__(self, sa_conn: "SAConnection") -> None:
        super().__init__(sa_conn, "mssql")
        self._outer = sa_conn.begin()
        self._savepoint = sa_conn.begin_nested()

    def commit(self) -> None:
        self._savepoint.commit()
        self._savepoint = self._sa.begin_nested()

    def rollback(self) -> None:
        if self._outer.is_active and self._savepoint.is_active:
            self._savepoint.rollback()
        else:  # SQL Server aborted the whole transaction (an error raised in a trigger)
            self._outer.rollback()
            self._outer = self._sa.begin()
        self._savepoint = self._sa.begin_nested()

    def close(self) -> None:
        """Kept open for the whole test; the fixture closes it."""

    def discard(self) -> None:
        """Undo everything the test wrote and close the session."""
        try:
            if self._outer.is_active:
                self._outer.rollback()
        finally:
            self._sa.close()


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


@contextmanager
def rollback_only_connection(scratch_conn_str: str, org_id: int) -> Iterator[_RollbackOnlyConnection]:
    """A repository connection to the scratch DB, stamped with ``org_id``, undone on exit."""
    assert_safe_test_db(_extract_db_name(scratch_conn_str))
    engine = create_engine(
        "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(scratch_conn_str),
        poolclass=NullPool,
    )
    conn = _RollbackOnlyConnection(engine.connect())
    try:
        stamp_org(conn, org_id)
        yield conn
    finally:
        try:
            conn.discard()
        finally:
            engine.dispose()


@pytest.fixture()
def db_conn(integration_scratch_db):
    """Function-scoped connection to the session scratch DB, rolled back after the test.

    It is the :class:`api.dialect.Connection` the repositories receive in the
    API, stamped with the scratch organization.
    """
    scratch_conn_str, db_name, org_id = integration_scratch_db
    assert_safe_test_db(db_name)
    with rollback_only_connection(scratch_conn_str, org_id) as conn:
        yield conn, db_name


@pytest.fixture()
def db_at_v200(db_conn):
    """Seeded scratch DB at the active schema version with per-test rollback."""
    return db_conn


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
    cursor = conn.cursor().insert(
        "EquipmentWiringHistory",
        {
            "Equipment_ID": equipment_id,
            "SignalInterface_ID": si_id,
            "SignalInterfacePort_ID": port_id,
            "ValidFrom": valid_from,
        },
        returning=["EquipmentWiringHistory_ID"],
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
    cursor = conn.cursor().insert(
        "EquipmentLocationHistory",
        {
            "Equipment_ID": equipment_id,
            "SamplingPoint_ID": sampling_point_id,
            "ValidFrom": valid_from,
        },
        returning=["EquipmentLocationHistory_ID"],
    )
    new_id = cursor.fetchone()[0]
    conn.commit()
    return new_id
