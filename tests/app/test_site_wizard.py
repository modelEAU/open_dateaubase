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
             with each sampling location in the process unit of its row
  step 1/2 — blank and NaN cells are blank; a tag is required
  step 3   — a failed row leaves the rest created, and a second attempt
             continues from what exists
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app.api_client import APIError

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


def _unit(uid: int, name: str, tag: str | None, kind: str | None = "Aeration") -> dict:
    return {"uid": uid, "Name": name, "P&ID Tag": tag, "Kind": kind}


def _point(uid: int, name: str, unit: int | None) -> dict:
    return {"uid": uid, "Name": name, "Description": None, "Process Unit": unit}


def _review(units: list[dict], points: list[dict]) -> AppTest:
    """The review step, with the entries already made. ``st.data_editor`` can't be driven
    through AppTest, so the rows its steps would have left are seeded."""
    at = AppTest.from_file(PAGE)
    at.session_state["site_wiz_step"] = 3
    at.session_state["site_wiz_s0_name"] = "Test Site"
    at.session_state["site_wiz_pu_rows"] = units
    at.session_state["site_wiz_sl_rows"] = points
    return at


def _confirm(at: AppTest, **calls) -> AppTest:
    """Press Confirm & Create with the API calls replaced by ``calls``."""
    with ExitStack() as stack:
        for name, mock in calls.items():
            stack.enter_context(patch(f"{MOD}.{name}", mock))
        return at.button(key="site_wiz_next_3").click().run()


def _api(**overrides):
    """A fake API that numbers what it creates: site 1, units 10+, points 20+."""
    from unittest.mock import MagicMock

    calls = {
        "create_site": MagicMock(return_value={"id": 1, "name": "Test Site"}),
        "create_process_unit": MagicMock(side_effect=lambda p: {"id": 10 + len(calls["create_process_unit"].mock_calls) - 1, **p}),
        "create_sampling_location": MagicMock(side_effect=lambda site, p: {"id": 20 + len(calls["create_sampling_location"].mock_calls) - 1}),
        "update_site": MagicMock(),
        "update_process_unit": MagicMock(),
        "update_sampling_location": MagicMock(),
        "list_process_units": MagicMock(return_value=[]),
        "list_site_sampling_locations": MagicMock(return_value=[]),
        "list_sites": MagicMock(return_value={"items": []}),
    }
    calls.update(overrides)
    return calls


def test_bulk_process_units_and_sampling_locations_reach_create_calls():
    with _patches():
        at = _review([_unit(0, "Aeration Tank", "AT-1")], [_point(0, "Influent", 0)])
        at.run()
        api = _api()
        _confirm(at, **api)

    assert not at.exception
    (pu_payload,) = api["create_process_unit"].call_args[0]
    assert pu_payload["name"] == "Aeration Tank"
    assert pu_payload["tag"] == "AT-1"
    assert pu_payload["process_unit_kind_id"] == 1
    sl_site_id, sl_payload = api["create_sampling_location"].call_args[0]
    assert sl_site_id == 1
    assert sl_payload["process_unit_id"] == 10


def test_two_units_of_one_name_each_get_the_point_that_names_their_row():
    with _patches():
        at = _review(
            [_unit(0, "Tank", "T-1"), _unit(1, "Tank", "T-2")],
            [_point(0, "First", 0), _point(1, "Second", 1)],
        )
        at.run()
        api = _api()
        _confirm(at, **api)

    units = {c[0][0]["tag"]: 10 + i for i, c in enumerate(api["create_process_unit"].call_args_list)}
    placed = {c[0][1]["name"]: c[0][1]["process_unit_id"] for c in api["create_sampling_location"].call_args_list}
    assert placed == {"First": units["T-1"], "Second": units["T-2"]}


def test_a_renamed_unit_keeps_its_points():
    # The point names its unit by row; the unit's name changing does not detach it.
    with _patches():
        at = _review([_unit(5, "Renamed tank", "T-1")], [_point(0, "Inlet", 5)])
        at.run()
        api = _api()
        _confirm(at, **api)
    assert api["create_sampling_location"].call_args[0][1]["process_unit_id"] == 10


def test_a_point_whose_unit_was_deleted_is_not_filed_without_a_unit():
    with _patches():
        at = _review([_unit(0, "Tank", "T-1")], [_point(0, "Inlet", 7)])
        at.run()
        api = _api()
        _confirm(at, **api)
    api["create_sampling_location"].assert_not_called()
    assert any("process unit was removed" in e.value for e in at.error)
    assert at.session_state["site_wiz_step"] == 3


def test_the_sampling_step_refuses_to_go_on_with_a_removed_unit():
    with _patches():
        at = AppTest.from_file(PAGE)
        at.session_state["site_wiz_step"] = 2
        at.session_state["site_wiz_pu_rows"] = [_unit(0, "Tank", "T-1")]
        at.session_state["site_wiz_sl_rows"] = [_point(0, "Inlet", 7)]
        at.run()
        at.button(key="site_wiz_next_2").click().run()
    assert any("its process unit was removed" in e.value for e in at.error)
    assert at.session_state["site_wiz_step"] == 2
    assert any("has since been removed" in w.value for w in at.warning)


