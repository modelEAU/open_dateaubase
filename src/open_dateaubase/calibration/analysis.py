"""Pure analysis of a channel's calibration, cleaning and validation history.

Input is the ``events`` list of ``GET /channels/{id}/calibration-history``. Every
fit here is computed on load and never stored; whatever it estimates is
"estimated from readings".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from math import sqrt
from typing import Any

import numpy as np
from numpy.polynomial import Polynomial

Event = Mapping[str, Any]

CALIBRATION = "Calibration"
VALIDATION = "Validation"
CLEANING = "Cleaning"

_GRID_POINTS = 2001
_NEWTON_STEPS = 3

# Changes a sensor value of an event before it is compared with a reference.
SensorTransform = Callable[[Event, float], float | None]


@dataclass(frozen=True)
class Mode:
    """Which events feed the error plots, and where a pair's reference comes from."""

    kinds: tuple[str, ...]
    reference: str  # "reference": the lab reference; "as_left": the reading after the action
    reference_label: str
    error_label: str
    total_label: str
    heading: str


MODES: dict[str, Mode] = {
    "Sensor drift": Mode(
        (CALIBRATION, VALIDATION), "reference", "reference", "error", "total adjustment",
        "Error over time",
    ),
    "Fouling drift": Mode(
        (CLEANING,), "as_left", "after cleaning (as left)", "fouling bias (before − after)",
        "total fouling bias (before − after)", "Fouling bias over time",
    ),
}


@dataclass(frozen=True)
class Pair:
    event_id: int
    when: datetime
    kind: str
    sensor: float
    reference: float

    @property
    def error(self) -> float:
        return self.sensor - self.reference

    @property
    def mean(self) -> float:
        return (self.sensor + self.reference) / 2


@dataclass(frozen=True)
class Adjustment:
    event_id: int
    when: datetime
    step: float
    total: float


@dataclass(frozen=True)
class LinearFit:
    slope: float
    intercept: float
    se_slope: float | None
    n: int


@dataclass(frozen=True)
class FoulingPoint:
    event_id: int
    when: datetime
    days_since_previous: float
    drift: float


@dataclass(frozen=True)
class CurveParameters:
    event_id: int
    when: datetime
    offset: float | None
    slope: float | None
    estimated: bool
    gain_assumed: bool = False


@dataclass(frozen=True)
class ErrorSummary:
    n: int
    mean: float | None
    sd: float | None


def _when(event: Event) -> datetime:
    raw = event["start_datetime"]
    if isinstance(raw, datetime):
        dt = raw
    else:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _chronological(events: Sequence[Event]) -> list[Event]:
    return sorted(events, key=_when)


def _of_kinds(events: Sequence[Event], kinds: Sequence[str]) -> list[Event]:
    return _chronological([e for e in events if e["event_kind_name"] in kinds])


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def build_pairs(
    events: Sequence[Event], mode: Mode, transform: SensorTransform | None = None
) -> list[Pair]:
    """One pair per reading with both a sensor value and a reference value.

    ``transform`` is applied to every sensor value (the as-found reading, and the
    as-left one when it is the reference); a value it maps to None drops the pair.
    """
    pairs: list[Pair] = []
    for event in _of_kinds(events, mode.kinds):
        for reading in event["readings"]:
            sensor = reading.get("as_found_value")
            if mode.reference == "as_left":
                reference = reading.get("as_left_value")
                if transform is not None and reference is not None:
                    reference = transform(event, reference)
            else:
                reference = (reading.get("reference") or {}).get("value")
            if transform is not None and sensor is not None:
                sensor = transform(event, sensor)
            if sensor is None or reference is None:
                continue
            pairs.append(
                Pair(event["event_id"], _when(event), event["event_kind_name"], sensor, reference)
            )
    return pairs


def summarize_errors(pairs: Sequence[Pair]) -> ErrorSummary:
    """Mean error and its sample standard deviation (none below two pairs)."""
    if not pairs:
        return ErrorSummary(0, None, None)
    errors = [p.error for p in pairs]
    mean = _mean(errors)
    if len(errors) < 2:
        return ErrorSummary(len(errors), mean, None)
    sd = sqrt(sum((e - mean) ** 2 for e in errors) / (len(errors) - 1))
    return ErrorSummary(len(errors), mean, sd)


