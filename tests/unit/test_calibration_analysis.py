"""Hand-computed checks of the calibration history analysis."""

from __future__ import annotations

from datetime import datetime

import pytest

from open_dateaubase.calibration import analysis as ca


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
    assert fit is not None
    assert fit.slope == pytest.approx(1.9)
    assert fit.intercept == pytest.approx(0.0)
    assert fit.se_slope == pytest.approx(0.264575, abs=1e-6)  # sqrt(0.7 / 2 / 5)


def test_fit_line_needs_spread_in_x_and_three_points_for_an_error():
    assert ca.fit_line([1], [1]) is None
    assert ca.fit_line([2, 2], [1, 3]) is None
    fit_two = ca.fit_line([0, 10], [1, 5])
    assert fit_two is not None
    assert fit_two.se_slope is None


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
    assert rate is not None
    assert rate.slope == pytest.approx(3 / 10.5)


def test_fit_drift_rate_handles_identical_periodic_intervals():
    events = [
        _event(1, "Cleaning", "2026-01-01T00:00:00", []),
        _event(2, "Cleaning", "2026-01-08T00:00:00", [_reading(5.0, 3.6)]),  # 1.4 over 7d
        _event(3, "Cleaning", "2026-01-15T00:00:00", [_reading(5.1, 3.0)]),  # 2.1 over 7d
        _event(4, "Cleaning", "2026-01-22T00:00:00", [_reading(6.0, 3.2)]),  # 2.8 over 7d
        _event(5, "Cleaning", "2026-01-29T00:00:00", [_reading(5.4, 3.3)]),  # 2.1 over 7d
    ]
    points = ca.fouling_points(events)
    assert len(points) == 4
    assert all(p.days_since_previous == pytest.approx(7.0) for p in points)
    rate = ca.fit_drift_rate(points)
    assert rate is not None
    assert rate.intercept == 0.0
    assert rate.slope == pytest.approx(0.3)  # mean(2.1) / 7.0
    assert rate.n == 4
    assert rate.se_slope is not None
    assert rate.se_slope > 0.0


def test_estimate_from_one_reading_is_an_offset():
    est = ca.estimated_parameters(EVENTS[2])
    assert est is not None
    assert (est.offset, est.slope, est.estimated) == (pytest.approx(-0.1), 1.0, True)


def test_estimate_from_two_readings_is_offset_and_slope():
    est = ca.estimated_parameters(EVENTS[1])
    assert est is not None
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
        _event(2, "Calibration", "2026-02-01T00:00:00", [_reading(10.0, 10.0)], reported),
        _event(3, "Calibration", "2026-03-01T00:00:00", [_reading(10.0, 10.5)], None),
        _event(4, "Calibration", "2026-04-01T00:00:00",
               [_reading(2.0, 2.0), _reading(20.0, 22.0)], None),
    ]
    second, third, fourth = ca.parameter_history(events)
    assert (second.offset, second.slope) == (-1.5, 1.05)
    # 0.5 + (-1.5 + 1.05 x)
    assert (third.offset, third.slope) == (pytest.approx(-1.0), pytest.approx(1.05))
    # gain 20/18 and offset 2 - 2*20/18 applied on top of the previous curve
    gain = 20.0 / 18.0
    assert fourth.slope == pytest.approx(1.05 * gain)
    assert fourth.offset == pytest.approx((2.0 - 2.0 * gain) + gain * -1.0)


def test_an_action_that_changed_no_value_has_no_estimate():
    event = _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(5.0, 5.0), _reading(8.0, 8.0)])
    assert ca.estimated_parameters(event) is None
    assert ca.parameter_history([event]) == []


def test_an_estimate_from_one_reading_says_the_gain_was_assumed():
    one = ca.estimated_parameters(_event(1, "Calibration", "2026-01-01T00:00:00", [_reading(5.0, 5.5)]))
    assert one is not None
    assert (one.offset, one.slope, one.gain_assumed) == (0.5, 1.0, True)
    two = ca.estimated_parameters(
        _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(5.0, 5.5), _reading(10.0, 11.0)])
    )
    assert two is not None
    assert two.gain_assumed is False


OFFSET_ONLY = {"coefficients": [{"power": 0, "value": 0.4}]}


def test_an_offset_only_curve_has_gain_one():
    event = _event(1, "Calibration", "2026-01-01T00:00:00", [], OFFSET_ONLY)
    params = ca.reported_parameters(event)
    assert params is not None
    assert (params.offset, params.slope) == (0.4, 1.0)
    assert ca.curve_polynomial(OFFSET_ONLY)(10.0) == pytest.approx(10.4)
    ((history),) = ca.parameter_history([event])
    assert (history.offset, history.slope) == (0.4, 1.0)


