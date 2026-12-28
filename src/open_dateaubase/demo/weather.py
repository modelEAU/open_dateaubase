"""One season of synthetic weather, shared by every site of the demo.

Rain dilutes sewage, washes solids through and cools the water, so the plants,
the sewer samples and the pilot all have to see the same storms.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache

from ._clock import GRID, LOCAL_GRID, STEPS_PER_DAY, index, local

_STEPS_PER_HOUR = STEPS_PER_DAY // 24

# Storms the story refers to: local start, duration in hours, depth in mm.
STORMS: tuple[tuple[str, int, float], ...] = (
    ("2026-07-14 15:00", 6, 41.0),
    ("2026-09-26 04:00", 11, 29.0),
    ("2026-11-09 20:00", 18, 37.0),
)


@lru_cache(maxsize=1)
def rainfall() -> tuple[float, ...]:
    """Rain on each grid step, in mm per 15 minutes."""
    rng = random.Random(20260504)
    rain = [0.0] * len(GRID)

    def fall(first: int, hours: int, depth: float) -> None:
        steps = hours * _STEPS_PER_HOUR
        weights = [math.sin(math.pi * (i + 0.5) / steps) * rng.uniform(0.3, 1.7) for i in range(steps)]
        total = sum(weights)
        for i, w in enumerate(weights):
            if first + i < len(rain):
                rain[first + i] += depth * w / total

    storms = [index(local(start)) for start, _, _ in STORMS]
    step = 0
    while True:
        step += int(rng.expovariate(1 / (2.6 * STEPS_PER_DAY))) + STEPS_PER_DAY // 4
        if step >= len(rain):
            break
        # The named storms stay the largest events around their dates.
        if min(abs(step - s) for s in storms) > 2 * STEPS_PER_DAY:
            fall(step, rng.randint(2, 11), min(22.0, rng.expovariate(1 / 7.5)))
    for start, hours, depth in STORMS:
        fall(index(local(start)), hours, depth)
    return tuple(round(r, 3) for r in rain)


@lru_cache(maxsize=1)
def runoff() -> tuple[float, ...]:
    """The part of the rain that reaches the sewers: December precipitation stays on the ground as snow."""
    return tuple(r * (0.1 if t.month == 12 else 1.0) for r, t in zip(rainfall(), LOCAL_GRID, strict=True))


def season(step: int) -> float:
    """-1 in early February to +1 in early August."""
    day = LOCAL_GRID[step].timetuple().tm_yday
    return math.cos(2 * math.pi * (day - 217) / 365)
