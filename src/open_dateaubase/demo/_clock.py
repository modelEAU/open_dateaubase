"""The period the demo covers, on one 15-minute grid.

People work in local time, instruments and the database in UTC: ``local`` reads
the first, ``iso`` writes the second.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

LOCAL_ZONE = "America/Toronto"
_ZONE = ZoneInfo(LOCAL_ZONE)
STEP = timedelta(minutes=15)
STEPS_PER_DAY = 96


def local(text: str) -> datetime:
    """UTC instant of a local wall-clock time such as ``2026-05-04 08:30`` or ``2026-05-04``."""
    return datetime.fromisoformat(text).replace(tzinfo=_ZONE).astimezone(UTC)


def to_local(when: datetime) -> datetime:
    return when.astimezone(_ZONE)


def iso(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


START = local("2026-05-04")
# Everything before this instant is entered by the loader; what follows is left
# in the source files the importer reads (see ``source_files``).
ENTERED_UNTIL = local("2026-12-14")
END = local("2026-12-21")

GRID: tuple[datetime, ...] = tuple(START + i * STEP for i in range((END - START) // STEP))
LOCAL_GRID: tuple[datetime, ...] = tuple(to_local(t) for t in GRID)


def index(when: datetime) -> int:
    """Position on the grid of the last step at or before ``when``."""
    return max(0, min(len(GRID) - 1, (when - START) // STEP))


def between(start: str, end: str) -> range:
    """Grid positions from local time ``start`` to local time ``end`` (excluded)."""
    return range(index(local(start)), index(local(end)))


def days(first: str, last: str, weekdays: tuple[int, ...]) -> list[date]:
    """Local dates from ``first`` to ``last`` (included) falling on ``weekdays`` (Monday is 0)."""
    day, stop = date.fromisoformat(first), date.fromisoformat(last)
    found = []
    while day <= stop:
        if day.weekday() in weekdays:
            found.append(day)
        day += timedelta(days=1)
    return found


def at(day: date, clock: str) -> datetime:
    """UTC instant of ``clock`` (``HH:MM``, local) on ``day``."""
    return local(f"{day.isoformat()} {clock}")
