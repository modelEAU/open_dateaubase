"""Fixtures for tenancy tests against the dev SQL Server container.

Connection settings come from ``.env.local`` (via ``api.config``). The whole
directory skips when the database is unreachable.
"""

from __future__ import annotations

import re
import socket
import urllib.parse
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

pyodbc = pytest.importorskip("pyodbc")

from api import database  # noqa: E402  (sets pyodbc.pooling before any connect)
from api.config import settings  # noqa: E402
from api.dialect import Connection  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402
from tests.tenancy.test_migration import _run  # noqa: E402

_ROOT = Path(__file__).resolve().parents[2]
_SCHEMA_VERSION = str(
    yaml.safe_load((_ROOT / "schema_dictionary" / "version.yaml").read_text())["schema_version"]
)
_SCHEMA_SCRIPTS = [
    _ROOT / "sql_generation_scripts" / f"v{_SCHEMA_VERSION}_{part}_mssql.sql"
    for part in ("create", "seed", "security")
]
_INIT_SCRIPTS = [
    _ROOT / "sql_generation_scripts" / f"v{_SCHEMA_VERSION}_create_mssql.sql",
    _ROOT / "sql_generation_scripts" / f"v{_SCHEMA_VERSION}_seed_mssql.sql",
    _ROOT / "sql" / "seed_demo.sql",
    _ROOT / "sql" / "seed_presentation.sql",
    _ROOT / "sql" / "seed_calibration_demo.sql",
    _ROOT / "sql_generation_scripts" / f"v{_SCHEMA_VERSION}_security_mssql.sql",
]

_SAFE_TEST_DB_RE = re.compile(r"^(test_|scratch_|records_|migration_)[A-Za-z0-9_]+$")
_LIVE_DB_NAMES = {"dateaubase", "open_dateaubase"}


def assert_safe_test_db(db_name: str) -> str:
    """Guard against running tenancy tests against a live/persistent database."""
    if (
        not db_name
        or db_name.lower() in _LIVE_DB_NAMES
        or not _SAFE_TEST_DB_RE.match(db_name)
    ):
        raise AssertionError(
            f"Refusing to run tenancy tests against non-scratch database {db_name!r}; "
            "expected prefix test_, scratch_, records_, or migration_."
        )
    return db_name


def _extract_db_name(conn_str: str) -> str:
    match = re.search(r"DATABASE=([^;]*);", conn_str, flags=re.IGNORECASE)
    return match.group(1) if match else ""


def _dispose_api_engine() -> None:
    if database._engine is not None:
        database._engine.dispose()
        database._engine = None


def _ensure_mssql_reachable() -> str:
    """Verify SQL Server is reachable on master; skip on connection/driver unavailability."""
    if not settings.db_host:
        pytest.skip("SQL Server not configured (DB_HOST unset)")
    try:
        with socket.create_connection((settings.db_host, int(settings.db_port)), timeout=3):
            pass
    except OSError as exc:
        pytest.skip(f"SQL Server unreachable: {exc}")

    base_str = database._build_odbc_str()
    master_str = re.sub(r"DATABASE=[^;]*;", "DATABASE=master;", base_str, flags=re.IGNORECASE)
    master_check_str = re.sub(
        r"Connection Timeout=\d+;", "Connection Timeout=3;", master_str, flags=re.IGNORECASE
    )
    try:
        pyodbc.connect(master_check_str, timeout=3, autocommit=True).close()
    except pyodbc.Error as exc:
        sqlstate = str(exc.args[0]) if exc.args else ""
        msg = str(exc)
        if sqlstate == "28000" or "18456" in msg or "Login failed" in msg:
            raise
        pytest.skip(f"SQL Server unreachable: {exc}")
    return master_str


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/tenancy/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.tenancy)


@pytest.fixture(scope="session")
def scratch_tenancy_db() -> Iterator[str]:
    """Session-scoped seeded scratch database (current schema version) for tenancy tests."""
    master_str = _ensure_mssql_reachable()
    scratch_name = assert_safe_test_db(f"scratch_tenancy_{uuid.uuid4().hex[:8]}")

    master = pyodbc.connect(master_str, autocommit=True)
    created = False
    original_db_name = settings.db_name
    try:
        master.execute(f"CREATE DATABASE [{scratch_name}]")
        created = True
        scratch_conn_str = re.sub(
            r"DATABASE=[^;]*;", f"DATABASE={scratch_name};", master_str, flags=re.IGNORECASE
        )
        assert_safe_test_db(_extract_db_name(scratch_conn_str))
        conn = pyodbc.connect(scratch_conn_str, autocommit=True)
        try:
            for script in _INIT_SCRIPTS:
                _run(conn, script)
        finally:
            conn.close()

        _dispose_api_engine()
        settings.db_name = scratch_name
        assert_safe_test_db(settings.db_name)
        live_conn_str = database._build_odbc_str()
        assert_safe_test_db(_extract_db_name(live_conn_str))
        yield live_conn_str
    finally:
        _dispose_api_engine()
        settings.db_name = original_db_name
        try:
            if created:
                master.execute(f"ALTER DATABASE [{scratch_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                master.execute(f"DROP DATABASE [{scratch_name}]")
        finally:
            master.close()


@pytest.fixture(scope="session")
def odbc_str(scratch_tenancy_db: str) -> str:
    assert_safe_test_db(_extract_db_name(scratch_tenancy_db))
    assert_safe_test_db(settings.db_name)
    return scratch_tenancy_db


@pytest.fixture
def two_orgs(odbc_str):
    """Two fresh organizations, each owning one Site: ``{"a": (org, site), "b": ...}``."""
    assert_safe_test_db(_extract_db_name(odbc_str))
    assert_safe_test_db(settings.db_name)
    tag = uuid.uuid4().hex[:8]
    raw = pyodbc.connect(odbc_str, autocommit=True)
    orgs = {}
    for key in ("a", "b"):
        org_id = raw.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"tenancy-{key}-{tag}",
        ).fetchone()[0]
        conn = database.get_connection(org_id)
        site_id = conn.cursor().execute(
            "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"site-{key}-{tag}"
        ).fetchone()[0]
        conn.commit()
        conn.close()
        orgs[key] = (org_id, site_id)
    yield orgs
    for org_id, _ in orgs.values():
        conn = database.get_connection(org_id)
        conn.cursor().execute("DELETE FROM dbo.Site WHERE OrgId = ?", org_id)
        conn.commit()
        conn.close()
        raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