def test_cleaning_effect_is_before_minus_after_everywhere():
    event = _event(1, "Cleaning", "2026-01-05T10:00:00", [_reading(8.0, 7.0), _reading(6.0, 5.5)])
    assert ca.fouling_bias(event) == pytest.approx(0.75)
    (adjustment,) = ca.cumulative_adjustment([event], ca.MODES["Fouling drift"])
    assert adjustment.step == pytest.approx(0.75)
    pair = ca.build_pairs([event], ca.MODES["Fouling drift"])[0]
    assert pair.error == pytest.approx(1.0)


def test_a_reported_curve_without_as_left_still_adjusts_the_cumulative_total():
    curve = {"input_unit_id": 5, "coefficients": [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.0}]}
    event = _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(10.0, None, 10.0)], curve)
    (adjustment,) = ca.cumulative_adjustment([event], ca.MODES["Sensor drift"], unit_id=5)
    assert adjustment.step == pytest.approx(-0.5)
    transfer = {**curve, "input_unit_id": 9}
    event = {**event, "curve": transfer}
    assert ca.cumulative_adjustment([event], ca.MODES["Sensor drift"], unit_id=5) == []


def test_parameters_are_limited_to_the_range_after_composing_the_whole_history():
    events = [
        _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(10.0, 11.0)]),
        _event(2, "Calibration", "2026-03-01T00:00:00", [_reading(10.0, 10.5)]),
    ]
    in_range = ca.within(
        ca.parameter_history(events), datetime(2026, 2, 1), datetime(2026, 4, 1)
    )
    (second,) = in_range
    assert second.offset == pytest.approx(1.5)  # 0.5 on top of the +1 in effect
    assert ca.parameter_history(events[1:])[0].offset == pytest.approx(0.5)


def _curve(*coefficients, input_unit_id=5, input_min=None, input_max=None):
    return {
        "input_unit_id": input_unit_id,
        "input_min": input_min,
        "input_max": input_max,
        "coefficients": [{"power": p, "value": v} for p, v in enumerate(coefficients)],
    }


def test_sequential_reported_offset_curves_without_as_left_do_not_double_count():
    events = [
        _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(10.0, None, 10.0)], _curve(-1.0, 1.0)),
        _event(2, "Calibration", "2026-02-01T00:00:00", [_reading(9.0, None, 10.0)], _curve(-1.2, 1.0)),
        _event(3, "Calibration", "2026-03-01T00:00:00", [_reading(8.8, None, 10.0)], _curve(-0.9, 1.0)),
    ]
    steps = ca.cumulative_adjustment(events, ca.MODES["Sensor drift"], unit_id=5)
    assert [a.event_id for a in steps] == [1, 2, 3]
    assert [a.step for a in steps] == pytest.approx([-1.0, -0.2, 0.3])
    assert [a.total for a in steps] == pytest.approx([-1.0, -1.2, -0.9])


def test_sequential_reported_slope_and_offset_curves_without_as_left():
    # p1(x) = -0.5 + 1.05 * x at raw [10, 20] -> [10.0, 20.5], mean shift = (0.0 + 0.5)/2 = 0.25
    # p2(x) = -0.8 + 1.10 * x at same raw [10, 20] (found = [10.0, 20.5]) -> [10.2, 21.2],
    # incremental mean shift = ((10.2 - 10.0) + (21.2 - 20.5)) / 2 = 0.45, cumulative = 0.70
    events = [
        _event(
            1,
            "Calibration",
            "2026-01-01T00:00:00",
            [_reading(10.0, None, 10.0), _reading(20.0, None, 20.0)],
            _curve(-0.5, 1.05),
        ),
        _event(
            2,
            "Calibration",
            "2026-02-01T00:00:00",
            [_reading(10.0, None, 10.0), _reading(20.5, None, 20.0)],
            _curve(-0.8, 1.10),
        ),
    ]
    steps = ca.cumulative_adjustment(events, ca.MODES["Sensor drift"], unit_id=5)
    assert [a.step for a in steps] == pytest.approx([0.25, 0.45])
    assert [a.total for a in steps] == pytest.approx([0.25, 0.70])


def test_mixed_reported_curve_with_as_left_then_reported_without_as_left():
    events = [
        _event(
            1,
            "Calibration",
            "2026-01-01T00:00:00",
            [_reading(10.5, 10.0, 10.0)],
            _curve(-0.5, 1.0),
        ),
        _event(
            2,
            "Calibration",
            "2026-02-01T00:00:00",
            [_reading(10.0, None, 10.0)],
            _curve(-0.8, 1.0),
        ),
    ]
    steps = ca.cumulative_adjustment(events, ca.MODES["Sensor drift"], unit_id=5)
    assert [a.step for a in steps] == pytest.approx([-0.5, -0.3])
    assert [a.total for a in steps] == pytest.approx([-0.5, -0.8])


def test_estimated_event_followed_by_reported_curve_without_as_left():
    events = [
        _event(1, "Calibration", "2026-01-01T00:00:00", [_reading(10.0, 11.0, 11.0)]),
        _event(
            2,
            "Calibration",
            "2026-02-01T00:00:00",
            [_reading(11.0, None, 10.0)],
            _curve(1.5, 1.0),
        ),
    ]
    steps = ca.cumulative_adjustment(events, ca.MODES["Sensor drift"], unit_id=5)
    assert [a.step for a in steps] == pytest.approx([1.0, 0.5])
    assert [a.total for a in steps] == pytest.approx([1.0, 1.5])


