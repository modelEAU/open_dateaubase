"""Calibration & Fouling page: every plot renders from the history, and other pages can preselect."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date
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


SERIES = {
    "data": [
        {"timestamp": "2026-01-31T12:00:00", "value": 9.0},
        {"timestamp": "2026-02-02T12:00:00", "value": 9.5},
    ]
}


def _windowed(series):
    def read(channel_id, start=None, end=None):
        rows = series["data"]
        if start is not None:
            rows = [r for r in rows if start <= r["timestamp"] <= end]
        return {"data": rows}

    return read


def _run(session=None, history=HISTORY, saved=None, interact=None, status="created", series=SERIES, left_out=0, ts_calls=None, put_error=None):
    charts = []

    def record_echarts(spec, **kwargs):
        charts.append({"kind": "echarts", "spec": spec, **kwargs})

    def record_uplot(payload, **kwargs):
        charts.append({"kind": "uplot", "payload": payload, **kwargs})

    def channels(equipment_id=None, parameter_id=None, **_):
        if equipment_id is not None:
            return {"items": CHANNELS[equipment_id]}
        return {"items": [c for cs in CHANNELS.values() for c in cs if c["parameter_id"] == parameter_id]}

    ts_reader = _windowed(series)

    def track_ts(channel_id, start=None, end=None):
        if ts_calls is not None:
            ts_calls.append((channel_id, start, end))
        return ts_reader(channel_id, start=start, end=end)

    with ExitStack() as stack:
        stack.enter_context(patch("app.api_client.list_equipment_lookup", return_value=EQUIPMENT))
        stack.enter_context(patch("app.api_client.list_channels", side_effect=channels))
        stack.enter_context(
            patch(
                "app.api_client.get_channel_calibration_history",
                side_effect=lambda channel_id, start=None, end=None: (
                    history(start, end) if callable(history) else history
                ),
            )
        )
        stack.enter_context(
            patch("app.api_client.get_channel_timeseries", side_effect=track_ts)
        )
        def _put(channel_id, payload=None):
            if put_error is not None:
                raise put_error
            if saved is not None:
                saved.append((channel_id, payload))
            return {
                "channel_id": 99,
                "processing_step_id": 7,
                "rows_written": 2,
                "left_out": left_out,
                "status": status,
            }

        stack.enter_context(patch("app.api_client.put_channel_reconstructed", side_effect=_put))
        stack.enter_context(patch("streamlit.echarts_chart", side_effect=record_echarts))
        stack.enter_context(
            patch("app.components.timeseries_chart.render_timeseries_chart", side_effect=record_uplot)
        )
        at = AppTest.from_file(PAGE, default_timeout=15)
        for key, value in (session or {}).items():
            at.session_state[key] = value
        at.run()
        if interact is not None:
            charts.clear()
            interact(at)
    return at, charts


def test_all_plots_render_in_both_modes():
    at, charts = _run()
    assert not at.exception
    assert [c["key"] for c in charts] == [
        "calfoul_error", "calfoul_scatter", "calfoul_tukey", "calfoul_fouling",
        "calfoul_parameters", "calfoul_reconstruction",
    ]
    at, _ = _run(interact=lambda at: at.radio[0].set_value("Fouling drift").run())
    assert not at.exception


def test_summary_line_reports_pairs_error_and_total_adjustment():
    at, _ = _run()
    text = " ".join(m.value for m in at.markdown)
    assert "2 pairs" in text
    assert "mean error 0.4" in text  # mean of 0.5 and 0.3
    assert "total adjustment -0.5 mg/L over 1 events (estimated from readings)" in text
    assert any("check-point deltas" in c.value for c in at.caption)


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


def _pairs(charts):
    scatter = [c for c in charts if c["key"] == "calfoul_scatter"][-1]
    return scatter["spec"]["series"][1]["data"]


def _choose_reconstructed(at):
    next(r for r in at.radio if r.label == "Sensor signal").set_value("Reconstructed").run()


def test_the_reconstructed_toggle_undoes_the_adjustments_in_effect_on_plot_two():
    _, as_found = _run()
    # the 2026-03-01 validation saw 16.3 through y = -0.5 + x, so the instrument's raw was 16.8
    assert [d[:2] for d in _pairs(as_found)] == [[10.0, 10.5], [16.0, 16.3]]
    _, reconstructed = _run(interact=_choose_reconstructed)
    assert [d[:2] for d in _pairs(reconstructed)] == [[10.0, 10.5], [16.0, 16.8]]


def test_the_reconstruction_panel_plots_recorded_and_reconstructed_values():
    _, charts = _run()
    payload = next(c for c in charts if c["key"] == "calfoul_reconstruction")["payload"]
    recorded, reconstructed = payload["panels"][0]["series"]
    assert recorded["v"] == [9.0, 9.5]
    assert reconstructed["v"] == [9.0, 10.0]  # 9.5 = -0.5 + 10.0


def _press_save(at):
    at.button(key="calibration_fouling_save_derived").click().run()


def test_saving_the_derived_series_defaults_to_viewed_bounds_without_client_values():
    saved: list = []
    ts_calls: list = []
    picked = (date(2026, 1, 15), date(2026, 2, 15))

    def press_save_and_record(at):
        ts_calls.clear()
        _press_save(at)

    at, _ = _run(
        {"calibration_fouling_range": picked},
        saved=saved,
        ts_calls=ts_calls,
        interact=press_save_and_record,
    )
    assert not at.exception
    ((channel_id, payload),) = saved
    assert channel_id == 25
    assert "values" not in payload
    assert "method_parameters" not in payload
    assert payload["start"].startswith("2026-01-15T00:00:00")
    assert payload["end"].startswith("2026-02-15T23:59:59")
    # Save must not fetch full-history timeseries from the client (only the viewed window on rerun)
    assert all(start is not None and end is not None for _, start, end in ts_calls)
    assert any("derived channel 99" in s.value for s in at.success)


def test_saving_an_unchanged_series_says_it_is_already_up_to_date():
    at, _ = _run(saved=[], interact=_press_save, status="unchanged")
    assert any("already up to date" in s.value for s in at.success)


def test_full_history_checkbox_omits_bounds_so_server_reconstructs_all():
    saved: list = []

    def check_and_save(at):
        at.checkbox(key="calibration_fouling_full_history").check().run()
        _press_save(at)

    at, _ = _run(saved=saved, interact=check_and_save)
    assert not at.exception
    ((channel_id, payload),) = saved
    assert channel_id == 25
    assert "start" not in payload
    assert "end" not in payload


def test_a_curve_that_cannot_be_inverted_is_reported_and_the_page_falls_back_to_as_found():
    bad = {
        "input_min": -5.0, "input_max": 5.0,
        "coefficients": [{"power": 2, "value": -1.0}],
    }
    history = {**HISTORY, "events": [*HISTORY["events"][:3], _event(9, "Calibration", "2026-02-02T09:00:00", [], bad)]}
    at, _ = _run(history=history)
    assert not at.exception
    radio = next(r for r in at.radio if r.label == "Sensor signal")
    assert list(radio.options) == ["As found"]
    assert any("not monotonic" in c.value for c in at.caption)


def test_the_plot_undoes_calibrations_made_before_the_selected_range():
    series = {"data": [{"timestamp": "2026-02-20T12:00:00", "value": 9.5}]}

    def history(start, end):
        if start is None:
            return HISTORY
        return {**HISTORY, "events": [e for e in HISTORY["events"] if e["start_datetime"] >= "2026-02-15"]}

    _, charts = _run(
        {"calibration_fouling_range": (date(2026, 2, 15), date(2026, 3, 10))},
        history=history,
        series=series,
    )
    reconstruction = next(c for c in charts if c["key"] == "calfoul_reconstruction")
    assert reconstruction["payload"]["panels"][0]["series"][1]["v"] == [10.0]


def test_values_outside_a_curve_range_are_reported_from_server_response():
    at, _ = _run(saved=[], interact=_press_save, left_out=1)
    assert any("1 values outside a curve's range" in s.value for s in at.success)


def _chart(charts, key):
    entry = [c for c in charts if c["key"] == key][-1]
    return entry["payload"] if entry["kind"] == "uplot" else entry["spec"]


EST_HISTORY = {
    **HISTORY,
    "unit_id": 5,
    "events": [
        _event(1, "Calibration", "2026-01-01T09:00:00", [_reading(10.0, 11.0, 11.0)]),
        _event(2, "Calibration", "2026-03-01T09:00:00", [_reading(10.0, 10.5, 10.5)]),
    ],
}


def _parameter_points(charts):
    payload = _chart(charts, "calfoul_parameters")
    return [
        payload["panels"][0]["series"][0]["v"],
        payload["panels"][1]["series"][0]["v"],
    ]


def test_the_parameter_plot_is_the_same_for_a_later_range_start():
    _, full = _run(
        {"calibration_fouling_range": (date(2026, 1, 1), date(2026, 4, 1))}, history=EST_HISTORY
    )
    _, later = _run(
        {"calibration_fouling_range": (date(2026, 2, 1), date(2026, 4, 1))}, history=EST_HISTORY
    )
    offsets_full, slopes_full = _parameter_points(full)
    offsets_later, slopes_later = _parameter_points(later)
    assert offsets_full[1:] == offsets_later == [1.5]
    assert slopes_full[1:] == slopes_later


def test_fouling_mode_names_what_it_shows_and_hides_the_signal_choice():
    at, charts = _run(interact=lambda at: at.radio[0].set_value("Fouling drift").run())
    assert not any(r.label == "Sensor signal" for r in at.radio)
    scatter = _chart(charts, "calfoul_scatter")
    assert "after cleaning" in scatter["xAxis"]["name"]
    error = _chart(charts, "calfoul_error")
    assert "fouling bias (before − after)" in error["panels"][0]["y_axes"][0]["label"]
    assert "estimated from readings" in error["panels"][1]["title"]
    assert "fouling bias" in error["panels"][1]["title"]
    assert "estimated" in _chart(charts, "calfoul_tukey")["title"]["subtext"]
    assert "total fouling bias (before − after)" in " ".join(m.value for m in at.markdown)


def test_the_reconstruction_panel_stays_when_no_event_falls_in_the_range():
    at, charts = _run({"calibration_fouling_range": (date(2026, 6, 1), date(2026, 7, 1))})
    assert any("No calibration" in i.value for i in at.info)
    assert "calfoul_reconstruction" in [c["key"] for c in charts] or any(
        "No data for this channel" in i.value for i in at.info
    )


def test_overlay_offers_only_non_derived_sensors_in_the_same_unit():
    channels = {
        **CHANNELS,
        4: [
            {"channel_id": 26, "tag_name": "NH4-B/Ammonium", "parameter_id": 11, "unit_id": 5},
            {"channel_id": 28, "tag_name": "NH4-B/mg", "parameter_id": 11, "unit_id": 9},
            {"channel_id": 29, "tag_name": "NH4-B/derived", "parameter_id": 11, "unit_id": 5,
             "produced_by_step_id": 7},
        ],
    }
    channels[3] = [{"channel_id": 25, "tag_name": "NH4-A/Ammonium", "parameter_id": 11, "unit_id": 5}]
    with patch.dict(CHANNELS, channels, clear=True):
        at, _ = _run()
    overlay = next(m for m in at.multiselect if m.label == "Overlay other sensors")
    assert list(overlay.options) == ["NH4-B/Ammonium"]


def test_both_save_outcomes_report_the_values_left_out():
    for status in ("created", "unchanged"):
        at, _ = _run(saved=[], interact=_press_save, status=status, left_out=1)
        assert any("1 values outside a curve's range" in s.value for s in at.success), status


def test_the_recorded_signal_is_drawn_in_time_order_whatever_order_the_api_answers():
    shuffled = {"data": list(reversed(SERIES["data"]))}
    _, charts = _run(series=shuffled)
    recorded = _chart(charts, "calfoul_reconstruction")["panels"][0]["series"][0]
    assert recorded["t"] == sorted(recorded["t"])


def test_both_signal_lines_run_forward_in_time_on_a_ranged_view():
    stamps = ["2026-02-20T12:00:00", "2026-02-18T12:00:00", "2026-02-25T12:00:00", "2026-02-19T12:00:00"]
    series = {"data": [{"timestamp": t, "value": 9.5 + i} for i, t in enumerate(stamps)]}
    _, charts = _run(
        {"calibration_fouling_range": (date(2026, 2, 15), date(2026, 3, 10))}, series=series
    )
    lines = _chart(charts, "calfoul_reconstruction")["panels"][0]["series"]
    assert [s["name"] for s in lines] == ["Recorded", "Reconstructed"]
    for line in lines:
        assert line["t"] == sorted(line["t"])
        drawn_times = [t for t, v in zip(line["t"], line["v"]) if v is not None]
        assert len(drawn_times) == len(stamps)
        assert drawn_times == sorted(drawn_times)


def test_fouling_mode_summary_says_fouling_bias_not_error():
    at, _ = _run(interact=lambda at: at.radio[0].set_value("Fouling drift").run())
    text = " ".join(m.value for m in at.markdown)
    assert "mean fouling bias (before − after)" in text
    assert "mean error" not in text


def test_the_first_section_is_named_after_what_the_mode_plots():
    at, _ = _run()
    assert "Error over time" in [s.value for s in at.subheader]
    at, _ = _run(interact=lambda at: at.radio[0].set_value("Fouling drift").run())
    names = [s.value for s in at.subheader]
    assert "Fouling bias over time" in names
    assert "Error over time" not in names


def test_windowed_fouling_plot_retains_first_cleaning_from_prior_cleaning():
    # Cleaning 1 is on 2026-01-01 (before window), Cleaning 2 on 2026-01-11 (inside window).
    _, charts = _run(
        {"calibration_fouling_range": (date(2026, 1, 5), date(2026, 2, 5))}
    )
    fouling_chart = _chart(charts, "calfoul_fouling")
    assert fouling_chart["series"][0]["data"] == [[10.0, 2.5], [20.0, 5.0]]


def test_page_passes_unit_id_to_parameter_history_and_notes_repeated_loa():
    transfer_history = {
        **HISTORY,
        "unit_id": 5,
        "events": [
            _event(
                1,
                "Calibration",
                "2026-01-01T09:00:00",
                [],
                {
                    "input_unit_id": 9,
                    "input_unit_name": "mV",
                    "coefficients": [{"power": 0, "value": -20.0}, {"power": 1, "value": 0.1}],
                },
            ),
            _event(
                2,
                "Calibration",
                "2026-02-01T09:00:00",
                [],
                {
                    "input_unit_id": 5,
                    "input_unit_name": "mg/L",
                    "coefficients": [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.02}],
                },
            ),
        ],
    }
    at, charts = _run(history=transfer_history)
    assert not at.exception
    offsets, gains = _parameter_points(charts)
    assert offsets == [-20.0, -0.5]
    assert gains == [1.02]  # 0.1 mV transfer sensitivity omitted
    assert any("Bland & Altman 2007" in c.value for c in at.caption)


def test_save_derived_series_displays_exact_date_span_and_explains_api_errors():
    from app.api_client import APIError

    at, _ = _run({"calibration_fouling_range": (date(2026, 1, 15), date(2026, 2, 15))})
    assert any(
        "Save scope:" in c.value
        and "2026-01-15 00:00 UTC → 2026-02-15 23:59 UTC" in c.value
        for c in at.caption
    )

    at_saved, _ = _run(
        {"calibration_fouling_range": (date(2026, 1, 15), date(2026, 2, 15))},
        saved=[],
        interact=_press_save,
    )
    assert any("2026-01-15 00:00 UTC → 2026-02-15 23:59 UTC" in s.value for s in at_saved.success)
    assert at_saved.toast

    at_err, _ = _run(
        interact=_press_save,
        put_error=APIError(500, "internal crash"),
    )
    assert any("Nothing was saved" in e.value for e in at_err.error)

