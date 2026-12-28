"""How an online sensor departs from the truth, and what its keeper does about it.

A sensor drifts and fouls. At each check its reading is compared with a
reference (a grab sample analysed in the laboratory, or a portable meter held
beside it). A difference inside the action limit is recorded and left alone.
Beyond it the sensor is cleaned, and adjusted to the reference if cleaning did
not bring it back within the warning limit. The reference has an error of its
own, so an adjustment also passes that error on to the sensor.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from ._clock import GRID, STEPS_PER_DAY, index
from .weather import season


@dataclass(frozen=True)
class Habit:
    """How one sensor misbehaves; errors are in its unit, at the value it typically reads."""

    typical: float
    noise: float
    walk: float = 0.0  # spread of the random drift after one day
    trend: float = 0.0  # systematic drift per day
    fouling: float = 0.0  # error the deposit adds per day since the last cleaning
    fouling_season: float = 0.0  # how much faster it fouls in August than on average
    proportional: bool = False  # errors grow with the reading instead of adding to it

    def reading(self, truth: float, error: float) -> float:
        """What the sensor shows for ``truth`` when its error at the typical value is ``error``."""
        if self.proportional:
            return truth * (1 + error / self.typical)
        return truth + error


@dataclass(frozen=True)
class Curve:
    """The correction set in the instrument: ``offset + slope * uncorrected reading``."""

    offset: float = 0.0
    slope: float = 1.0


@dataclass(frozen=True)
class Check:
    """One comparison with a reference, and what was done; errors at the sensor's typical value."""

    when: datetime
    reference_error: float
    found: float
    cleaned: float | None = None  # error left once clean, if it was cleaned
    adjusted: float | None = None  # error left once adjusted, if it was adjusted
    curve: Curve | None = None  # what the adjustment set


@dataclass(frozen=True)
class SensorRun:
    habit: Habit
    error: tuple[float, ...]  # on the grid, before noise
    checks: tuple[Check, ...]

    def signal(self, truth: Sequence[float], seed: int, floor: float = 0.0) -> list[float]:
        """The record the sensor leaves of ``truth``."""
        rng = random.Random(seed)
        habit = self.habit
        shown = []
        for true, error in zip(truth, self.error, strict=True):
            scale = true / habit.typical if habit.proportional else 1.0
            shown.append(max(floor, habit.reading(true, error) + rng.gauss(0, habit.noise * scale)))
        return shown


def keep(
    habit: Habit,
    checks: Sequence[datetime],
    *,
    warning: float,
    action: float,
    reference_spread: float,
    seed: int,
    renewed: Sequence[datetime] = (),
) -> SensorRun:
    """Follow one sensor through the season.

    ``renewed`` are the times its sensing element was replaced, which takes the
    drift, the deposit and any correction away.
    """
    rng = random.Random(seed)
    due = {index(when): when for when in checks}
    fresh = {index(when) for when in renewed}
    drift = deposit = 0.0
    curve = Curve()

    def error(uncorrected: float) -> float:
        if habit.proportional:
            return habit.typical * ((1 + uncorrected / habit.typical) * curve.slope - 1)
        return uncorrected + curve.offset

    errors: list[float] = []
    record: list[Check] = []
    day = 1 / STEPS_PER_DAY
    for step in range(len(GRID)):
        drift += habit.trend * day + rng.gauss(0, habit.walk * day**0.5)
        deposit += habit.fouling * (1 + habit.fouling_season * season(step)) * day
        if step in fresh:
            drift = deposit = 0.0
            curve = Curve()
        when = due.get(step)
        if when is not None:
            reference = rng.gauss(0, reference_spread)
            found, cleaned, adjusted, applied = error(drift + deposit), None, None, None
            if abs(found - reference) > action:
                deposit = 0.0
                cleaned = error(drift)
                if abs(cleaned - reference) > warning:
                    if habit.proportional:
                        slope = (1 + reference / habit.typical) / (1 + drift / habit.typical)
                        curve = Curve(slope=slope)
                    else:
                        curve = Curve(offset=reference - drift)
                    adjusted, applied = error(drift), curve
            record.append(Check(when, reference, found, cleaned, adjusted, applied))
        errors.append(error(drift + deposit))
    return SensorRun(habit, tuple(errors), tuple(record))


@dataclass(frozen=True)
class Signal:
    """What an acquisition system logged under one tag, one value in ``every`` grid steps."""

    values: Sequence[float]
    digits: int = 2
    every: int = 1
    missing: frozenset[int] = frozenset()

    def steps(self, first: datetime, last: datetime) -> list[int]:
        """Grid positions logged from ``first`` up to ``last`` (excluded)."""
        return [
            i for i in range(0, len(self.values), self.every) if first <= GRID[i] < last and i not in self.missing
        ]

    def rows(self, first: datetime, last: datetime) -> list[tuple[datetime, float]]:
        return [(GRID[i], round(self.values[i], self.digits)) for i in self.steps(first, last)]


def hold(values: Sequence[float], steps: range) -> list[float]:
    """The same record with its value frozen over ``steps``, as a hung instrument repeats itself."""
    out = list(values)
    out[steps.start : steps.stop] = [out[steps.start]] * len(steps)
    return out
