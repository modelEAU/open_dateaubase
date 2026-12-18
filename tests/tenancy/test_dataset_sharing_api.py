"""Sharing a dataset through the API, against the real database."""

from __future__ import annotations

import uuid
from datetime import datetime

import pyodbc
import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.services.auth_service import AuthService
from tests.tenancy.conftest import add_login, remove_memberships

pytestmark = pytest.mark.no_auth_override

TOKENS = AuthService(None)


@pytest.fixture
def world(odbc_str, demo_org):
    """The demo org (owner: alice, bob, admin) and a receiving org (carol, dave).

    Yields ``{"orgs": {"demo": id, "recv": id}, "people": {name: (user_id, org_id)},
    "channel": id, "range": (first, last)}``.
    """
    tag = uuid.uuid4().hex[:8]
    raw = pyodbc.connect(odbc_str, autocommit=True)
    recv = raw.execute(
        "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)", f"recv-{tag}"
    ).fetchone()[0]
    people = {}
    for name, org_id, role in [
        ("admin", demo_org, "admin"),
        ("alice", demo_org, "member"),
        ("bob", demo_org, "member"),
        ("carol", recv, "admin"),
        ("dave", recv, "member"),
    ]:
        user_id = raw.execute(
            "INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) OUTPUT INSERTED.UserAccount_ID VALUES (?, ?, ?, '')",
            f"{name}-{tag}@share.test",
            name.title(),
            "Test",
        ).fetchone()[0]
        add_login(raw, user_id, org_id, role, name.title(), "Test", f"{name}-{tag}@share.test")
        people[name] = (user_id, org_id)

    conn = database.get_connection(demo_org)
    row = conn.cursor().execute(
        """
        SELECT TOP 1 o.Channel_ID, MIN(o.[Timestamp]), MAX(o.[Timestamp])
        FROM dbo.Observation o JOIN dbo.[Value] v ON v.Observation_ID = o.Observation_ID
        WHERE o.Channel_ID IS NOT NULL
        GROUP BY o.Channel_ID HAVING COUNT(*) >= 10 ORDER BY o.Channel_ID
        """
    ).fetchone()
    assert row is not None
    channel_id, first, last = row
    conn.close()

    yield {"orgs": {"demo": demo_org, "recv": recv}, "people": people, "channel": channel_id, "range": (first, last)}

    ids = [u for u, _ in people.values()]
    marks = ", ".join("?" * len(ids))
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    owned = f"SELECT Dataset_ID FROM dbo.Dataset WHERE OwnerAccount_ID IN ({marks})"
    cur.execute(f"DELETE FROM dbo.DatasetShare WHERE Dataset_ID IN ({owned})", *ids)
    cur.execute(f"DELETE FROM dbo.DatasetChannel WHERE Dataset_ID IN ({owned})", *ids)
    cur.execute(f"DELETE FROM dbo.Dataset WHERE OwnerAccount_ID IN ({marks})", *ids)
    cur.execute(f"DELETE FROM dbo.AuditLog WHERE UserAccount_ID IN ({marks})", *ids)
    conn.commit()
    conn.close()
    remove_memberships(raw, user_ids=ids)
    raw.execute(f"DELETE FROM dbo.UserAccount WHERE UserAccount_ID IN ({marks})", *ids)
    raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", recv)
    raw.close()


def series_rows(world) -> int:
    conn = database.get_connection(world["orgs"]["demo"])
    try:
        return conn.cursor().execute("SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ?", world["channel"]).fetchone()[0]
    finally:
        conn.close()


def _as(world, name):
    user_id, org_id = world["people"][name]
    return {"Authorization": f"Bearer {TOKENS._generate_token({"user_id": user_id, "email": f'{name}@share.test', "token_version": 0}, org_id)}"}


def _middle_third(world) -> tuple[str, str]:
    first, last = world["range"]
    return (first + (last - first) / 3).isoformat() + "Z", (first + (last - first) * 2 / 3).isoformat() + "Z"


