"""A process unit is never placed inside itself, directly or through other units."""

from __future__ import annotations

import threading
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.errors import ConflictError
from api.v1.repositories import process_unit_repository
from tests.tenancy.test_campaign_guests import _as, world  # noqa: F401

pytestmark = pytest.mark.tenancy

LOOP = "A process unit cannot be placed inside itself or inside one of its own sub-units."
# How long a blocked write is left waiting, in seconds, and how long it may wait on a lock, in milliseconds.
_WAIT = 1.0
_LOCK_TIMEOUT_MS = 8000


@pytest.fixture
def plant(world):  # noqa: F811
    """A site with a chain ``top`` > ``middle`` > ``bottom`` and two free units, ``left`` and ``right``."""
    headers, tag = _as(world, "admin"), world["tag"]
    with TestClient(app, headers=headers) as client:

        def made(url: str, body: dict) -> int:
            resp = client.post(url, json=body)
            assert resp.status_code == 201, resp.text
            return resp.json()["id"]

        site = made("/api/v1/sites", {"name": f"loops-{tag}"})

        def unit(name: str, parent: int | None = None) -> int:
            return made("/api/v1/process-units", {"site_id": site, "tag": name, "name": name, "parent_id": parent})

        top = unit("top")
        middle = unit("middle", top)
        bottom = unit("bottom", middle)
        left, right = unit("left"), unit("right")
        ids = {"site": site, "top": top, "middle": middle, "bottom": bottom, "left": left, "right": right}
        yield {"client": client, "org": world["org"], **ids}

        conn = database.get_connection(world["org"])
        conn.cursor().execute("UPDATE dbo.ProcessUnit SET Parent_ID = NULL WHERE Site_ID = ?", site)
        conn.commit()
        conn.close()
        for name in ("bottom", "middle", "top", "left", "right"):
            assert client.delete(f"/api/v1/process-units/{ids[name]}").status_code == 204
        assert client.delete(f"/api/v1/sites/{site}").status_code == 204


def _put(plant, unit_name: str, **changes):
    url = f"/api/v1/process-units/{plant[unit_name]}"
    unit = plant["client"].get(url).json()
    body = {k: unit[k] for k in ("site_id", "tag", "name", "description", "process_unit_kind_id", "treatment_stage_id", "parent_id")}
    return plant["client"].put(url, json={**body, **changes})


def _patch(plant, name: str, parent: str | None):
    return plant["client"].patch(
        f"/api/v1/process-units/{plant[name]}", json={"parent_id": plant[parent] if parent else None}
    )


@pytest.mark.parametrize("name", ["left", "bottom"])
def test_a_unit_cannot_be_its_own_parent(plant, name):
    for resp in (_patch(plant, name, name), _put(plant, name, parent_id=plant[name])):
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == LOOP


@pytest.mark.parametrize("name, parent", [("top", "middle"), ("top", "bottom"), ("middle", "bottom")])
def test_a_unit_cannot_be_placed_inside_one_of_its_own_descendants(plant, name, parent):
    for resp in (_patch(plant, name, parent), _put(plant, name, parent_id=plant[parent])):
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == LOOP
    kept = plant["client"].get(f"/api/v1/process-units/{plant[name]}").json()
    assert kept["parent_id"] != plant[parent]


def test_units_can_still_be_moved_within_their_tree(plant):
    assert _patch(plant, "bottom", "top").status_code == 200
    assert _put(plant, "left", parent_id=plant["bottom"]).status_code == 200
    assert _patch(plant, "top", None).status_code == 200
    # Saving a unit without changing its parent is not a move.
    assert _put(plant, "left", name="Left side").status_code == 200


def test_a_new_unit_can_go_under_any_unit(plant):
    resp = plant["client"].post(
        "/api/v1/process-units",
        json={"site_id": plant["site"], "tag": "new", "name": "new", "parent_id": plant["bottom"]},
    )
    assert resp.status_code == 201, resp.text
    assert plant["client"].delete(f"/api/v1/process-units/{resp.json()['id']}").status_code == 204


