"""Events page: recording a calibration with readings against standard bottles, meters, and lab observations."""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import date, time
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

CHANNEL = {"channel_id": 5, "tag_name": "COD probe", "parameter_id": 2, "unit_id": 3}
DEFAULTS = {
    "list_channels": {"items": [CHANNEL]},
    "list_channel_lookup": [{"channel_id": 5, "name": "COD probe"}],
    "get_channel": CHANNEL,
    "list_analysis_series_lookup": [],
    "get_analysis_series_timeseries": {"data": []},
    "list_parameters_lookup": [{"parameter_id": 2, "parameter_name": "COD"}],
    "list_units_lookup": [{"unit_id": 3, "unit": "mg/L"}, {"unit_id": 4, "unit": "mV"}],
    "list_laboratories_lookup": [],
    "list_sampling_points_lookup": [{"sampling_point_id": 11, "label": "Inlet"}],
    "list_equipment_lookup": [
        {"equipment_id": 3, "identifier": "COD-PROBE-03"},
        {"equipment_id": 4, "identifier": "COD-PROBE-04"},
    ],
    "list_signal_interfaces_lookup": [
        {"signal_interface_id": 21, "name": "AI_01", "das_name": "PLC-1"}
    ],
    "list_das_lookup": [{"das_id": 31, "name": "PLC-1"}],
    "list_process_units_lookup": [{"id": 41, "name": "Aeration Tank", "tag": "AT-1"}],
    "list_sites_lookup": [{"site_id": 51, "name": "North Plant"}],
    "list_campaigns_lookup": [{"campaign_id": 61, "name": "Spring Survey"}],
    "create_event": {"event_id": 10},
    "record_event": {"event": {"event_id": 10}, "readings": [], "curves": []},
}


def _form() -> None:  # pragma: no cover - executed inside AppTest
    from app.components.event_create_form import create_event_form

    create_event_form(
        [
            {"event_kind_id": 1, "name": "Calibration", "description": "Adjust sensor against reference."},
            {"event_kind_id": 3, "name": "Repair", "description": "Hardware repair."},
        ]
    )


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
    """The Create Event form, aimed at equipment COD-PROBE-03 (#3) at 2026-03-01 09:00 UTC."""
    with _patched(**overrides) as mocks:
        at = AppTest.from_function(_form, default_timeout=10).run()
        _widget(at.selectbox, "Event kind *").select(kind).run()
        _widget(at.selectbox, "Timezone").select("UTC").run()
        _widget(at.date_input, "Start date *").set_value(date(2026, 3, 1)).run()
        _widget(at.time_input, "Start time *").set_value(time(9, 0)).run()
        _widget(at.selectbox, "Target type *").select("Equipment").run()
        _widget(at.selectbox, "Equipment *").select("COD-PROBE-03").run()
        yield at, mocks


def _fill_bottle_point(at):
    at.radio[0].set_value("Standard bottle").run()
    _widget(at.text_input, "Lot").set_value("L-42").run()
    _widget(at.number_input, "Certified value").set_value(50.0).run()
    _widget(at.number_input, "As found").set_value(47.5).run()
    _widget(at.number_input, "As left (optional)").set_value(50.1).run()


def test_calibration_against_a_new_bottle_records_event_reference_and_readings_at_once() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.date_input, "Certificate date").set_value(date(2026, 1, 15)).run()
        _widget(at.button, "Create").click().run()

    assert not at.exception
    mocks["create_event"].assert_not_called()
    mocks["record_event"].assert_called_once_with(
        {
            "event": {
                "event_kind_id": 1,
                "start_datetime": "2026-03-01T09:00:00+00:00",
                "equipment_id": 3,
            },
            "readings": [
                {
                    "channel_id": 5,
                    "as_found_value": 47.5,
                    "as_left_value": 50.1,
                    "raw_signal": None,
                    "raw_signal_unit_id": None,
                    "reference": {
                        "parameter_id": 2,
                        "unit_id": 3,
                        "value": 50.0,
                        "lot": "L-42",
                        "certificate_date": "2026-01-15T00:00:00Z",
                    },
                }
            ],
            "curves": [],
        }
    )