def _dataset(client, world, name="alice", dated=True) -> int:
    start, end = _middle_third(world) if dated else (None, None)
    resp = client.post(
        "/api/v1/datasets",
        json={"name": "Influent", "channel_ids": [world["channel"]], "start_datetime": start, "end_datetime": end},
        headers=_as(world, name),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["dataset_id"]


def _share(client, world, dataset_id, name="alice"):
    return client.put(f"/api/v1/datasets/{dataset_id}/shares/{world['orgs']['recv']}", headers=_as(world, name))


def test_undated_dataset_cannot_be_shared(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world, dated=False)
        assert _share(client, world, dataset_id).status_code == 409


def test_receiving_org_lists_the_dataset_and_reads_only_its_range(world):
    start, end = _middle_third(world)
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        assert _share(client, world, dataset_id).status_code == 200

        listed = client.get("/api/v1/datasets", headers=_as(world, "dave")).json()
        series = client.get(f"/api/v1/timeseries/{world['channel']}", headers=_as(world, "dave"))

        own = client.get("/api/v1/datasets", headers=_as(world, "alice")).json()
    assert [(d["dataset_id"], d["shared_by"]) for d in listed] == [(dataset_id, "modelEAU")]
    assert {d["dataset_id"]: d["shared_by"] for d in own}[dataset_id] is None
    assert series.status_code == 200
    stamps = [datetime.fromisoformat(p["timestamp"]) for p in series.json()["data"]]
    lo, hi = datetime.fromisoformat(start), datetime.fromisoformat(end)
    assert stamps and all(lo <= s <= hi for s in stamps)
    assert len(stamps) < series_rows(world)


def test_shared_dataset_freezes_channels_and_dates(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        _share(client, world, dataset_id)
        url = f"/api/v1/datasets/{dataset_id}"

        assert client.patch(url, json={"end_datetime": None}, headers=_as(world, "alice")).status_code == 409
        assert client.patch(url, json={"channel_ids": []}, headers=_as(world, "alice")).status_code == 409
        renamed = client.patch(url, json={"name": "Renamed"}, headers=_as(world, "alice"))
    assert renamed.status_code == 200 and renamed.json()["name"] == "Renamed"


def test_only_the_creator_or_an_admin_shares(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        assert _share(client, world, dataset_id, "bob").status_code == 403
        assert _share(client, world, dataset_id, "admin").status_code == 200


def test_receiving_org_cannot_change_or_reshare(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        _share(client, world, dataset_id)
        url = f"/api/v1/datasets/{dataset_id}"
        assert client.patch(url, json={"name": "mine now"}, headers=_as(world, "carol")).status_code == 403
        assert client.delete(f"{url}/shares/{world['orgs']['recv']}", headers=_as(world, "carol")).status_code == 403


def test_revoke_stops_access_and_both_ends_are_audited(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        _share(client, world, dataset_id)
        revoked = client.delete(f"/api/v1/datasets/{dataset_id}/shares/{world['orgs']['recv']}", headers=_as(world, "alice"))
        listed = client.get("/api/v1/datasets", headers=_as(world, "dave")).json()
        series = client.get(f"/api/v1/timeseries/{world['channel']}", headers=_as(world, "dave"))

    assert revoked.status_code == 204
    assert listed == [] and series.status_code == 404
    conn = database.get_connection(world["orgs"]["demo"])
    try:
        actions = {
            r[0]
            for r in conn.cursor()
            .execute("SELECT Action FROM dbo.AuditLog WHERE ResourceID = ?", str(dataset_id))
            .fetchall()
        }
    finally:
        conn.close()
    assert {"DATASET_SHARE", "DATASET_UNSHARE"} <= actions


def test_share_targets_must_be_another_existing_org(world):
    with TestClient(app) as client:
        dataset_id = _dataset(client, world)
        own = client.put(f"/api/v1/datasets/{dataset_id}/shares/{world['orgs']['demo']}", headers=_as(world, "alice"))
        missing = client.put(f"/api/v1/datasets/{dataset_id}/shares/999999", headers=_as(world, "alice"))
    assert own.status_code == 400 and missing.status_code == 404


def test_dataset_channels_must_belong_to_the_org(world):
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/datasets", json={"name": "foreign", "channel_ids": [world["channel"]]}, headers=_as(world, "dave")
        )
    assert resp.status_code == 422
