"""Sampling Locations: the page reads the shapes the API declares."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from api.v1.schemas.metadata import SamplingLocationOut, SiteLookupOut
from api.v1.schemas.process_unit import ProcessUnitLookupOut

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "sampling_locations.py")

SITES = [SiteLookupOut(site_id=i, name=n).model_dump() for i, n in ((7, "Plant"), (8, "Pilot"))]
UNITS = [
    ProcessUnitLookupOut(id=3, name="Basin", tag="B-1", site_id=7).model_dump(),
    ProcessUnitLookupOut(id=4, name="Column", tag="C-1", site_id=8).model_dump(),
]
LOCATIONS = [
    SamplingLocationOut(
        id=11, name="Inlet", description=None, latitude=None, longitude=None, site_id=7, site_name="Plant"
    ).model_dump()
]


def _run(at: AppTest) -> tuple[AppTest, dict]:
    with (
        patch("app.api_client.list_sites_lookup", return_value=SITES),
        patch("app.api_client.list_process_units_lookup", return_value=UNITS),
        patch("app.api_client.list_all_sampling_locations", return_value=LOCATIONS) as locations,
    ):
        at.run()
    assert not at.exception
    return at, {"locations": locations}


def test_locations_are_listed():
    at, _ = _run(AppTest.from_file(PAGE))
    assert list(at.dataframe[0].value["Name"]) == ["Inlet"]


def test_the_site_filter_narrows_units_and_locations_by_site_id():
    at, _ = _run(AppTest.from_file(PAGE))
    at.selectbox(key="sl_site_filter").select("Plant")
    at, calls = _run(at)
    assert at.selectbox(key="sl_pu_filter").options[1:] == ["B-1 — Basin"]
    calls["locations"].assert_called_with(site_id=7, process_unit_id=None)


def test_a_new_location_is_offered_only_the_units_of_its_site():
    at, _ = _run(AppTest.from_file(PAGE))
    at.button[0].click()
    at, _ = _run(at)
    fields = {s.label: s for s in at.selectbox}
    assert fields["Site *"].value == "Plant"
    assert fields["Process Unit"].options[1:] == ["B-1 — Basin"]
