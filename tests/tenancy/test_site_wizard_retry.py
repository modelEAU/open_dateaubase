"""The New Site Wizard on the real API: an answer that never arrives does not leave a duplicate.

The page runs in ``AppTest`` against the application and database through the real client;
only the transport is wrapped, so a chosen request is carried out and its answer is then
lost, as when the connection drops. Pressing Confirm again must end with one record of each
kind, as the entries describe them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from api import database
from api.main import app
from open_dateaubase.client import APIError
from tests.tenancy.test_campaign_guests import _as, world  # noqa: F401

pytestmark = pytest.mark.tenancy

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "site_wizard.py")
NO_ANSWER = "The API took too long to answer. The change may have been saved; check before sending it again."

# The request of each kind that creates it.
_CREATES: dict[str, Callable[[str, str], bool]] = {
    "watershed": lambda method, path: method == "POST" and path == "/vocab/watersheds",
    "site": lambda method, path: method == "POST" and path == "/sites",
    "unit": lambda method, path: method == "POST" and path == "/process-units",
    "point": lambda method, path: method == "POST" and path.endswith("/sampling-locations"),
}


@pytest.fixture
def api(world) -> Iterator[dict[str, Any]]:  # noqa: F811
    """A client of the application that can lose the answer to one chosen request."""
    owner = world["people"]["alice"]
    with TestClient(app, headers=_as(world, "alice")) as client:
        lose: list[Callable[[str, str], bool]] = []

        def raw_request(self, method: str, path: str, **kwargs: Any):
            kwargs = {k: v for k, v in kwargs.items() if v is not None}
            response = client.request(method, "/api/v1" + path, **kwargs)
            if lose and lose[0](method, path):
                lose.pop(0)
                raise APIError(504, NO_ANSWER)
            return response, True

        with patch("open_dateaubase.client.DateaubaseClient.raw_request", raw_request):
            yield {"client": client, "lose": lose, "tag": world["tag"]}

    conn = database.get_connection(world["org"])
    cursor = conn.cursor()
    mine = "(SELECT Site_ID FROM dbo.Site WHERE OwnerAccount_ID=?)"
    cursor.execute(f"DELETE FROM dbo.SamplingPoint WHERE Site_ID IN {mine}", owner)
    cursor.execute(f"DELETE FROM dbo.ProcessUnit WHERE Site_ID IN {mine}", owner)
    cursor.execute("DELETE FROM dbo.Site WHERE OwnerAccount_ID=?", owner)
    cursor.execute("DELETE FROM dbo.Watershed WHERE OwnerAccount_ID=?", owner)
    conn.commit()
    conn.close()


def _wizard(api: dict[str, Any]) -> AppTest:
    """The review step, with a new watershed, a site, a unit and a point in that unit."""
    tag = api["tag"]
    at = AppTest.from_file(PAGE, default_timeout=60)
    state = {
        "step": 3,
        "ws_mode": "Create new",
        "ws_new_name": f"W-{tag}",
        "ws_new_surface_area": 12.34,
        "s0_name": f"S-{tag}",
        "s0_description": "before",
        "pu_rows": [{"uid": 0, "Name": "Tank", "P&ID Tag": "T-1", "Kind": None}],
        "sl_rows": [{"uid": 0, "Name": "Inlet", "Description": "before", "Process Unit": 0}],
    }
    for key, value in state.items():
        at.session_state[f"site_wiz_{key}"] = value
    return at


def _confirm(at: AppTest) -> AppTest:
    return at.button(key="site_wiz_next_3").click().run()


def _records(api: dict[str, Any]) -> dict[str, list[dict]]:
    """What the database holds for this wizard's entries."""
    client, tag = api["client"], api["tag"]
    sites = [s for s in client.get("/api/v1/sites").json() if s["name"] == f"S-{tag}"]
    watersheds = [w for w in client.get("/api/v1/vocab/watersheds").json() if w["name"] == f"W-{tag}"]
    units = [u for s in sites for u in client.get("/api/v1/process-units", params={"site_id": s["id"]}).json()]
    points = [p for s in sites for p in client.get(f"/api/v1/sites/{s['id']}/sampling-locations").json()]
    return {"watershed": watersheds, "site": sites, "unit": units, "point": points}


def _edit(at: AppTest, kind: str) -> None:
    """Change the entry of ``kind`` after the first attempt."""
    if kind == "watershed":
        at.session_state["site_wiz_ws_new_description"] = "after"
    elif kind == "site":
        at.session_state["site_wiz_s0_description"] = "after"
    elif kind == "unit":
        at.session_state["site_wiz_pu_rows"] = [{"uid": 0, "Name": "Tank 1", "P&ID Tag": "T-1", "Kind": None}]
    else:
        at.session_state["site_wiz_sl_rows"] = [
            {"uid": 0, "Name": "Inlet", "Description": "after", "Process Unit": 0}
        ]


_CHANGED = {"watershed": "description", "site": "description", "unit": "name", "point": "description"}
_NEW_VALUE = {"watershed": "after", "site": "after", "unit": "Tank 1", "point": "after"}


@pytest.mark.parametrize("edited", [False, True], ids=["as_sent", "edited_meanwhile"])
@pytest.mark.parametrize("kind", list(_CREATES))
def test_a_creation_whose_answer_was_lost_gives_one_record_when_confirmed_again(api, kind, edited):
    api["lose"].append(_CREATES[kind])
    at = _wizard(api).run()

    at = _confirm(at)
    assert not at.exception, at.exception
    assert at.session_state["site_wiz_step"] == 3
    assert any("may have been saved" in e.value and "Confirm again" in e.value for e in at.error), [
        e.value for e in at.error
    ]

    if edited:
        _edit(at, kind)
        at.run()
    at = _confirm(at)
    assert not at.exception, at.exception
    assert at.session_state["site_wiz_step"] == 4, [e.value for e in at.error]

    records = _records(api)
    assert {k: len(v) for k, v in records.items()} == {"watershed": 1, "site": 1, "unit": 1, "point": 1}
    (point,) = records["point"]
    (unit,) = records["unit"]
    assert point["process_unit_id"] == unit["id"]
    if edited:
        (found,) = records[kind]
        assert found[_CHANGED[kind]] == _NEW_VALUE[kind]
    (site,) = records["site"]
    (watershed,) = records["watershed"]
    assert site["watershed_id"] == watershed["watershed_id"]
