"""Equipment Report: calibration readings, adjustment and link to the calibration page."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "equipment_story.py")

_EQUIPMENT = [{"equipment_id": 3, "identifier": "NH4-A"}, {"equipment_id": 2, "identifier": "TEST_NH4-Meter-01"}]
_STORY = {
    "equipment": {"equipment_id": 3, "identifier": "NH4-A", "is_active": True},
    "campaigns": [],
    "location_history": [],
    "events": [
        {"id": 10, "kind": "Calibration", "start": "2026-03-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 11, "kind": "Calibration", "start": "2026-02-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 12, "kind": "Calibration", "start": "2026-01-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 13, "kind": "Validation", "start": "2025-12-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 15, "kind": "Calibration", "start": "2025-10-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 16, "kind": "Calibration", "start": "2025-09-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 17, "kind": "Calibration", "start": "2025-08-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
        {"id": 14, "kind": "Cleaning", "start": "2025-11-01T00:00:00", "end": None,
         "instantaneous": True, "notes": None},
    ],
    "streams": [{"stream_id": 25, "parameter_name": "NH4", "unit_name": "mg/L",
                 "channel_kind": "Value", "point_count": 5}],
    "annotations": [],
}
_REF = {"value": 10.0, "unit_name": "mg/L", "sample_kind_name": "Standard",
        "sample_identifier": "LOT-77", "procedure_name": None}


def _reading(found, left, raw=None):
    return {"as_found_value": found, "as_left_value": left, "raw_signal": raw,
            "raw_signal_unit_name": "mV" if raw is not None else None, "reference": _REF}


def _with_kind(events):
    kinds = {13: "Validation", 14: "Cleaning"}
    return [
        {"event_kind_name": kinds.get(e["event_id"], "Calibration"),
         "start_datetime": "2026-01-01T00:00:00", **e}
        for e in events
    ]


_HISTORY = {
    "channel_id": 25, "unit_name": "mg/L",
    "events": _with_kind([
        {"event_id": 10, "readings": [_reading(9.0, 10.0, 120.0)],
         "curve": {"coefficients": [{"power": 1, "value": 1.05}, {"power": 0, "value": -0.2}]}},
        {"event_id": 11, "readings": [_reading(9.0, 10.0), _reading(19.0, 20.0)], "curve": None},
        {"event_id": 12, "readings": [_reading(10.0, 10.0)], "curve": None},
        {"event_id": 15, "readings": [_reading(9.0, 10.0)],
         "curve": {"coefficients": [{"power": 0, "value": 1.0}, {"power": 1, "value": 2.0},
                                    {"power": 2, "value": 3.0}]}},
        {"event_id": 13, "event_kind_name": "Validation", "curve": None,
         "readings": [{**_reading(9.5, None), "reference": {**_REF, "analysis_equipment_id": 2,
                                                            "sample_kind_name": None,
                                                            "sample_identifier": None}}]},
        {"event_id": 14, "event_kind_name": "Cleaning", "curve": None,
         "readings": [{**_reading(9.281, 9.0), "reference": None}]},
        {"event_id": 16, "readings": [_reading(9.0, None)], "curve": None},
        {"event_id": 17, "readings": [_reading(9.0, None)], "curve": {"coefficients": [{"power": 0, "value": 0.4}]}},
    ]),
}


def _run(seed=None):
    at = AppTest.from_file(PAGE)
    for k, v in (seed or {}).items():
        at.session_state[k] = v
    with (
        patch("app.api_client.list_equipment_lookup", return_value=_EQUIPMENT),
        patch("app.api_client.get_equipment_story", return_value=_STORY),
        patch("app.api_client.get_channel_calibration_history", return_value=_HISTORY),
        patch("streamlit.switch_page") as switch,
    ):
        at.run()
        return at, switch


def _text(at) -> str:
    return " ".join(m.value for m in at.markdown)


def test_calibration_shows_readings_and_reported_curve():
    at, _ = _run()
    blob = _text(at)
    assert "reference 10 mg/L (Standard, LOT-77)" in blob
    assert "as found 9 mg/L" in blob and "as left 10 mg/L" in blob
    assert "raw signal 120 mV" in blob
    assert "reported: offset -0.2, gain 1.05" in blob


def test_estimated_adjustment_from_readings():
    at, _ = _run()
    assert "estimated from readings: offset 1, gain 1" in _text(at)


def test_unadjusted_calibration_says_no_adjustment():
    at, _ = _run()
    assert "no adjustment" in _text(at)


def test_link_sets_selection_and_switches_page():
    at = AppTest.from_file(PAGE)
    with (
        patch("app.api_client.list_equipment_lookup", return_value=_EQUIPMENT),
        patch("app.api_client.get_equipment_story", return_value=_STORY),
        patch("app.api_client.get_channel_calibration_history", return_value=_HISTORY),
        patch("streamlit.switch_page") as switch,
    ):
        at.run()
        at.button(key="calfoul_10_25").click().run()
    assert at.session_state["calibration_page_equipment_id"] == 3
    assert at.session_state["calibration_page_channel_id"] == 25
    switch.assert_called_with("pages/calibration_fouling.py")


def test_meter_validation_names_the_meter_and_omits_as_left():
    at, _ = _run()
    line = next(m.value for m in at.markdown if "in-situ meter" in m.value)
    assert "in-situ meter TEST_NH4-Meter-01" in line
    assert "as left" not in line


def test_cleaning_shows_signed_effect_without_reference():
    at, _ = _run()
    blob = _text(at)
    assert "fouling bias (before − after): +0.281 mg/L (read high)" in blob
    assert "no reference" not in blob


def test_higher_degree_curve_is_a_polynomial():
    at, _ = _run()
    assert "reported: 1 + 2·x + 3·x²" in _text(at)


def test_a_calibration_without_as_left_or_curve_is_not_called_unadjusted():
    at, _ = _run()
    assert "**Adjustment:** no as-left recorded" in _text(at)


def test_an_offset_only_curve_reads_with_gain_one():
    at, _ = _run()
    assert "reported: offset 0.4, gain 1" in _text(at)


def test_a_validation_without_as_left_has_no_adjustment():
    at, _ = _run()
    assert "**Adjustment:** no adjustment" in _text(at)


def test_a_failed_history_is_reported_once():
    from app.api_client import APIError

    at = AppTest.from_file(PAGE)
    with (
        patch("app.api_client.list_equipment_lookup", return_value=_EQUIPMENT),
        patch("app.api_client.get_equipment_story", return_value=_STORY),
        patch("app.api_client.get_channel_calibration_history", side_effect=APIError(500, "down")),
    ):
        at.run()
    assert not at.exception
    assert sum("could not be loaded" in c.value for c in at.caption) == 1
