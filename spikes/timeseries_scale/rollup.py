"""Read scalar series of any length at the cost of what is shown, not of what is stored.

Readings stay in ``Observation`` and ``Value``. ``ScalarRollup`` holds, per
channel, fixed width and quality code, the count, sum and the first, last,
lowest and highest reading of each bucket. A read covers its window with the
widest buckets that fit wholly inside it and takes the rest, down to single
readings at the edges, from narrower buckets.

Database triggers record the range of every change in ``ScalarRollupStale``.
A read takes those ranges from the readings themselves, so its answer is exact
whether or not :func:`refresh` has run. An organization reading a shared
dataset sees no rollup rows, and so reads the shared readings only.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from api.dialect import Connection, Cursor
from open_dateaubase.datetime_utils import to_utc_naive

ORIGIN = datetime(2000, 1, 3)  # a Monday, so week-wide buckets start on Mondays
_MS = 1000

# Bucket widths in milliseconds. Each divides the next.
WIDTHS_MS = (
    10, 50, 250, 1_000, 5_000, 15_000, 60_000, 300_000, 900_000,
    3_600_000, 10_800_000, 43_200_000, 86_400_000, 604_800_000,
)  # fmt: skip
READINGS_PER_BASE_BUCKET = 12
MAX_BUCKETS = 2000
MAX_RAW_READINGS = 4000

_COLUMNS = (
    "[ReadingCount], [MissingCount], [ValueSum], [MinValue], [MinTime], [MaxValue], [MaxTime],"
    " [FirstValue], [FirstTime], [LastValue], [LastTime]"
)


class Segment(NamedTuple):
    """Part of a window, in microseconds since ``ORIGIN``, end excluded. Width 0 means single readings."""

    width_ms: int
    start: int
    end: int


@dataclass(frozen=True)
class Bucket:
    channel_id: int
    start: datetime
    quality: int
    count: int
    missing: int
    total: float | None
    min: tuple[datetime, float] | None
    max: tuple[datetime, float] | None
    first: tuple[datetime, float] | None
    last: tuple[datetime, float] | None


def _us(moment: datetime) -> int:
    return (to_utc_naive(moment) - ORIGIN) // timedelta(microseconds=1)


def _at(us: int) -> datetime:
    return ORIGIN + timedelta(microseconds=us)


def _floor(us: int, width_ms: int) -> int:
    return us - us % (width_ms * _MS)


def _ceil(us: int, width_ms: int) -> int:
    return -_floor(-us, width_ms)


def _merge(ranges: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def cover(start: int, end: int, widths: Sequence[int], stale: Sequence[tuple[int, int]] = ()) -> list[Segment]:
    """Split ``[start, end)`` into buckets of ``widths`` (widest first) and single readings.

    No bucket reaches outside the window or touches a ``stale`` range.
    """
    if start >= end:
        return []
    if not widths:
        return [Segment(0, start, end)]
    width, narrower = widths[0], widths[1:]
    low, high = _ceil(start, width), _floor(end, width)
    if low >= high:
        return cover(start, end, narrower, stale)
    out = cover(start, low, narrower, stale)
    at = low
    dirty = [(_floor(s, width), _ceil(e, width)) for s, e in stale if s < high and e > low]
    for s, e in _merge(dirty):
        s, e = max(s, low), min(e, high)
        if at < s:
            out.append(Segment(width, at, s))
        out += cover(s, e, narrower, stale)
        at = e
    if at < high:
        out.append(Segment(width, at, high))
    return out + cover(high, end, narrower, stale)


def _bucket_sql(conn: Connection, width_ms: int, moment: str) -> str:
    """SQL for the start of the ``width_ms`` bucket that holds ``moment``."""
    origin = ORIGIN.isoformat(sep=" ")
    if conn.platform == "postgres":
        return f"date_bin(INTERVAL '{int(width_ms)} milliseconds', {moment}, TIMESTAMP '{origin}')"
    return f"DATE_BUCKET(millisecond, {int(width_ms)}, {moment}, CAST('{origin}' AS datetime2(7)))"


def _summarize_readings(bucket: str, where: str) -> str:
    """SELECT one row per channel, bucket and quality code from the readings themselves."""
    return f"""
        SELECT [ch], [b], [q], COUNT([x]) AS [n], COUNT(*) - COUNT([x]) AS [miss], SUM([x]) AS [total],
               MIN([x]) AS [lo], MIN(CASE WHEN [x] = [lo_x] THEN [t] END) AS [lo_t],
               MAX([x]) AS [hi], MIN(CASE WHEN [x] = [hi_x] THEN [t] END) AS [hi_t],
               MIN(CASE WHEN [t] = [first_t] THEN [x] END) AS [first_x], MIN([first_t]) AS [first_t],
               MIN(CASE WHEN [t] = [last_t] THEN [x] END) AS [last_x], MIN([last_t]) AS [last_t]
        FROM (
            SELECT r.*, MIN([x]) OVER (PARTITION BY [ch], [b], [q]) AS [lo_x],
                   MAX([x]) OVER (PARTITION BY [ch], [b], [q]) AS [hi_x],
                   MIN(CASE WHEN [x] IS NOT NULL THEN [t] END) OVER (PARTITION BY [ch], [b], [q]) AS [first_t],
                   MAX(CASE WHEN [x] IS NOT NULL THEN [t] END) OVER (PARTITION BY [ch], [b], [q]) AS [last_t]
            FROM (
                SELECT o.[Channel_ID] AS [ch], {bucket} AS [b], COALESCE(v.[QualityCode], 0) AS [q],
                       o.[Timestamp] AS [t], v.[Value] AS [x]
                FROM [dbo].[Observation] o
                JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
                WHERE {where} AND o.[ValueKind_ID] = 1
            ) r
        ) w
        GROUP BY [ch], [b], [q]"""


def _summarize_buckets(bucket: str) -> str:
    """SELECT one row per wider bucket from the buckets one width below."""
    return f"""
        SELECT [Channel_ID], [b], [QualityKey], SUM([ReadingCount]) AS [n], SUM([MissingCount]) AS [miss],
               SUM([ValueSum]) AS [total],
               MIN([MinValue]) AS [lo], MIN(CASE WHEN [MinValue] = [lo_x] THEN [MinTime] END) AS [lo_t],
               MAX([MaxValue]) AS [hi], MIN(CASE WHEN [MaxValue] = [hi_x] THEN [MaxTime] END) AS [hi_t],
               MIN(CASE WHEN [FirstTime] = [first_t] THEN [FirstValue] END) AS [first_x], MIN([first_t]) AS [first_t],
               MIN(CASE WHEN [LastTime] = [last_t] THEN [LastValue] END) AS [last_x], MIN([last_t]) AS [last_t]
        FROM (
            SELECT r.*, MIN([MinValue]) OVER (PARTITION BY [b], [QualityKey]) AS [lo_x],
                   MAX([MaxValue]) OVER (PARTITION BY [b], [QualityKey]) AS [hi_x],
                   MIN([FirstTime]) OVER (PARTITION BY [b], [QualityKey]) AS [first_t],
                   MAX([LastTime]) OVER (PARTITION BY [b], [QualityKey]) AS [last_t]
            FROM (
                SELECT s.*, {bucket} AS [b] FROM [dbo].[ScalarRollup] s
                WHERE s.[Channel_ID] = ? AND s.[WidthMs] = ? AND s.[BucketStart] >= ? AND s.[BucketStart] < ?
            ) r
        ) w
        GROUP BY [Channel_ID], [b], [QualityKey]"""


# --- keeping the rollup -----------------------------------------------------


def _base_width(conn: Connection, channel_id: int, count: int, first: datetime, last: datetime) -> int:
    """The narrowest width whose occupied buckets hold enough readings to be worth storing.

    Counting occupied buckets keeps a long gap from passing for a slow sensor.
    """
    wanted = (last - first) / timedelta(milliseconds=1) / (count - 1) * READINGS_PER_BASE_BUCKET
    i = next((i for i, w in enumerate(WIDTHS_MS) if w >= wanted), len(WIDTHS_MS) - 1)
    while i > 0:
        bucket = _bucket_sql(conn, WIDTHS_MS[i - 1], "[Timestamp]")
        row = conn.execute(
            f"SELECT COUNT(*) FROM (SELECT DISTINCT {bucket} AS [b] FROM [dbo].[Observation]"
            " WHERE [Channel_ID] = ? AND [ValueKind_ID] = 1) d",
            channel_id,
        ).fetchone()
        if row is None or count / row[0] < READINGS_PER_BASE_BUCKET:
            break
        i -= 1
    return WIDTHS_MS[i]


def refresh(conn: Connection, channel_id: int) -> int:
    """Rebuild the buckets that recorded changes touch; return how many changes were absorbed.

    A change committed after its record was read keeps that record, so it is
    absorbed by the next refresh. A channel gets a rollup once it holds more
    readings than a read returns whole.
    """
    cursor = conn.cursor()
    held = cursor.select_for_update("ScalarRollupChannel", ["BaseWidthMs"], {"Channel_ID": channel_id}).fetchone()
    stale = cursor.execute(
        "SELECT [Stale_ID], [FromTime], [ToTime] FROM [dbo].[ScalarRollupStale] WHERE [Channel_ID] = ?", channel_id
    ).fetchall()
    if not stale:
        return 0
    changed = [(_us(a), _us(b)) for _, a, b in stale]
    if held is None:
        # Nothing is stored yet, so the first build takes in every reading.
        count, first, last = cursor.execute(
            "SELECT COUNT(*), MIN([Timestamp]), MAX([Timestamp]) FROM [dbo].[Observation]"
            " WHERE [Channel_ID] = ? AND [ValueKind_ID] = 1",
            channel_id,
        ).fetchall()[0]
        if count <= MAX_RAW_READINGS:
            _forget(cursor, [row[0] for row in stale])
            return len(stale)
        base = _base_width(conn, channel_id, count, first, last)
        cursor.insert("ScalarRollupChannel", {"Channel_ID": channel_id, "BaseWidthMs": base})
        changed = [(_us(first), _us(last))]
    else:
        base = held[0]

    widths = [w for w in WIDTHS_MS if w >= base]
    ranges = _merge([(_floor(a, base), _floor(b, base) + base * _MS) for a, b in changed])
    for start, end in ranges:
        for i, width in enumerate(widths):
            lo, hi = _at(_floor(start, width)), _at(_ceil(end, width))
            cursor.execute(
                "DELETE FROM [dbo].[ScalarRollup]"
                " WHERE [Channel_ID] = ? AND [WidthMs] = ? AND [BucketStart] >= ? AND [BucketStart] < ?",
                channel_id, width, lo, hi,
            )  # fmt: skip
            if i == 0:
                source = _summarize_readings(
                    _bucket_sql(conn, width, "o.[Timestamp]"),
                    "o.[Channel_ID] = ? AND o.[Timestamp] >= ? AND o.[Timestamp] < ?",
                )
                params: tuple[Any, ...] = (channel_id, lo, hi)
                key = "[ch], [b], [q]"
            else:
                source = _summarize_buckets(_bucket_sql(conn, width, "s.[BucketStart]"))
                params = (channel_id, widths[i - 1], lo, hi)
                key = "[Channel_ID], [b], [QualityKey]"
            cursor.execute(
                f"INSERT INTO [dbo].[ScalarRollup] ([Channel_ID], [WidthMs], [BucketStart], [QualityKey], {_COLUMNS})"
                f" SELECT {key.replace(', [b]', f', {int(width)}, [b]')}, [n], [miss], [total], [lo], [lo_t], [hi], [hi_t],"
                f" [first_x], [first_t], [last_x], [last_t] FROM ({source}) z",
                *params,
            )
    _forget(cursor, [row[0] for row in stale])
    return len(stale)


def _forget(cursor: Cursor, ids: Sequence[int]) -> None:
    for i in range(0, len(ids), 1000):
        chunk = ids[i : i + 1000]
        cursor.execute(
            f"DELETE FROM [dbo].[ScalarRollupStale] WHERE [Stale_ID] IN ({', '.join('?' * len(chunk))})", *chunk
        )


# --- reading ----------------------------------------------------------------


def _state(conn: Connection, channel_ids: Sequence[int]) -> dict[int, tuple[int | None, tuple[tuple[int, int], ...]]]:
    """Per channel, its narrowest stored width (None without a rollup) and its stale ranges.

    Read before any bucket: a range refreshed in between is then read from the
    readings, which is just as exact.
    """
    marks = ", ".join("?" * len(channel_ids))
    stale: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for ch, a, b in conn.execute(
        f"SELECT [Channel_ID], [FromTime], [ToTime] FROM [dbo].[ScalarRollupStale] WHERE [Channel_ID] IN ({marks})",
        *channel_ids,
    ).fetchall():
        stale[ch].append((_us(a), _us(b) + 1))
    base = {
        ch: w
        for ch, w in conn.execute(
            f"SELECT [Channel_ID], [BaseWidthMs] FROM [dbo].[ScalarRollupChannel] WHERE [Channel_ID] IN ({marks})",
            *channel_ids,
        ).fetchall()
    }
    return {ch: (base.get(ch), tuple(_merge(stale[ch]))) for ch in channel_ids}


def _bucket(row: Any) -> Bucket:
    ch, start, q, n, missing, total, lo, lo_t, hi, hi_t, first, first_t, last, last_t = row

    def at(t: datetime | None, v: float | None) -> tuple[datetime, float] | None:
        return None if t is None or v is None else (t, v)

    return Bucket(
        ch, start, q, int(n), int(missing), total, at(lo_t, lo), at(hi_t, hi), at(first_t, first), at(last_t, last)
    )


def _read_segments(
    conn: Connection, channel_ids: Sequence[int], segments: Sequence[Segment], raw_width_ms: int
) -> list[Bucket]:
    """Every bucket of ``segments``; stretches of single readings are summarized at ``raw_width_ms``."""
    out: list[Bucket] = []
    marks = ", ".join("?" * len(channel_ids))
    stored = [s for s in segments if s.width_ms]
    for i in range(0, len(stored), 100):
        chunk = stored[i : i + 100]
        ranges = " OR ".join(["(s.[WidthMs] = ? AND s.[BucketStart] >= ? AND s.[BucketStart] < ?)"] * len(chunk))
        params = [p for s in chunk for p in (s.width_ms, _at(s.start), _at(s.end))]
        out += [
            _bucket(r)
            for r in conn.execute(
                f"SELECT s.[Channel_ID], s.[BucketStart], s.[QualityKey], {_COLUMNS} FROM [dbo].[ScalarRollup] s"
                f" WHERE s.[Channel_ID] IN ({marks}) AND ({ranges})",
                *channel_ids, *params,
            ).fetchall()
        ]  # fmt: skip
    for s in segments:
        if s.width_ms == 0:
            sql = _summarize_readings(
                _bucket_sql(conn, raw_width_ms, "o.[Timestamp]"),
                f"o.[Channel_ID] IN ({marks}) AND o.[Timestamp] >= ? AND o.[Timestamp] < ?",
            )
            out += [_bucket(r) for r in conn.execute(sql, *channel_ids, _at(s.start), _at(s.end)).fetchall()]
    return out


def extent(conn: Connection, channel_id: int) -> tuple[datetime, datetime] | None:
    """The first and last reading time of a channel.

    Read as the first row in each direction: under row-level security SQL Server
    answers MIN and MAX by testing every row.
    """
    ends = [
        conn.execute(
            "SELECT [Timestamp] FROM [dbo].[Observation] WHERE [Channel_ID] = ? AND [ValueKind_ID] = 1"
            f" ORDER BY [Timestamp] {direction} OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY",
            channel_id,
        ).fetchone()
        for direction in ("ASC", "DESC")
    ]
    return None if ends[0] is None or ends[1] is None else (ends[0][0], ends[1][0])


def overview(
    conn: Connection,
    channel_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
    max_buckets: int = MAX_BUCKETS,
) -> dict[str, Any]:
    """What to draw of ``[start, end]``: real readings that include every extreme of every quality code.

    A window with few readings returns all of them (``complete``). ``stats``
    describes every reading of the window either way.
    """
    if start is None or end is None:
        span = extent(conn, channel_id)
        if span is None:
            return {"complete": True, "width_ms": None, "points": [], "stats": _stats([])}
        start, end = start or span[0], end or span[1]
    a, b = _us(start), _us(end) + 1
    display = next((w for w in WIDTHS_MS if (b - a) / (w * _MS) <= max_buckets), WIDTHS_MS[-1])
    base, stale = _state(conn, [channel_id])[channel_id]
    widths = [] if base is None else [w for w in reversed(WIDTHS_MS) if base <= w <= max(display, base)]
    buckets = _read_segments(conn, [channel_id], cover(a, b, widths, stale), display)
    stats = _stats(buckets)
    complete = stats["count"] + stats["missing"] <= MAX_RAW_READINGS
    if complete:
        points = [
            (t, v, q or 0)
            for t, v, q in conn.execute(
                "SELECT o.[Timestamp], v.[Value], v.[QualityCode] FROM [dbo].[Observation] o"
                " JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]"
                " WHERE o.[Channel_ID] = ? AND o.[ValueKind_ID] = 1 AND o.[Timestamp] >= ? AND o.[Timestamp] < ?"
                " ORDER BY o.[Timestamp]",
                channel_id, _at(a), _at(b),
            ).fetchall()
        ]  # fmt: skip
    else:
        points = sorted({(*p, k.quality) for k in buckets for p in (k.first, k.min, k.max, k.last) if p is not None})
    return {"complete": complete, "width_ms": None if complete else display, "points": points, "stats": stats}


def _stats(buckets: Sequence[Bucket]) -> dict[str, Any]:
    n = sum(k.count for k in buckets)
    return {
        "count": n,
        "missing": sum(k.missing for k in buckets),
        "min": min((k.min[1] for k in buckets if k.min), default=None),
        "max": max((k.max[1] for k in buckets if k.max), default=None),
        "mean": sum(k.total for k in buckets if k.total is not None) / n if n else None,
    }


def report(
    conn: Connection, channel_ids: Sequence[int], edges: Sequence[datetime], qualities: Sequence[int] | None = None
) -> dict[int, list[dict[str, Any]]]:
    """Count, min, max and mean of each channel between consecutive ``edges``, end excluded.

    Edges can be any times, such as local midnights across a clock change.
    ``qualities`` keeps only readings with those quality codes, 0 being unflagged.
    """
    ends = [_us(e) for e in edges]
    alike: dict[tuple[int | None, tuple[tuple[int, int], ...]], list[int]] = defaultdict(list)
    for ch, state in _state(conn, channel_ids).items():
        alike[state].append(ch)

    parts: dict[tuple[int, int], list[tuple]] = defaultdict(list)
    for (base, stale), channels in alike.items():
        widths = [] if base is None else [w for w in reversed(WIDTHS_MS) if w >= base]
        rows = [(i, *s) for i in range(len(ends) - 1) for s in cover(ends[i], ends[i + 1], widths, stale)]
        for from_buckets in (True, False):
            chosen = [r for r in rows if bool(r[1]) is from_buckets]
            for i in range(0, len(chosen), 200):
                for ch, slot, *rest in _aggregate(conn, channels, chosen[i : i + 200], qualities, from_buckets):
                    parts[ch, slot].append(tuple(rest))

    def row(ch: int, slot: int) -> dict[str, Any]:
        got = parts.get((ch, slot), [])
        n = sum(int(p[0]) for p in got)
        return {
            "start": edges[slot],
            "end": edges[slot + 1],
            "count": n,
            "missing": sum(int(p[1]) for p in got),
            "min": min((p[3] for p in got if p[3] is not None), default=None),
            "max": max((p[4] for p in got if p[4] is not None), default=None),
            "mean": sum(p[2] for p in got if p[2] is not None) / n if n else None,
        }

    return {ch: [row(ch, i) for i in range(len(ends) - 1)] for ch in channel_ids}


def _aggregate(
    conn: Connection,
    channels: Sequence[int],
    rows: Sequence[tuple[int, int, int, int]],
    qualities: Sequence[int] | None,
    from_buckets: bool,
) -> list[Any]:
    """Count, missing, sum, min and max per channel and slot over ``(slot, width, start, end)`` rows.

    Each channel and range is aggregated in its own subquery. That keeps the cost
    at one key lookup per pair: a planner can't estimate a plain join on ranges,
    and may then read the whole table instead.
    """
    if conn.platform == "postgres":
        each, moment = "CROSS JOIN LATERAL", "timestamp"
    else:
        each, moment = "CROSS APPLY", "datetime2(7)"
    values = ", ".join([f"(CAST(? AS int), CAST(? AS int), CAST(? AS {moment}), CAST(? AS {moment}))"] * len(rows))
    wanted = ", ".join(["(CAST(? AS int))"] * len(channels))
    params: list[Any] = [p for i, w, a, b in rows for p in (i, w, _at(a), _at(b))]
    keep = ""
    if qualities is not None:
        column = "s.[QualityKey]" if from_buckets else "COALESCE(v.[QualityCode], 0)"
        keep = f" AND {column} IN ({', '.join('?' * len(qualities))})"
    if from_buckets:
        source = f"""
                SELECT SUM(s.[ReadingCount]) AS [n], SUM(s.[MissingCount]) AS [miss], SUM(s.[ValueSum]) AS [total],
                       MIN(s.[MinValue]) AS [lo], MAX(s.[MaxValue]) AS [hi]
                FROM [dbo].[ScalarRollup] s
                WHERE s.[Channel_ID] = c.[ch] AND s.[WidthMs] = g.[w]
                  AND s.[BucketStart] >= g.[a] AND s.[BucketStart] < g.[b]{keep}"""
    else:
        source = f"""
                SELECT COUNT(v.[Value]) AS [n], COUNT(*) - COUNT(v.[Value]) AS [miss], SUM(v.[Value]) AS [total],
                       MIN(v.[Value]) AS [lo], MAX(v.[Value]) AS [hi]
                FROM [dbo].[Observation] o
                JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
                WHERE o.[Channel_ID] = c.[ch] AND o.[ValueKind_ID] = 1
                  AND o.[Timestamp] >= g.[a] AND o.[Timestamp] < g.[b]{keep}"""
    sql = f"""
            SELECT c.[ch], g.[slot], x.[n], x.[miss], x.[total], x.[lo], x.[hi]
            FROM (VALUES {values}) g ([slot], [w], [a], [b])
            CROSS JOIN (VALUES {wanted}) c ([ch])
            {each} ({source}) x
            WHERE x.[n] + x.[miss] > 0"""
    return conn.execute(sql, *params, *channels, *(qualities or ())).fetchall()
