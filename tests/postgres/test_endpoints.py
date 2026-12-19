"""The API's endpoints on PostgreSQL: every read answers, and a write path runs end to end.

These exercise the SQL assembled at run time, which the statement sweep cannot
prepare on its own.
"""

from __future__ import annotations

import uuid

import pytest

pytest.importorskip("psycopg")
pytestmark = pytest.mark.no_auth_override

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402
from api.v1.services.auth_service import AuthService  # noqa: E402


@pytest.fixture
def admin(api_db, pg_owner):
    """An organization with one site and an admin account: the admin's request headers."""
    tag = uuid.uuid4().hex[:8]
    org_id = pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"', (f"ep-{tag}",)
    ).fetchone()[0]
    pg_owner.execute('INSERT INTO "dbo"."Site" ("Name", "OrgId") VALUES (%s, %s)', (f"ep-site-{tag}", org_id))
    email = f"admin-{tag}@endpoints.test"
    user_id = pg_owner.execute(
        'INSERT INTO "dbo"."UserAccount" ("Email", "FirstName", "LastName", "PasswordHash")'
        ' VALUES (%s, %s, %s, %s) RETURNING "UserAccount_ID"',
        (email, "Ada", "Admin", ""),
    ).fetchone()[0]
    person_id = pg_owner.execute(
        'INSERT INTO "dbo"."Person" ("FirstName", "LastName", "Email", "OrgId") VALUES (%s, %s, %s, %s)'
        ' RETURNING "Person_ID"',
        ("Ada", "Admin", email, org_id),
    ).fetchone()[0]
    pg_owner.execute(
        'INSERT INTO "dbo"."Membership" ("UserAccount_ID", "Organization_ID", "Person_ID", "Role")'
        " VALUES (%s, %s, %s, 'admin')",
        (user_id, org_id, person_id),
    )
    token = AuthService(None)._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)
    yield {"Authorization": f"Bearer {token}"}


def _parameterless_reads() -> list[str]:
    paths = app.openapi()["paths"]
    return sorted(path for path, operations in paths.items() if "get" in operations and "{" not in path)


def test_every_parameterless_read_answers_without_a_server_error(admin):
    failures = []
    with TestClient(app, raise_server_exceptions=False) as client:
        for path in _parameterless_reads():
            response = client.get(path, headers=admin)
            if response.status_code >= 500:
                failures.append(f"{path}: {response.status_code} {response.text[:200]}")
    assert failures == []


def test_a_site_is_created_patched_and_read_back(admin):
    name = f"ep-new-{uuid.uuid4().hex[:8]}"
    with TestClient(app) as client:
        created = client.post("/api/v1/sites", json={"name": name, "city": "Québec"}, headers=admin)
        assert created.status_code == 201, created.text
        site_id = created.json()["id"]

        patched = client.patch(f"/api/v1/sites/{site_id}", json={"description": "100% portable"}, headers=admin)
        assert patched.status_code == 200, patched.text

        read = client.get(f"/api/v1/sites/{site_id}", headers=admin).json()
    assert (read["name"], read["city"], read["description"]) == (name, "Québec", "100% portable")


def test_a_second_campaign_of_the_same_name_is_a_409_explaining_itself(admin):
    body = {"name": f"ep-campaign-{uuid.uuid4().hex[:8]}", "campaign_kind_id": 1}
    with TestClient(app) as client:
        assert client.post("/api/v1/campaigns", json=body, headers=admin).status_code == 201
        again = client.post("/api/v1/campaigns", json=body, headers=admin)
    assert again.status_code == 409
    assert again.json()["detail"] == "A campaign with this name already exists."
