"""Pure analysis of a channel's calibration, cleaning and validation history.

Input is the ``events`` list of ``GET /channels/{id}/calibration-history``. Every
fit here is computed on load and never stored; whatever it estimates is
"estimated from readings".
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import sqrt
from typing import Any

from numpy.polynomial import Polynomial

Event = Mapping[str, Any]

CALIBRATION = "Calibration"
VALIDATION = "Validation"
CLEANING = "Cleaning"

# Changes a sensor value of an event before it is compared with a reference.
SensorTransform = Callable[[Event, float], float | None]


@dataclass(frozen=True)
class Mode:
    """Which events feed the error plots, and where a pair's reference comes from."""

    kinds: tuple[str, ...]
    reference: str  # "reference": the lab reference; "as_left": the reading after the action


MODES: dict[str, Mode] = {
    "Sensor drift": Mode((CALIBRATION, VALIDATION), "reference"),
    "Fouling drift": Mode((CLEANING,), "as_left"),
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


@dataclass(frozen=True)
class ErrorSummary:
    n: int
    mean: float | None
    sd: float | None


def _when(event: Event) -> datetime:
    return datetime.fromisoformat(str(event["start_datetime"]))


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


def cumulative_adjustment(events: Sequence[Event], mode: Mode) -> list[Adjustment]:
    """Running total of what each event changed: the mean of as-left minus as-found."""
    adjustments: list[Adjustment] = []
    total = 0.0
    for event in _of_kinds(events, mode.kinds):
        steps = [
            r["as_left_value"] - r["as_found_value"]
            for r in event["readings"]
            if r.get("as_left_value") is not None and r.get("as_found_value") is not None
        ]
        if not steps:
            continue
        step = _mean(steps)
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
        drops = [
            r["as_found_value"] - r["as_left_value"]
            for r in event["readings"]
            if r.get("as_left_value") is not None and r.get("as_found_value") is not None
        ]
        if previous is not None and drops:
            days = (when - previous).total_seconds() / 86400
            points.append(FoulingPoint(event["event_id"], when, days, _mean(drops)))
        previous = when
    return points


def fit_drift_rate(points: Sequence[FoulingPoint]) -> LinearFit | None:
    """Fouling drift per day: slope of drift against days since the previous cleaning."""
    return fit_line([p.days_since_previous for p in points], [p.drift for p in points])


def reported_parameters(event: Event) -> CurveParameters | None:
    """Offset and slope of the curve the instrument reported for this event."""
    curve = event.get("curve")
    if not curve:
        return None
    coefficients = {c["power"]: c["value"] for c in curve["coefficients"]}
    return CurveParameters(
        event["event_id"], _when(event), coefficients.get(0), coefficients.get(1), False
    )


def estimated_parameters(event: Event) -> CurveParameters | None:
    """Offset (one reading) or offset and slope (several) mapping as-found to as-left."""
    points = [
        (r["as_found_value"], r["as_left_value"])
        for r in event["readings"]
        if r.get("as_left_value") is not None and r.get("as_found_value") is not None
    ]
    if not points:
        return None
    when = _when(event)
    fit = fit_line([p[0] for p in points], [p[1] for p in points]) if len(points) > 1 else None
    if fit is None:
        return CurveParameters(
            event["event_id"], when, _mean([left - found for found, left in points]), 1.0, True
        )
    return CurveParameters(event["event_id"], when, fit.intercept, fit.slope, True)


def curve_polynomial(curve: Mapping[str, Any]) -> Polynomial:
    """The polynomial of a reported curve; powers it does not list are zero."""
    terms = {c["power"]: c["value"] for c in curve["coefficients"]}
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
        if change is None:
            continue
        in_effect = Polynomial([change.offset, change.slope])(in_effect)
        history.append(
            CurveParameters(
                change.event_id,
                change.when,
                _coefficient(in_effect, 0),
                _coefficient(in_effect, 1),
                True,
            )
        )
    return history
