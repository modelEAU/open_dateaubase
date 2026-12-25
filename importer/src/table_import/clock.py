"""Every conversion of a time read from a source into UTC.

Past this module every timestamp in the importer is a timezone-aware UTC value.
Nothing here reads the machine's clock settings: a naive value is never taken
for local time, so a run gives the same instants wherever it is started.

A wall-clock time can name two instants (the hour that repeats when clocks go
back) or none (the hour skipped when they go forward). ``wall_clock_to_utc``
settles each case from the rows of one file or one query, in the order the
source gives them:

* Repeated hour. Where the source's own order steps back in time by more than a
  minute, rows before the largest step are daylight time and rows after it are
  standard time. Else, if every repeated wall time occurs exactly twice, the
  first occurrence is daylight time and the second standard time. Else the
  rows are standard time, unless that would put the last of them more than 30
  minutes after the moment the data was read: then they are daylight time.
* Skipped hour: the reading with the standard offset.

Each clock change is settled on its own, from the rows that fall on its date.
The inference needs both passes through the hour to be in the source. A file
that holds only one of them is read as standard time (or daylight time while it
is being written), and the hour's rows are then an hour off if that was wrong.
"""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

_BACKWARD_STEP = timedelta(minutes=1)
_FUTURE_TOLERANCE = timedelta(minutes=30)


def parse_instant(text: str) -> datetime:
    """An ISO 8601 time as UTC. A value with an offset is converted; one without is UTC."""
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def read_bound(path: str) -> datetime:
    """The latest moment a file can hold: when it was last written, or now when that is unknown."""
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), UTC)
    except OSError:
        return datetime.now(UTC)


@dataclass(frozen=True)
class Window:
    """The instants a run may send: later than ``after``, not before ``start``, before ``end``."""

    after: datetime = EPOCH
    start: datetime | None = None
    end: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("after", "start", "end"):
            value = getattr(self, name)
            if value is not None and value.tzinfo is None:
                raise ValueError(f"Window.{name} must carry a timezone, got {value!r}")

    @property
    def lower(self) -> datetime:
        """The earliest instant the window can hold."""
        return self.after if self.start is None else max(self.after, self.start)

    def contains(self, instant: datetime) -> bool:
        return (
            instant > self.after
            and (self.start is None or instant >= self.start)
            and (self.end is None or instant < self.end)
        )

    def select(self, timestamps: pd.Series) -> pd.Series:
        """Which of the (UTC) timestamps lie in the window."""
        mask = timestamps > self.after
        if self.start is not None:
            mask &= timestamps >= self.start
        if self.end is not None:
            mask &= timestamps < self.end
        return mask


def _readings(wall: datetime, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The instants a wall-clock time can mean: the earlier and the later reading."""
    first, second = (
        wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)
    )
    return min(first, second), max(first, second)


def earliest_utc(wall: datetime, zone: str) -> datetime:
    """The earliest instant a wall-clock time can mean."""
    return _readings(wall, ZoneInfo(zone))[0]


def _standard(wall: datetime, zone: ZoneInfo) -> datetime:
    return _readings(wall, zone)[1]


def _repeats(wall: datetime, zone: ZoneInfo) -> bool:
    """Whether a time that no single instant fits falls in the repeated hour, not the skipped one."""
    first = wall.replace(tzinfo=zone, fold=0)
    return first.astimezone(UTC).astimezone(zone).replace(tzinfo=None) == wall


def _daylight_rows(
    walls: list[datetime], zone: ZoneInfo, bound: datetime
) -> list[bool]:
    """Which rows of one repeated hour are read as daylight time."""
    backward = [
        (walls[i] - walls[i - 1], i)
        for i in range(1, len(walls))
        if walls[i] - walls[i - 1] < -_BACKWARD_STEP
    ]
    if backward:
        _, step = min(backward)
        return [i < step for i in range(len(walls))]
    if all(count == 2 for count in Counter(walls).values()):
        seen: set[datetime] = set()
        daylight = []
        for wall in walls:
            daylight.append(wall not in seen)
            seen.add(wall)
        return daylight
    return [_standard(walls[-1], zone) > bound + _FUTURE_TOLERANCE] * len(walls)


def _resolve(
    walls: list[datetime], zone: ZoneInfo, bound: datetime
) -> list[datetime]:
    resolved: list[datetime | None] = [None] * len(walls)
    repeated: dict[date, list[int]] = {}
    for position, wall in enumerate(walls):
        if _repeats(wall, zone):
            repeated.setdefault(wall.date(), []).append(position)
        else:
            resolved[position] = _standard(wall, zone)
    for positions in repeated.values():
        rows = [walls[p] for p in positions]
        for position, wall, daylight in zip(
            positions, rows, _daylight_rows(rows, zone, bound)
        ):
            resolved[position] = _readings(wall, zone)[0 if daylight else 1]
    return [instant for instant in resolved if instant is not None]


def wall_clock_to_utc(walls: pd.Series, zone: str, bound: datetime) -> pd.Series:
    """The UTC instants of wall-clock times given in ``zone``, in the source's own order.

    ``walls`` holds naive datetimes; ``bound`` is the latest moment the source
    can contain (see ``read_bound``). Missing values stay missing.
    """
    tz = ZoneInfo(zone)
    local = walls.dt.tz_localize(tz, ambiguous="NaT", nonexistent="NaT")
    instants = local.dt.tz_convert("UTC")
    unclear = (local.isna() & walls.notna()).to_numpy().nonzero()[0]
    if len(unclear):
        resolved = _resolve([walls.iloc[p].to_pydatetime() for p in unclear], tz, bound)
        instants = instants.copy()
        instants.iloc[unclear] = pd.Series(resolved, dtype=instants.dtype).to_numpy()
    return instants


def wall_time_to_utc(wall: datetime, zone: str, bound: datetime) -> datetime:
    """The UTC instant of one wall-clock time given in ``zone``."""
    return wall_clock_to_utc(pd.Series([wall]), zone, bound).iloc[0].to_pydatetime()


def to_wall_clock(instant: datetime, zone: str) -> datetime:
    """The naive wall-clock time that ``zone`` shows at an instant."""
    return instant.astimezone(ZoneInfo(zone)).replace(tzinfo=None)