def _paired(event: Event) -> list[tuple[float, float]]:
    """(as found, as left) of every reading that has both."""
    return [
        (r["as_found_value"], r["as_left_value"])
        for r in event["readings"]
        if r.get("as_left_value") is not None and r.get("as_found_value") is not None
    ]


def fouling_bias(event: Event) -> float | None:
    """Mean of before minus after (as found minus as left): the bias fouling put on the reading,
    over the readings that have both. Negative: the sensor read low."""
    pairs = _paired(event)
    return _mean([found - left for found, left in pairs]) if pairs else None


def _invert_grid(
    polynomial: Polynomial, low: float | None, high: float | None, label: str = "Curve"
) -> tuple[np.ndarray, np.ndarray]:
    """Sample a degree > 1 polynomial over ``[low, high]`` and verify strict monotonicity."""
    poly = polynomial.trim()
    if low is None or high is None:
        raise ValueError(
            f"{label}: a degree {poly.degree()} curve needs its "
            "input range (InputMin and InputMax) to be inverted."
        )
    xs = np.linspace(low, high, _GRID_POINTS)
    ys = poly(xs)
    steps = np.diff(ys)
    if not (np.all(steps > 0) or np.all(steps < 0)):
        raise ValueError(
            f"{label}: the curve is not monotonic over its input range "
            f"[{low:g}, {high:g}], so it has no unique inverse."
        )
    return xs, ys


def _invert_polynomial(
    polynomial: Polynomial,
    values: np.ndarray,
    low: float | None = None,
    high: float | None = None,
    label: str = "Curve",
) -> np.ndarray:
    """Invert ``polynomial`` on ``values``: exact for a line, grid + Newton otherwise."""
    poly = polynomial.trim()
    degree = poly.degree()
    if degree < 1:
        raise ValueError(f"{label}: a constant curve cannot be inverted.")
    if degree == 1:
        offset, slope = float(poly.coef[0]), float(poly.coef[1])
        if slope == 0.0:
            raise ValueError(f"{label}: a constant curve cannot be inverted.")
        return (values - offset) / slope
    xs, ys = _invert_grid(poly, low, high, label)
    if ys[0] > ys[-1]:
        xs, ys = xs[::-1], ys[::-1]
    found = np.interp(values, ys, xs, left=np.nan, right=np.nan)
    slope = poly.deriv()
    with np.errstate(divide="ignore", invalid="ignore"):
        for _ in range(_NEWTON_STEPS):
            found = found - (poly(found) - values) / slope(found)
    return found


@dataclass(frozen=True)
class _ActiveCurve:
    polynomial: Polynomial
    low: float | None = None
    high: float | None = None

    def compose_linear(self, offset: float, slope: float) -> _ActiveCurve:
        return _ActiveCurve(Polynomial([offset, slope])(self.polynomial), self.low, self.high)


def _as_found_values(event: Event) -> list[float]:
    return [r["as_found_value"] for r in event["readings"] if r.get("as_found_value") is not None]


def _curve_step(
    next_curve: _ActiveCurve,
    prev_curve: _ActiveCurve | None,
    found: Sequence[float],
) -> float | None:
    """Incremental shift ``next_curve(prev_curve^-1(found)) - found`` at check-point readings."""
    if prev_curve is None or not found:
        return None
    found_arr = np.asarray(found, dtype=float)
    try:
        raw_arr = _invert_polynomial(
            prev_curve.polynomial, found_arr, prev_curve.low, prev_curve.high
        )
    except ValueError:
        return None
    deltas = [
        float(next_curve.polynomial(float(raw))) - float(obs)
        for obs, raw in zip(found_arr, raw_arr)
        if not np.isnan(raw)
    ]
    return _mean(deltas) if deltas else None