def test_a_bottle_without_a_lot_blocks_the_event() -> None:
    with _dialog() as (at, mocks):
        at.radio[0].set_value("Standard bottle").run()
        _widget(at.number_input, "Certified value").set_value(50.0).run()
        _widget(at.number_input, "As found").set_value(47.5).run()
        _widget(at.button, "Create").click().run()

    assert any("lot" in e.value for e in at.error)
    mocks["record_event"].assert_not_called()


def test_curve_applied_by_the_instrument_is_saved_with_its_coefficients() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.checkbox, "Curve applied by the instrument").check().run()
        _widget(at.selectbox, "Input unit").select("mV").run()
        _widget(at.number_input, "Coefficient of x^0").set_value(0.1).run()
        _widget(at.number_input, "Coefficient of x^1").set_value(0.98).run()
        assert any("y = 0.98·x + 0.1" in c.value for c in at.caption)
        _widget(at.button, "Create").click().run()

    assert not at.exception
    (curve,) = mocks["record_event"].call_args.args[0]["curves"]
    assert curve == {
        "channel_id": 5,
        "input_unit_id": 4,
        "input_min": None,
        "input_max": None,
        "coefficients": [{"power": 0, "value": 0.1}, {"power": 1, "value": 0.98}],
    }


def test_other_event_kinds_have_no_readings_section() -> None:
    with _dialog("Repair") as (at, mocks):
        assert not [n for n in at.number_input if n.label == "Reference points"]
        _widget(at.button, "Create").click().run()

    mocks["create_event"].assert_called_once()
    mocks["record_event"].assert_not_called()


def test_calibration_against_an_existing_lab_observation_filters_to_7d_and_formats_moment() -> None:
    series = [{"analysis_series_id": 9, "name": "COD lab"}]
    points = {
        "data": [
            {"timestamp": "2026-02-01T10:00:00Z", "value": 9.0, "observation_id": 6750},
            {"timestamp": "2026-02-28T10:00:00Z", "value": 10.0, "observation_id": 6751},
        ]
    }
    with _dialog(
        list_analysis_series_lookup=series, get_analysis_series_timeseries=points
    ) as (at, mocks):
        at.radio[0].set_value("Existing lab observation").run()
        _widget(at.selectbox, "Lab series").select("COD lab (#9)").run()
        obs_box = _widget(at.selectbox, "Observation")
        # Default ±7 days around 2026-03-01 shows Feb 28 (formatted via moment), hides Feb 1
        assert "2026-02-28 10:00 UTC — 10.0" in obs_box.options
        assert not any("2026-02-01" in opt for opt in obs_box.options)
        assert not any("T10:00:00" in opt for opt in obs_box.options)

        obs_box.select("2026-02-28 10:00 UTC — 10.0").run()
        _widget(at.number_input, "As found").set_value(10.4).run()
        # Live drift delta appears for existing lab observations too
        assert any("Drift delta: +0.4 mg/L (+4.00%)" in c.value for c in at.caption)
        _widget(at.button, "Create").click().run()

    assert not at.exception
    (reading,) = mocks["record_event"].call_args.args[0]["readings"]
    assert reading["reference_observation_id"] == 6751
    assert "reference" not in reading


def test_show_all_dates_toggle_reveals_lab_observations_outside_7_days() -> None:
    series = [{"analysis_series_id": 9, "name": "COD lab"}]
    points = {
        "data": [
            {"timestamp": "2026-02-01T10:00:00Z", "value": 9.0, "observation_id": 6750},
        ]
    }
    with _dialog(
        list_analysis_series_lookup=series, get_analysis_series_timeseries=points
    ) as (at, mocks):
        at.radio[0].set_value("Existing lab observation").run()
        _widget(at.selectbox, "Lab series").select("COD lab (#9)").run()
        assert any("within ±7 days" in c.value for c in at.caption)
        _widget(at.checkbox, "Show all dates").check().run()
        obs_box = _widget(at.selectbox, "Observation")
        assert "2026-02-01 10:00 UTC — 9.0" in obs_box.options
        obs_box.select("2026-02-01 10:00 UTC — 9.0").run()
        _widget(at.number_input, "As found").set_value(9.5).run()
        _widget(at.button, "Create").click().run()

    assert not at.exception
    (reading,) = mocks["record_event"].call_args.args[0]["readings"]
    assert reading["reference_observation_id"] == 6750


