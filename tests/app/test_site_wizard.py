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
  step 2   — a pasted unit label resolves to its row, other text is reported; the grid is
             drawn from what the rows hold, so a renamed unit keeps its points
  step 3   — a failed row leaves the rest created, and a second attempt
             continues from what exists
  step 3   — a creation that got no answer is looked for, adopted only when it
             is the record sent, and brought up to date with later edits
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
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
    calls = {
        "create_site": MagicMock(return_value={"id": 1, "name": "Test Site"}),
        "create_process_unit": MagicMock(side_effect=lambda p: {"id": 10 + len(calls["create_process_unit"].mock_calls) - 1, **p}),
        "create_sampling_location": MagicMock(side_effect=lambda site, p: {"id": 20 + len(calls["create_sampling_location"].mock_calls) - 1}),
        "update_site": MagicMock(),
        "update_process_unit": MagicMock(),
        "update_sampling_location": MagicMock(),
        "list_process_units": MagicMock(return_value=[]),
        "list_site_sampling_locations": MagicMock(return_value=[]),
        "list_sites": MagicMock(return_value=[]),
        "list_watersheds": MagicMock(return_value=[{"watershed_id": 1, "name": "Watershed A"}]),
        "create_watershed": MagicMock(return_value={"watershed_id": 5}),
        "update_watershed": MagicMock(),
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
    assert any("its process unit was removed" in w.value for w in at.warning)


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


# ---------------------------------------------------------------------------
# Choosing a unit by pasting its label into the sampling-location grid
# ---------------------------------------------------------------------------

_TANKS = [_unit(0, "Tank", "T-1"), _unit(1, "Tank", "T-2"), _unit(2, "Mixer", "M-1")]


def _sampling_step(typed: str | None, units: list[dict] = _TANKS) -> AppTest:
    """The sampling-location step with one point whose unit cell holds ``typed``, as the grid returns it."""
    edited = pd.DataFrame([{"Name": "Inlet", "Description": None, "Process Unit": typed}]).astype(object)
    at = AppTest.from_file(PAGE)
    at.session_state["site_wiz_step"] = 2
    at.session_state["site_wiz_pu_rows"] = units
    with _patches(), patch("streamlit.data_editor", return_value=edited):
        at.run()
        at.button(key="site_wiz_next_2").click().run()
    return at


@pytest.mark.parametrize(
    ("typed", "unit"),
    [
        ("1. Tank (T-1)", 0),
        ("2. Tank (T-2)", 1),
        ("3. Mixer (M-1)", 2),
    ],
)
def test_pasted_text_that_is_a_listed_unit_chooses_that_row(typed, unit):
    at = _sampling_step(typed)
    assert at.session_state["site_wiz_sl_rows"][0]["Process Unit"] == unit
    assert at.session_state["site_wiz_step"] == 3
    assert not at.error


def test_text_that_is_not_a_listed_unit_is_reported_and_stops_the_step():
    typed, words = "Reactor", "is not one of this site's process units"
    at = _sampling_step(typed)
    assert at.session_state["site_wiz_step"] == 2
    assert any(words in e.value and typed in e.value for e in at.error)
    assert any(words in w.value for w in at.warning)
    assert at.session_state["site_wiz_sl_rows"][0]["Process Unit"] == typed  # kept as typed, not emptied


def test_the_unit_column_is_drawn_from_the_rows_so_a_renamed_unit_keeps_its_points():
    # The kept value is the unit's row, so the grid is drawn with the unit's current label.
    at = AppTest.from_file(PAGE)
    at.session_state["site_wiz_step"] = 2
    at.session_state["site_wiz_pu_rows"] = [_unit(5, "Renamed tank", "T-1"), _unit(6, "Other", "O-1")]
    at.session_state["site_wiz_sl_rows"] = [_point(0, "Inlet", 6), _point(1, "Gone", 9), _point(2, "Bare", None)]
    with _patches():
        at.run()
    seed = at.session_state["site_wiz_sl_seed"]
    shown = list(seed["Process Unit"])
    assert shown[:2] == ["2. Other (O-1)", "(removed process unit)"] and pd.isna(shown[2])
    assert [r["Process Unit"] for r in at.session_state["site_wiz_sl_rows"]] == [6, "(removed process unit)", None]


# ---------------------------------------------------------------------------
# A creation that got no answer
# ---------------------------------------------------------------------------

NO_ANSWER = "The API took too long to answer. The change may have been saved; check before sending it again."

_SITE_STATE = {
    "site_wiz_ws_mode": "Create new",
    "site_wiz_ws_new_name": "Basin",
    "site_wiz_ws_new_surface_area": 12.34,
}


def _lost_review(**state) -> AppTest:
    at = _review([_unit(0, "Tank", "T-1")], [_point(0, "Inlet", 0)])
    for key, value in {**_SITE_STATE, **state}.items():
        at.session_state[key] = value
    return at


# What each kind is, and how the entry is changed between two attempts.
_KINDS = {
    "watershed": ("create_watershed", "update_watershed", "list_watersheds", "watershed_id"),
    "site": ("create_site", "update_site", "list_sites", "id"),
    "unit": ("create_process_unit", "update_process_unit", "list_process_units", "id"),
    "point": ("create_sampling_location", "update_sampling_location", "list_site_sampling_locations", "id"),
}


def _change(at: AppTest, kind: str) -> dict:
    """Edit the entry of ``kind``; return the field it changed and its new value."""
    if kind == "watershed":
        at.session_state["site_wiz_ws_new_description"] = "after"
        return {"description": "after"}
    if kind == "site":
        at.session_state["site_wiz_s0_description"] = "after"
        return {"description": "after"}
    if kind == "unit":
        at.session_state["site_wiz_pu_rows"] = [_unit(0, "Tank after", "T-1")]
        return {"name": "Tank after"}
    at.session_state["site_wiz_sl_rows"] = [{**_point(0, "Inlet", 0), "Description": "after"}]
    return {"description": "after"}


def _sent(api: dict, kind: str) -> dict:
    """The payload the first attempt sent for ``kind``."""
    args = api[_KINDS[kind][0]].call_args[0]
    return args[-1]


@pytest.mark.parametrize("kind", list(_KINDS))
def test_a_record_whose_answer_was_lost_is_adopted_and_brought_up_to_date(kind):
    create, update, listing, id_field = _KINDS[kind]
    with _patches():
        at = _lost_review()
        at.run()
        api = _api()
        api[create].side_effect = APIError(504, NO_ANSWER)
        _confirm(at, **api)
        assert at.session_state["site_wiz_step"] == 3
        assert any("may have been saved" in e.value and "Confirm again" in e.value for e in at.error)

        sent = _sent(api, kind)
        changed = _change(at, kind)
        stored = {id_field: 77, **sent}
        api[listing].return_value = [stored]
        api[create].side_effect = AssertionError("the record exists; it must not be created again")
        _confirm(at, **api)

    assert at.session_state["site_wiz_step"] == 4, [e.value for e in at.error]
    (record_id, payload), _ = api[update].call_args
    assert record_id == 77
    assert all(payload[field] == value for field, value in changed.items())
    assert at.session_state["site_wiz_made"][kind][0]["id"] == 77


@pytest.mark.parametrize("kind", list(_KINDS))
def test_a_record_that_is_not_the_one_sent_is_not_adopted(kind):
    create, _update, listing, id_field = _KINDS[kind]
    with _patches():
        at = _lost_review()
        at.run()
        api = _api()
        api[create].side_effect = APIError(504, NO_ANSWER)
        _confirm(at, **api)
        sent = _sent(api, kind)
        other = {"watershed": {"surface_area": 99.0}, "site": {"watershed_id": 41}, "unit": {"name": "Somebody else's"}, "point": {"description": "other"}}[kind]
        api[listing].return_value = [{id_field: 77, **sent, **other}]
        api[create].side_effect = APIError(409, "That name already exists.")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 3
    assert any("already exists" in e.value for e in at.error)
    assert not at.session_state["site_wiz_made"][kind]


def test_a_watershed_with_a_decimal_area_is_recognised_although_the_database_keeps_it_in_single_precision():
    with _patches():
        at = _lost_review()
        at.run()
        api = _api()
        api["create_watershed"].side_effect = APIError(504, NO_ANSWER)
        _confirm(at, **api)
        sent = _sent(api, "watershed")
        assert sent["surface_area"] == 12.34
        stored = {**sent, "watershed_id": 77, "surface_area": float(np.float32(12.34))}
        assert stored["surface_area"] != 12.34
        api["list_watersheds"].return_value = [stored]
        api["create_watershed"].side_effect = AssertionError("the record exists; it must not be created again")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 4
    api["update_watershed"].assert_not_called()


def test_a_failed_look_for_the_record_keeps_the_doubt_for_the_next_attempt():
    with _patches():
        at = _lost_review()
        at.run()
        api = _api()
        api["create_process_unit"].side_effect = APIError(504, NO_ANSWER)
        _confirm(at, **api)
        sent = _sent(api, "unit")

        api["list_process_units"].side_effect = APIError(503, "The database is not reachable")
        _confirm(at, **api)
        assert at.session_state["site_wiz_step"] == 3
        assert any("may have been saved" in e.value for e in at.error)
        assert api["create_process_unit"].call_count == 1

        api["list_process_units"].side_effect = None
        api["list_process_units"].return_value = [{**sent, "id": 77}]
        api["create_process_unit"].side_effect = AssertionError("the record exists; it must not be created again")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 4


def test_swapping_the_tags_of_two_created_units_says_to_use_a_temporary_tag():
    with _patches():
        at = _review([_unit(0, "A", "T-1"), _unit(1, "B", "T-2")], [_point(0, "Inlet", 0)])
        at.run()
        api = _api()
        api["create_sampling_location"].side_effect = APIError(409, "A sampling point with that name exists.")
        _confirm(at, **api)
        assert at.session_state["site_wiz_step"] == 3

        at.session_state["site_wiz_pu_rows"] = [_unit(0, "A", "T-2"), _unit(1, "B", "T-1")]
        api["update_process_unit"].side_effect = APIError(409, "A process unit with that tag already exists at this site.")
        _confirm(at, **api)
    assert at.session_state["site_wiz_step"] == 3
    assert any("temporary tag" in e.value and "already exists" in e.value for e in at.error)
