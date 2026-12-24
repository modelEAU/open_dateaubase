"""Campaign roles and guests through the API, against the real database."""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timedelta

import pyodbc
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from api import database
from api.main import app
from api.v1.repositories.campaign_repository import campaign_has_observation
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)
PASSWORD = "correct-horse-battery"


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
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, ?)",
            email,
            name.title(),
            "Test",
            TOKENS._hash_password(PASSWORD),
        ).fetchone()[0]
        add_login(raw, user_id, demo_org, role, name.title(), "Test", email)
        people[name], emails[name] = user_id, email

    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    row = cur.execute(
        """
        SELECT TOP 1 o.Channel_ID, MIN(o.[Timestamp]), MAX(o.[Timestamp])
        FROM dbo.Observation o JOIN dbo.[Value] v ON v.Observation_ID = o.Observation_ID
        JOIN dbo.Channel ch ON ch.Stream_ID = o.Channel_ID AND ch.ValueKind_ID = 1
        WHERE o.Channel_ID IS NOT NULL
        GROUP BY o.Channel_ID HAVING COUNT(*) >= 10 ORDER BY o.Channel_ID
        """
    ).fetchone()
    assert row is not None
    channel_id, first, last = row
    point = cur.execute("SELECT TOP 1 SamplingPoint_ID FROM dbo.SamplingPoint ORDER BY SamplingPoint_ID").fetchone()[0]
    conn.close()

    world = {"tag": tag, "extra_users": [], "org": demo_org, "people": people, "emails": emails, "channel": channel_id, "range": (first, last), "point": point}
    yield world

    ids = list(people.values()) + world["extra_users"]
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
    for table in ("Sample", "CampaignMembership", "CampaignStream", "CampaignEquipment", "CampaignSamplingLocation"):
        cur.execute(f"DELETE FROM dbo.[{table}] WHERE Campaign_ID IN ({mine})", *ids)
    cur.execute(f"DELETE FROM dbo.Invite WHERE CreatedByAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.Campaign WHERE OwnerAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.AuditLog WHERE UserAccount_ID IN ({marks})", *ids)
    conn.commit()
    conn.close()
    remove_memberships(raw, user_ids=ids)
    raw.execute("EXEC sp_set_session_context N'OrgId', ?", demo_org)
    raw.execute("DELETE FROM dbo.Person WHERE Email LIKE ?", f"%-{tag}@campaign.test")
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({marks})", *ids)
    raw.close()


def _as(world, name: str) -> dict:
    user_id = world["people"][name]
    token = TOKENS._generate_token({"user_id": user_id, "email": world["emails"][name], "token_version": 0}, world["org"])
    return {"Authorization": f"Bearer {token}"}


