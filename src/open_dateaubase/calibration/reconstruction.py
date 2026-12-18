"""Undo the calibration adjustments an instrument applied to a channel's signal.

Every Calibration event changes the curve the instrument applies to its raw
response. Reconstruction maps each recorded value back to what the instrument
would have shown had it never been adjusted:

* a reported correction curve (input in the channel's unit) is inverted exactly;
* a reported transfer curve (raw input in another unit) is inverted to recover the
  raw input, then the first transfer curve on record is applied to it;
* with no reported curve, the change is estimated from the readings (offset for one,
  offset and gain for several) and undone on top of what came before.

Segments that depend on an estimate are marked, until a reported curve replaces it.
Pure functions: events and rows in, numbers out.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np
from numpy.polynomial import Polynomial

from open_dateaubase.calibration.analysis import (
    CALIBRATION,
    Event,
    _of_kinds,
    _when,
    curve_polynomial,
    estimated_parameters,
    is_transfer_curve,
)

REPORTED = "reported"
ESTIMATED = "estimated"
_GRID_POINTS = 2001
_NEWTON_STEPS = 3


@dataclass(frozen=True)
class Apply:
    """Evaluate a polynomial."""

    polynomial: Polynomial

    def __call__(self, values: np.ndarray) -> np.ndarray:
        return self.polynomial(values)


@dataclass(frozen=True)
class Undo:
    """Invert a polynomial: exactly for a line, numerically within its span otherwise.

    Raises ValueError on construction if the curve cannot be inverted, naming ``label``.
    """

    polynomial: Polynomial
    low: float | None
    high: float | None
    label: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "polynomial", self.polynomial.trim())
        degree = self.polynomial.degree()
        if degree < 1:
            raise ValueError(f"{self.label}: a constant curve cannot be inverted.")
        if degree > 1:
            self._grid()

    def _grid(self) -> tuple[np.ndarray, np.ndarray]:
        if self.low is None or self.high is None:
            raise ValueError(
                f"{self.label}: a degree {self.polynomial.degree()} curve needs its "
                "input range (InputMin and InputMax) to be inverted."
            )
        xs = np.linspace(self.low, self.high, _GRID_POINTS)
        ys = self.polynomial(xs)
        steps = np.diff(ys)
        if not (np.all(steps > 0) or np.all(steps < 0)):
            raise ValueError(
                f"{self.label}: the curve is not monotonic over its input range "
                f"[{self.low:g}, {self.high:g}], so it has no unique inverse."
            )
        return xs, ys

    def __call__(self, values: np.ndarray) -> np.ndarray:
        if self.polynomial.degree() == 1:
            offset, slope = self.polynomial.coef[0], self.polynomial.coef[1]
            return (values - offset) / slope
        xs, ys = self._grid()
        if ys[0] > ys[-1]:
            xs, ys = xs[::-1], ys[::-1]
        found = np.interp(values, ys, xs, left=np.nan, right=np.nan)
        slope = self.polynomial.deriv()
        for _ in range(_NEWTON_STEPS):
            found = found - (self.polynomial(found) - values) / slope(found)
        return found


Step = Apply | Undo


@dataclass(frozen=True)
class Segment:
    """From ``start`` until the next segment: how to undo the adjustments in effect."""

    start: datetime | None
    event_id: int | None
    basis: str | None
    estimated: bool
    steps: tuple[Step, ...]

    def undo(self, values: np.ndarray) -> np.ndarray:
        for step in self.steps:
            values = step(values)
        return values


def _span(curve: Mapping[str, Any]) -> tuple[float | None, float | None]:
    return curve.get("input_min"), curve.get("input_max")


def build_segments(events: Sequence[Event], unit_id: int | None = None) -> list[Segment]:
    """One segment per Calibration event that adjusted the instrument, after an untouched one.

    ``unit_id`` is the channel's unit; a reported curve whose input unit differs is a
    transfer curve. Raises ValueError if a curve in the chain cannot be inverted.
    """
    calibrations = _of_kinds(events, (CALIBRATION,))
    first_transfer = next(
        (
            curve_polynomial(e["curve"])
            for e in calibrations
            if e.get("curve") and is_transfer_curve(e["curve"], unit_id)
        ),
        None,
    )
    segments = [Segment(None, None, None, False, ())]
    for event in calibrations:
        label = f"Event {event['event_id']}"
        curve = event.get("curve")
        previous = segments[-1]
        if curve:
            low, high = _span(curve)
            steps: tuple[Step, ...] = (Undo(curve_polynomial(curve), low, high, label),)
            if is_transfer_curve(curve, unit_id) and first_transfer is not None:
                steps += (Apply(first_transfer),)
            segments.append(Segment(_when(event), event["event_id"], REPORTED, False, steps))
            continue
        change = estimated_parameters(event)
        if change is None or change.offset is None or change.slope is None:
            continue
        step = Undo(Polynomial([change.offset, change.slope]), None, None, label)
        segments.append(
            Segment(_when(event), event["event_id"], ESTIMATED, True, (step, *previous.steps))
        )
    return segments


def segment_before(segments: Sequence[Segment], when: datetime) -> Segment:
    """The segment in effect just before ``when``: what an as-found reading went through."""
    return next(s for s in reversed(segments) if s.start is None or s.start < when)


def pair_transform(
    segments: Sequence[Segment],
) -> Callable[[Event, float], float | None]:
    """A sensor value of an event, with the adjustments in effect before it undone."""

    def transform(event: Event, value: float) -> float | None:
        undone = float(segment_before(segments, _when(event)).undo(np.array([value]))[0])
        return None if np.isnan(undone) else undone

    return transform


def parse_timestamp(value: str | datetime) -> datetime:
    """A naive UTC datetime, as events carry theirs."""
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def reconstruct_rows(
    rows: Sequence[Mapping[str, Any]], segments: Sequence[Segment]
) -> list[dict[str, Any]]:
    """Reconstructed ``{timestamp, value}`` rows; rows without a value or outside a curve's range drop out."""
    rows = sorted(rows, key=lambda r: parse_timestamp(r["timestamp"]))
    stamps = [parse_timestamp(r["timestamp"]) for r in rows]
    starts = [s.start for s in segments[1:] if s.start is not None]
    bounds = [bisect_left(stamps, start) for start in starts] + [len(rows)]
    out: list[dict[str, Any]] = []
    for segment, lo, hi in zip(segments, [0, *bounds[:-1]], bounds):
        chunk = [r for r in rows[lo:hi] if r.get("value") is not None]
        if not chunk:
            continue
        undone = segment.undo(np.array([r["value"] for r in chunk], dtype=float))
        out += [
            {"timestamp": r["timestamp"], "value": float(v)}
            for r, v in zip(chunk, undone)
            if not np.isnan(v)
        ]
    return out


def estimated_spans(
    segments: Sequence[Segment], end: datetime
) -> list[tuple[datetime, datetime]]:
    """Time spans of the signal that rest on an estimate, merged and cut at ``end``."""
    spans: list[tuple[datetime, datetime]] = []
    for index, segment in enumerate(segments):
        if not segment.estimated or segment.start is None:
            continue
        stop = segments[index + 1].start if index + 1 < len(segments) else end
        if stop is None:
            stop = end
        if spans and spans[-1][1] == segment.start:
            spans[-1] = (spans[-1][0], stop)
        else:
            spans.append((segment.start, stop))
    return spans


def method_parameters(
    segments: Sequence[Segment], until: datetime, left_out: int = 0
) -> dict[str, Any]:
    """What a derived series records: each adjustment used and whether it was reported or
    estimated, and how many recorded values lie outside a curve's range and have no reconstruction."""
    return {
        "adjustments": [
            {"event_id": s.event_id, "basis": s.basis}
            for s in segments
            if s.event_id is not None and s.start is not None and s.start <= until
        ],
        "left_out": left_out,
    }
