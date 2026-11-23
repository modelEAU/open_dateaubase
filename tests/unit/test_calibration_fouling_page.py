"""Calibration & Fouling page: every plot renders from the history, and other pages can preselect."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "calibration_fouling.py")

EQUIPMENT = [
    {"equipment_id": 3, "identifier": "NH4-A"},
    {"equipment_id": 4, "identifier": "NH4-B"},
]
CHANNELS = {
    3: [{"channel_id": 25, "tag_name": "NH4-A/Ammonium", "parameter_id": 11}],
    4: [
        {"channel_id": 26, "tag_name": "NH4-B/Ammonium", "parameter_id": 11},
        {"channel_id": 27, "tag_name": "NH4-B/Temp", "parameter_id": 12},
    ],
}


def _reading(found, left=None, reference=None):
    return {
        "as_found_value": found,
        "as_left_value": left,
        "reference": None if reference is None else {"value": reference},
    }


def _event(event_id, kind, when, readings, curve=None):
    return {
        "event_id": event_id, "event_kind_name": kind, "start_datetime": when,
        "readings": readings, "curve": curve,
    }


HISTORY = {
    "channel_id": 25,
    "unit_name": "mg/L",
    "events": [
        _event(1, "Cleaning", "2026-01-01T09:00:00", [_reading(5.0, 4.0)]),
        _event(2, "Cleaning", "2026-01-11T09:00:00", [_reading(7.0, 4.5)]),
        _event(3, "Cleaning", "2026-01-31T09:00:00", [_reading(9.0, 4.0)]),
        _event(4, "Calibration", "2026-02-01T09:00:00", [_reading(10.5, 10.0, 10.0)],
               {"coefficients": [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.0}]}),
        _event(5, "Validation", "2026-03-01T09:00:00", [_reading(16.3, None, 16.0)]),
    ],
}


def _run(session=None):
    charts = []

    def record(**kwargs):
        charts.append(kwargs)

    def channels(equipment_id=None, parameter_id=None, **_):
        if equipment_id is not None:
            return {"items": CHANNELS[equipment_id]}
        return {"items": [c for cs in CHANNELS.values() for c in cs if c["parameter_id"] == parameter_id]}

    with ExitStack() as stack:
        stack.enter_context(patch("app.api_client.list_equipment_lookup", return_value=EQUIPMENT))
        stack.enter_context(patch("app.api_client.list_channels", side_effect=channels))
        stack.enter_context(
            patch("app.api_client.get_channel_calibration_history", return_value=HISTORY)
        )
        stack.enter_context(patch("streamlit_echarts.st_echarts", side_effect=record))
        at = AppTest.from_file(PAGE, default_timeout=15)
        for key, value in (session or {}).items():
            at.session_state[key] = value
        at.run()
    return at, charts


def test_all_five_plots_render_in_both_modes():
    at, charts = _run()
    assert not at.exception
    assert [c["key"] for c in charts] == [
        "calfoul_error", "calfoul_scatter", "calfoul_tukey", "calfoul_fouling", "calfoul_parameters",
    ]
    at.radio[0].set_value("Fouling drift").run()
    assert not at.exception


def test_summary_line_reports_pairs_error_and_total_adjustment():
    at, _ = _run()
    text = " ".join(m.value for m in at.markdown)
    assert "2 pairs" in text
    assert "mean error 0.4" in text  # mean of 0.5 and 0.3
    assert "total adjustment -0.5 mg/L over 1 adjustments" in text


def test_another_page_can_preselect_the_equipment_and_channel():
    at, _ = _run(
        {"calibration_page_equipment_id": 4, "calibration_page_channel_id": 26}
    )
    assert not at.exception
    assert at.selectbox[0].value == 4
    assert at.selectbox[1].value == 26
    assert "calibration_page_equipment_id" not in at.session_state


def test_a_preselection_that_no_longer_exists_is_ignored():
    at, _ = _run({"calibration_page_equipment_id": 99, "calibration_page_channel_id": 26})
    assert not at.exception
    assert at.selectbox[0].value == 3