def test_a_loop_already_stored_is_shown_not_hidden(plant):
    conn = database.get_connection(plant["org"])
    conn.cursor().execute("UPDATE dbo.ProcessUnit SET Parent_ID = ? WHERE ProcessUnit_ID = ?", plant["bottom"], plant["top"])
    conn.commit()
    conn.close()

    client, site = plant["client"], plant["site"]
    tree = client.get("/api/v1/process-units", params={"site_id": site, "tree": True}).json()

    def ids(nodes: list[dict]) -> list[int]:
        return [n["id"] for n in nodes] + [i for n in nodes for i in ids(n["children"])]

    assert sorted(ids(tree)) == sorted(plant[n] for n in ("top", "middle", "bottom", "left", "right"))
    assert len(ids(tree)) == 5
    flat = client.get("/api/v1/process-units", params={"site_id": site}).json()
    assert len(flat) == 5
    # Renaming a unit inside the loop is allowed; making the loop worse is not.
    assert _put(plant, "middle", name="Middle").status_code == 200
    assert _patch(plant, "left", "left").status_code == 409
    # Setting its parent free breaks the loop.
    assert _patch(plant, "top", None).status_code == 200


def test_two_writes_that_form_a_loop_only_together_are_checked_one_after_the_other(plant):
    org, left, right = plant["org"], plant["left"], plant["right"]
    first, second = database.get_connection(org), database.get_connection(org)
    try:
        second.cursor().execute(f"SET LOCK_TIMEOUT {_LOCK_TIMEOUT_MS}")
        process_unit_repository.patch_process_unit(first, left, {"parent_id": right})
        outcome: list[BaseException | None] = []

        def second_write() -> None:
            try:
                process_unit_repository.patch_process_unit(second, right, {"parent_id": left})
                second.commit()
                outcome.append(None)
            except BaseException as exc:  # noqa: BLE001 - reported below
                outcome.append(exc)

        writer = threading.Thread(target=second_write)
        writer.start()
        writer.join(_WAIT)
        waiting = writer.is_alive()
        first.commit()
        writer.join()
        assert waiting, f"the second write did not wait for the first: {outcome}"
        assert len(outcome) == 1 and isinstance(outcome[0], ConflictError), outcome
    finally:
        second.rollback()
        first.close()
        second.close()
    parents = {u["id"]: u["parent_id"] for u in plant["client"].get("/api/v1/process-units", params={"site_id": plant["site"]}).json()}
    assert parents[left] == right and parents[right] is None


@pytest.mark.parametrize("write", ["put", "patch"])
def test_a_write_that_looks_like_leaving_the_parent_alone_is_checked_against_the_parent_found_under_the_lock(
    plant, write
):
    """Sending the parent a unit has is not a move, unless another write changed it meanwhile."""
    org, top, middle = plant["org"], plant["top"], plant["middle"]
    first, other = database.get_connection(org), database.get_connection(org)
    real = process_unit_repository.get_process_unit_by_id
    interleaved: list[bool] = []

    def read_then_let_the_other_write_in(conn, process_unit_id):
        unit = real(conn, process_unit_id)
        if conn is first and not interleaved:
            interleaved.append(True)
            process_unit_repository.patch_process_unit(other, middle, {"parent_id": None})
            process_unit_repository.patch_process_unit(other, top, {"parent_id": middle})
            other.commit()
        return unit

    try:
        other.cursor().execute(f"SET LOCK_TIMEOUT {_LOCK_TIMEOUT_MS}")
        with patch.object(process_unit_repository, "get_process_unit_by_id", read_then_let_the_other_write_in):
            with pytest.raises(ConflictError):
                if write == "put":
                    body = {"site_id": plant["site"], "tag": "middle", "name": "Middle", "parent_id": top}
                    process_unit_repository.update_process_unit(first, middle, body)
                else:
                    process_unit_repository.patch_process_unit(first, middle, {"name": "Middle", "parent_id": top})
        first.rollback()
    finally:
        first.close()
        other.close()
    parents = {u["id"]: u["parent_id"] for u in plant["client"].get("/api/v1/process-units", params={"site_id": plant["site"]}).json()}
    assert parents[middle] is None and parents[top] == middle
