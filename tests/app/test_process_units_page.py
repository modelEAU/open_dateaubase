"""Process Units: a unit's parent is chosen among the units of its own site."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from api.v1.schemas.process_unit import ProcessUnitLookupOut

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "process_units.py")

SITES = [{"id": 7, "name": "Plant"}, {"id": 8, "name": "Pilot"}]
UNITS = [
    ProcessUnitLookupOut(id=3, name="Basin", tag="B-1", site_id=7).model_dump(),
    ProcessUnitLookupOut(id=4, name="Column", tag="C-1", site_id=8).model_dump(),
]


def test_a_new_unit_is_offered_only_the_parents_of_its_site():
    with (
        patch("app.api_client.list_sites", return_value=SITES),
        patch("app.api_client.list_process_unit_types", return_value=[]),
        patch("app.api_client.list_treatment_stages", return_value=[]),
        patch("app.api_client.list_process_units", return_value=[]),
        patch("app.api_client.list_process_units_lookup", return_value=UNITS),
    ):
        at = AppTest.from_file(PAGE).run()
        at.button[0].click().run()
    assert not at.exception, at.exception
    offered = [s.options[1:] for s in at.selectbox if "B-1 — Basin" in s.options or "C-1 — Column" in s.options]
    assert offered == [["B-1 — Basin"]]


def _row(uid: int, tag: str, parent: int | None, kind: str | None = None) -> dict:
    return {
        "id": uid, "site_id": 7, "tag": tag, "name": f"Unit {tag}", "description": None,
        "process_unit_kind_id": None, "process_unit_kind_name": kind,
        "treatment_stage_id": None, "treatment_stage_name": None,
        "parent_id": parent, "parent_name": None,
    }


def _hierarchy(units: list[dict]) -> list[dict]:
    """Open the page on site 7 and return the rows of its hierarchy table."""
    with (
        patch("app.api_client.list_sites", return_value=SITES),
        patch("app.api_client.list_process_unit_types", return_value=[]),
        patch("app.api_client.list_treatment_stages", return_value=[]),
        patch("app.api_client.list_process_units", return_value=units),
        patch("app.api_client.list_process_units_lookup", return_value=[]),
        patch("app.api_client.list_sites_lookup", return_value=[]),
    ):
        at = AppTest.from_file(PAGE)
        at.session_state["pu_site_filter"] = "Plant"
        at.run()
    assert not at.exception, at.exception
    return at.dataframe[-1].value.to_dict("records")


def test_the_hierarchy_shows_each_units_kind():
    rows = _hierarchy([_row(1, "R-1", None, kind="Reactor"), _row(2, "P-1", 1)])
    assert [r["Type"] for r in rows] == ["Reactor", ""]


def test_units_that_are_their_own_ancestors_are_listed_not_fatal():
    rows = _hierarchy([_row(1, "A", 2), _row(2, "B", 1), _row(3, "C", 3)])
    assert sorted(r["Name"] for r in rows) == ["Unit A", "Unit B", "Unit C"]