def _stepped_section() -> None:  # pragma: no cover - executed inside AppTest
    from datetime import datetime, timezone

    import streamlit as st

    from app.components.calibration_readings import render_readings

    if st.session_state.get("on_screen", True):
        render_readings(
            "rd",
            kind_name="Calibration",
            channels=[{"channel_id": 5, "tag_name": "COD probe", "parameter_id": 2, "unit_id": 3}],
            event_datetime=datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc),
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


def test_an_offset_only_curve_is_sent_without_a_gain_term() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.checkbox, "Curve applied by the instrument").check().run()
        _widget(at.selectbox, "Input unit").select("mg/L").run()
        _widget(at.number_input, "Coefficient of x^0").set_value(0.4).run()
        assert any("y = x + 0.4" in c.value for c in at.caption)
        _widget(at.button, "Create").click().run()

    (curve,) = mocks["record_event"].call_args.args[0]["curves"]
    assert curve["coefficients"] == [{"power": 0, "value": 0.4}]


def test_the_next_event_starts_without_the_readings_of_the_last_one() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.button, "Create").click().run()
        assert not at.exception
        assert _widget(at.number_input, "As found").value is None
        assert _widget(at.text_input, "Lot").value == ""
        assert _widget(at.number_input, "Reference points").value == 1


def test_a_second_press_with_the_same_values_creates_nothing_more() -> None:
    with _dialog() as (at, mocks):
        _fill_bottle_point(at)
        _widget(at.button, "Create").click().run()
        _fill_bottle_point(at)
        _widget(at.button, "Create").click().run()

    assert mocks["record_event"].call_count == 1
    assert any("already created" in i.value for i in at.info)


def test_a_failed_save_leaves_the_form_to_retry_and_never_splits_the_save() -> None:
    from app.api_client import APIError

    with _dialog() as (at, mocks):
        mocks["record_event"].side_effect = [APIError(422, "unit mismatch"), {"event": {"event_id": 11}}]
        _fill_bottle_point(at)
        _widget(at.button, "Create").click().run()
        assert any("Nothing was created" in e.value for e in at.error)
        assert _widget(at.number_input, "As found").value == 47.5
        _widget(at.button, "Create").click().run()

    mocks["create_event"].assert_not_called()
    assert mocks["record_event"].call_count == 2
    first, second = (c.args[0] for c in mocks["record_event"].call_args_list)
    assert first == second


def test_a_failed_channel_lookup_is_shown_with_plain_language_error() -> None:
    from app.api_client import APIError

    with _dialog(get_channel={}) as (at, mocks):
        mocks["list_channels"].side_effect = APIError(500, "down")
        _widget(at.selectbox, "Equipment *").select("COD-PROBE-04").run()

    assert any("Nothing was loaded" in e.value for e in at.error)


def _switching_section() -> None:  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.calibration_readings import render_readings

    render_readings("rd", kind_name="Calibration", channels=[st.session_state["channel"]])


def test_the_reference_parameter_and_unit_follow_a_changed_channel() -> None:
    turbidity = {"channel_id": 8, "tag_name": "Turb probe", "parameter_id": 7, "unit_id": 4}
    parameters = [
        {"parameter_id": 2, "parameter_name": "COD"},
        {"parameter_id": 7, "parameter_name": "Turbidity"},
    ]
    with _patched(list_parameters_lookup=parameters):
        at = AppTest.from_function(_switching_section, default_timeout=10)
        at.session_state["channel"] = turbidity
        at.run()
        assert _widget(at.selectbox, "Parameter").value == "Turbidity"
        at.session_state["channel"] = CHANNEL
        at.run()

    assert _widget(at.selectbox, "Parameter").value == "COD"
    assert _widget(at.selectbox, "Unit").value == "mg/L"
