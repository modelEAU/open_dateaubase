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
from typing import Any, TypeVar

import numpy as np
from numpy.polynomial import Polynomial

Event = Mapping[str, Any]

CALIBRATION = "Calibration"
VALIDATION = "Validation"
CLEANING = "Cleaning"

_SEED_GRID_POINTS = 513
_MAX_BISECT_ITERS = 100
_RESIDUAL_ATOL = 1e-12
_RESIDUAL_RTOL = 1e-10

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
    is_transfer: bool = False
    degree: int = 1
    input_unit_name: str | None = None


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


@dataclass(frozen=True)
class _PolynomialInverter:
    """Pre-validated, cached inverter for a strictly monotonic polynomial."""

    polynomial: Polynomial
    low: float | None
    high: float | None
    degree: int
    y_low: float = 0.0
    y_high: float = 0.0
    increasing: bool = True
    deriv: Polynomial | None = None
    grid_x: np.ndarray | None = None
    grid_y: np.ndarray | None = None

    def _solve_quadratic(self, y: np.ndarray) -> np.ndarray:
        assert self.low is not None and self.high is not None
        c0 = float(self.polynomial.coef[0])
        c1 = float(self.polynomial.coef[1])
        c2 = float(self.polynomial.coef[2])
        mid = 0.5 * (self.low + self.high)
        want_right = (c1 + 2.0 * c2 * mid >= 0.0) if c2 > 0.0 else (c1 + 2.0 * c2 * mid <= 0.0)
        if c1 == 0.0:
            mag = np.sqrt(np.maximum((y - c0) / c2, 0.0))
            return mag if want_right else -mag
        disc = np.maximum(c1 * c1 - 4.0 * c2 * (c0 - y), 0.0)
        sqrt_disc = np.sqrt(disc)
        q = -0.5 * (c1 + np.copysign(sqrt_disc, c1))
        r1_is_right = (c1 * c2) < 0.0
        if want_right == r1_is_right:
            return q / c2
        return (c0 - y) / q

    def _solve_bracketed(self, y: np.ndarray) -> np.ndarray:
        assert (
            self.low is not None
            and self.high is not None
            and self.deriv is not None
            and self.grid_x is not None
            and self.grid_y is not None
        )
        sign = 1.0 if self.increasing else -1.0
        idx = np.clip(np.searchsorted(self.grid_y, y, side="right"), 1, len(self.grid_x) - 1)
        x0 = self.grid_x[idx - 1]
        x1 = self.grid_x[idx]
        a = np.minimum(x0, x1)
        b = np.maximum(x0, x1)
        bad_bracket = (sign * (self.polynomial(a) - y) > 0.0) | (
            sign * (self.polynomial(b) - y) < 0.0
        )
        a = np.where(bad_bracket, self.low, a)
        b = np.where(bad_bracket, self.high, b)

        x = 0.5 * (a + b)
        dx_old = b - a
        dx = dx_old.copy()
        eps = float(np.finfo(float).eps)

        for _ in range(_MAX_BISECT_ITERS):
            fx = self.polynomial(x) - y
            s_fx = sign * fx
            a = np.where(s_fx < 0.0, x, a)
            b = np.where(s_fx > 0.0, x, b)
            a = np.where(fx == 0.0, x, a)
            b = np.where(fx == 0.0, x, b)

            x_tol = 4.0 * eps * np.maximum(1.0, np.abs(x))
            done = (fx == 0.0) | ((b - a) <= x_tol)
            if np.all(done):
                break

            dfx = self.deriv(x)
            nonzero = dfx != 0.0
            safe_dfx = np.where(nonzero, dfx, 1.0)
            x_newton = np.where(nonzero, x - fx / safe_dfx, x)
            inside = nonzero & (x_newton > a) & (x_newton < b)
            fast = np.abs(2.0 * fx) < np.abs(dx_old * safe_dfx)
            use_newton = inside & fast & (~done)

            x_next = np.where(done, x, np.where(use_newton, x_newton, 0.5 * (a + b)))
            dx_old = np.where(done, dx_old, dx)
            dx = np.where(done, 0.0, np.abs(x_next - x))
            x = x_next

        res = np.abs(self.polynomial(x) - y)
        tol_y = _RESIDUAL_ATOL + _RESIDUAL_RTOL * np.abs(y)
        return np.where(res <= tol_y, x, np.nan)

    def __call__(self, values: np.ndarray) -> np.ndarray:
        vals = np.asarray(values, dtype=float)
        if vals.size == 0:
            return np.empty(vals.shape, dtype=float)
        if self.degree == 1:
            offset, slope = float(self.polynomial.coef[0]), float(self.polynomial.coef[1])
            found = (vals - offset) / slope
            if self.low is not None:
                found = np.where(found < self.low, np.nan, found)
            if self.high is not None:
                found = np.where(found > self.high, np.nan, found)
            return found

        assert self.low is not None and self.high is not None
        y_min = min(self.y_low, self.y_high)
        y_max = max(self.y_low, self.y_high)
        out = np.full(vals.shape, np.nan, dtype=float)
        in_range = np.isfinite(vals) & (vals >= y_min) & (vals <= y_max)
        if not np.any(in_range):
            return out
        y = vals[in_range]
        x = self._solve_quadratic(y) if self.degree == 2 else self._solve_bracketed(y)
        x = np.where(y == self.y_low, self.low, x)
        x = np.where(y == self.y_high, self.high, x)
        out[in_range] = np.clip(x, self.low, self.high)
        return out