@pytest.mark.parametrize("blank", [None, float("nan"), "", "   "])
def test_a_blank_tag_is_asked_for_never_saved_as_text(blank):
    with _patches():
        at = AppTest.from_file(PAGE)
        at.session_state["site_wiz_step"] = 1
        at.session_state["site_wiz_pu_rows"] = [_unit(0, "Tank", blank)]
        at.run()
        at.button(key="site_wiz_next_1").click().run()
    assert any("P&ID tag is required" in e.value for e in at.error)
    assert at.session_state["site_wiz_step"] == 1


def test_a_failed_row_leaves_the_others_created_and_the_retry_creates_only_what_is_missing():
    units = [_unit(0, "Tank", "T-1"), _unit(1, "Clarifier", "C-1")]
    points = [_point(0, "Inlet", 0), _point(1, "Outlet", 1)]
    with _patches():
        at = _review(units, points)
        at.run()
        api = _api()
        fail_once = {"left": 1}
        counter = {"n": 0}

        def create(payload):
            if payload["tag"] == "T-1" and fail_once["left"]:
                fail_once["left"] -= 1
                raise APIError(409, "A process unit with that tag exists.")
            counter["n"] += 1
            return {"id": 100 + counter["n"]}

        api["create_process_unit"].side_effect = create
        _confirm(at, **api)

        assert at.session_state["site_wiz_step"] == 3
        assert any("Process unit 'Tank'" in e.value for e in at.error)
        assert any("Sampling location 'Inlet'" in e.value and "waits" in e.value for e in at.error)
        # The clarifier and its point were not held back by the tank.
        assert [c[0][1]["name"] for c in api["create_sampling_location"].call_args_list] == ["Outlet"]
        assert at.session_state["site_wiz_pu_rows"] == units

        _confirm(at, **api)

    assert at.session_state["site_wiz_step"] == 4
    created = [c[0][0]["tag"] for c in api["create_process_unit"].call_args_list]
    assert created == ["T-1", "C-1", "T-1"]  # the clarifier is not made a second time
    assert api["create_site"].call_count == 1
    assert sorted(c[0][1]["name"] for c in api["create_sampling_location"].call_args_list) == ["Inlet", "Outlet"]
    assert not at.exception


def test_a_row_edited_between_attempts_is_sent_as_an_update():
    with _patches():
        at = _review([_unit(0, "Tank", "T-1")], [_point(0, "Inlet", 0)])
        at.run()
        api = _api()
        api["create_sampling_location"].side_effect = APIError(409, "A sampling point with that name exists.")
        _confirm(at, **api)
        assert at.session_state["site_wiz_step"] == 3

        at.session_state["site_wiz_pu_rows"] = [_unit(0, "Tank 1", "T-1")]
        api["create_sampling_location"].side_effect = lambda site, p: {"id": 21}
        _confirm(at, **api)

    assert api["create_process_unit"].call_count == 1
    (unit_id, payload), _ = api["update_process_unit"].call_args
    assert unit_id == 10 and payload["name"] == "Tank 1"
    api["update_site"].assert_not_called()


def test_a_creation_that_got_no_answer_is_recognised_only_when_it_is_the_same_record():
    same = {"id": 55, "tag": "T-1", "name": "Tank", "process_unit_kind_id": 1}
    with _patches():
        at = _review([_unit(0, "Tank", "T-1")], [])
        at.run()
        api = _api()
        api["create_process_unit"].side_effect = APIError(504, "The API took too long to answer. The change may have been saved; check before sending it again.")
        _confirm(at, **api)
        assert at.session_state["site_wiz_step"] == 3

        api["list_process_units"].return_value = [same]
        api["create_process_unit"].side_effect = AssertionError("must not create it a second time")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 4
    assert at.session_state["site_wiz_made"]["unit"][0]["id"] == 55


def test_a_record_that_is_not_the_one_sent_stays_an_ordinary_conflict():
    other = {"id": 55, "tag": "T-1", "name": "Somebody else's tank", "process_unit_kind_id": 1}
    with _patches():
        at = _review([_unit(0, "Tank", "T-1")], [])
        at.run()
        api = _api()
        api["create_process_unit"].side_effect = APIError(504, "The API took too long to answer.")
        _confirm(at, **api)
        api["list_process_units"].return_value = [other]
        api["create_process_unit"].side_effect = APIError(409, "A process unit with that tag exists.")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 3
    assert any("that tag exists" in e.value for e in at.error)
    assert 0 not in at.session_state["site_wiz_made"]["unit"]


def test_going_back_and_forth_between_the_steps_keeps_the_rows():
    with _patches():
        at = AppTest.from_file(PAGE)
        at.session_state["site_wiz_step"] = 1
        at.session_state["site_wiz_pu_rows"] = [_unit(0, "Tank", "T-1")]
        at.run()
        at.button(key="site_wiz_next_1").click().run()
        at.button(key="site_wiz_back_2").click().run()
        assert at.session_state["site_wiz_step"] == 1
    assert at.session_state["site_wiz_pu_rows"] == [_unit(0, "Tank", "T-1")]