def _sensor_adjustments(
    events: Sequence[Event], kinds: Sequence[str], unit_id: int | None
) -> list[Adjustment]:
    adjustments: list[Adjustment] = []
    total = 0.0
    active_correction = _ActiveCurve(Polynomial([0.0, 1.0]))
    active_transfer: tuple[int, _ActiveCurve] | None = None

    for event in _of_kinds(events, kinds):
        pairs = _paired(event)
        curve = event.get("curve")
        has_curve = bool(curve and curve.get("coefficients"))

        step: float | None = _mean([left - found for found, left in pairs]) if pairs else None

        if has_curve:
            assert curve is not None
            next_curve = _ActiveCurve(
                curve_polynomial(curve), curve.get("input_min"), curve.get("input_max")
            )
            if is_transfer_curve(curve, unit_id):
                input_unit = curve.get("input_unit_id")
                prev_transfer = (
                    active_transfer[1]
                    if active_transfer is not None and active_transfer[0] == input_unit
                    else None
                )
                if not pairs:
                    step = _curve_step(next_curve, prev_transfer, _as_found_values(event))
                if input_unit is not None:
                    active_transfer = (input_unit, next_curve)
            else:
                if not pairs:
                    step = _curve_step(next_curve, active_correction, _as_found_values(event))
                active_correction = next_curve
                active_transfer = None
        elif pairs:
            change = estimated_parameters(event)
            if change is not None and change.offset is not None and change.slope is not None:
                active_correction = active_correction.compose_linear(change.offset, change.slope)
                if active_transfer is not None:
                    active_transfer = (
                        active_transfer[0],
                        active_transfer[1].compose_linear(change.offset, change.slope),
                    )

        if step is not None:
            total += step
            adjustments.append(Adjustment(event["event_id"], _when(event), step, total))

    return adjustments


def cumulative_adjustment(
    events: Sequence[Event], mode: Mode, unit_id: int | None = None
) -> list[Adjustment]:
    """Running sum of incremental per-event shifts evaluated at each event's check-point readings.

    Sensor drift (``mode.reference == "reference"``):
        * Paired readings (both ``as_found_value`` and ``as_left_value``): step is
          ``mean(as_left - as_found)``. When no reported curve is present, the linear
          change estimated from the readings is composed onto the active curve; when a
          reported curve is present, the active curve updates to that reported curve.
        * Reported correction curve without ``as_left``: stored curves are absolute
          (``CalibrationCurve``), so the previous active correction curve :math:`p_{k-1}`
          (initially the identity :math:`y = x`) is inverted on each ``as_found`` reading
          to recover the uncorrected input :math:`x_{\\text{raw}} = p_{k-1}^{-1}(x_{\\text{found}})`,
          and the incremental step is :math:`\\text{mean}(p_k(x_{\\text{raw}}) - x_{\\text{found}})`.
          Non-invertible previous curves or readings outside the curve's valid range are
          skipped rather than raising.
        * Transfer curves (``input_unit_id != unit_id``): tracked separately per input unit
          so they are never misinterpreted as correction curves; a transfer curve without
          ``as_left`` is skipped unless a prior transfer curve with the same input unit is
          already active.
        * Because each step is evaluated at that event's check-point readings, when
          calibration standards vary across slope changes the cumulative sum reflects
          check-point deltas rather than a shift at a single fixed concentration.

    Fouling drift (``mode.reference == "as_left"``):
        Running sum of the fouling each cleaning removed, ``mean(as_found - as_left)``.
    """
    if mode.reference != "as_left":
        return _sensor_adjustments(events, mode.kinds, unit_id)

    adjustments: list[Adjustment] = []
    total = 0.0
    for event in _of_kinds(events, mode.kinds):
        step = fouling_bias(event)
        if step is None:
            continue
        total += step
        adjustments.append(Adjustment(event["event_id"], _when(event), step, total))
    return adjustments


def fit_line(xs: Sequence[float], ys: Sequence[float]) -> LinearFit | None:
    """Least-squares line; the slope's standard error needs three points."""
    n = len(xs)
    if n < 2:
        return None
    mean_x, mean_y = _mean(xs), _mean(ys)
    sxx = sum((x - mean_x) ** 2 for x in xs)
    if sxx == 0:
        return None
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / sxx
    intercept = mean_y - slope * mean_x
    if n < 3:
        return LinearFit(slope, intercept, None, n)
    rss = sum((y - intercept - slope * x) ** 2 for x, y in zip(xs, ys))
    return LinearFit(slope, intercept, sqrt(rss / (n - 2) / sxx), n)


