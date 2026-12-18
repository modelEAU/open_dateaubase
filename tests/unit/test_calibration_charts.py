"""Option builders for the Calibration & Fouling page."""

from __future__ import annotations

from datetime import datetime

from open_dateaubase.calibration import analysis as ca
from app.components import calibration_charts as cc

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


def test_tukey_plots_error_against_pair_mean_with_limits_of_agreement():
    option = cc.tukey_option(PAIRS, "mg/L", tolerance=0.25)
    assert [d[0] for d in _line_values(option, "Pairs")] == [2.05, 10.25, 16.15]
    labels = [m["label"]["formatter"].split()[0] for m in option["series"][0]["markLine"]["data"]]
    assert labels == ["+tol", "-tol", "bias", "+1.96", "-1.96"]


def test_tolerance_band_is_off_by_default():
    option = cc.error_over_time_option(PAIRS, [], "mg/L")
    assert len(option["series"][0]["markLine"]["data"]) == 1  # the zero line only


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


def test_reported_parameters_are_solid_and_estimates_hollow():
    histories = {
        "A": [
            ca.CurveParameters(1, datetime(2026, 1, 1), -0.1, 1.0, False),
            ca.CurveParameters(2, datetime(2026, 2, 1), -0.2, 0.98, True),
        ]
    }
    option = cc.parameters_option(histories, "mg/L")
    offset = _line_values(option, "A")
    assert "itemStyle" not in offset[0]
    assert offset[1]["itemStyle"]["color"] == "#ffffff"
    assert "estimated from readings" in option["title"]["subtext"]


def test_reconstruction_plot_shades_only_the_estimated_stretches():
    rows = [{"timestamp": "2026-01-01T00:00:00", "value": 1.0}]
    span = (datetime(2026, 1, 1), datetime(2026, 1, 2))
    shaded = cc.reconstruction_option(rows, rows, [span], "mg/L")
    assert shaded["series"][0]["markArea"]["data"][0][0]["xAxis"] == "2026-01-01T00:00:00"
    assert "markArea" not in cc.reconstruction_option(rows, rows, [], "mg/L")["series"][0]


def test_reconstruction_plot_rounds_values_for_display():
    rows = [{"timestamp": "2026-01-01T00:00:00", "value": 8.421369450714824}]
    option = cc.reconstruction_option(rows, rows, [], "mg/L")
    assert option["series"][1]["data"] == [["2026-01-01T00:00:00", 8.421]]


def test_cumulative_axis_title_fits_beside_the_axis_and_the_estimate_is_in_the_subtitle():
    option = cc.error_over_time_option(PAIRS, [], "mg/L", total_label="total adjustment")
    axis = option["yAxis"][1]
    assert axis["name"] == "cumulative (mg/L), est."
    assert axis["nameLocation"] == "middle"
    assert axis["nameGap"] < option["grid"][1]["left"]
    assert "estimated from readings" in option["title"]["subtext"]


def test_every_value_axis_title_sits_inside_the_grid_margin():
    options = [
        cc.error_over_time_option(PAIRS, [], "mg/L", error_label="fouling bias (before − after)"),
        cc.sensor_vs_reference_option(PAIRS, "mg/L", "As found"),
        cc.tukey_option(PAIRS, "mg/L"),
        cc.fouling_option([], None, "mg/L"),
        cc.parameters_option({}, "mg/L"),
        cc.reconstruction_option([], [], [], "mg/L"),
    ]
    for option in options:
        axes = option["yAxis"] if isinstance(option["yAxis"], list) else [option["yAxis"]]
        grids = option["grid"] if isinstance(option["grid"], list) else [option["grid"]]
        for axis in axes:
            assert axis["nameLocation"] == "middle"
            assert all(axis["nameGap"] + 14 <= grid["left"] for grid in grids)


def test_cumulative_subtitle_sits_over_the_cumulative_panel():
    option = cc.error_over_time_option(PAIRS, [], "mg/L")
    first, second = option["grid"]
    first_bottom = float(first["height"].rstrip("%"))  # percent of the chart, after a 50px head
    title_top = float(option["title"]["top"].rstrip("%"))
    assert title_top > first_bottom
    assert title_top < float(second["top"].rstrip("%"))
