"""Each reconstruction path recovers a known synthetic signal."""

from __future__ import annotations

import warnings
from datetime import datetime, timedelta

import numpy as np
import pytest
from numpy.polynomial import Polynomial

from open_dateaubase.calibration import analysis as ca
from open_dateaubase.calibration import reconstruction as cr

START = datetime(2026, 1, 1)
UNIT = 1


def _truth(hour: int) -> float:
    return 10.0 + 4.0 * np.sin(hour / 5.0) + 0.01 * hour


def _stamp(hour: int) -> str:
    return (START + timedelta(hours=hour)).isoformat()


def _event(event_id, hour, readings=(), curve=None):
    return {
        "event_id": event_id,
        "event_kind_name": "Calibration",
        "start_datetime": _stamp(hour),
        "readings": [
            {"as_found_value": found, "as_left_value": left, "reference": None}
            for found, left in readings
        ],
        "curve": curve,
    }


def _curve(*coefficients, input_unit_id=UNIT, input_min=None, input_max=None):
    return {
        "input_unit_id": input_unit_id,
        "input_min": input_min,
        "input_max": input_max,
        "coefficients": [{"power": p, "value": v} for p, v in enumerate(coefficients)],
    }


def _recorded(hours: int, displayed) -> list[dict]:
    """Rows of what the instrument showed; ``displayed(hour)`` is its map of the truth."""
    return [{"timestamp": _stamp(h), "value": displayed(h)} for h in range(hours)]


def _reconstruct(rows, events, unit_id=UNIT):
    segments = cr.build_segments(events, unit_id)
    return segments, cr.reconstruct_rows(rows, segments)


def _assert_recovers(rows, expected):
    assert len(rows) == len(expected)
    assert [r["value"] for r in rows] == pytest.approx([expected(h) for h in range(len(rows))])


class _Truth(list):
    """The truth at each hour, indexable like a function for readability."""

    def __call__(self, hour: int) -> float:
        return self[hour]


def _truth_series(hours: int) -> _Truth:
    return _Truth(_truth(h) for h in range(hours))


def test_an_offset_only_estimate_is_undone():
    truth = _truth_series(48)
    events = [_event(1, 24, [(truth(24) + 0.0, truth(24) + 1.7)])]
    rows = _recorded(48, lambda h: truth(h) + (1.7 if h >= 24 else 0.0))
    segments, out = _reconstruct(rows, events)
    _assert_recovers(out, truth)
    assert [s.estimated for s in segments] == [False, True]


def test_an_offset_and_gain_estimate_is_undone():
    truth = _truth_series(48)
    shown = lambda x: 0.4 + 1.08 * x  # noqa: E731
    events = [_event(1, 24, [(3.0, shown(3.0)), (18.0, shown(18.0))])]
    rows = _recorded(48, lambda h: shown(truth(h)) if h >= 24 else truth(h))
    _, out = _reconstruct(rows, events)
    _assert_recovers(out, truth)


def test_a_reported_degree_one_correction_is_undone():
    truth = _truth_series(48)
    events = [_event(1, 24, curve=_curve(-1.5, 1.05))]
    rows = _recorded(48, lambda h: -1.5 + 1.05 * truth(h) if h >= 24 else truth(h))
    segments, out = _reconstruct(rows, events)
    _assert_recovers(out, truth)
    assert [s.estimated for s in segments] == [False, False]


def test_a_reported_degree_two_correction_is_inverted_numerically_within_its_span():
    truth = _truth_series(48)
    curve = _curve(1.0, 0.8, 0.02, input_min=0.0, input_max=30.0)
    events = [_event(1, 24, curve=curve)]
    rows = _recorded(48, lambda h: 1.0 + 0.8 * truth(h) + 0.02 * truth(h) ** 2 if h >= 24 else truth(h))
    _, out = _reconstruct(rows, events)
    assert [r["value"] for r in out] == pytest.approx(list(truth), abs=1e-9)


def test_a_decreasing_curve_is_inverted_too():
    truth = _truth_series(30)
    curve = _curve(40.0, -1.0, -0.01, input_min=0.0, input_max=30.0)
    events = [_event(1, 0, curve=curve)]
    rows = _recorded(30, lambda h: 40.0 - truth(h) - 0.01 * truth(h) ** 2)
    _, out = _reconstruct(rows, events)
    assert [r["value"] for r in out] == pytest.approx(list(truth), abs=1e-9)


def test_values_outside_the_curves_range_are_dropped():
    curve = _curve(0.0, 1.0, 0.02, input_min=0.0, input_max=10.0)
    segments = cr.build_segments([_event(1, 0, curve=curve)])
    out = cr.reconstruct_rows(
        [{"timestamp": _stamp(1), "value": 4.0}, {"timestamp": _stamp(2), "value": 500.0}],
        segments,
    )
    assert len(out) == 1


