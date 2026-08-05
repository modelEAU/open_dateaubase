"""Site setup wizard coverage via AppTest (previously untested).

The page runs main() itself, so AppTest executes it directly with the four
lookup calls mocked. Covers that step 0 renders and that its required-field
validation fires.

``st.data_editor`` can't be driven through AppTest widget interactions, so
the process-unit/sampling-location bulk-add steps are covered by seeding
their stable session_state keys directly (same pattern as lab_ingest's
results grid) rather than the editor's own widget key.

Coverage map:
  step 0 — renders (site name input present)
  step 0 — site name required; new-watershed name required
  step 1/2 — bulk-pasted process units + sampling locations reach create_*
             with the process unit resolved by name, not by row order
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "site_wizard.py")
# AppTest runs the page as a fresh script, so its `from app.api_client import ...`
# binds at run time — patch the source module, which the import then picks up.
MOD = "app.api_client"

_LOOKUP_SPECS = [
    (f"{MOD}.list_site_kinds", [{"id": 1, "name": "WWTP"}]),
    (f"{MOD}.list_process_unit_types", [{"process_unit_kind_id": 1, "name": "Aeration"}]),
    (f"{MOD}.list_process_units_lookup", []),
    (f"{MOD}.list_watersheds", [{"watershed_id": 1, "name": "Watershed A"}]),
]


@contextmanager
def _patches():
    with ExitStack() as stack:
        for target, ret in _LOOKUP_SPECS:
            stack.enter_context(patch(target, return_value=ret))
        yield


def test_step0_renders_site_name_input():
    at = AppTest.from_file(PAGE)
    with _patches():
        at.run()
    assert not at.exception
    assert any("Site name" in ti.label for ti in at.text_input)


def test_step0_site_name_required():
    at = AppTest.from_file(PAGE)
    with _patches():
        at.run()
        at.button(key="site_wiz_next_0").click().run()
    assert any("Site name is required" in e.value for e in at.error)


def test_step0_new_watershed_name_required():
    # Choose "Create new" watershed but leave site + watershed names blank.
    at = AppTest.from_file(PAGE)
    with _patches():
        at.session_state["site_wiz_ws_mode"] = "Create new"
        at.run()
        at.button(key="site_wiz_next_0").click().run()
    msgs = [e.value for e in at.error]
    assert any("Watershed name is required" in m for m in msgs)


def test_bulk_process_units_and_sampling_locations_reach_create_calls():
    """Rows pasted into the process-unit / sampling-location data_editors are
    submitted, with the sampling location's process unit resolved by the name
    typed in the editor (not by wizard row order/id). Jumps straight to the
    review step, pre-seeded, since ``st.data_editor`` can't be driven through
    AppTest widget interactions and step 0's location picker isn't needed here."""
    at = AppTest.from_file(PAGE)
    with _patches():
        at.session_state["site_wiz_step"] = 3
        at.session_state["site_wiz_s0_name"] = "Test Site"
        at.session_state["site_wiz_pu_rows"] = [
            {"Name": "Aeration Tank", "P&ID Tag": "AT-1", "Kind": "Aeration"},
        ]
        at.session_state["site_wiz_sl_rows"] = [
            {"Name": "Influent", "Description": "", "Process Unit": "Aeration Tank"},
        ]
        at.run()

        with (
            patch(f"{MOD}.create_site", return_value={"id": 1, "name": "Test Site"}),
            patch(f"{MOD}.create_process_unit", return_value={"id": 10, "name": "Aeration Tank"}) as m_pu,
            patch(f"{MOD}.create_sampling_location", return_value={"id": 20}) as m_sl,
        ):
            at.button(key="site_wiz_next_3").click().run()

    assert not at.exception
    m_pu.assert_called_once()
    (pu_payload,) = m_pu.call_args[0]
    assert pu_payload["name"] == "Aeration Tank"
    assert pu_payload["process_unit_kind_id"] == 1

    m_sl.assert_called_once()
    sl_site_id, sl_payload = m_sl.call_args[0]
    assert sl_site_id == 1
    assert sl_payload["process_unit_id"] == 10
