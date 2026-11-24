"""Fixtures for tenancy tests against the dev SQL Server container.

Connection settings come from ``.env.local`` (via ``api.config``). The whole
directory skips when the database is unreachable.
"""

from __future__ import annotations

import uuid

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api import database  # noqa: E402  (sets pyodbc.pooling before any connect)


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/tenancy/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.tenancy)


@pytest.fixture(scope="session")
def odbc_str() -> str:
    conn_str = database._build_odbc_str()
    try:
        pyodbc.connect(conn_str, timeout=3).close()
    except pyodbc.Error as exc:
        pytest.skip(f"SQL Server unreachable: {exc}")
    return conn_str


@pytest.fixture
def two_orgs(odbc_str):
    """Two fresh organizations, each owning one Site: ``{"a": (org, site), "b": ...}``."""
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
    raw = pyodbc.connect(odbc_str, autocommit=True)
    row = raw.execute("SELECT Organization_ID FROM dbo.Organization WHERE Name = N'modelEAU'").fetchone()
    raw.close()
    if row is None:
        pytest.skip("demo seed not loaded")
    return row[0]


@pytest.fixture
def fresh_org(odbc_str):
    """An organization that owns nothing."""
    raw = pyodbc.connect(odbc_str, autocommit=True)
    org_id = raw.execute(
        "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
        f"tenancy-empty-{uuid.uuid4().hex[:8]}",
    ).fetchone()[0]
    yield org_id
    raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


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
