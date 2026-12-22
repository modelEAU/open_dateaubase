"""Sampling Locations: the page reads the shapes the API declares."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from api.v1.schemas.metadata import SamplingLocationOut, SiteLookupOut
from api.v1.schemas.process_unit import ProcessUnitLookupOut

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "sampling_locations.py")

SITES = [SiteLookupOut(site_id=7, name="Plant").model_dump()]
UNITS = [ProcessUnitLookupOut(id=3, name="Basin", tag="B-1", site_id=7).model_dump()]
LOCATIONS = [
    SamplingLocationOut(
        id=11, name="Inlet", description=None, latitude=None, longitude=None, site_id=7, site_name="Plant"
    ).model_dump()
]


def _run(at: AppTest) -> tuple[AppTest, dict]:
    with (
        patch("app.api_client.list_sites_lookup", return_value=SITES),
        patch("app.api_client.list_process_units_lookup", return_value=UNITS) as units,
        patch("app.api_client.list_all_sampling_locations", return_value=LOCATIONS) as locations,
    ):
        at.run()
    assert not at.exception
    return at, {"units": units, "locations": locations}


def test_locations_are_listed():
    at, _ = _run(AppTest.from_file(PAGE))
    assert list(at.dataframe[0].value["name"]) == ["Inlet"]


def test_the_site_filter_narrows_units_and_locations_by_site_id():
    at, _ = _run(AppTest.from_file(PAGE))
    at.selectbox(key="sl_site_filter").select("Plant")
    at, calls = _run(at)
    calls["units"].assert_called_with(site_id=7)
    calls["locations"].assert_called_with(site_id=7, process_unit_id=None)