def fouling_points(events: Sequence[Event]) -> list[FoulingPoint]:
    """Before-minus-after of each cleaning against the days since the cleaning before it."""
    points: list[FoulingPoint] = []
    previous: datetime | None = None
    for event in _of_kinds(events, (CLEANING,)):
        when = _when(event)
        drop = fouling_bias(event)
        if previous is not None and drop is not None:
            days = (when - previous).total_seconds() / 86400
            points.append(FoulingPoint(event["event_id"], when, days, drop))
        previous = when
    return points


def fit_drift_rate(points: Sequence[FoulingPoint]) -> LinearFit | None:
    """Fouling drift per day: slope of drift against days since the previous cleaning."""
    return fit_line([p.days_since_previous for p in points], [p.drift for p in points])


def is_transfer_curve(curve: Mapping[str, Any], unit_id: int | None) -> bool:
    """A curve whose input is in another unit than the channel's maps a raw signal, not a reading."""
    input_unit = curve.get("input_unit_id")
    return input_unit is not None and unit_id is not None and input_unit != unit_id


def curve_terms(curve: Mapping[str, Any]) -> dict[int, float]:
    """A reported curve's coefficients by power. A curve with only an offset omits the
    gain, which is 1: it reads y = x + c0."""
    terms = {c["power"]: c["value"] for c in curve["coefficients"]}
    if terms and max(terms) == 0:
        terms[1] = 1.0
    return terms


def reported_parameters(event: Event) -> CurveParameters | None:
    """Offset and slope of the curve the instrument reported for this event."""
    curve = event.get("curve")
    if not curve:
        return None
    terms = curve_terms(curve)
    return CurveParameters(event["event_id"], _when(event), terms.get(0), terms.get(1), False)


def estimated_parameters(event: Event) -> CurveParameters | None:
    """Offset (one reading) or offset and slope (several) mapping as-found to as-left.

    None when there is no as-found/as-left pair or the action changed no value. With one
    reading, or identical as-found values, only an offset is determined: the gain is
    assumed to be 1 (``gain_assumed``).
    """
    points = _paired(event)
    if not points or all(abs(left - found) < 1e-12 for found, left in points):
        return None
    when = _when(event)
    fit = fit_line([p[0] for p in points], [p[1] for p in points]) if len(points) > 1 else None
    if fit is None:
        return CurveParameters(
            event["event_id"], when, _mean([left - found for found, left in points]), 1.0, True, True
        )
    return CurveParameters(event["event_id"], when, fit.intercept, fit.slope, True)


def curve_polynomial(curve: Mapping[str, Any]) -> Polynomial:
    """The polynomial of a reported curve; powers it does not list are zero, except that
    a curve with only an offset has gain 1."""
    terms = curve_terms(curve)
    return Polynomial([terms.get(power, 0.0) for power in range(max(terms) + 1)])


def _coefficient(polynomial: Polynomial, power: int) -> float:
    return float(polynomial.coef[power]) if power < len(polynomial.coef) else 0.0


def parameter_history(events: Sequence[Event]) -> list[CurveParameters]:
    """Per calibration, the absolute curve in effect after it.

    A reported curve is that curve. An estimate is only the change the event made, so
    it is applied on top of the curve before it (the identity until one is known).
    """
    history: list[CurveParameters] = []
    in_effect = Polynomial([0.0, 1.0])
    for event in _of_kinds(events, (CALIBRATION,)):
        reported = reported_parameters(event)
        if reported is not None:
            in_effect = curve_polynomial(event["curve"])
            history.append(reported)
            continue
        change = estimated_parameters(event)
        if change is None or change.offset is None or change.slope is None:
            continue
        in_effect = Polynomial([change.offset, change.slope])(in_effect)
        history.append(
            CurveParameters(
                change.event_id,
                change.when,
                _coefficient(in_effect, 0),
                _coefficient(in_effect, 1),
                True,
                change.gain_assumed,
            )
        )
    return history


def within(
    history: Sequence[CurveParameters], start: datetime, end: datetime
) -> list[CurveParameters]:
    """The parameters of the calibrations that fall in ``start`` to ``end``."""
    return [p for p in history if start <= p.when <= end]