@pytest.fixture
def demo_org(odbc_str) -> int:
    """The organization the demo seed lands in."""
    assert_safe_test_db(_extract_db_name(odbc_str))
    assert_safe_test_db(settings.db_name)
    raw = pyodbc.connect(odbc_str, autocommit=True)
    row = raw.execute("SELECT Organization_ID FROM dbo.Organization WHERE Name = N'modelEAU'").fetchone()
    raw.close()
    if row is None:
        pytest.skip("demo seed not loaded")
    return row[0]


@pytest.fixture
def fresh_org(odbc_str):
    """An organization that owns nothing."""
    assert_safe_test_db(_extract_db_name(odbc_str))
    assert_safe_test_db(settings.db_name)
    raw = pyodbc.connect(odbc_str, autocommit=True)
    org_id = raw.execute(
        "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
        f"tenancy-empty-{uuid.uuid4().hex[:8]}",
    ).fetchone()[0]
    yield org_id
    raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


@pytest.fixture(scope="module")
def db(odbc_str):
    """A scratch database holding the current schema version, one organization and one site."""
    assert_safe_test_db(_extract_db_name(odbc_str))
    name = assert_safe_test_db(f"records_{uuid.uuid4().hex[:8]}")
    master = pyodbc.connect(re.sub(r"DATABASE=[^;]*;", "DATABASE=master;", odbc_str), autocommit=True)
    created = False
    engine = None
    conn = None
    try:
        master.execute(f"CREATE DATABASE [{name}]")
        created = True
        db_str = re.sub(r"DATABASE=[^;]*;", f"DATABASE={name};", odbc_str)
        raw = pyodbc.connect(db_str, autocommit=True)
        try:
            for script in _SCHEMA_SCRIPTS:
                _run(raw, script)
            _run(
                raw,
                "INSERT INTO dbo.Organization (Name) VALUES (N'Org'); EXEC sp_set_session_context N'OrgId', 1;"
                "INSERT INTO dbo.Site (Name) VALUES (N'Site');",
            )
        finally:
            raw.close()
        engine = create_engine(
            "mssql+pyodbc:///?odbc_connect=" + urllib.parse.quote_plus(db_str), poolclass=NullPool
        )
        conn = Connection(engine.connect(), "mssql")
        conn.execute("EXEC sp_set_session_context N'OrgId', 1")
        conn.commit()
        yield conn
    finally:
        if conn is not None:
            conn.close()
        if engine is not None:
            engine.dispose()
        try:
            if created:
                master.execute(f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                master.execute(f"DROP DATABASE [{name}]")
        finally:
            master.close()


def add_login(raw, user_id: int, org_id: int, role: str, first_name: str, last_name: str, email: str) -> int:
    """Make the account a member of the organization as a new person there; returns the person's id."""
    raw.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)
    person_id = raw.execute(
        "INSERT INTO dbo.Person (FirstName, LastName, Email) OUTPUT INSERTED.Person_ID VALUES (?, ?, ?)",
        first_name,
        last_name,
        email,
    ).fetchone()[0]
    raw.execute(
        "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Person_ID, Role) VALUES (?, ?, ?, ?)",
        user_id,
        org_id,
        person_id,
        role,
    )
    return person_id


def remove_memberships(raw, *, user_ids: list[int] | None = None, org_id: int | None = None) -> None:
    """Delete memberships of the accounts or of the organization, and the people they named."""
    if user_ids is not None:
        marks = ", ".join("?" * len(user_ids))
        where, args = f"UserAccount_ID IN ({marks})", list(user_ids)
    else:
        where, args = "Organization_ID = ?", [org_id]
    rows = raw.execute(f"SELECT Person_ID, Organization_ID FROM dbo.Membership WHERE {where}", *args).fetchall()
    raw.execute(f"DELETE FROM dbo.Membership WHERE {where}", *args)
    for person_id, person_org in rows:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", person_org)
        raw.execute("DELETE FROM dbo.Person WHERE Person_ID = ?", person_id)
