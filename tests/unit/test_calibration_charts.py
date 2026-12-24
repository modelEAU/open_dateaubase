"""Chart builder tests for the Calibration & Fouling page."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from open_dateaubase.calibration import analysis as ca
from app.components import calibration_charts as cc
from app.components import theme

PAIRS = [
    ca.Pair(1, datetime(2026, 1, 1), "Calibration", 2.1, 2.0),
    ca.Pair(2, datetime(2026, 2, 1), "Validation", 10.5, 10.0),
    ca.Pair(3, datetime(2026, 3, 1), "Validation", 16.3, 16.0),
]


def _line_values(option, name):
    series = next(s for s in option["series"] if s["name"] == name)
    return series["data"]


def test_scatter_has_a_one_to_one_line_spanning_the_data():
    option = cc.sensor_vs_reference_option(PAIRS, "mg/L", "As found")
    assert _line_values(option, "1:1") == [[2.0, 2.0], [16.3, 16.3]]
    assert [d[:2] for d in _line_values(option, "Pairs")] == [[2.0, 2.1], [10.0, 10.5], [16.0, 16.3]]
    assert json.dumps(theme.apply_echarts_theme(option))


def test_tukey_plots_error_against_reference_with_finite_sample_t_loa():
    option = cc.tukey_option(PAIRS, "mg/L", tolerance=0.25)
    assert [d[0] for d in _line_values(option, "Pairs")] == [2.0, 10.0, 16.0]
    assert option["xAxis"]["name"] == "reference (mg/L)"
    mark_lines = option["series"][0]["markLine"]["data"]
    labels = [m["label"]["formatter"].split()[0] for m in mark_lines]
    assert labels == ["+tol", "-tol", "bias", "+4.30", "-4.30"]
    summary = ca.summarize_errors(PAIRS)
    assert summary.mean is not None and summary.sd is not None
    assert mark_lines[3]["yAxis"] == pytest.approx(summary.mean + 4.302653 * summary.sd)
    assert mark_lines[4]["yAxis"] == pytest.approx(summary.mean - 4.302653 * summary.sd)
    assert json.dumps(theme.apply_echarts_theme(option))


def test_tukey_omits_loa_below_three_pairs_and_converges_to_normal_for_large_n():
    opt_two = cc.tukey_option(PAIRS[:2], "mg/L")
    labels_two = [m["label"]["formatter"].split()[0] for m in opt_two["series"][0]["markLine"]["data"]]
    assert labels_two == ["bias"]

    many = [
        ca.Pair(i, datetime(2026, 1, 1) + timedelta(hours=i), "Validation", 10.0 + (i % 3) * 0.1, 10.0)
        for i in range(1200)
    ]
    opt_many = cc.tukey_option(many, "mg/L")
    labels_many = [m["label"]["formatter"].split()[0] for m in opt_many["series"][0]["markLine"]["data"]]
    assert labels_many == ["bias", "+1.96", "-1.96"]


def test_tolerance_band_is_off_by_default_and_on_when_set():
    payload = cc.error_over_time_payload(PAIRS, [], "mg/L")
    assert len(payload["panels"][0]["hlines"]) == 1  # the zero line only
    assert payload["panels"][0]["hlines"][0]["value"] == 0.0

    with_tol = cc.error_over_time_payload(PAIRS, [], "mg/L", tolerance=0.5)
    assert [h["value"] for h in with_tol["panels"][0]["hlines"]] == [0.0, 0.5, -0.5]
    assert json.dumps(with_tol)


def test_fouling_subtitle_carries_the_rate_and_the_estimate_label():
    points = [
        ca.FoulingPoint(2, datetime(2026, 1, 11), 10.0, 2.0),
        ca.FoulingPoint(3, datetime(2026, 1, 31), 20.0, 6.0),
        ca.FoulingPoint(4, datetime(2026, 2, 10), 10.0, 2.5),
    ]
    option = cc.fouling_option(points, ca.fit_drift_rate(points), "mg/L")
    assert "estimated from readings" in option["title"]["subtext"]
    assert "mg/L/day" in option["title"]["subtext"]
    assert [s["name"] for s in option["series"]] == ["Cleanings", "Linear fit"]
    assert json.dumps(theme.apply_echarts_theme(option))


def test_reported_parameters_are_solid_and_estimates_hollow():
    histories = {
        "A": [
            ca.CurveParameters(1, datetime(2026, 1, 1), -0.1, 1.0, False),
            ca.CurveParameters(2, datetime(2026, 2, 1), -0.2, 0.98, True),
        ]
    }
    payload = cc.parameters_payload(histories, "mg/L")
    offset_markers = payload["panels"][0]["series"][0]["markers"]
    assert offset_markers[0]["hollow"] is False
    assert offset_markers[1]["hollow"] is True
    assert "estimated from readings" in payload["subtitle"]
    assert json.dumps(payload)


def test_parameters_payload_separates_transfer_curves_and_marks_assumed_gain_and_higher_degree():
    histories = {
        "A": [
            ca.CurveParameters(
                1, datetime(2026, 1, 1), -20.0, 0.1, False, is_transfer=True, input_unit_name="mV"
            ),
            ca.CurveParameters(2, datetime(2026, 2, 1), -0.2, 1.0, True, gain_assumed=True),
            ca.CurveParameters(3, datetime(2026, 3, 1), 0.1, 0.99, False, degree=2),
        ]
    }
    payload = cc.parameters_payload(histories, "mg/L")
    offset_series = payload["panels"][0]["series"][0]
    slope_series = payload["panels"][1]["series"][0]
    assert len(offset_series["v"]) == 3
    assert len(slope_series["v"]) == 2  # transfer sensitivity omitted from dimensionless gain
    assert slope_series["v"] == [1.0, 0.99]
    assert slope_series["markers"][0]["symbol"] == "diamond"
    assert slope_series["markers"][0]["hollow"] is True
    assert slope_series["markers"][0]["dashed"] is True
    assert slope_series["markers"][1]["symbol"] == "triangle"
    assert slope_series["markers"][1]["degree"] == 2
    subtitle = payload["subtitle"]
    assert "omitted from dimensionless gain" in subtitle
    assert "mV" in subtitle
    assert "assumed gain" in subtitle
    assert "degree" in subtitle


def test_reconstruction_payload_shades_only_the_estimated_stretches():
    rows = [{"timestamp": "2026-01-01T00:00:00", "value": 1.0}]
    span = (datetime(2026, 1, 1), datetime(2026, 1, 2))
    shaded = cc.reconstruction_payload(rows, rows, [span], "mg/L")
    assert len(shaded["panels"][0]["bands"]) == 1
    assert "shaded:" in shaded["subtitle"]
    unshaded = cc.reconstruction_payload(rows, rows, [], "mg/L")
    assert unshaded["panels"][0]["bands"] == []
    assert unshaded["subtitle"] == ""
    assert json.dumps(shaded)


def test_reconstruction_payload_rounds_values_for_display():
    rows = [{"timestamp": "2026-01-01T00:00:00", "value": 8.421369450714824}]
    payload = cc.reconstruction_payload(rows, rows, [], "mg/L")
    assert payload["panels"][0]["series"][1]["v"] == [8.421]


def test_cumulative_axis_title_and_estimate_subtitle_on_error_over_time():
    payload = cc.error_over_time_payload(PAIRS, [], "mg/L", total_label="total adjustment")
    assert payload["panels"][0]["y_axes"][0]["label"] == "error (mg/L)"
    assert payload["panels"][1]["y_axes"][0]["label"] == "cumulative (mg/L), est."
    assert payload["panels"][1]["series"][0]["style"] == "step"
    assert "estimated from readings" in payload["panels"][1]["title"]


def test_every_echarts_value_axis_title_sits_inside_the_grid_margin():
    options = [
        cc.sensor_vs_reference_option(PAIRS, "mg/L", "As found"),
        cc.tukey_option(PAIRS, "mg/L"),
        cc.fouling_option([], None, "mg/L"),
    ]
    for option in options:
        axes = option["yAxis"] if isinstance(option["yAxis"], list) else [option["yAxis"]]
        grids = option["grid"] if isinstance(option["grid"], list) else [option["grid"]]
        for axis in axes:
            assert axis["nameLocation"] == "middle"
            assert all(axis["nameGap"] + 14 <= grid["left"] for grid in grids)