def test_degree_one_curve_enforces_input_bounds():
    curve = _curve(0.0, 1.0, input_min=0.0, input_max=10.0)
    segments = cr.build_segments([_event(1, 0, curve=curve)])
    out = cr.reconstruct_rows(
        [
            {"timestamp": _stamp(1), "value": -1.0},
            {"timestamp": _stamp(2), "value": 5.0},
            {"timestamp": _stamp(3), "value": 500.0},
        ],
        segments,
    )
    assert out == [{"timestamp": _stamp(2), "value": 5.0}]

    # Single-sided bounds only clip that side
    upper_only = cr.Undo(Polynomial([0.0, 2.0]), None, 10.0, "upper")
    res_upper = upper_only(np.array([-10.0, 20.0, 22.0]))
    assert res_upper[0] == pytest.approx(-5.0)
    assert res_upper[1] == pytest.approx(10.0)
    assert np.isnan(res_upper[2])


def test_degree_two_inversion_at_zero_slope_boundary_is_clean_and_exact():
    poly = Polynomial([0.0, 0.0, 1.0])
    undo = cr.Undo(poly, 0.0, 100.0, "quad")
    ys = np.array([0.0, 1e-6, 1e-4, 100.0])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        xs = undo(ys)
    assert [w for w in caught if issubclass(w.category, RuntimeWarning)] == []
    assert not np.any(np.isnan(xs))
    assert np.allclose(poly(xs), ys, rtol=1e-10, atol=1e-12)


def test_degree_three_inversion_handles_inflection_point_cleanly():
    poly = Polynomial([0.0, 0.0, 0.0, 1.0])
    for low, high, ys in (
        (-1.0, 1.0, np.array([-1.0, -1e-6, 0.0, 1e-6, 1.0])),
        (0.0, 10.0, np.array([0.0, 1e-6, 1e-4, 1.0, 1000.0])),
    ):
        undo = cr.Undo(poly, low, high, "cubic")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", RuntimeWarning)
            xs = undo(ys)
        assert [w for w in caught if issubclass(w.category, RuntimeWarning)] == []
        assert not np.any(np.isnan(xs))
        assert np.allclose(poly(xs), ys, rtol=1e-10, atol=1e-12)


def test_subgrid_non_monotonic_cubic_is_rejected():
    # x^3 - 0.6 x^2 + 0.09 x has extrema at x=0.1 and x=0.3, missed by a 2001-pt grid on [0, 1000]
    curve = _curve(0.0, 0.09, -0.6, 1.0, input_min=0.0, input_max=1000.0)
    with pytest.raises(ValueError, match=r"Event 8.*not monotonic"):
        cr.build_segments([_event(8, 0, curve=curve)])


def test_undo_caches_inverter_on_construction(monkeypatch):
    poly = Polynomial([0.0, 0.0, 0.0, 1.0])
    undo = cr.Undo(poly, -1.0, 1.0, "cached")
    monkeypatch.setattr(
        ca,
        "_prepare_inverter",
        lambda *args, **kwargs: pytest.fail("_prepare_inverter must not run on __call__"),
    )
    out = undo(np.array([0.0, 0.125]))
    assert np.allclose(out, [0.0, 0.5], atol=1e-12)


def test_a_transfer_curve_is_undone_back_to_the_first_curve_on_record():
    raw = [200.0 + 30.0 * np.sin(h / 4.0) for h in range(60)]
    first = (-20.0, 0.1)
    second = (-18.0, 0.095)
    events = [
        _event(1, 10, curve=_curve(*first, input_unit_id=9)),
        _event(2, 40, curve=_curve(*second, input_unit_id=9)),
    ]

    def shown(h: int) -> float:
        a, b = first if h < 40 else second
        return a + b * raw[h]

    rows = _recorded(60, shown)
    _, out = _reconstruct(rows, events)
    by_hour = {r["timestamp"]: r["value"] for r in out}
    for h in range(10, 60):
        assert by_hour[_stamp(h)] == pytest.approx(first[0] + first[1] * raw[h])


def test_an_estimate_on_top_of_a_reported_curve_is_undone_and_a_later_curve_resets_it():
    truth = _truth_series(72)
    reported = (-1.5, 1.05)
    shown_after_estimate = lambda y: 0.6 + 0.97 * y  # noqa: E731
    events = [
        _event(1, 20, curve=_curve(*reported)),
        _event(2, 40, [(5.0, shown_after_estimate(5.0)), (20.0, shown_after_estimate(20.0))]),
        _event(3, 60, curve=_curve(0.2, 1.01)),
    ]

    def shown(h: int) -> float:
        x = truth(h)
        if h < 20:
            return x
        if h < 40:
            return reported[0] + reported[1] * x
        if h < 60:
            return shown_after_estimate(reported[0] + reported[1] * x)
        return 0.2 + 1.01 * x

    segments, out = _reconstruct(_recorded(72, shown), events)
    by_hour = {r["timestamp"]: r["value"] for r in out}
    for h in range(72):
        assert by_hour[_stamp(h)] == pytest.approx(truth(h))
    assert [s.estimated for s in segments] == [False, False, True, False]
    assert cr.estimated_spans(segments, START + timedelta(hours=71)) == [
        (START + timedelta(hours=40), START + timedelta(hours=60))
    ]


