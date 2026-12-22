"""Process units, their parents and their sampling points stay at one site."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.main import app
from tests.tenancy.test_campaign_guests import _as, world  # noqa: F401


@pytest.fixture
def plant(world):  # noqa: F811
    """Two sites; the first has a unit with a child, the second a unit of its own."""
    headers, tag = _as(world, "admin"), world["tag"]
    with TestClient(app, headers=headers) as client:

        def made(url: str, body: dict) -> int:
            resp = client.post(url, json=body)
            assert resp.status_code == 201, resp.text
            return resp.json()["id"]

        north, south = (made("/api/v1/sites", {"name": f"{n}-{tag}"}) for n in ("north", "south"))
        line = made("/api/v1/process-units", {"site_id": north, "tag": "L", "name": "Line"})
        tank = made("/api/v1/process-units", {"site_id": north, "tag": "T", "name": "Tank", "parent_id": line})
        far = made("/api/v1/process-units", {"site_id": south, "tag": "L", "name": "Line"})
        point = made(f"/api/v1/sites/{north}/sampling-locations", {"name": "Inlet", "process_unit_id": tank})
        yield {"client": client, "north": north, "south": south, "line": line, "tank": tank, "far": far, "point": point}
        for url in (f"sites/sampling-locations/{point}", f"process-units/{tank}", f"process-units/{line}", f"process-units/{far}", f"sites/{north}", f"sites/{south}"):
            assert client.delete(f"/api/v1/{url}").status_code == 204, url


def test_a_sampling_point_is_refused_a_unit_of_another_site(plant):
    client, far = plant["client"], plant["far"]
    added = client.post(f"/api/v1/sites/{plant['north']}/sampling-locations", json={"name": "Outlet", "process_unit_id": far})
    changed = client.put(f"/api/v1/sites/sampling-locations/{plant['point']}", json={"name": "Inlet", "process_unit_id": far})
    for resp in (added, changed):
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == "A sampling point and its process unit must be at the same site."
    kept = client.put(f"/api/v1/sites/sampling-locations/{plant['point']}", json={"name": "Inlet", "process_unit_id": plant["line"]})
    assert kept.status_code == 200 and kept.json()["process_unit_id"] == plant["line"]


def test_a_unit_is_refused_a_parent_of_another_site(plant):
    client = plant["client"]
    url = f"/api/v1/process-units/{plant['tank']}"
    added = client.post("/api/v1/process-units", json={"site_id": plant["south"], "tag": "X", "name": "X", "parent_id": plant["line"]})
    for resp in (added, client.patch(url, json={"parent_id": plant["far"]})):
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == "A process unit and its parent unit must be at the same site."


def test_a_unit_in_use_cannot_move_to_another_site(plant):
    client = plant["client"]
    # The line has a child; the tank, once freed from its parent, still has a sampling point.
    line = client.put(f"/api/v1/process-units/{plant['line']}", json={"site_id": plant["south"], "tag": "L2", "name": "Line"})
    tank = client.put(f"/api/v1/process-units/{plant['tank']}", json={"site_id": plant["south"], "tag": "T", "name": "Tank"})
    assert (line.status_code, tank.status_code) == (409, 409)
    assert "same site" in line.json()["detail"] and "same site" in tank.json()["detail"]
    free = client.put(f"/api/v1/process-units/{plant['far']}", json={"site_id": plant["north"], "tag": "F", "name": "Far"})
    assert free.status_code == 200 and free.json()["site_id"] == plant["north"]


def test_a_units_treatment_stage_can_be_changed_alone(plant):
    client = plant["client"]
    stage = client.get("/api/v1/treatment-stages").json()[0]["treatment_stage_id"]
    changed = client.patch(f"/api/v1/process-units/{plant['tank']}", json={"treatment_stage_id": stage})
    assert changed.status_code == 200 and changed.json()["treatment_stage_id"] == stage
