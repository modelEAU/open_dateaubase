"""Events page: recording a calibration with readings against a new standard bottle."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

CHANNEL = {"channel_id": 5, "tag_name": "COD probe", "parameter_id": 2, "unit_id": 3}
DEFAULTS = {
    "list_channels": {"items": [CHANNEL]},
    "get_channel": CHANNEL,
    "list_analysis_series_lookup": [],
    "get_analysis_series_timeseries": {"data": []},
    "list_parameters_lookup": [{"parameter_id": 2, "parameter_name": "COD"}],
    "list_units_lookup": [{"unit_id": 3, "unit": "mg/L"}, {"unit_id": 4, "unit": "mV"}],
    "list_laboratories_lookup": [],
    "list_sampling_points_lookup": [],
    "list_equipment_lookup": [],
    "create_event": {"event_id": 10},
    "create_reference_observation": {"observation_id": 100},
    "put_event_readings": [],
    "put_event_curve": {},
}


def _form() -> None:  # pragma: no cover - executed inside AppTest
    from app.components.event_create_form import create_event_form

    create_event_form({"Calibration": 1, "Repair": 3})


def _widget(elements, label):
    return next(e for e in elements if e.label == label)


@contextmanager
def _patched(**overrides):
    with ExitStack() as stack:
        yield {
            name: stack.enter_context(patch(f"app.api_client.{name}", return_value=value))
            for name, value in {**DEFAULTS, **overrides}.items()
        }


@contextmanager
def _dialog(kind: str = "Calibration", **overrides):
    """The Create Event form, aimed at equipment 3, with every API call mocked."""
    with _patched(**overrides) as mocks:
        at = AppTest.from_function(_form, default_timeout=10).run()
        _widget(at.selectbox, "Event kind *").select(kind).run()
        _widget(at.selectbox, "Target type *").select("equipment_id").run()
        _widget(at.number_input, "Target ID *").set_value(3).run()
        _widget(at.text_input, "Start datetime * (YYYY-MM-DD HH:MM:SS)").set_value(
            "2026-03-01 09:00:00"
        ).run()
        yield at, mocks


def _fill_bottle_point(at):
    at.radio[0].set_value("Standard bottle").run()
    _widget(at.text_input, "Lot").set_value("L-42").run()
    _widget(at.number_input, "Certified value").set_value(50.0).run()
    _widget(at.number_input, "As found").set_value(47.5).run()
    _widget(at.number_input, "As left (optional)").set_value(50.1).run()


def test_calibration_against_a_new_bottle_creates_the_reference_and_the_readings() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.button, "Create").click().run()

    assert not at.exception
    mocks["create_event"].assert_called_once()
    mocks["create_reference_observation"].assert_called_once_with(
        10,
        {
            "parameter_id": 2,
            "unit_id": 3,
            "value": 50.0,
            "lot": "L-42",
            "sampling_point_id": None,
            "equipment_id": None,
            "laboratory_id": None,
        },
    )
    mocks["put_event_readings"].assert_called_once_with(
        10,
        [
            {
                "channel_id": 5,
                "reference_observation_id": 100,
                "as_found_value": 47.5,
                "as_left_value": 50.1,
                "raw_signal": None,
                "raw_signal_unit_id": None,
            }
        ],
    )
    mocks["put_event_curve"].assert_not_called()


def test_a_bottle_without_a_lot_blocks_the_event() -> None:
    with _dialog() as (at, mocks):
        at.radio[0].set_value("Standard bottle").run()
        _widget(at.number_input, "Certified value").set_value(50.0).run()
        _widget(at.number_input, "As found").set_value(47.5).run()
        _widget(at.button, "Create").click().run()

    assert any("lot" in e.value for e in at.error)
    mocks["create_event"].assert_not_called()


def test_curve_applied_by_the_instrument_is_saved_with_its_coefficients() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.checkbox, "Curve applied by the instrument").check().run()
        _widget(at.selectbox, "Input unit").select("mV").run()
        _widget(at.number_input, "Coefficient of x^0").set_value(0.1).run()
        _widget(at.number_input, "Coefficient of x^1").set_value(0.98).run()
        _widget(at.button, "Create").click().run()

    assert not at.exception
    mocks["put_event_curve"].assert_called_once_with(
        10,
        {
            "channel_id": 5,
            "input_unit_id": 4,
            "input_min": None,
            "input_max": None,
            "coefficients": [{"power": 0, "value": 0.1}, {"power": 1, "value": 0.98}],
        },
    )


def test_other_event_kinds_have_no_readings_section() -> None:
    with _dialog("Repair") as (at, mocks):
        assert not [n for n in at.number_input if n.label == "Reference points"]
        _widget(at.button, "Create").click().run()

    mocks["create_event"].assert_called_once()
    mocks["put_event_readings"].assert_not_called()
    mocks["create_reference_observation"].assert_not_called()


def test_calibration_against_an_existing_lab_observation_creates_no_reference() -> None:
    series = [{"analysis_series_id": 9, "name": "COD lab"}]
    points = {"data": [{"timestamp": "2026-02-01T10:00:00", "value": 10.0, "observation_id": 6751}]}
    with _dialog(
        list_analysis_series_lookup=series, get_analysis_series_timeseries=points
    ) as (at, mocks):
        at.radio[0].set_value("Existing lab observation").run()
        _widget(at.selectbox, "Lab series").select("COD lab (#9)").run()
        _widget(at.selectbox, "Observation").select("2026-02-01T10:00:00  —  10.0").run()
        _widget(at.number_input, "As found").set_value(10.4).run()
        _widget(at.button, "Create").click().run()

    assert not at.exception
    mocks["create_reference_observation"].assert_not_called()
    assert mocks["put_event_readings"].call_args.args[1][0]["reference_observation_id"] == 6751


def _stepped_section() -> None:  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.calibration_readings import render_readings

    if st.session_state.get("on_screen", True):
        render_readings(
            "rd",
            kind_name="Calibration",
            channels=[{"channel_id": 5, "tag_name": "COD probe", "parameter_id": 2, "unit_id": 3}],
        )


def test_entered_readings_survive_leaving_and_returning_to_the_step() -> None:
    with _patched():
        at = AppTest.from_function(_stepped_section, default_timeout=10).run()
        at.radio[0].set_value("Standard bottle").run()
        _widget(at.text_input, "Lot").set_value("L-42").run()
        _widget(at.number_input, "As found").set_value(47.5).run()
        at.session_state["on_screen"] = False
        at.run()
        at.session_state["on_screen"] = True
        at.run()

    assert not at.exception
    assert _widget(at.number_input, "As found").value == 47.5
    assert _widget(at.text_input, "Lot").value == "L-42"
    assert at.radio[0].value == "Standard bottle"