def test_a_curve_that_is_not_monotonic_over_its_span_fails_with_a_reason():
    curve = _curve(0.0, 0.0, -1.0, input_min=-5.0, input_max=5.0)
    with pytest.raises(ValueError, match=r"Event 7.*not monotonic.*\[-5, 5\]"):
        cr.build_segments([_event(7, 0, curve=curve)])


def test_a_curve_of_degree_two_needs_its_span():
    with pytest.raises(ValueError, match="InputMin and InputMax"):
        cr.build_segments([_event(7, 0, curve=_curve(0.0, 1.0, 0.1))])


def test_a_flat_estimate_cannot_be_undone():
    with pytest.raises(ValueError, match="constant"):
        cr.build_segments([_event(3, 0, [(1.0, 2.0), (5.0, 2.0)])])


def test_no_calibration_leaves_the_signal_untouched():
    rows = _recorded(5, _truth)
    _, out = _reconstruct(rows, [])
    assert [r["value"] for r in out] == pytest.approx([r["value"] for r in rows])


def test_rows_without_a_value_drop_out_and_timestamps_are_kept():
    rows = [
        {"timestamp": "2026-01-01T00:00:00Z", "value": 3.0},
        {"timestamp": "2026-01-01T01:00:00Z", "value": None},
    ]
    out = cr.reconstruct_rows(rows, cr.build_segments([]))
    assert out == [{"timestamp": "2026-01-01T00:00:00Z", "value": 3.0}]


def test_the_method_parameters_name_each_event_used_and_its_basis():
    events = [
        _event(5, 10, curve=_curve(0.0, 1.1)),
        _event(6, 30, [(4.0, 4.4)]),
        _event(9, 500, curve=_curve(0.0, 1.0)),
    ]
    segments = cr.build_segments(events)
    assert cr.method_parameters(segments, START + timedelta(hours=100), left_out=3) == {
        "adjustments": [
            {"event_id": 5, "basis": "reported"},
            {"event_id": 6, "basis": "estimated"},
        ],
        "left_out": 3,
    }


def test_pairs_can_compare_the_reconstructed_as_found_with_the_reference():
    reported = (-1.5, 1.05)
    events = [
        _event(1, 24, curve=_curve(*reported)),
        {
            "event_id": 2,
            "event_kind_name": "Validation",
            "start_datetime": _stamp(48),
            "readings": [
                {"as_found_value": reported[0] + reported[1] * 12.0, "as_left_value": None,
                 "reference": {"value": 12.0}},
            ],
            "curve": None,
        },
    ]
    transform = cr.pair_transform(cr.build_segments(events))
    mode = ca.MODES["Sensor drift"]
    (as_found,) = ca.build_pairs(events, mode)
    (reconstructed,) = ca.build_pairs(events, mode, transform)
    assert as_found.error == pytest.approx(-1.5 + 0.05 * 12.0)
    assert reconstructed.error == pytest.approx(0.0)


def test_the_as_found_of_the_adjusting_event_goes_through_the_curve_before_it():
    shown = lambda x: 0.5 + x  # noqa: E731
    events = [
        _event(1, 10, curve=_curve(0.5, 1.0)),
        _event(2, 30, [(shown(7.0), 7.0)], curve=_curve(0.9, 1.0)),
    ]
    transform = cr.pair_transform(cr.build_segments(events))
    assert transform(events[1], shown(7.0)) == pytest.approx(7.0)


def test_an_offset_only_curve_is_undone_as_y_equals_x_plus_c0():
    events = [_event(1, 10, curve=_curve(0.4))]
    segments = cr.build_segments(events, UNIT)
    rows = [{"timestamp": _stamp(20), "value": 10.4}]
    assert cr.reconstruct_rows(rows, segments)[0]["value"] == pytest.approx(10.0)


def test_an_action_that_changed_nothing_adds_no_segment():
    events = [_event(1, 10, readings=[(5.0, 5.0), (8.0, 8.0)])]
    assert len(cr.build_segments(events, UNIT)) == 1


