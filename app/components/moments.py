"""One way to print a stored timestamp, wherever the app shows one.

Forms and exports keep ISO 8601; these are for reading.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

_MISSING = "—"


def moment(value: object) -> str:
    """``2026-05-26 09:00 UTC`` — to the minute, naming the zone the value carries, if any."""
    if value in (None, ""):
        return _MISSING
    try:
        ts = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    offset = ts.utcoffset()
    if offset is None:
        zone = ""
    elif offset == timedelta(0):
        zone = " UTC"
    else:
        zone = f" {ts:%:z}"
    return f"{ts:%Y-%m-%d %H:%M}{zone}"


def day(value: object) -> str:
    """``2026-05-26`` — for values whose time of day carries no meaning, such as a campaign's period."""
    if value in (None, ""):
        return _MISSING
    if isinstance(value, date):
        return f"{value:%Y-%m-%d}"
    return str(value)[:10]


def span(start: object, end: object, *, fmt: Callable[[object], str] = moment, open_end: str = "ongoing") -> str:
    """``start → end``; an open interval ends in ``open_end``."""
    return f"{fmt(start)} → {fmt(end) if end else open_end}"


_DAYS_PER_MONTH = 30.44
_MONTHS_FROM_DAYS = 60


def elapsed(days: int | None) -> str:
    """``12 days`` or ``5 months`` — how long ago something was, counted from whole days."""
    if days is None:
        return _MISSING
    if days < _MONTHS_FROM_DAYS:
        return f"{days} day" if days == 1 else f"{days} days"
    return f"{round(days / _DAYS_PER_MONTH)} months"