def _campaign(client, world, by: str = "alice", **dates) -> int:
    first, last = world["range"]
    start = dates.get("start", first + (last - first) / 4)
    end = dates.get("end", first + (last - first) / 2)
    body = {
        "name": f"campaign-{uuid.uuid4().hex[:6]}",
        "campaign_kind_id": 1,
        "start_date": start and start.isoformat(),
        "end_date": end and end.isoformat(),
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


def _accept(client, token: str, email: str, names: tuple[str, str] | None = None):
    first, last = names or (None, None)
    body = {"token": token, "email": email, "password": PASSWORD, "first_name": first, "last_name": last}
    return client.post("/api/v1/auth/invites/accept", json=body)


def test_campaign_admin_invites_a_guest_into_the_campaign(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        _campaign(client, world)
        url = f"/api/v1/campaigns/{campaign}/invites"
        assert client.post(url, json={"role": "editor"}, headers=_as(world, "bob")).status_code == 403
        invite = client.post(url, json={"role": "editor"}, headers=_as(world, "alice"))
        assert invite.status_code == 201
        assert (invite.json()["role"], invite.json()["campaign_role"]) == ("guest", "editor")

        joined = _accept(client, invite.json()["token"], f"newbie-{world['tag']}@campaign.test", ("New", "Bie"))
        assert joined.status_code == 200, joined.text
        world["extra_users"].append(joined.json()["user"]["user_id"])
        headers = {"Authorization": f"Bearer {joined.json()['access_token']}"}

        assert client.get("/api/v1/auth/me", headers=headers).json()["role"] == "guest"
        assert _ids(client.get("/api/v1/campaigns", headers=headers)) == {campaign}
        members = client.get(f"/api/v1/campaigns/{campaign}/members", headers=_as(world, "alice")).json()
        assert {(m["user_id"], m["role"]) for m in members} >= {(joined.json()["user"]["user_id"], "editor")}


def test_guest_already_in_the_org_joins_another_campaign(world):
    with TestClient(app) as client:
        first = _campaign(client, world)
        second = _campaign(client, world)
        client.put(f"/api/v1/campaigns/{first}/members/{world['people']['gus']}", json={"role": "editor"}, headers=_as(world, "alice"))
        token = client.post(f"/api/v1/campaigns/{second}/invites", json={"role": "viewer"}, headers=_as(world, "alice")).json()["token"]

        assert _accept(client, token, world["emails"]["gus"]).status_code == 200
        assert _ids(client.get("/api/v1/campaigns", headers=_as(world, "gus"))) == {first, second}


def test_guests_are_invited_only_into_dated_campaigns(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world, start=None, end=None)
        resp = client.post(f"/api/v1/campaigns/{campaign}/invites", json={"role": "viewer"}, headers=_as(world, "alice"))
    assert resp.status_code == 409


def _with_guests(client, world, campaign: int) -> None:
    """Put the channel in the campaign, gus as viewer and gil as editor."""
    alice = _as(world, "alice")
    client.put(f"/api/v1/campaigns/{campaign}/channels/{world['channel']}", headers=alice)
    for name, role in (("gus", "viewer"), ("gil", "editor")):
        client.put(f"/api/v1/campaigns/{campaign}/members/{world['people'][name]}", json={"role": role}, headers=alice)


def _dates(client, world, campaign: int) -> tuple[datetime, datetime]:
    c = client.get(f"/api/v1/campaigns/{campaign}", headers=_as(world, "alice")).json()
    return datetime.fromisoformat(c["start_date"]), datetime.fromisoformat(c["end_date"])


def test_guest_reads_campaign_channels_only_inside_the_campaign_dates(world):
    first, last = world["range"]
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        _with_guests(client, world, campaign)
        start, end = _dates(client, world, campaign)
        url = f"/api/v1/campaigns/{campaign}/channels/{world['channel']}/timeseries"

        series = client.get(url, params={"from": first.isoformat() + "Z", "to": last.isoformat() + "Z"}, headers=_as(world, "gus"))
        assert series.status_code == 200
        stamps = [datetime.fromisoformat(r["timestamp"]).replace(tzinfo=None) for r in series.json()["data"]]
        assert stamps and all(start.replace(tzinfo=None) <= t <= end.replace(tzinfo=None) for t in stamps)
        full = client.get(f"/api/v1/timeseries/{world['channel']}", headers=_as(world, "bob")).json()["row_count"]
        assert len(stamps) < full

        assert client.get(f"/api/v1/timeseries/{world['channel']}", headers=_as(world, "gus")).status_code == 403
        assert client.get(url, headers=_as(world, "bob")).status_code == 200
        other = _campaign(client, world)
        assert client.get(f"/api/v1/campaigns/{other}/channels/{world['channel']}/timeseries", headers=_as(world, "alice")).status_code == 404


def test_guest_editor_adds_observations_on_campaign_channels_only(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        _with_guests(client, world, campaign)
        start, end = _dates(client, world, campaign)
        url = f"/api/v1/campaigns/{campaign}/channels/{world['channel']}/observations"
        inside = start + timedelta(seconds=7)
        world["written"] = [inside]

        assert client.post(url, json=[{"timestamp": inside.isoformat(), "value": 1.5}], headers=_as(world, "gus")).status_code == 403
        late = end + timedelta(days=1)
        assert client.post(url, json=[{"timestamp": late.isoformat(), "value": 1.5}], headers=_as(world, "gil")).status_code == 422
        written = client.post(url, json=[{"timestamp": inside.isoformat(), "value": 1.5}], headers=_as(world, "gil"))
        assert written.status_code == 201 and written.json()["rows_written"] == 1

        other = _campaign(client, world)
        client.put(f"/api/v1/campaigns/{other}/members/{world['people']['gil']}", json={"role": "editor"}, headers=_as(world, "alice"))
        elsewhere = f"/api/v1/campaigns/{other}/channels/{world['channel']}/observations"
        assert client.post(elsewhere, json=[{"timestamp": inside.isoformat(), "value": 2}], headers=_as(world, "gil")).status_code == 404
        sensor = {"das_name": "x", "signal_interface_name": "si", "tag": "y", "parameter_name": "pH", "unit_name": "-", "values": [{"timestamp": inside.isoformat(), "value": 1}]}
        assert client.post("/api/v1/ingest/sensor", json=sensor, headers=_as(world, "gil")).status_code == 403


def test_guest_editor_records_and_corrects_the_campaigns_samples(world):
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        _with_guests(client, world, campaign)
        conn = database.get_connection(world["org"])
        conn.cursor().execute(
            "INSERT INTO dbo.CampaignSamplingLocation (Campaign_ID, SamplingPoint_ID) VALUES (?, ?)", campaign, world["point"]
        )
        conn.commit()
        conn.close()
        start, end = _dates(client, world, campaign)
        url = f"/api/v1/campaigns/{campaign}/samples"
        sample = {"sampling_point_id": world["point"], "sample_datetime_start": (start + timedelta(hours=1)).isoformat()}

        points = client.get(f"/api/v1/campaigns/{campaign}/sampling-points", headers=_as(world, "gus")).json()
        assert [p["sampling_point_id"] for p in points] == [world["point"]]
        assert client.post(url, json=sample, headers=_as(world, "gus")).status_code == 403
        assert client.post(url, json={**sample, "sampling_point_id": 2147483000}, headers=_as(world, "gil")).status_code == 422
        late = {**sample, "sample_datetime_start": (end + timedelta(days=1)).isoformat()}
        assert client.post(url, json=late, headers=_as(world, "gil")).status_code == 422

        created = client.post(url, json=sample, headers=_as(world, "gil"))
        assert created.status_code == 201, created.text
        sample_url = f"{url}/{created.json()['sample_id']}"
        assert client.patch(sample_url, json={"description": "rinsed"}, headers=_as(world, "gil")).json()["description"] == "rinsed"
        assert client.patch(sample_url, json={"description": "x"}, headers=_as(world, "gus")).status_code == 403
        assert client.patch(sample_url, json={"replicate": None}, headers=_as(world, "gil")).status_code == 422
        assert [s["description"] for s in client.get(url, headers=_as(world, "gus")).json()] == ["rinsed"]


def test_org_admin_sees_and_removes_any_guest(world):
    gus = world["people"]["gus"]
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        _with_guests(client, world, campaign)
        members = client.get("/api/v1/org/members", headers=_as(world, "admin")).json()
        assert {"user_id": gus, "role": "guest"}.items() <= next(m for m in members if m["user_id"] == gus).items()

        assert client.delete(f"/api/v1/org/members/{gus}", headers=_as(world, "admin")).status_code == 204
        assert client.get("/api/v1/campaigns", headers=_as(world, "gus")).status_code == 403
        collaborators = client.get(f"/api/v1/campaigns/{campaign}/members", headers=_as(world, "alice")).json()
    assert gus not in {c["user_id"] for c in collaborators}


def test_guest_cannot_be_granted_campaign_admin_role(world):
    gus = world["people"]["gus"]
    bob = world["people"]["bob"]
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        for caller in ("alice", "admin"):
            resp = client.put(
                f"/api/v1/campaigns/{campaign}/members/{gus}",
                json={"role": "admin"},
                headers=_as(world, caller),
            )
            assert resp.status_code == 422, resp.text
            inv = client.post(
                f"/api/v1/campaigns/{campaign}/invites",
                json={"role": "admin"},
                headers=_as(world, caller),
            )
            assert inv.status_code == 422, inv.text

        # Org members may still receive campaign admin role.
        promoted = client.put(
            f"/api/v1/campaigns/{campaign}/members/{bob}",
            json={"role": "admin"},
            headers=_as(world, "alice"),
        )
        assert promoted.status_code == 200 and promoted.json()["role"] == "admin"
        collaborators = client.get(f"/api/v1/campaigns/{campaign}/members", headers=_as(world, "alice")).json()
    assert gus not in {c["user_id"] for c in collaborators}


def test_guest_with_legacy_campaign_admin_cannot_manage_channels_or_members(world):
    gus = world["people"]["gus"]
    bob = world["people"]["bob"]
    with TestClient(app) as client:
        campaign = _campaign(client, world)
        assert (
            client.put(
                f"/api/v1/campaigns/{campaign}/channels/{world['channel']}",
                headers=_as(world, "alice"),
            ).status_code
            == 204
        )
        assert (
            client.put(
                f"/api/v1/campaigns/{campaign}/members/{bob}",
                json={"role": "viewer"},
                headers=_as(world, "alice"),
            ).status_code
            == 200
        )

        conn = database.get_connection(world["org"])
        cur = conn.cursor()
        other_channel = cur.execute(
            "SELECT TOP 1 Stream_ID FROM dbo.Channel WHERE Stream_ID <> ? ORDER BY Stream_ID",
            world["channel"],
        ).fetchone()[0]
        cur.execute(
            "INSERT INTO dbo.CampaignMembership (Campaign_ID, UserAccount_ID, Role) VALUES (?, ?, N'admin')",
            campaign,
            gus,
        )
        conn.commit()
        conn.close()

        assert (
            client.put(
                f"/api/v1/campaigns/{campaign}/channels/{other_channel}",
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/campaigns/{campaign}/channels/{world['channel']}",
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/campaigns/{campaign}/members/{bob}",
                json={"role": "editor"},
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/campaigns/{campaign}/members/2147483000",
                json={"role": "viewer"},
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/campaigns/{campaign}/members/{bob}",
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.get(
                f"/api/v1/campaigns/{campaign}/members",
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/campaigns/{campaign}/invites",
                json={"role": "viewer"},
                headers=_as(world, "gus"),
            ).status_code
            == 403
        )

        channels = client.get(f"/api/v1/campaigns/{campaign}/channels", headers=_as(world, "alice")).json()
    assert [c["channel_id"] for c in channels] == [world["channel"]]


@pytest.fixture
def lab(world):
    """Two campaigns measuring the same thing at the same place, so sharing one lab series.

    ``mine`` has gus as a viewer, ``other`` has no guest. Yields the ids of the
    campaigns, of the scalar series and of each campaign's image.
    """
    alice = _as(world, "alice")
    conn = database.get_connection(world["org"])
    cur = conn.cursor()
    allowed = cur.execute("SELECT TOP 1 Parameter_ID, Unit_ID FROM dbo.ParameterHasUnit ORDER BY Parameter_ID").fetchone()
    assert allowed is not None
    parameter, unit = allowed
    inserted = cur.execute(
        "INSERT INTO dbo.Laboratory (Name) OUTPUT INSERTED.Laboratory_ID VALUES (?)", f"lab-{world['tag']}"
    ).fetchone()
    assert inserted is not None
    laboratory = inserted[0]
    conn.commit()
    conn.close()

    with TestClient(app) as client:
        mine, other = _campaign(client, world), _campaign(client, world)
        client.put(f"/api/v1/campaigns/{mine}/members/{world['people']['gus']}", json={"role": "viewer"}, headers=alice)
        start, end = _dates(client, world, mine)
        # A sample is identified by its place and time, so each is taken at its own minute.
        inside, foreign, unfiled = ((start + timedelta(hours=1, minutes=m)).isoformat() for m in range(3))
        late = (end + timedelta(days=1)).isoformat()
        samples = [
            {"campaign_id": mine, "sample_datetime_start": inside},
            {"campaign_id": mine, "sample_datetime_start": late},
            {"campaign_id": other, "sample_datetime_start": foreign},
            {"campaign_id": None, "sample_datetime_start": unfiled},
        ]
        series = {
            "parameter_id": parameter, "unit_id": unit, "sampling_point_id": world["point"],
            "laboratory_id": laboratory, "series_name": f"series-{world['tag']}",
        }
        done = client.post(
            "/api/v1/ingest/lab",
            json={
                "name": f"exp-{world['tag']}", "experiment_datetime": inside, "campaign_id": mine,
                "samples": [{"sampling_point_id": world["point"], **s} for s in samples],
                "measurements": [{**series, "sample_index": i, "value": v} for i, v in enumerate([10, 11, 20, 12])],
            },
            headers=alice,
        )
        assert done.status_code == 201, done.text

        images = {}
        for shade, campaign in enumerate((mine, other)):
            sample = client.post(
                "/api/v1/ingest/samples",
                json={"sampling_point_id": world["point"], "campaign_id": campaign, "sample_datetime_start": (start + timedelta(hours=2, minutes=shade)).isoformat()},
                headers=alice,
            ).json()["sample_id"]
            picture = io.BytesIO()
            Image.new("RGB", (8, 8), (shade * 90, 10, 10)).save(picture, "PNG")
            stored = client.post(
                "/api/v1/ingest/lab-image",
                data={
                    **series, "name": f"exp-{world['tag']}-{shade}", "experiment_datetime": inside, "sample_id": sample,
                    "campaign_id": campaign, "series_name": f"images-{world['tag']}",
                },
                files=[("images", ("p.png", picture.getvalue(), "image/png"))],
                headers=alice,
            )
            assert stored.status_code == 201, stored.text
            listed = client.get(f"/api/v1/campaigns/{campaign}/lab-series", headers=alice).json()
            image_series = next(s["analysis_series_id"] for s in listed if s["value_kind_id"] == 4)
            url = f"/api/v1/campaigns/{campaign}/lab-series/{image_series}/timeseries"
            (row,) = client.get(url, headers=alice).json()["data"]
            images[campaign] = row["observation_id"]
        scalar = next(s["analysis_series_id"] for s in listed if s["value_kind_id"] == 1)

    yield {"mine": mine, "other": other, "series": scalar, "images": images}

    conn = database.get_connection(world["org"])
    cur = conn.cursor()
    analyses = (
        "SELECT la.LabAnalysis_ID FROM dbo.LabAnalysis la "
        "JOIN dbo.LabExperiment le ON le.LabExperiment_ID = la.LabExperiment_ID WHERE le.Name LIKE ?"
    )
    name = f"exp-{world['tag']}%"
    for table in ("Value", "ValueImage"):
        cur.execute(
            f"DELETE FROM dbo.[{table}] WHERE Observation_ID IN "
            f"(SELECT Observation_ID FROM dbo.Observation WHERE LabAnalysis_ID IN ({analyses}))", name
        )
    streams = [r[0] for r in cur.execute("SELECT Stream_ID FROM dbo.AnalysisSeries WHERE Laboratory_ID = ?", laboratory).fetchall()]
    cur.execute(f"DELETE FROM dbo.Observation WHERE LabAnalysis_ID IN ({analyses})", name)
    cur.execute("DELETE FROM dbo.LabAnalysis WHERE LabExperiment_ID IN (SELECT LabExperiment_ID FROM dbo.LabExperiment WHERE Name LIKE ?)", name)
    cur.execute("DELETE FROM dbo.LabExperiment WHERE Name LIKE ?", name)
    cur.execute("DELETE FROM dbo.AnalysisSeries WHERE Laboratory_ID = ?", laboratory)
    for stream in streams:
        cur.execute("DELETE FROM dbo.CampaignStream WHERE Stream_ID = ?", stream)
        cur.execute("DELETE FROM dbo.Stream WHERE Stream_ID = ?", stream)
    cur.execute(
        "DELETE FROM dbo.Sample WHERE Campaign_ID IS NULL AND SamplingPoint_ID = ? AND SampleDateTimeStart = ?",
        world["point"], datetime.fromisoformat(unfiled).replace(tzinfo=None),
    )
    cur.execute("DELETE FROM dbo.Laboratory WHERE Laboratory_ID = ?", laboratory)
    conn.commit()
    conn.close()


def test_guest_reads_the_lab_results_made_for_the_campaign(world, lab):
    """A series is shared between campaigns; each guest reads only their campaign's part of it."""
    gus = _as(world, "gus")
    with TestClient(app) as client:
        url = f"/api/v1/campaigns/{lab['mine']}/lab-series"
        listed = client.get(url, headers=gus)
        assert listed.status_code == 200, listed.text
        assert {(s["name"], s["laboratory_name"]) for s in listed.json()} == {
            (f"series-{world['tag']}", f"lab-{world['tag']}"), (f"images-{world['tag']}", f"lab-{world['tag']}"),
        }

        read = client.get(f"{url}/{lab['series']}/timeseries", headers=gus)
        assert read.status_code == 200, read.text
        # With 11, sampled for the campaign after its last day; without 20, another campaign's sample.
        assert sorted(r["value"] for r in read.json()["data"]) == [10, 11, 12]
        until = {"to": _dates(client, world, lab["mine"])[1].isoformat()}
        assert client.get(f"{url}/{lab['series']}/timeseries", params=until, headers=gus).json()["row_count"] == 2

        assert client.get(f"{url}/2147483000/timeseries", headers=gus).status_code == 404
        elsewhere = f"/api/v1/campaigns/{lab['other']}/lab-series"
        assert client.get(elsewhere, headers=gus).status_code == 404
        assert client.get(f"{elsewhere}/{lab['series']}/timeseries", headers=gus).status_code == 404
        others = client.get(f"{elsewhere}/{lab['series']}/timeseries", headers=_as(world, "bob")).json()["data"]
        assert [r["value"] for r in others] == [20]
        assert client.get(f"/api/v1/analysis-series/{lab['series']}", headers=gus).status_code == 403


def test_a_linked_series_also_gives_the_campaign_its_other_results_inside_its_dates(world, lab):
    gus, alice = _as(world, "gus"), _as(world, "alice")
    url = f"/api/v1/campaigns/{lab['mine']}/lab-series"
    link = f"{url}/{lab['series']}"
    with TestClient(app) as client:
        assert client.put(link, headers=gus).status_code == 403
        assert client.put(f"{url}/{world['channel']}", headers=alice).status_code == 422
        channel_link = f"/api/v1/campaigns/{lab['mine']}/channels/{lab['series']}"
        assert client.put(channel_link, headers=alice).status_code == 422
        for _ in range(2):
            assert client.put(link, headers=alice).status_code == 204

        read = client.get(f"{link}/timeseries", headers=gus).json()["data"]
        # Its own results, the late one included, and now the other campaign's sample.
        assert sorted(r["value"] for r in read) == [10, 11, 12, 20]
        assert [s["linked"] for s in client.get(url, headers=gus).json() if s["analysis_series_id"] == lab["series"]] == [True]
        assert client.delete(channel_link, headers=alice).status_code == 404

        # The other campaign's dates close before its sample: the link adds nothing, what was made for it stays.
        third = _campaign(client, world)
        elsewhere = f"/api/v1/campaigns/{third}/lab-series"
        assert client.put(f"{elsewhere}/{lab['series']}", headers=alice).status_code == 204
        start, _end = _dates(client, world, third)
        client.patch(f"/api/v1/campaigns/{third}", json={"end_date": (start + timedelta(minutes=30)).isoformat()}, headers=alice)
        assert client.get(f"{elsewhere}/{lab['series']}/timeseries", headers=alice).json()["row_count"] == 0

        lookup = client.get("/api/v1/ingest/lab/analysis-series/lookup", headers=alice).json()
        (series,) = [s for s in lookup if s["analysis_series_id"] == lab["series"]]
        assert {lab["mine"], lab["other"], third} == {c["campaign_id"] for c in series["campaigns"]}

        assert client.delete(link, headers=alice).status_code == 204
        read = client.get(f"{link}/timeseries", headers=gus).json()["data"]
        assert sorted(r["value"] for r in read) == [10, 11, 12]


def test_guest_opens_only_the_campaigns_images(world, lab):
    gus = _as(world, "gus")
    own, foreign = lab["images"][lab["mine"]], lab["images"][lab["other"]]
    with TestClient(app) as client:
        for part in ("thumbnail", "file"):
            url = f"/api/v1/campaigns/{lab['mine']}/images"
            shown = client.get(f"{url}/{own}/{part}", headers=gus)
            assert shown.status_code == 200 and shown.headers["content-type"].startswith("image/")
            assert client.get(f"{url}/{foreign}/{part}", headers=gus).status_code == 404
            assert client.get(f"/api/v1/campaigns/{lab['other']}/images/{foreign}/{part}", headers=gus).status_code == 404
            assert client.get(f"/api/v1/timeseries/images/{own}/{part}", headers=gus).status_code == 403

        end = _dates(client, world, lab["mine"])[0] + timedelta(minutes=1)
        client.patch(f"/api/v1/campaigns/{lab['mine']}", json={"end_date": end.isoformat()}, headers=_as(world, "alice"))
        assert client.get(f"/api/v1/campaigns/{lab['mine']}/images/{own}/file", headers=gus).status_code == 200


def test_a_sensors_observation_is_the_campaigns_only_inside_its_dates(world):
    with TestClient(app) as client:
        campaign, unlisted = _campaign(client, world), _campaign(client, world)
        _with_guests(client, world, campaign)
        start, end = (d.replace(tzinfo=None) for d in _dates(client, world, campaign))
    conn = database.get_connection(world["org"])
    find = "SELECT MIN(Observation_ID) FROM dbo.Observation WHERE Channel_ID = ? AND Timestamp"
    (during,) = conn.cursor().execute(f"{find} BETWEEN ? AND ?", world["channel"], start, end).fetchone() or (None,)
    (after,) = conn.cursor().execute(f"{find} > ?", world["channel"], end).fetchone() or (None,)
    assert during and after
    assert campaign_has_observation(conn, campaign, during, start, end)
    assert not campaign_has_observation(conn, campaign, after, start, end)
    assert not campaign_has_observation(conn, unlisted, during, start, end)
    conn.close()


def test_org_members_lookup_allows_members_and_refuses_guests(world):
    with TestClient(app) as client:
        ok = client.get("/api/v1/org/members/lookup", headers=_as(world, "alice"))
        assert ok.status_code == 200, ok.text
        rows = ok.json()
        by_id = {r["user_id"]: r for r in rows}
        assert world["people"]["alice"] in by_id
        assert world["people"]["gus"] in by_id
        assert set(by_id[world["people"]["alice"]].keys()) == {"user_id", "full_name", "role"}

        denied = client.get("/api/v1/org/members/lookup", headers=_as(world, "gus"))
        assert denied.status_code == 403


def test_guest_campaign_overview_is_strictly_scoped(world, lab):
    alice, gus = _as(world, "alice"), _as(world, "gus")
    conn = database.get_connection(world["org"])
    cur = conn.cursor()
    eq_row = cur.execute(
        """
        SELECT TOP 1 ewh.Equipment_ID
        FROM dbo.EquipmentWiringHistory ewh
        JOIN dbo.Channel c ON c.SignalInterface_ID = ewh.SignalInterface_ID
        WHERE c.Stream_ID = ? AND ewh.ValidTo IS NULL
        """,
        world["channel"],
    ).fetchone()
    assert eq_row is not None
    eq_id = eq_row[0]
    unlisted_row = cur.execute(
        "SELECT TOP 1 Stream_ID FROM dbo.Channel WHERE Stream_ID <> ? ORDER BY Stream_ID",
        world["channel"],
    ).fetchone()
    assert unlisted_row is not None
    unlisted_ch = unlisted_row[0]
    ann_kind = cur.execute("SELECT TOP 1 AnnotationKind_ID FROM dbo.AnnotationKind ORDER BY AnnotationKind_ID").fetchone()[0]
    ev_kind = cur.execute("SELECT TOP 1 EventKind_ID FROM dbo.EventKind ORDER BY EventKind_ID").fetchone()[0]
    conn.close()

    created_annotations: list[int] = []
    created_events: list[int] = []
    try:
        with TestClient(app) as client:
            mine = lab["mine"]
            other = lab["other"]
            undated = _campaign(client, world, start=None, end=None)
            client.put(f"/api/v1/campaigns/{undated}/members/{world['people']['gus']}", json={"role": "viewer"}, headers=alice)
            client.put(f"/api/v1/campaigns/{mine}/channels/{world['channel']}", headers=alice)
            client.put(f"/api/v1/campaigns/{mine}/equipment/{eq_id}", json={"role": "Primary"}, headers=alice)
            start, end = (d.replace(tzinfo=None) for d in _dates(client, world, mine))

            conn = database.get_connection(world["org"])
            cur = conn.cursor()
            # In-window annotation on listed channel, out-of-window on listed channel, in-window on unlisted channel.
            for stream_id, ts, title in (
                (world["channel"], start + timedelta(minutes=5), f"in-{world['tag']}"),
                (world["channel"], end + timedelta(days=30), f"out-{world['tag']}"),
                (unlisted_ch, start + timedelta(minutes=6), f"unlisted-{world['tag']}"),
            ):
                aid = cur.execute(
                    "INSERT INTO dbo.Annotation (Stream_ID, AnnotationKind_ID, StartTime, Title) "
                    "OUTPUT INSERTED.Annotation_ID VALUES (?, ?, ?, ?)",
                    stream_id, ann_kind, ts, title,
                ).fetchone()[0]
                created_annotations.append(aid)
            # Ongoing event starting AFTER the campaign window must not leak as ongoing_event.
            ev_id = cur.execute(
                "INSERT INTO dbo.Event (Equipment_ID, EventKind_ID, EventDateTimeStart, IsInstantaneous, Notes) "
                "OUTPUT INSERTED.Event_ID VALUES (?, ?, ?, 0, ?)",
                eq_id, ev_kind, end + timedelta(days=10), f"future-ongoing-{world['tag']}",
            ).fetchone()[0]
            created_events.append(ev_id)
            conn.commit()
            conn.close()

            assert client.get(f"/api/v1/campaigns/{other}/overview", headers=gus).status_code == 404
            assert client.get(f"/api/v1/campaigns/{undated}/overview", headers=gus).status_code == 409

            resp = client.get(f"/api/v1/campaigns/{mine}/overview", headers=gus)
            assert resp.status_code == 200, resp.text
            ov = resp.json()

            sensor_fresh = [f for f in ov["freshness"] if f["kind"] == "sensor"]
            assert [f["stream_id"] for f in sensor_fresh] == [world["channel"]]
            for f in sensor_fresh:
                if f["first_point"]:
                    assert datetime.fromisoformat(f["first_point"]).replace(tzinfo=None) >= start
                if f["last_point"]:
                    assert datetime.fromisoformat(f["last_point"]).replace(tzinfo=None) <= end

            assert {s["name"] for s in ov["lab_series"]} == {
                f"series-{world['tag']}",
                f"images-{world['tag']}",
            }
            ann_titles = {a["title"] for a in ov["annotations"]}
            assert f"in-{world['tag']}" in ann_titles
            assert f"out-{world['tag']}" not in ann_titles
            assert f"unlisted-{world['tag']}" not in ann_titles

            eq_entry = next(e for e in ov["equipment"] if e["equipment_id"] == eq_id)
            assert eq_entry["ongoing_event"] is None
    finally:
        conn = database.get_connection(world["org"])
        cur = conn.cursor()
        for aid in created_annotations:
            cur.execute("DELETE FROM dbo.Annotation WHERE Annotation_ID = ?", aid)
        for ev_id in created_events:
            cur.execute("DELETE FROM dbo.Event WHERE Event_ID = ?", ev_id)
        conn.commit()
        conn.close()


def test_guest_campaign_equipment_report_is_strictly_scoped(world):
    alice, gus = _as(world, "alice"), _as(world, "gus")
    conn = database.get_connection(world["org"])
    cur = conn.cursor()
    eq_row = cur.execute(
        """
        SELECT TOP 1 ewh.Equipment_ID
        FROM dbo.EquipmentWiringHistory ewh
        JOIN dbo.Channel c ON c.SignalInterface_ID = ewh.SignalInterface_ID
        WHERE c.Stream_ID = ? AND ewh.ValidTo IS NULL
        """,
        world["channel"],
    ).fetchone()
    assert eq_row is not None
    eq_id = eq_row[0]
    other_eq_row = cur.execute(
        "SELECT TOP 1 Equipment_ID FROM dbo.Equipment WHERE Equipment_ID <> ? ORDER BY Equipment_ID",
        eq_id,
    ).fetchone()
    assert other_eq_row is not None
    other_eq_id = other_eq_row[0]
    ann_kind = cur.execute("SELECT TOP 1 AnnotationKind_ID FROM dbo.AnnotationKind ORDER BY AnnotationKind_ID").fetchone()[0]
    ev_kind = cur.execute("SELECT TOP 1 EventKind_ID FROM dbo.EventKind ORDER BY EventKind_ID").fetchone()[0]
    conn.close()

    created_annotations: list[int] = []
    created_events: list[int] = []
    try:
        with TestClient(app) as client:
            mine = _campaign(client, world)
            other = _campaign(client, world)
            undated = _campaign(client, world, start=None, end=None)
            _with_guests(client, world, mine)
            client.put(f"/api/v1/campaigns/{undated}/members/{world['people']['gus']}", json={"role": "viewer"}, headers=alice)
            for cid in (mine, other, undated):
                client.put(f"/api/v1/campaigns/{cid}/equipment/{eq_id}", json={"role": "Primary"}, headers=alice)
            start, end = (d.replace(tzinfo=None) for d in _dates(client, world, mine))

            conn = database.get_connection(world["org"])
            cur = conn.cursor()
            in_win_row = cur.execute(
                "SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ? AND [Timestamp] >= ? AND [Timestamp] <= ?",
                world["channel"], start, end,
            ).fetchone()
            assert in_win_row is not None
            in_window_count = in_win_row[0]
            total_row = cur.execute(
                "SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ?",
                world["channel"],
            ).fetchone()
            assert total_row is not None
            total_count = total_row[0]
            assert 0 < in_window_count < total_count

            for ts, note in (
                (start + timedelta(minutes=10), f"ev-in-{world['tag']}"),
                (end + timedelta(days=20), f"ev-out-{world['tag']}"),
            ):
                eid = cur.execute(
                    "INSERT INTO dbo.Event (Equipment_ID, EventKind_ID, EventDateTimeStart, IsInstantaneous, Notes) "
                    "OUTPUT INSERTED.Event_ID VALUES (?, ?, ?, 1, ?)",
                    eq_id, ev_kind, ts, note,
                ).fetchone()[0]
                created_events.append(eid)
            for ts, title in (
                (start + timedelta(minutes=11), f"ann-in-{world['tag']}"),
                (end + timedelta(days=21), f"ann-out-{world['tag']}"),
            ):
                aid = cur.execute(
                    "INSERT INTO dbo.Annotation (Stream_ID, AnnotationKind_ID, StartTime, Title) "
                    "OUTPUT INSERTED.Annotation_ID VALUES (?, ?, ?, ?)",
                    world["channel"], ann_kind, ts, title,
                ).fetchone()[0]
                created_annotations.append(aid)
            conn.commit()
            conn.close()

            assert client.get(f"/api/v1/campaigns/{other}/equipment/{eq_id}/report", headers=gus).status_code == 404
            assert client.get(f"/api/v1/campaigns/{mine}/equipment/{other_eq_id}/report", headers=gus).status_code == 404
            assert client.get(f"/api/v1/campaigns/{undated}/equipment/{eq_id}/report", headers=gus).status_code == 409

            resp = client.get(f"/api/v1/campaigns/{mine}/equipment/{eq_id}/report", headers=gus)
            assert resp.status_code == 200, resp.text
            rep = resp.json()

            assert [c["id"] for c in rep["campaigns"]] == [mine]
            assert all(loc["campaign"] != other for loc in rep["location_history"])
            ev_notes = {e["notes"] for e in rep["events"]}
            assert f"ev-in-{world['tag']}" in ev_notes
            assert f"ev-out-{world['tag']}" not in ev_notes
            assert [s["stream_id"] for s in rep["streams"]] == [world["channel"]]
            assert rep["streams"][0]["point_count"] == in_window_count
            ann_titles = {a["title"] for a in rep["annotations"]}
            assert f"ann-in-{world['tag']}" in ann_titles
            assert f"ann-out-{world['tag']}" not in ann_titles
    finally:
        conn = database.get_connection(world["org"])
        cur = conn.cursor()
        for aid in created_annotations:
            cur.execute("DELETE FROM dbo.Annotation WHERE Annotation_ID = ?", aid)
        for ev_id in created_events:
            cur.execute("DELETE FROM dbo.Event WHERE Event_ID = ?", ev_id)
        conn.commit()
        conn.close()
