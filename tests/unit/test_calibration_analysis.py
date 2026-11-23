"""Hand-computed checks of the calibration history analysis."""

from __future__ import annotations

from datetime import datetime

import pytest

from app import calibration_analysis as ca


def _reading(found, left=None, reference=None):
    return {
        "as_found_value": found,
        "as_left_value": left,
        "reference": None if reference is None else {"value": reference},
    }


def _event(event_id, kind, when, readings, curve=None):
    return {
        "event_id": event_id,
        "event_kind_name": kind,
        "start_datetime": when,
        "readings": readings,
        "curve": curve,
    }


EVENTS = [
    _event(3, "Validation", "2026-02-15T10:00:00", [_reading(5.3, None, 5.0)]),
    _event(2, "Calibration", "2026-02-01T10:00:00",
           [_reading(10.5, 10.0, 10.0), _reading(20.9, 20.0, 20.0)]),
    _event(1, "Calibration", "2026-01-01T10:00:00", [_reading(2.1, 2.0, 2.0)]),
    _event(4, "Cleaning", "2026-01-05T10:00:00", [_reading(8.0, 7.0)]),
]


def test_pairs_are_chronological_and_follow_the_mode():
    pairs = ca.build_pairs(EVENTS, ca.MODES["Sensor drift"])
    assert [p.event_id for p in pairs] == [1, 2, 2, 3]
    assert [round(p.error, 6) for p in pairs] == [0.1, 0.5, 0.9, 0.3]
    assert pairs[1].mean == pytest.approx(10.25)


def test_a_reading_without_a_reference_makes_no_pair():
    events = [_event(1, "Calibration", "2026-01-01T00:00:00", [_reading(2.1, 2.0)])]
    assert ca.build_pairs(events, ca.MODES["Sensor drift"]) == []


def test_fouling_mode_takes_the_after_reading_as_reference():
    pairs = ca.build_pairs(EVENTS, ca.MODES["Fouling drift"])
    assert [(p.sensor, p.reference, p.error) for p in pairs] == [(8.0, 7.0, 1.0)]


def test_error_summary_is_mean_and_sample_sd():
    summary = ca.summarize_errors(ca.build_pairs(EVENTS, ca.MODES["Sensor drift"]))
    assert summary.n == 4
    assert summary.mean == pytest.approx(0.45)
    assert summary.sd == pytest.approx(0.341565, abs=1e-6)  # sqrt(0.35 / 3)


def test_error_summary_of_one_pair_has_no_sd():
    summary = ca.summarize_errors(ca.build_pairs(EVENTS[:1], ca.MODES["Sensor drift"]))
    assert (summary.n, summary.sd) == (1, None)


def test_cumulative_adjustment_adds_the_mean_as_left_minus_as_found():
    steps = ca.cumulative_adjustment(EVENTS, ca.MODES["Sensor drift"])
    assert [a.event_id for a in steps] == [1, 2]  # the validation changed nothing
    assert [a.step for a in steps] == pytest.approx([-0.1, -0.7])
    assert [a.total for a in steps] == pytest.approx([-0.1, -0.8])


def test_fit_line_slope_and_its_standard_error():
    fit = ca.fit_line([1, 2, 3, 4], [2, 4, 5, 8])
    assert fit.slope == pytest.approx(1.9)
    assert fit.intercept == pytest.approx(0.0)
    assert fit.se_slope == pytest.approx(0.264575, abs=1e-6)  # sqrt(0.7 / 2 / 5)


def test_fit_line_needs_spread_in_x_and_three_points_for_an_error():
    assert ca.fit_line([1], [1]) is None
    assert ca.fit_line([2, 2], [1, 3]) is None
    assert ca.fit_line([0, 10], [1, 5]).se_slope is None


def test_fouling_points_use_days_since_the_previous_cleaning():
    events = [
        _event(1, "Cleaning", "2026-01-01T00:00:00", []),
        _event(2, "Cleaning", "2026-01-11T00:00:00", [_reading(5.0, 3.0)]),
        _event(3, "Cleaning", "2026-01-31T12:00:00", [_reading(9.0, 3.0), _reading(8.0, 4.0)]),
    ]
    points = ca.fouling_points(events)
    assert [(p.event_id, p.days_since_previous, p.drift) for p in points] == [
        (2, 10.0, 2.0),
        (3, 20.5, 5.0),
    ]
    rate = ca.fit_drift_rate(points)
    assert rate.slope == pytest.approx(3 / 10.5)


def test_estimate_from_one_reading_is_an_offset():
    est = ca.estimated_parameters(EVENTS[2])
    assert (est.offset, est.slope, est.estimated) == (pytest.approx(-0.1), 1.0, True)


def test_estimate_from_two_readings_is_offset_and_slope():
    est = ca.estimated_parameters(EVENTS[1])
    slope = 10.0 / 10.4
    assert est.slope == pytest.approx(slope)
    assert est.offset == pytest.approx(10.0 - slope * 10.5)


def test_reported_curve_wins_over_the_estimate():
    curve = {"coefficients": [{"power": 0, "value": -0.0757}, {"power": 1, "value": 0.99}]}
    event = _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(2.1, 2.0, 2.0)], curve)
    (params,) = ca.parameter_history([event])
    assert (params.offset, params.slope, params.estimated) == (-0.0757, 0.99, False)


def test_parameter_history_is_calibrations_only_and_chronological():
    history = ca.parameter_history(EVENTS)
    assert [p.event_id for p in history] == [1, 2]
    assert history[0].when == datetime(2026, 1, 1, 10)


def test_an_estimated_point_is_the_absolute_curve_in_effect_after_the_event():
    reported = {"coefficients": [{"power": 0, "value": -1.5}, {"power": 1, "value": 1.05}]}
    events = [
        _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(5.0, 5.0)], None),
        _event(2, "Calibration", "2026-02-01T00:00:00", [_reading(10.0, 10.0)], reported),
        _event(3, "Calibration", "2026-03-01T00:00:00", [_reading(10.0, 10.5)], None),
        _event(4, "Calibration", "2026-04-01T00:00:00",
               [_reading(2.0, 2.0), _reading(20.0, 22.0)], None),
    ]
    first, second, third, fourth = ca.parameter_history(events)
    assert (first.offset, first.slope) == (pytest.approx(0.0), pytest.approx(1.0))
    assert (second.offset, second.slope) == (-1.5, 1.05)
    # 0.5 + (-1.5 + 1.05 x)
    assert (third.offset, third.slope) == (pytest.approx(-1.0), pytest.approx(1.05))
    # gain 20/18 and offset 2 - 2*20/18 applied on top of the previous curve
    gain = 20.0 / 18.0
    assert fourth.slope == pytest.approx(1.05 * gain)
    assert fourth.offset == pytest.approx((2.0 - 2.0 * gain) + gain * -1.0)
