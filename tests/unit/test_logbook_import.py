"""Importing a plant logbook: nothing is lost, repeated or recorded wrongly without saying so."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd
import pytest

from app.api_client import APIError
from app.components.import_workspace.adapter import (
    apply_ui_action,
    evaluate_workspace,
    initial_workspace_state,
    load_workbook_into_state,
    state_to_portable_recipe,
    submit_built_payloads,
)

HEADER = ["Date", "Heure", "Quoi", "Equipement", "Commentaires"]
LOOKUPS: dict[str, list[dict[str, Any]]] = {
    "EventKind": [{"event_kind_id": 2, "name": "Cleaning"}, {"event_kind_id": 3, "name": "Repair"}],
    "Equipment": [{"equipment_id": 1, "identifier": "R240"}, {"equipment_id": 2, "identifier": "R250"}],
    "Site": [{"site_id": 9, "name": "Pilot"}],
    "ProcessUnit": [{"id": 4, "name": "Clarifier", "site_id": 9}],
    "DataAcquisitionSystem": [{"das_id": 6, "name": "PLC"}],
    "SignalInterface": [{"signal_interface_id": 7, "name": "IQ net"}],
    "Campaign": [{"campaign_id": 8, "name": "Routine"}],
}


class FakeApi:
    """Events as the API keeps them: one per kind, target and start."""

    def __init__(self, fail_notes: tuple[str, ...] = (), down_after: int | None = None) -> None:
        self.events: list[dict[str, Any]] = []
        self.fail_notes = fail_notes
        self.down_after = down_after
        self.updates: list[tuple[int, dict[str, Any]]] = []

    @staticmethod
    def _key(e: dict[str, Any]) -> tuple[Any, ...]:
        arcs = tuple((k, v) for k, v in sorted(e.items()) if k.endswith("_id") and k not in ("event_id", "performed_by_person_id") and v)
        return arcs, dt.datetime.fromisoformat(str(e["start_datetime"]).replace("Z", "+00:00"))

    def create_event(self, data: dict[str, Any]) -> dict[str, Any]:
        if self.down_after is not None and len(self.events) >= self.down_after:
            raise APIError(503, "Cannot reach API")
        if data.get("notes") in self.fail_notes:
            raise APIError(422, "refused")
        if any(self._key(e) == self._key(data) for e in self.events):
            raise APIError(409, "This event is already recorded")
        self.events.append({"event_id": len(self.events) + 1, **data})
        return self.events[-1]

    def list_events(self, **filters: Any) -> list[dict[str, Any]]:
        return [e for e in self.events if all(e.get(k) == v for k, v in filters.items())]

    def update_event(self, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
        self.updates.append((event_id, data))
        event = next(e for e in self.events if e["event_id"] == event_id)
        event.update(data)
        return event


def _state(**over: Any) -> dict[str, Any]:
    s = initial_workspace_state(target_kind="event")
    s["active_sheet"] = "General"
    for op, params in (
        ("combine_datetime", {"date_col": "Date", "time_col": "Heure", "target": "t"}),
        ("parse_datetime", {"col": "t", "target": "t_utc", "timezone": "UTC"}),
    ):
        s = apply_ui_action(s, {"type": "add_step", "op": op, "params": params})
    for src, key in (
        ("t_utc", "start_datetime"),
        ("Quoi", "event_kind_id"),
        ("Equipement", "equipment_id"),
        ("Commentaires", "notes"),
    ):
        s = apply_ui_action(s, {"type": "connect", "source_col": src, "target_key": f"event.{key}"})
    return {**s, **over}


def _grid(*rows: list[Any], header: list[str] | None = None) -> pd.DataFrame:
    return pd.DataFrame([header or HEADER, *rows], dtype=object)


def _run(state: dict[str, Any], *rows: list[Any]):
    return evaluate_workspace(state, grids={"General": _grid(*rows)}, lookups=LOOKUPS)


ROW1 = ["2025-03-03", "09:00", "Cleaning", "R240", "nettoyage"]
ROW2 = ["2025-03-10", "09:15", "Cleaning", "R240", "nettoyage"]
ROW3 = ["2025-03-17", "09:00", "Cleaning", "R250", "ajout"]


def _import(api: FakeApi, state: dict[str, Any], *rows: list[Any]):
    _, built, diff = _run(state, *rows)
    assert built is not None
    summary = submit_built_payloads("event", built, diff, api=api)
    state["committed_ledger"].update(summary.ledger_updates)
    return summary


def test_a_growing_logbook_can_be_uploaded_every_week():
    api, state = FakeApi(), _state()
    assert _import(api, state, ROW1, ROW2).submitted == 2
    second = _import(api, state, ROW1, ROW2, ROW3)
    assert (second.submitted, second.skipped, second.failures) == (1, 2, [])
    assert len(api.events) == 3
    third = _import(api, state, ROW1, ROW2, ROW3)
    assert (third.submitted, third.skipped) == (0, 3)


def test_reupload_without_a_saved_workbook_recognizes_recorded_events():
    api = FakeApi()
    _import(api, _state(), ROW1, ROW2)
    again = _import(api, _state(), ROW1, ROW2, ROW3)
    assert (again.submitted, again.skipped, again.failures) == (1, 2, [])
    assert len(api.events) == 3


def test_a_corrected_note_updates_the_recorded_event():
    api, state = FakeApi(), _state()
    _import(api, state, ROW1)
    done = _import(api, state, [*ROW1[:4], "corrected"])
    assert (done.updated, done.failures) == (1, [])
    assert [e["notes"] for e in api.events] == ["corrected"]


def test_an_event_recorded_elsewhere_with_another_note_is_reported_not_overwritten():
    api = FakeApi()
    _import(api, _state(), ROW1)
    clash = _import(api, _state(), [*ROW1[:4], "something else"])
    assert clash.submitted == clash.updated == 0
    assert len(clash.failures) == 1 and not clash.ledger_updates
    assert api.events[0]["notes"] == "nettoyage"


def test_a_note_removed_from_the_file_is_not_claimed_as_updated():
    api, state = FakeApi(), _state()
    _import(api, state, ROW1)
    done = _import(api, state, [*ROW1[:4], None])
    assert done.updated == 0 and len(done.failures) == 1


def test_one_refused_event_does_not_stop_or_hide_the_others():
    api, state = FakeApi(fail_notes=("bad",)), _state()
    done = _import(api, state, ROW1, [*ROW2[:4], "bad"], ROW3)
    assert done.submitted == 2 and len(done.failures) == 1
    api.fail_notes = ()
    retry = _import(api, state, ROW1, [*ROW2[:4], "bad"], ROW3)
    assert (retry.submitted, retry.skipped) == (1, 2)


def test_losing_the_connection_keeps_what_was_recorded():
    api, state = FakeApi(down_after=1), _state()
    done = _import(api, state, ROW1, ROW2, ROW3)
    assert done.submitted == 1 and len(done.failures) == 2
    api.down_after = None
    assert _import(api, state, ROW1, ROW2, ROW3).submitted == 2


def test_an_unreadable_date_is_an_error_on_its_own_sheet_row():
    surface, built, _ = _run(_state(), ROW1, ["2025-21-29", "17:30", "Repair", "R240", "PLC"], ROW2)
    assert built is not None and len(built.payloads) == 2
    assert surface["accounting"]["errored_rows"] == 1
    assert any("Row 3" in e for e in surface["build_errors"])
    assert [r["status"] for r in surface["preview_rows"]] == ["new", "error", "new"]
    assert [r["sheet_row"] for r in surface["preview_rows"]] == [2, 3, 4]


def test_correcting_the_date_cell_fixes_the_row():
    rows = (ROW1, ["2025-21-29", "17:30", "Repair", "R240", "PLC"])
    state = apply_ui_action(
        _state(),
        {"type": "cell_edit", "sheet": "General", "sheet_row": 3, "part": 0, "col": "Date", "value": "2025-01-29"},
    )
    surface, built, _ = _run(state, *rows)
    assert built is not None and surface["accounting"]["errored_rows"] == 0
    assert built.payloads[1]["start_datetime"].startswith("2025-01-29T17:30")


def test_edits_stay_on_their_row_and_sheet():
    edit = {"type": "cell_edit", "sheet": "General", "sheet_row": 4, "part": 0, "col": "t_utc", "value": "2025-05-05T05:00Z"}
    state = apply_ui_action(_state(), edit)
    state = apply_ui_action(
        state, {"type": "add_step", "op": "filter", "params": {"col": "Commentaires", "operator": "not_null"}}
    )
    _, built, _ = _run(state, ["2025-03-01", "08:00", "Cleaning", "R240", None], ROW1, ROW2)
    assert built is not None
    assert [p["start_datetime"][:10] for p in built.payloads] == ["2025-03-03", "2025-05-05"]

    state["active_sheet"] = "Other"
    _, other, _ = evaluate_workspace(state, grids={"Other": _grid(ROW1, ROW2, ROW3)}, lookups=LOOKUPS)
    assert other is not None and "2025-05-05" not in str(other.payloads)


def test_a_note_without_a_date_is_an_error_and_an_empty_row_is_not():
    surface, built, _ = _run(_state(), ROW1, [None, None, None, None, "continued"], [None] * 5)
    assert built is not None and len(built.payloads) == 1 and built.ignored_rows == 1
    assert surface["accounting"]["errored_rows"] == 1


def test_two_entries_that_would_be_the_same_event_are_reported():
    surface, _, _ = _run(_state(), ROW1, [*ROW1[:4], "another thing at the same time"])
    assert surface["accounting"]["errored_rows"] == 1
    assert "row 2" in surface["build_errors"][0].lower()


def test_missing_and_unreadable_times_are_disclosed():
    surface, _, _ = _run(_state(), ["2025-03-03", None, "Cleaning", "R240", "x"])
    assert any("no time" in w for w in surface["build_warnings"])


def test_an_entry_without_an_end_is_a_moment_not_an_ongoing_event():
    _, built, _ = _run(_state(), ROW1)
    assert built is not None and built.payloads[0]["is_instantaneous"] is True


@pytest.mark.parametrize(
    ("field", "label", "expected"),
    [
        ("site_id", "Pilot", 9),
        ("process_unit_id", "Clarifier", 4),
        ("data_acquisition_system_id", "PLC", 6),
        ("signal_interface_id", "IQ net", 7),
        ("campaign_id", "Routine", 8),
    ],
)
def test_every_kind_of_target_can_be_chosen(field: str, label: str, expected: int):
    state = _state()
    state["mapping"].pop("event.equipment_id")
    state = apply_ui_action(state, {"type": "set_constant", "target_key": f"event.{field}", "value": label})
    surface, built, _ = _run(state, ROW1)
    options = next(f for f in surface["target_fields"] if f["key"] == f"event.{field}")["options"]
    assert label in options
    assert built is not None and built.payloads[0][field] == expected


def test_the_row_target_wins_over_the_default_target():
    state = apply_ui_action(_state(), {"type": "set_constant", "target_key": "event.site_id", "value": "Pilot"})
    _, built, _ = _run(state, ROW1, [*ROW2[:3], None, "whole plant"])
    assert built is not None and not built.row_errors
    assert built.payloads[0]["equipment_id"] == 1 and "site_id" not in built.payloads[0]
    assert built.payloads[1]["site_id"] == 9


def test_a_name_shared_by_two_things_is_not_guessed():
    lookups = {**LOOKUPS, "Equipment": [*LOOKUPS["Equipment"], {"equipment_id": 5, "identifier": "R240"}]}
    surface, _, _ = evaluate_workspace(_state(), grids={"General": _grid(ROW1)}, lookups=lookups)
    assert [u["raw_value"] for u in surface["unresolved_entities"]] == ["R240"]
    labels = [o["label"] for o in surface["unresolved_entities"][0]["options"]]
    assert len(set(labels)) == len(labels)


def test_a_long_logbook_is_imported_to_its_last_row():
    start = dt.datetime(2020, 1, 1)
    rows = [
        [(start + dt.timedelta(days=i)).strftime("%Y-%m-%d"), "09:00", "Cleaning", "R240", f"n{i}"] for i in range(2100)
    ]
    _, built, _ = _run(_state(), *rows)
    assert built is not None and len(built.payloads) == 2100


def test_a_missing_column_is_explained_instead_of_crashing():
    surface, built, _ = evaluate_workspace(
        _state(), grids={"General": _grid(["a", "b"], header=["X", "Y"])}, lookups=LOOKUPS
    )
    assert built is None and surface["preview_columns"][:2] == ["X", "Y"]
    assert "Date" in surface["build_errors"][0]


def test_sheets_without_the_columns_are_skipped_and_named():
    state = _state(mode="multitab")
    surface, built, _ = evaluate_workspace(
        state,
        grids={"General": _grid(ROW1), "Autre": _grid(ROW3), "Notes": _grid(["a", "b"], header=["X", "Y"])},
        lookups=LOOKUPS,
    )
    assert built is not None and len(built.payloads) == 2
    assert any("Notes" in w for w in surface["build_warnings"])
    assert {s["name"]: s["matched"] for s in surface["sheets"]} == {"General": True, "Autre": True, "Notes": False}


def test_a_two_row_header_survives_saving_the_workbook():
    state = apply_ui_action(_state(), {"type": "set_rows", "header_row": 7, "header_end_row": 8, "data_start_row": 9})
    recipe = state_to_portable_recipe(state)
    loaded = load_workbook_into_state({"name": "w", "target_kind": "event", "recipe_json": recipe, "config_json": {}})
    assert (loaded["header_row"], loaded["header_end_row"], loaded["data_start_row"]) == (7, 8, 9)


def test_year_first_dates_are_never_read_day_first():
    _, built, _ = _run(_state(), ["2025-03-04", "09:00", "Cleaning", "R240", "x"])
    assert built is not None and built.payloads[0]["start_datetime"].startswith("2025-03-04")
    surface, built, _ = _run(_state(), ["2025-13-04", "09:00", "Cleaning", "R240", "x"])
    assert built is not None and not built.payloads and surface["accounting"]["errored_rows"] == 1


@pytest.mark.parametrize(("dayfirst", "expected"), [("", "2025-04-03"), ("false", "2025-03-04")])
def test_a_date_readable_two_ways_is_disclosed_and_can_be_switched(dayfirst: str, expected: str):
    state = _state()
    state["steps"][0]["params"]["dayfirst"] = dayfirst
    surface, built, _ = _run(state, ["03/04/2025", "09:00", "Cleaning", "R240", "x"])
    assert built is not None and built.payloads[0]["start_datetime"].startswith(expected)
    assert any("read two ways" in w for w in surface["build_warnings"])


def test_failures_name_the_row_of_the_file():
    state = apply_ui_action(
        _state(), {"type": "add_step", "op": "filter", "params": {"col": "Commentaires", "operator": "not_null"}}
    )
    done = _import(FakeApi(fail_notes=("bad",)), state, [*ROW1[:4], None], [*ROW2[:4], "bad"])
    assert done.failures == ["[General] Row 3: refused"] and done.failed_rows == {("General", 3)}


class FakeCalibrationApi(FakeApi):
    def __init__(self) -> None:
        super().__init__()
        self.readings: dict[int, list[dict[str, Any]]] = {}

    def record_event(self, data: dict[str, Any]) -> dict[str, Any]:
        event = self.create_event(data["event"])
        self.readings[event["event_id"]] = data["readings"]
        return event

    def update_event_record(self, event_id: int, data: dict[str, Any]) -> None:
        self.update_event(event_id, data["event"] or {})
        self.readings[event_id] = data["readings"]

    def get_event_readings(self, event_id: int) -> list[dict[str, Any]]:
        return self.readings[event_id]

    def get_event_curves(self, event_id: int) -> list[dict[str, Any]]:
        return []


def _calibration(api: FakeApi, state: dict[str, Any], *rows: list[Any]):
    header = ["Date", "Before", "After"]
    surface, built, diff = evaluate_workspace(
        state,
        grids={"R240": _grid(*rows, header=header)},
        lookups={**LOOKUPS, "Channel": [{"channel_id": 3, "tag": "TSS"}]},
    )
    assert built is not None
    done = submit_built_payloads("calibration", built, diff, api=api)
    state["committed_ledger"].update(done.ledger_updates)
    return surface, done


def test_calibrations_can_be_uploaded_again_added_to_and_corrected():
    state = initial_workspace_state(target_kind="calibration")
    state = apply_ui_action(
        state, {"type": "add_step", "op": "parse_datetime", "params": {"col": "Date", "target": "t", "timezone": "UTC"}}
    )
    for col, key in (("t", "event.start_datetime"), ("Before", "reading.as_found_value"), ("After", "reading.as_left_value")):
        state = apply_ui_action(state, {"type": "connect", "source_col": col, "target_key": key})
    for key, val in (("event.event_kind_id", "Cleaning"), ("event.equipment_id", "R240"), ("reading.channel_id", "TSS")):
        state = apply_ui_action(state, {"type": "set_constant", "target_key": key, "value": val})

    api = FakeCalibrationApi()
    first, second = ["2025-03-03 09:00", 10.0, 11.0], ["2025-03-10 09:00", 12.0, 11.5]
    assert _calibration(api, state, first)[1].submitted == 1
    _, done = _calibration(api, state, first, second)
    assert (done.submitted, done.skipped, done.failures) == (1, 1, [])
    _, done = _calibration(api, state, first, [second[0], 12.0, 11.0])
    assert (done.updated, done.skipped, done.failures) == (1, 1, [])
    assert api.readings[2][0]["as_left_value"] == 11.0 and len(api.events) == 2

    surface, done = _calibration(api, state, first, ["not a date", 9.0, 9.5])
    assert surface["accounting"]["errored_rows"] == 1 and "Row 3" in surface["build_errors"][0]


def _mapped(**over: Any) -> dict[str, Any]:
    """The fields connected straight to the columns, with no step for the date."""
    s = initial_workspace_state(target_kind="event")
    s["active_sheet"] = "General"
    s["mapping"] = {
        "event.start_datetime": "Date",
        "event.event_kind_id": "Quoi",
        "event.equipment_id": "Equipement",
        "event.notes": "Commentaires",
    }
    s.update(over)
    return s


def _starts(built: Any) -> list[str]:
    return [p["start_datetime"] for p in built.payloads]


def test_times_are_read_in_the_timezone_of_the_file():
    row = ["2026-03-16 09:05", None, "Cleaning", "R240", "x"]
    surface, built, _ = _run(_mapped(), row)
    assert surface["timezone"] == "America/Toronto"
    assert _starts(built) == ["2026-03-16T13:05:00Z"]
    state = apply_ui_action(_mapped(), {"type": "set_dates", "timezone": "Europe/Paris"})
    assert _starts(_run(state, row)[1]) == ["2026-03-16T08:05:00Z"]
    assert apply_ui_action(state, {"type": "set_dates", "timezone": "Quebec City"})["timezone"] == "Europe/Paris"


def test_a_time_that_states_its_zone_keeps_it():
    _, built, _ = _run(_mapped(), ["2026-03-16T09:05:00Z", None, "Cleaning", "R240", "x"])
    assert _starts(built) == ["2026-03-16T09:05:00Z"]


def test_joining_the_time_column_keeps_local_time_and_leaves_the_preview_alone():
    rows = [["2026-03-02", "09:00", "Cleaning", "R240", "x"], ["2026-03-16", "09:05", "Cleaning", "R240", "y"]]
    surface, _, _ = _run(_mapped(), *rows)
    hint = surface["separate_time"]
    assert (hint["date_col"], hint["time_col"]) == ("Date", "Heure")
    state = apply_ui_action(_mapped(), {"type": "join_time", **hint})
    surface, built, _ = _run(state, *rows)
    assert surface["separate_time"] is None
    assert _starts(built) == ["2026-03-02T14:00:00Z", "2026-03-16T13:05:00Z"]
    assert surface["preview_columns"] == [*HEADER, "Date + Heure"]


def test_day_or_month_first_is_one_setting_for_the_file():
    row = ["03/04/2026 09:00", None, "Cleaning", "R240", "x"]
    assert _starts(_run(_mapped(), row)[1]) == ["2026-04-03T13:00:00Z"]
    state = apply_ui_action(_mapped(), {"type": "set_dates", "dayfirst": "false"})
    assert _starts(_run(state, row)[1]) == ["2026-03-04T14:00:00Z"]


def test_a_fixed_date_is_local_too_and_an_unreadable_one_is_an_error():
    state = _mapped()
    del state["mapping"]["event.start_datetime"]
    state["constants"] = {"event.start_datetime": "2026-03-16 09:05"}
    row = [None, None, "Cleaning", "R240", "x"]
    assert _starts(_run(state, row)[1]) == ["2026-03-16T13:05:00Z"]
    state["constants"] = {"event.start_datetime": "last Monday-ish"}
    assert any("last Monday-ish" in e for e in _run(state, row)[0]["build_errors"])


def test_an_hour_that_does_not_exist_is_reported_on_its_row():
    surface, built, _ = _run(_mapped(), ["2026-03-08 02:30", None, "Cleaning", "R240", "x"])
    assert built is not None and not built.payloads
    assert "Row 2" in surface["build_errors"][0]


def test_dates_read_day_first_leave_year_first_ones_alone():
    rows = [["03/04/2026 09:00", None, "Cleaning", "R240", "x"], ["2026/03/04 09:00", None, "Cleaning", "R240", "y"]]
    assert _starts(_run(_mapped(), *rows)[1]) == ["2026-04-03T13:00:00Z", "2026-03-04T14:00:00Z"]


def test_a_recipe_remembers_how_to_read_the_dates():
    recipe = state_to_portable_recipe(_mapped(timezone="Europe/Paris", dayfirst=False))
    loaded = load_workbook_into_state({"name": "w", "target_kind": "event", "recipe_json": recipe})
    assert (loaded["timezone"], loaded["dayfirst"]) == ("Europe/Paris", False)
    with pytest.raises(ValueError, match="Unknown timezone"):
        state_to_portable_recipe(_mapped(timezone="Mars/Base"))


def test_each_sheet_keeps_its_own_layout():
    state = _mapped(header_row=3, data_start_row=4)
    other = apply_ui_action(state, {"type": "select_sheet", "sheet": "Notes"})
    grids = {"General": _grid(ROW1), "Notes": pd.DataFrame([["Jour", "Texte"], ["2026-03-02", "rien"]])}
    surface, _, _ = evaluate_workspace(other, grids=grids, lookups=LOOKUPS)
    assert surface["layout_misfit"]
    other = apply_ui_action(other, {"type": "reset_sheet"})
    assert (other["header_row"], other["mapping"]) == (1, {})
    assert not evaluate_workspace(other, grids=grids, lookups=LOOKUPS)[0]["layout_misfit"]
    back = apply_ui_action(other, {"type": "select_sheet", "sheet": "General"})
    assert (back["header_row"], back["mapping"]) == (3, state["mapping"])


@pytest.mark.parametrize(
    ("text", "offered"),
    [("Marc Lavoie", True), ("Jean-Marc O'Neil", True), ("M.L.", False), ("R.G. + M.", False), ("Marc", False)],
)
def test_a_person_is_only_created_from_a_full_name(text: str, offered: bool):
    state = _mapped()
    state["mapping"]["event.performed_by_person_id"] = "Commentaires"
    surface, _, _ = _run(state, ["2026-03-02 09:00", None, "Cleaning", "R240", text])
    assert [u["can_create"] for u in surface["unresolved_entities"]] == [offered]


def test_nothing_is_offered_that_the_account_may_not_create():
    surface, _, _ = evaluate_workspace(
        _mapped(),
        grids={"General": _grid(["2026-03-02 09:00", None, "graissage", "R240", "x"])},
        lookups=LOOKUPS,
        may_create=lambda table: table != "EventKind",
    )
    assert [u["can_create"] for u in surface["unresolved_entities"]] == [False]