def test_fouling_pairs_compare_reconstructed_as_found_with_reconstructed_as_left():
    def shown(x: float) -> float:
        return 0.5 + 1.1 * x

    events = [
        _event(1, 10, curve=_curve(0.5, 1.1)),
        {
            "event_id": 2,
            "event_kind_name": "Cleaning",
            "start_datetime": _stamp(30),
            "readings": [
                {"as_found_value": shown(9.0), "as_left_value": shown(7.0), "reference": None},
            ],
            "curve": None,
        },
    ]
    transform = cr.pair_transform(cr.build_segments(events))
    (pair,) = ca.build_pairs(events, ca.MODES["Fouling drift"], transform)
    assert (pair.sensor, pair.reference) == pytest.approx((9.0, 7.0))
    assert pair.error == pytest.approx(2.0)


def test_timestamps_with_an_offset_are_converted_to_utc():
    expected = datetime(2026, 1, 1, 12)
    assert cr.parse_timestamp("2026-01-01T07:00:00-05:00") == expected
    assert cr.parse_timestamp("2026-01-01T12:00:00Z") == expected
    assert cr.parse_timestamp(datetime.fromisoformat("2026-01-01T14:00:00+02:00")) == expected


def test_a_row_stamped_in_another_offset_falls_on_its_utc_side_of_a_calibration():
    segments = cr.build_segments([_event(1, 10, curve=_curve(1.0, 1.0))])
    rows = [
        {"timestamp": "2026-01-01T07:00:00-05:00", "value": 6.0},  # 12:00 UTC, after
        {"timestamp": "2026-01-01T04:00:00-05:00", "value": 6.0},  # 09:00 UTC, before
    ]
    by_stamp = {r["timestamp"]: r["value"] for r in cr.reconstruct_rows(rows, segments)}
    assert by_stamp == {
        "2026-01-01T04:00:00-05:00": pytest.approx(6.0),
        "2026-01-01T07:00:00-05:00": pytest.approx(5.0),
    }


def test_rows_out_of_order_are_reconstructed_by_their_time():
    truth = _truth_series(40)
    events = [_event(1, 10, curve=_curve(-1.0, 1.2)), _event(2, 25, curve=_curve(0.3, 0.9))]

    def shown(h: int) -> float:
        if h < 10:
            return truth(h)
        if h < 25:
            return -1.0 + 1.2 * truth(h)
        return 0.3 + 0.9 * truth(h)

    rows = _recorded(40, shown)
    shuffled = rows[25:] + rows[:10][::-1] + rows[10:25][::-1]
    _, out = _reconstruct(shuffled, events)
    assert len(out) == 40
    by_stamp = {r["timestamp"]: r["value"] for r in out}
    for h in range(40):
        assert by_stamp[_stamp(h)] == pytest.approx(truth(h))


def test_a_curve_flat_to_machine_precision_over_its_span_is_rejected():
    curve = _curve(1.0, 0.0, 1e-20, input_min=1.0, input_max=2.0)
    with pytest.raises(ValueError, match=r"Event 4.*not monotonic"):
        cr.build_segments([_event(4, 0, curve=curve)])


def test_back_to_back_estimates_form_one_estimated_span():
    events = [
        _event(1, 10, [(5.0, 5.5)]),
        _event(2, 20, [(5.0, 5.2)]),
        _event(3, 30, curve=_curve(0.0, 1.0)),
        _event(4, 40, [(5.0, 5.1)]),
    ]
    segments = cr.build_segments(events)
    assert [s.estimated for s in segments] == [False, True, True, False, True]
    assert cr.estimated_spans(segments, START + timedelta(hours=50)) == [
        (START + timedelta(hours=10), START + timedelta(hours=30)),
        (START + timedelta(hours=40), START + timedelta(hours=50)),
    ]


def test_a_curve_whose_slope_is_lost_in_rounding_over_its_span_is_rejected():
    # 1e12 (x - 1)^3 expanded: the slope over [1 - 1e-7, 1 + 1e-7] is below rounding noise
    # everywhere, while the end values still differ by rounding.
    k = 1e12
    curve = _curve(-k, 3 * k, -3 * k, k, input_min=1 - 1e-7, input_max=1 + 1e-7)
    with pytest.raises(ValueError, match=r"Event 6.*not monotonic"):
        cr.build_segments([_event(6, 0, curve=curve)])


def test_a_curve_whose_end_values_contradict_its_slope_is_rejected():
    # (x - 1)^3 expanded: the slope over [1 - 1e-6, 1 + 1e-6] says increasing,
    # while rounding makes the end values decrease.
    curve = _curve(-1.0, 3.0, -3.0, 1.0, input_min=1 - 1e-6, input_max=1 + 1e-6)
    with pytest.raises(ValueError, match=r"Event 7.*not monotonic"):
        cr.build_segments([_event(7, 0, curve=curve)])
