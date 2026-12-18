"""Campaign roles and guests through the API, against the real database."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pyodbc
import pytest
import yaml
from fastapi.testclient import TestClient

from api import database
from api.config import settings
from api.main import app
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships
from tests.tenancy.test_migration import _run

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)
PASSWORD = "correct-horse-battery"
_REPO_ROOT = Path(__file__).resolve().parents[2]
_SAFE_DB_RE = re.compile(r"^(test_|scratch_|records_|migration_)[A-Za-z0-9_]+$")


def _dispose_api_engine() -> None:
    if database._engine is not None:
        database._engine.dispose()
        database._engine = None


@pytest.fixture(scope="module")
def odbc_str():
    """Ensure tenancy tests in this module always run against an ephemeral scratch DB."""
    if not settings.db_host:
        pytest.skip("DB_HOST not configured")

    if _SAFE_DB_RE.match(settings.db_name or ""):
        conn_str = database._build_odbc_str()
        try:
            pyodbc.connect(conn_str, timeout=3).close()
        except pyodbc.Error as exc:
            sqlstate = str(exc.args[0]) if exc.args else ""
            if sqlstate == "28000" or "18456" in str(exc) or "Login failed" in str(exc):
                raise
            pytest.skip(f"SQL Server unreachable: {exc}")
        yield conn_str
        return

    master_str = re.sub(r"DATABASE=[^;]*;", "DATABASE=master;", database._build_odbc_str(), flags=re.IGNORECASE)
    try:
        master = pyodbc.connect(master_str, autocommit=True, timeout=3)
    except pyodbc.Error as exc:
        sqlstate = str(exc.args[0]) if exc.args else ""
        if sqlstate == "28000" or "18456" in str(exc) or "Login failed" in str(exc):
            raise
        pytest.skip(f"SQL Server unreachable: {exc}")

    scratch_name = f"scratch_campaign_guests_{uuid.uuid4().hex[:8]}"
    assert _SAFE_DB_RE.match(scratch_name)
    original_db_name = settings.db_name
    created = False
    try:
        master.execute(f"CREATE DATABASE [{scratch_name}]")
        created = True
        scratch_conn_str = re.sub(
            r"DATABASE=[^;]*;", f"DATABASE={scratch_name};", master_str, flags=re.IGNORECASE
        )
        version = yaml.safe_load((_REPO_ROOT / "schema_dictionary" / "version.yaml").read_text())["schema_version"]
        scripts = [
            _REPO_ROOT / "sql_generation_scripts" / f"v{version}_create_mssql.sql",
            _REPO_ROOT / "sql_generation_scripts" / f"v{version}_seed_mssql.sql",
            _REPO_ROOT / "sql" / "seed_demo.sql",
            _REPO_ROOT / "sql" / "seed_presentation.sql",
            _REPO_ROOT / "sql" / "seed_calibration_demo.sql",
            _REPO_ROOT / "sql_generation_scripts" / f"v{version}_security_mssql.sql",
        ]
        conn = pyodbc.connect(scratch_conn_str, autocommit=True)
        try:
            for script in scripts:
                _run(conn, script)
        finally:
            conn.close()

        _dispose_api_engine()
        settings.db_name = scratch_name
        live_conn_str = database._build_odbc_str()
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
    for table in ("Sample", "CampaignMembership", "CampaignChannel", "CampaignSamplingLocation"):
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
