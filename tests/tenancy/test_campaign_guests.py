"""Campaign roles and guests through the API, against the real database."""

from __future__ import annotations

import uuid

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.services.auth_service import AuthService

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)


@pytest.fixture
def world(odbc_str, demo_org):
    """The demo org with an admin, two members (alice, bob) and two guests.

    Yields ``{"org": id, "people": {name: user_id}, "emails": {name: email},
    "channel": id, "range": (first, last), "point": sampling point id}``.
    """
    tag = uuid.uuid4().hex[:8]
    raw = pyodbc.connect(odbc_str, autocommit=True)
    people, emails = {}, {}
    for name, role in [("admin", "admin"), ("alice", "member"), ("bob", "member"), ("gus", "guest"), ("gil", "guest")]:
        email = f"{name}-{tag}@campaign.test"
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, '')",
            email,
            name.title(),
        ).fetchone()[0]
        raw.execute(
            "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role) VALUES (?, ?, ?)", user_id, demo_org, role
        )
        people[name], emails[name] = user_id, email

    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    channel_id, first, last = cur.execute(
        """
        SELECT TOP 1 o.Channel_ID, MIN(o.[Timestamp]), MAX(o.[Timestamp])
        FROM dbo.Observation o JOIN dbo.[Value] v ON v.Observation_ID = o.Observation_ID
        JOIN dbo.Channel ch ON ch.Stream_ID = o.Channel_ID AND ch.ValueKind_ID = 1
        WHERE o.Channel_ID IS NOT NULL
        GROUP BY o.Channel_ID HAVING COUNT(*) >= 10 ORDER BY o.Channel_ID
        """
    ).fetchone()
    point = cur.execute("SELECT TOP 1 SamplingPoint_ID FROM dbo.SamplingPoint ORDER BY SamplingPoint_ID").fetchone()[0]
    conn.close()

    world = {"org": demo_org, "people": people, "emails": emails, "channel": channel_id, "range": (first, last), "point": point}
    yield world

    ids = list(people.values()) + world.get("extra_users", [])
    marks = ", ".join("?" * len(ids))
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    mine = f"SELECT Campaign_ID FROM dbo.Campaign WHERE OwnerAccount_ID IN ({marks})"
    for ts in world.get("written", []):
        cur.execute(
            "DELETE v FROM dbo.[Value] v JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID "
            "WHERE o.Channel_ID = ? AND o.[Timestamp] = ?",
            channel_id,
            ts,
        )
        cur.execute("DELETE FROM dbo.Observation WHERE Channel_ID = ? AND [Timestamp] = ?", channel_id, ts)
    for table in ("Sample", "CampaignMembership", "CampaignChannel", "CampaignSamplingLocation"):
        cur.execute(f"DELETE FROM dbo.[{table}] WHERE Campaign_ID IN ({mine})", *ids)
    cur.execute(f"DELETE FROM dbo.Invite WHERE CreatedByAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.Campaign WHERE OwnerAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.AuditLog WHERE UserAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.Person WHERE Email LIKE ?", f"%-{tag}@campaign.test")
    conn.commit()
    conn.close()
    raw.execute(f"DELETE FROM dbo.Membership WHERE UserAccount_ID IN ({marks})", *ids)
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({marks})", *ids)
    raw.close()


def _as(world, name: str) -> dict:
    user_id = world["people"][name]
    token = TOKENS._generate_token(user_id, world["emails"][name], world["org"])
    return {"Authorization": f"Bearer {token}"}


def _campaign(client, world, by: str = "alice", **dates) -> int:
    first, last = world["range"]
    body = {
        "name": f"campaign-{uuid.uuid4().hex[:6]}",
        "campaign_kind_id": 1,
        "start_date": dates.get("start", first + (last - first) / 4).isoformat(),
        "end_date": dates.get("end", first + (last - first) / 2).isoformat(),
    }
    resp = client.post("/api/v1/campaigns", json=body, headers=_as(world, by))
    assert resp.status_code == 201, resp.text
    return resp.json()["campaign_id"]


def _ids(resp) -> set[int]:
    return {c["campaign_id"] for c in resp.json()}


def test_creator_becomes_the_campaign_admin(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        members = client.get(f"/api/v1/campaigns/{campaign}/members", headers=_as(world, "alice"))
        assert members.status_code == 200
        assert [(m["user_id"], m["role"]) for m in members.json()] == [(world["people"]["alice"], "admin")]
        assert client.get(f"/api/v1/campaigns/{campaign}/members", headers=_as(world, "bob")).status_code == 403


def test_guest_sees_only_the_campaigns_they_are_on(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        other = _campaign(client, world)
        url = f"/api/v1/campaigns/{campaign}"

        assert campaign not in _ids(client.get("/api/v1/campaigns", headers=_as(world, "gus")))
        assert client.get(url, headers=_as(world, "gus")).status_code == 404
        assert client.get(f"{url}/channels", headers=_as(world, "gus")).status_code == 404

        added = client.put(f"{url}/members/{world['people']['gus']}", json={"role": "viewer"}, headers=_as(world, "alice"))
        assert added.status_code == 200 and added.json()["role"] == "viewer"

        assert _ids(client.get("/api/v1/campaigns", headers=_as(world, "gus"))) == {campaign}
        assert client.get(url, headers=_as(world, "gus")).status_code == 200
        assert client.get(f"/api/v1/campaigns/{other}", headers=_as(world, "gus")).status_code == 404
        assert {campaign, other} <= _ids(client.get("/api/v1/campaigns", headers=_as(world, "bob")))


def test_only_organization_users_become_collaborators(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        resp = client.put(f"/api/v1/campaigns/{campaign}/members/2147483000", json={"role": "viewer"}, headers=_as(world, "alice"))
    assert resp.status_code == 404


def test_guest_cannot_create_sites_equipment_or_channels(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        client.put(f"/api/v1/campaigns/{campaign}/members/{world['people']['gus']}", json={"role": "editor"}, headers=_as(world, "alice"))
        for path in ("/api/v1/sites", "/api/v1/equipment", "/api/v1/channels", "/api/v1/campaigns"):
            assert client.post(path, json={}, headers=_as(world, "gus")).status_code == 403, path
        assert client.patch(f"/api/v1/campaigns/{campaign}", json={"name": "x"}, headers=_as(world, "gus")).status_code == 403


def test_campaign_admin_chooses_the_channels(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        url = f"/api/v1/campaigns/{campaign}/channels"

        assert client.put(f"{url}/{world['channel']}", headers=_as(world, "bob")).status_code == 403
        assert client.put(f"{url}/2147483000", headers=_as(world, "alice")).status_code == 422
        assert client.put(f"{url}/{world['channel']}", headers=_as(world, "alice")).status_code == 204
        assert client.put(f"{url}/{world['channel']}", headers=_as(world, "alice")).status_code == 204
        assert [c["channel_id"] for c in client.get(url, headers=_as(world, "bob")).json()] == [world["channel"]]

        assert client.delete(f"{url}/{world['channel']}", headers=_as(world, "admin")).status_code == 204
        assert client.get(url, headers=_as(world, "alice")).json() == []


def test_deleting_a_campaign_drops_its_roles_and_channels(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        client.put(f"/api/v1/campaigns/{campaign}/channels/{world['channel']}", headers=_as(world, "alice"))
        assert client.delete(f"/api/v1/campaigns/{campaign}", headers=_as(world, "alice")).status_code == 204
        assert client.get(f"/api/v1/campaigns/{campaign}", headers=_as(world, "alice")).status_code == 404