def _prepare_inverter(
    polynomial: Polynomial,
    low: float | None = None,
    high: float | None = None,
    label: str = "Curve",
) -> _PolynomialInverter:
    """Validate strict monotonicity via derivative roots and cache inversion metadata."""
    poly = polynomial.trim()
    if not np.all(np.isfinite(poly.coef)):
        raise ValueError(f"{label}: curve coefficients must be finite.")
    degree = poly.degree()
    if degree < 1:
        raise ValueError(f"{label}: a constant curve cannot be inverted.")
    if low is not None and not np.isfinite(low):
        raise ValueError(f"{label}: InputMin must be finite.")
    if high is not None and not np.isfinite(high):
        raise ValueError(f"{label}: InputMax must be finite.")
    if degree == 1:
        slope = float(poly.coef[1])
        if slope == 0.0:
            raise ValueError(f"{label}: a constant curve cannot be inverted.")
        if low is not None and high is not None and low > high:
            raise ValueError(f"{label}: invalid input range [{low:g}, {high:g}].")
        return _PolynomialInverter(poly, low, high, degree)

    if low is None or high is None:
        raise ValueError(
            f"{label}: a degree {degree} curve needs its "
            "input range (InputMin and InputMax) to be inverted."
        )
    if low >= high:
        raise ValueError(f"{label}: invalid input range [{low:g}, {high:g}].")

    deriv = poly.deriv().trim()
    roots = deriv.roots() if deriv.degree() > 0 else np.empty(0, dtype=complex)
    roots_real = np.real(roots)
    roots_imag = np.imag(roots)
    imag_tol = 1e-6 * np.maximum(1.0, np.abs(roots_real))
    real_roots = roots_real[
        (np.abs(roots_imag) <= imag_tol) & (roots_real > low) & (roots_real < high)
    ]
    pts = np.unique(np.concatenate(([float(low)], real_roots, [float(high)])))
    mids = 0.5 * (pts[:-1] + pts[1:])
    d_mids = deriv(mids)
    abs_deriv = Polynomial(np.abs(deriv.coef))
    noise = 100.0 * float(np.finfo(float).eps) * abs_deriv(np.abs(mids))
    has_pos = bool(np.any(d_mids > noise))
    has_neg = bool(np.any(d_mids < -noise))
    y_low = float(poly(low))
    y_high = float(poly(high))
    if (
        (has_pos and has_neg)
        or (not has_pos and not has_neg)
        or y_low == y_high
        or has_pos != (y_high > y_low)
    ):
        raise ValueError(
            f"{label}: the curve is not monotonic over its input range "
            f"[{low:g}, {high:g}], so it has no unique inverse."
        )
    increasing = y_high > y_low
    if degree == 2:
        return _PolynomialInverter(poly, float(low), float(high), degree, y_low, y_high, increasing)

    xs = np.linspace(float(low), float(high), _SEED_GRID_POINTS)
    ys = poly(xs)
    if increasing:
        grid_x, grid_y = xs, np.maximum.accumulate(ys)
    else:
        grid_x, grid_y = xs[::-1], np.maximum.accumulate(ys[::-1])
    return _PolynomialInverter(
        poly, float(low), float(high), degree, y_low, y_high, increasing, deriv, grid_x, grid_y
    )