def test_transfer_curves_are_not_misinterpreted_as_correction_curves():
    # Transfer curve (unit 9 -> channel unit 5) followed by correction curve (unit 5 -> unit 5)
    transfer_only = _event(
        1,
        "Calibration",
        "2026-01-01T00:00:00",
        [_reading(10.0, None, 10.0)],
        _curve(-20.0, 0.1, input_unit_id=9),
    )
    correction = _event(
        2,
        "Calibration",
        "2026-02-01T00:00:00",
        [_reading(10.0, None, 10.0)],
        _curve(-0.5, 1.0, input_unit_id=5),
    )
    steps = ca.cumulative_adjustment([transfer_only, correction], ca.MODES["Sensor drift"], unit_id=5)
    assert [(a.event_id, a.step, a.total) for a in steps] == [
        (2, pytest.approx(-0.5), pytest.approx(-0.5))
    ]

    # Sequential transfer curves with same input_unit_id recover raw input from prior transfer curve
    transfer_two = _event(
        2,
        "Calibration",
        "2026-02-01T00:00:00",
        [_reading(0.0, None, 0.0)],
        _curve(-18.0, 0.095, input_unit_id=9),
    )
    # T1^-1(0.0) = 200.0 mV; T2(200.0) - 0.0 = 1.0 mg/L
    transfer_steps = ca.cumulative_adjustment(
        [transfer_only, transfer_two], ca.MODES["Sensor drift"], unit_id=5
    )
    assert [(a.event_id, a.step, a.total) for a in transfer_steps] == [
        (2, pytest.approx(1.0), pytest.approx(1.0))
    ]


def test_non_invertible_previous_curve_skips_step_without_crashing():
    events = [
        _event(
            1,
            "Calibration",
            "2026-01-01T00:00:00",
            [_reading(4.0, None, 4.0)],
            _curve(5.0, 0.0),  # constant: invertible identity before it, non-invertible after
        ),
        _event(
            2,
            "Calibration",
            "2026-02-01T00:00:00",
            [_reading(5.0, None, 5.0)],
            _curve(-0.2, 1.0),  # skips because Event 1 is constant, then becomes active curve
        ),
        _event(
            3,
            "Calibration",
            "2026-03-01T00:00:00",
            [_reading(4.8, None, 5.0)],
            _curve(-0.5, 1.0),  # inverts Event 2 -> raw=5.0 -> step=-0.3
        ),
    ]
    steps = ca.cumulative_adjustment(events, ca.MODES["Sensor drift"], unit_id=5)
    assert [(a.event_id, a.step, a.total) for a in steps] == [
        (1, pytest.approx(1.0), pytest.approx(1.0)),
        (3, pytest.approx(-0.3), pytest.approx(0.7)),
    ]

    # Non-monotonic quadratic with bounds also skips safely
    non_monotonic = [
        _event(
            1,
            "Calibration",
            "2026-01-01T00:00:00",
            [_reading(2.0, None, 2.0)],
            _curve(0.0, 0.0, -1.0, input_min=-5.0, input_max=5.0),
        ),
        _event(
            2,
            "Calibration",
            "2026-02-01T00:00:00",
            [_reading(-4.0, None, 2.0)],
            _curve(-0.5, 1.0),
        ),
    ]
    nm_steps = ca.cumulative_adjustment(non_monotonic, ca.MODES["Sensor drift"], unit_id=5)
    assert [(a.event_id, a.step, a.total) for a in nm_steps] == [
        (1, pytest.approx(-6.0), pytest.approx(-6.0))
    ]


def test_parameter_history_tags_transfer_curves_and_degree():
    transfer = {
        "input_unit_id": 9,
        "input_unit_name": "mV",
        "coefficients": [{"power": 0, "value": -20.0}, {"power": 1, "value": 0.1}],
    }
    quad_corr = {
        "input_unit_id": 5,
        "input_unit_name": "mg/L",
        "coefficients": [
            {"power": 0, "value": 0.1},
            {"power": 1, "value": 0.98},
            {"power": 2, "value": 0.01},
        ],
    }
    events = [
        _event(1, "Calibration", "2026-01-01T00:00:00", [], transfer),
        _event(2, "Calibration", "2026-02-01T00:00:00", [_reading(10.0, 10.5)]),
        _event(3, "Calibration", "2026-03-01T00:00:00", [], quad_corr),
    ]
    p1, p2, p3 = ca.parameter_history(events, unit_id=5)
    assert (p1.is_transfer, p1.degree, p1.input_unit_name) == (True, 1, "mV")
    assert (p2.is_transfer, p2.estimated, p2.gain_assumed) == (True, True, True)
    assert (p3.is_transfer, p3.degree, p3.input_unit_name) == (False, 2, "mg/L")
