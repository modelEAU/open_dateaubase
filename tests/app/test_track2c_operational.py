"""Wave 4 Track 2C: Domain-first Events, Calibration, Binning & Explore Help tests."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date, time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from tests.app.explore_context import patch_empty_context, select
from tests.paths import REPO_ROOT

PAGES = REPO_ROOT / "app" / "pages"
EXPLORE_HARNESS = str(Path(__file__).parent / "explore_harness.py")
EXPLORE_MOD = "app.pages.explore"
EXPLORE_DATA = "app.components.explore_data"

PLATFORM_ADMIN = {
    "user_id": 1,
    "role": "admin",
    "is_platform_admin": True,
    "person_id": 10,
}


def _widget(elements, label: str):
    return next(e for e in elements if e.label == label)


# ── F12 & F15: Domain-first Event creation + timezone-aware date/time ────────


def _event_form_app() -> None:  # pragma: no cover - executed inside AppTest
    from app.components.event_create_form import create_event_form

    create_event_form(
        [
            {
                "event_kind_id": 1,
                "name": "Calibration",
                "description": "Compare and adjust a sensor against a known reference.",
            },
            {
                "event_kind_id": 2,
                "name": "Power Outage",
                "description": "Unplanned loss of electrical supply at the site.",
            },
        ]
    )


def _event_lookups() -> dict:
    return {
        "list_channel_lookup": [{"channel_id": 5, "name": "Inlet / COD"}],
        "list_equipment_lookup": [{"equipment_id": 3, "identifier": "COD-03"}],
        "list_signal_interfaces_lookup": [
            {"signal_interface_id": 21, "name": "AI_01", "das_name": "PLC-1"}
        ],
        "list_das_lookup": [{"das_id": 31, "name": "PLC-1"}],
        "list_sampling_points_lookup": [{"sampling_point_id": 11, "label": "Inlet"}],
        "list_process_units_lookup": [{"id": 41, "name": "Aeration Tank", "tag": "AT-1"}],
        "list_sites_lookup": [{"site_id": 51, "name": "North Plant"}],
        "list_campaigns_lookup": [{"campaign_id": 61, "name": "Spring Survey"}],
        "get_channel": {"channel_id": 5, "tag_name": "Inlet / COD", "parameter_id": 2, "unit_id": 3},
        "list_channels": {
            "items": [{"channel_id": 5, "tag_name": "Inlet / COD", "parameter_id": 2, "unit_id": 3}]
        },
        "list_analysis_series_lookup": [],
        "get_analysis_series_timeseries": {"data": []},
        "list_parameters_lookup": [{"parameter_id": 2, "parameter_name": "COD"}],
        "list_units_lookup": [{"unit_id": 3, "unit": "mg/L"}],
        "list_laboratories_lookup": [],
        "create_event": {"event_id": 99},
        "record_event": {"event": {"event_id": 99}, "readings": [], "curves": []},
    }


def test_f12_event_form_has_human_target_labels_no_arc_fk_and_surfaces_kind_description():
    with ExitStack() as stack:
        mocks = {
            name: stack.enter_context(patch(f"app.api_client.{name}", return_value=val))
            for name, val in _event_lookups().items()
        }
        at = AppTest.from_function(_event_form_app, default_timeout=10).run()
        assert not at.exception

        # Zero raw Target ID number_input; zero arc FK jargon
        assert not any("Target ID" in n.label for n in at.number_input)
        all_md = " ".join(m.value for m in at.markdown)
        assert "arc FK" not in all_md

        # Kind definition surfaced inline via kind_select
        assert any("Compare and adjust a sensor" in c.value for c in at.caption)

        # Human target type labels (no snake_case)
        tt = _widget(at.selectbox, "Target type *")
        assert list(tt.options) == [
            "Channel",
            "Equipment",
            "Signal interface",
            "Data acquisition system",
            "Sampling point",
            "Process unit",
            "Site",
            "Campaign",
        ]
        assert all("_" not in opt for opt in tt.options)

        # Select Site -> North Plant, Power Outage, timezone conversion America/Toronto -> UTC
        _widget(at.selectbox, "Event kind *").select("Power Outage").run()
        assert any("Unplanned loss of electrical supply" in c.value for c in at.caption)
        _widget(at.selectbox, "Timezone").select("America/Toronto").run()
        _widget(at.date_input, "Start date *").set_value(date(2026, 1, 15)).run()
        _widget(at.time_input, "Start time *").set_value(time(9, 30)).run()
        # 09:30 EST (UTC-5) = 14:30 UTC
        assert any("2026-01-15 14:30 UTC" in c.value for c in at.caption)

        _widget(at.selectbox, "Target type *").select("Site").run()
        _widget(at.selectbox, "Site *").select("North Plant").run()
        _widget(at.button, "Create").click().run()

    assert not at.exception
    mocks["create_event"].assert_called_once_with(
        {
            "event_kind_id": 2,
            "start_datetime": "2026-01-15T14:30:00+00:00",
            "site_id": 51,
        }
    )


def test_f15_event_form_rejects_end_before_start_and_explains_lookup_failure():
    with ExitStack() as stack:
        mocks = {
            name: stack.enter_context(patch(f"app.api_client.{name}", return_value=val))
            for name, val in _event_lookups().items()
        }
        at = AppTest.from_function(_event_form_app, default_timeout=10).run()
        _widget(at.selectbox, "Event kind *").select("Power Outage").run()
        _widget(at.selectbox, "Timezone").select("UTC").run()
        _widget(at.date_input, "Start date *").set_value(date(2026, 3, 10)).run()
        _widget(at.time_input, "Start time *").set_value(time(12, 0)).run()
        _widget(at.checkbox, "Include end time").check().run()
        _widget(at.date_input, "End date").set_value(date(2026, 3, 10)).run()
        _widget(at.time_input, "End time").set_value(time(11, 0)).run()
        _widget(at.button, "Create").click().run()

        assert any("at or after start time" in e.value for e in at.error)
        mocks["create_event"].assert_not_called()

        # Target lookup failure surfaces plain-language problems.explain error
        mocks["list_sites_lookup"].side_effect = APIError(503, "db down")
        _widget(at.selectbox, "Target type *").select("Site").run()
        assert any("database is not reachable" in e.value for e in at.error)


def test_events_page_renders_human_target_summary_and_formatted_timestamp():
    event_row = {
        "event_id": 15,
        "event_kind_id": 2,
        "event_kind_name": "Calibration",
        "channel_id": 7,
        "start_datetime": "2026-05-01T09:00:00Z",
        "notes": "Two-point check",
    }
    later = {
        "event_id": 3,
        "event_kind_name": "Cleaning",
        "equipment_id": 4,
        "performed_by_person_id": 6,
        "start_datetime": "2026-05-02T09:00:00Z",
    }
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                "app.api_client.list_event_kinds_lookup",
                return_value=[{"event_kind_id": 2, "name": "Calibration", "description": "Calib"}],
            )
        )
        stack.enter_context(patch("app.api_client.list_events", return_value=[event_row, later]))
        for lookup, rows in {
            "list_channel_lookup": [],
            "list_equipment_lookup": [{"equipment_id": 4, "identifier": "Turb-001"}],
            "list_persons_lookup": [{"person_id": 6, "label": "Ada Roy"}],
        }.items():
            stack.enter_context(patch(f"app.api_client.{lookup}", return_value=rows))
        at = AppTest.from_file(str(PAGES / "events.py"), default_timeout=15)
        at.session_state["user"] = PLATFORM_ADMIN
        at.session_state["authenticated"] = True
        at.run()

    assert not at.exception
    table_df = at.dataframe[0].value
    assert list(table_df["Target"]) == ["Equipment: Turb-001", "Channel #7"]
    assert list(table_df["Start datetime"]) == ["2026-05-02 09:00 UTC", "2026-05-01 09:00 UTC"]
    assert list(table_df["Performed by"]) == ["Ada Roy", "—"]


# ── F36: Calibration readings drift delta, equation & expander ───────────────


def test_f36_calibration_readings_expander_drift_delta_and_linear_fit():
    from app.components.calibration_readings import (
        fit_points_equation,
        format_drift_delta,
        format_polynomial_equation,
    )

    assert format_drift_delta(47.5, 50.0, as_left=50.1, unit="mg/L") == (
        "Drift delta: -2.5 mg/L (-5.00%) · post-adjustment: +0.1 mg/L"
    )
    assert format_polynomial_equation(
        [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.02}]
    ) == "y = 1.02·x − 0.5"
    assert format_polynomial_equation([{"power": 0, "value": 0.4}]) == "y = x + 0.4"

    # Two-point linear fit: (10 -> 10.5) and (20 -> 21.5) => y = 1.1·x − 0.5
    fitted = fit_points_equation(
        [
            {"as_found_value": 10.0, "reference": {"value": 10.5}},
            {"as_found_value": 20.0, "reference": {"value": 21.5}},
        ]
    )
    assert fitted == "Estimated linear fit (2 points): y = 1.1·x − 0.5"

    # Render in AppTest and verify expander + live drift delta + linear fit appear
    def _readings_app() -> None:  # pragma: no cover
        from datetime import datetime, timezone

        from app.components.calibration_readings import render_readings

        render_readings(
            "cal",
            kind_name="Calibration",
            channels=[{"channel_id": 5, "tag_name": "COD probe", "parameter_id": 2, "unit_id": 3}],
            event_datetime=datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc),
        )

    with ExitStack() as stack:
        for name, val in _event_lookups().items():
            stack.enter_context(patch(f"app.api_client.{name}", return_value=val))
        at = AppTest.from_function(_readings_app, default_timeout=10).run()
        assert any(exp.label == "Raw signal & details" for exp in at.expander)
        _widget(at.number_input, "Reference points").set_value(2).run()
        # Fill point 1 & point 2
        cert_inputs = [n for n in at.number_input if n.label == "Certified value"]
        found_inputs = [n for n in at.number_input if n.label == "As found"]
        cert_inputs[0].set_value(10.5).run()
        found_inputs[0].set_value(10.0).run()
        cert_inputs = [n for n in at.number_input if n.label == "Certified value"]
        found_inputs = [n for n in at.number_input if n.label == "As found"]
        cert_inputs[1].set_value(21.5).run()
        found_inputs[1].set_value(20.0).run()

    assert not at.exception
    captions = " ".join(c.value for c in at.caption)
    assert "Drift delta: -0.5 mg/L (-4.76%)" in captions
    assert "Estimated linear fit (2 points): y = 1.1·x − 0.5" in captions


# ── F31: Binning axes reactive rows, Linear/Log generator & bound validation ─


def test_f31_binning_axes_generator_and_validation_helpers():
    def _reopen_and_run(at: AppTest) -> AppTest:
        _widget(at.button, "New Axis").click()
        return at.run()

    with ExitStack() as stack:
        stack.enter_context(patch("app.api_client.list_binning_axes", return_value=[]))
        stack.enter_context(
            patch("app.api_client.list_units_lookup", return_value=[{"unit_id": 1, "unit": "nm"}])
        )
        at = AppTest.from_file(str(PAGES / "binning_axes.py"), default_timeout=15)
        at.session_state["user"] = PLATFORM_ADMIN
        at.run()
        _reopen_and_run(at)
        assert not at.exception

        # Initial number of rows reacts when changed (from 10 to 4)
        _widget(at.number_input, "Initial number of rows").set_value(4)
        _reopen_and_run(at)
        assert len(at.session_state["new_axis_bins_interval"]) == 4

        # Generate 5 linear bins across [200, 300]
        _widget(at.number_input, "Min").set_value(200.0)
        _widget(at.number_input, "Max").set_value(300.0)
        _widget(at.number_input, "Number of bins").set_value(5)
        _widget(at.button, "Generate bins").click()
        _reopen_and_run(at)

        gen_df = at.session_state["new_axis_bins_interval"]
        assert len(gen_df) == 5
        assert list(gen_df["lower_bound"]) == [200.0, 220.0, 240.0, 260.0, 280.0]
        assert list(gen_df["upper_bound"]) == [220.0, 240.0, 260.0, 280.0, 300.0]

        # Logarithmic scale with Min <= 0 reports error cleanly
        _widget(at.radio, "Scale").set_value("Logarithmic")
        _widget(at.number_input, "Min").set_value(0.0)
        _widget(at.button, "Generate bins").click()
        _reopen_and_run(at)
        assert any("Min > 0" in e.value for e in at.error)

        # Logarithmic scale with positive bounds [1, 1000] -> 3 bins [1..10, 10..100, 100..1000]
        _widget(at.number_input, "Min").set_value(1.0)
        _widget(at.number_input, "Max").set_value(1000.0)
        _widget(at.number_input, "Number of bins").set_value(3)
        _widget(at.button, "Generate bins").click()
        _reopen_and_run(at)
        log_df = at.session_state["new_axis_bins_interval"]
        assert list(log_df["lower_bound"]) == pytest.approx([1.0, 10.0, 100.0])
        assert list(log_df["upper_bound"]) == pytest.approx([10.0, 100.0, 1000.0])


def test_f31_binning_axes_blocks_invalid_lower_ge_upper_bounds():
    import pandas as pd

    create_mock = MagicMock()
    with ExitStack() as stack:
        stack.enter_context(patch("app.api_client.list_binning_axes", return_value=[]))
        stack.enter_context(
            patch("app.api_client.list_units_lookup", return_value=[{"unit_id": 1, "unit": "nm"}])
        )
        stack.enter_context(patch("app.api_client.create_binning_axis", create_mock))
        at = AppTest.from_file(str(PAGES / "binning_axes.py"), default_timeout=15)
        at.session_state["user"] = PLATFORM_ADMIN
        at.session_state["new_axis_bins_interval"] = pd.DataFrame(
            {"lower_bound": [10.0, 50.0], "upper_bound": [20.0, 40.0]}
        )
        at.session_state["new_axis_row_count_interval"] = 10
        at.run()
        _widget(at.button, "New Axis").click().run()
        _widget(at.text_input, "Name *").set_value("Bad Axis")
        _widget(at.button, "New Axis").click().run()

    assert not at.exception
    assert any("Row 2" in e.value and "strictly less than" in e.value for e in at.error)
    assert _widget(at.button, "Create Axis").disabled is True
    create_mock.assert_not_called()


# ── F42: Explore disabled "Rewrite quality codes" dynamic help ───────────────


def test_f42_explore_rewrite_quality_codes_button_explains_disabled_reasons():
    ch_meta = {
        5: {
            "channel_id": 5,
            "equipment_id": 5,
            "equipment_identifier": "EQ5",
            "parameter_id": 5,
            "parameter_name": "TSS",
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "sampling_point_label": "Effluent",
            "campaign_name": "Campaign A",
        }
    }
    ts_payload = {
        "channel_id": 5,
        "parameter": "TSS",
        "unit": "mg/L",
        "row_count": 2,
        "data": [
            {"timestamp": "2026-05-02T00:00:00", "value": 10.0, "quality_code": 1, "observation_id": 1},
            {"timestamp": "2026-05-03T00:00:00", "value": 12.0, "quality_code": 1, "observation_id": 2},
        ],
    }
    qc_rows = [
        {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
        {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
    ]

    with ExitStack() as stack:
        patch_empty_context(stack)
        for target, answer in (
            (f"{EXPLORE_MOD}.list_analysis_series_lookup", []),
            (f"{EXPLORE_MOD}.list_deployment_traces_lookup", []),
            (f"{EXPLORE_MOD}.list_annotation_kinds", [{"id": 7, "name": "Anomaly"}]),
            (f"{EXPLORE_MOD}.list_event_kinds", []),
            (f"{EXPLORE_MOD}.list_quality_codes", qc_rows),
            (
                f"{EXPLORE_MOD}.get_channel_stats",
                {
                    "channel_id": 5,
                    "min_timestamp": "2026-05-02T00:00:00",
                    "max_timestamp": "2026-05-03T00:00:00",
                    "row_count": 2,
                },
            ),
            (f"{EXPLORE_DATA}.get_channel_timeseries", ts_payload),
            (f"{EXPLORE_DATA}._api_list_annotations_for_channel", []),
            (f"{EXPLORE_DATA}.get_equipment_events", []),
        ):
            stack.enter_context(patch(target, return_value=answer))

        at = AppTest.from_file(EXPLORE_HARNESS, default_timeout=15)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = ch_meta
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        select(at, "ch:5", "2026-05-02T00:00:00", "2026-05-03T00:00:00")
        at.session_state["rec_act"] = "Change quality code"
        at.run()

        assert not at.exception
        btn = at.button(key="btn_apply_qc")
        assert btn.disabled is True
        assert btn.help is not None
        assert "choose a new quality code" in btn.help
        assert "tick 'Rewrite these stored codes' to confirm" in btn.help

        # Choose a quality code -> only confirmation remains
        at.selectbox(key="qc_sel").select("Rejected (not usable)").run()
        btn = at.button(key="btn_apply_qc")
        assert btn.disabled is True
        assert "choose a new quality code" not in btn.help
        assert "tick 'Rewrite these stored codes' to confirm" in btn.help

        # Tick confirmation -> button enables and help describes the action
        at.checkbox(key="qc_confirm").check().run()
        btn = at.button(key="btn_apply_qc")
        assert btn.disabled is False
        assert "Disabled" not in btn.help
        assert "Rewrites the stored quality codes" in btn.help
