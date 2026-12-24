"""``POST /value-binning-axes/resolve`` finds or creates an axis inside the caller's organization only.

Any member may call it, because the importer does. That is safe as long as one
organization's axis names neither reach nor block another's.
"""

from __future__ import annotations

import uuid

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override


@pytest.fixture
def members(odbc_str, two_orgs):
    """Request headers of one ordinary member of each organization: ``{"a": ..., "b": ...}``."""
    raw = pyodbc.connect(odbc_str, autocommit=True)
    users, headers = [], {}
    for key, (org_id, _) in two_orgs.items():
        email = f"{key}-{uuid.uuid4().hex[:8]}@axis.test"
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) "
            "OUTPUT INSERTED.UserAccount_ID VALUES (?, 'Axis', 'Test', '')",
            email,
        ).fetchone()[0]
        add_login(raw, user_id, org_id, "member", "Axis", "Test", email)
        token = AuthService(None)._generate_token({"user_id": user_id, "email": email, "token_version": 0}, org_id)
        users.append(user_id)
        headers[key] = {"Authorization": f"Bearer {token}"}
    yield headers
    for org_id, _ in two_orgs.values():
        conn = database.get_connection(org_id)
        conn.cursor().execute("DELETE FROM dbo.ValueBin")
        conn.cursor().execute("DELETE FROM dbo.ValueBinningAxis")
        conn.cursor().execute("DELETE FROM dbo.AuditLog WHERE OrgId = ?", org_id)
        conn.commit()
        conn.close()
    remove_memberships(raw, user_ids=users)
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({', '.join('?' * len(users))})", *users)
    raw.close()


def test_the_same_axis_name_in_two_organizations_gives_two_axes(members):
    def resolve(key: str, wavelengths: list[float]):
        return client.post(
            "/api/v1/value-binning-axes/resolve",
            json={
                "name": "UV-Vis",
                "unit_name": "nm",
                "bin_kind": "nominal",
                "bins": [{"bin_index": i, "nominal_value": w} for i, w in enumerate(wavelengths)],
            },
            headers=members[key],
        )

    with TestClient(app) as client:
        first = resolve("a", [200.0, 210.0])
        assert (first.status_code, first.json()["created"]) == (200, True), first.text

        # Different bins under the same name: a conflict if B could reach A's axis.
        other = resolve("b", [400.0, 410.0, 420.0])
        assert (other.status_code, other.json()["created"]) == (200, True), other.text
        assert other.json()["axis_id"] != first.json()["axis_id"]

        again = resolve("a", [200.0, 210.0])
        assert again.json() == {"axis_id": first.json()["axis_id"], "created": False, "warnings": []}

        for key, own in (("a", first), ("b", other)):
            listed = client.get("/api/v1/value-binning-axes", headers=members[key]).json()
            assert [axis["value_binning_axis_id"] for axis in listed] == [own.json()["axis_id"]]
        foreign = f"/api/v1/value-binning-axes/{first.json()['axis_id']}"
        assert client.get(foreign, headers=members["b"]).status_code == 404