def _invert_polynomial(
    polynomial: Polynomial,
    values: np.ndarray,
    low: float | None = None,
    high: float | None = None,
    label: str = "Curve",
) -> np.ndarray:
    """Invert ``polynomial`` on ``values`` within optional ``[low, high]`` domain."""
    return _prepare_inverter(polynomial, low, high, label)(values)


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
    """Fouling drift per day: slope of drift against days since the previous cleaning.

    When cleaning intervals vary (``sxx > 0``), fits unconstrained OLS
    ``drift = intercept + slope * dt`` via :func:`fit_line`. When all intervals are
    identical and positive (``n >= 2`` and ``sxx == 0``), fits a through-the-origin
    accumulation model ``drift = slope * dt`` (``intercept = 0.0``,
    ``slope = sum(dt * drift) / sum(dt^2)``,
    ``se_slope = sqrt(rss / ((n - 1) * sum(dt^2)))``).
    """
    xs = [p.days_since_previous for p in points]
    ys = [p.drift for p in points]
    fit = fit_line(xs, ys)
    if fit is not None or len(xs) < 2:
        return fit
    sum_x2 = sum(x * x for x in xs)
    if sum_x2 <= 0.0 or any(x <= 0.0 for x in xs):
        return None
    slope = sum(x * y for x, y in zip(xs, ys)) / sum_x2
    rss = sum((y - slope * x) ** 2 for x, y in zip(xs, ys))
    return LinearFit(slope, 0.0, sqrt(rss / (len(xs) - 1) / sum_x2), len(xs))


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


def reported_parameters(event: Event, unit_id: int | None = None) -> CurveParameters | None:
    """Offset and slope of the curve the instrument reported for this event."""
    curve = event.get("curve")
    if not curve or not curve.get("coefficients"):
        return None
    terms = curve_terms(curve)
    degree = max(terms) if terms else 0
    return CurveParameters(
        event["event_id"],
        _when(event),
        terms.get(0),
        terms.get(1),
        False,
        False,
        is_transfer_curve(curve, unit_id),
        degree,
        curve.get("input_unit_name"),
    )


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


def parameter_history(events: Sequence[Event], unit_id: int | None = None) -> list[CurveParameters]:
    """Per calibration, the absolute curve in effect after it.

    A reported curve is that curve (tagged ``is_transfer=True`` when its input unit differs
    from ``unit_id``). An estimate is only the change the event made, so it is applied on top
    of the curve before it (the identity until one is known).
    """
    history: list[CurveParameters] = []
    in_effect = Polynomial([0.0, 1.0])
    in_effect_transfer = False
    in_effect_input_unit: str | None = None
    for event in _of_kinds(events, (CALIBRATION,)):
        reported = reported_parameters(event, unit_id)
        if reported is not None:
            in_effect = curve_polynomial(event["curve"])
            in_effect_transfer = reported.is_transfer
            in_effect_input_unit = reported.input_unit_name
            history.append(reported)
            continue
        change = estimated_parameters(event)
        if change is None or change.offset is None or change.slope is None:
            continue
        in_effect = Polynomial([change.offset, change.slope])(in_effect)
        degree = max(1, in_effect.trim().degree())
        history.append(
            CurveParameters(
                change.event_id,
                change.when,
                _coefficient(in_effect, 0),
                _coefficient(in_effect, 1),
                True,
                change.gain_assumed,
                in_effect_transfer,
                degree,
                in_effect_input_unit,
            )
        )
    return history


_Timed = TypeVar("_Timed", CurveParameters, FoulingPoint)


def within(history: Sequence[_Timed], start: datetime, end: datetime) -> list[_Timed]:
    """Items (parameters or fouling points) whose timestamp falls in ``start`` to ``end``."""
    return [p for p in history if start <= p.when <= end]
