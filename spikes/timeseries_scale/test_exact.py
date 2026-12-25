"""A rollup answer must equal one computed from every reading, on both engines, refreshed or not."""

from __future__ import annotations

import math
import os
import random
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest

if "SPIKE_PASSWORD" not in os.environ:
    pytest.skip("needs the servers described in README.md", allow_module_level=True)

from api.v1.repositories import value_repository
from spikes.timeseries_scale import engines, rollup

START = datetime(2025, 3, 5, 7, 3, 11, 250_000)
MODES = [None, [0, 1, 2, 6]]


@pytest.fixture(scope="module", params=["postgres", "mssql"])
def engine(request) -> Iterator[str]:
    name = f"scratch_rollup_{uuid.uuid4().hex[:8]}"
    engines.create(request.param, name)
    engines.point_api_at(request.param, name)
    yield request.param
    engines.database.get_engine().dispose()
    engines.drop(request.param, name)


@pytest.fixture
def channel(engine) -> int:
    with engines.session() as conn:
        return engines.new_channel(conn)


def _readings(conn, channel: int) -> list[tuple[datetime, float | None, int]]:
    return [
        (t, v, q or 0)
        for t, v, q in conn.execute(
            "SELECT o.[Timestamp], v.[Value], v.[QualityCode] FROM [dbo].[Observation] o"
            " JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]"
            " WHERE o.[Channel_ID] = ? ORDER BY o.[Timestamp]",
            channel,
        ).fetchall()
    ]


def _expected(rows) -> dict:
    values = [v for _, v, _ in rows if v is not None]
    return {
        "count": len(values),
        "missing": len(rows) - len(values),
        "min": min(values, default=None),
        "max": max(values, default=None),
        "mean": math.fsum(values) / len(values) if values else None,
    }


def _assert_same(got: dict, rows) -> None:
    want = _expected(rows)
    assert {k: got[k] for k in ("count", "missing", "min", "max")} == {
        k: want[k] for k in ("count", "missing", "min", "max")
    }
    assert (got["mean"] is None) == (want["mean"] is None)
    if want["mean"] is not None:
        assert got["mean"] == pytest.approx(want["mean"], rel=1e-9, abs=1e-9)


def _check(conn, channel: int, rng: random.Random, windows: int = 6) -> None:
    rows = _readings(conn, channel)
    t0, t1 = rows[0][0], rows[-1][0]
    for i in range(windows):
        a, b = sorted(t0 + (t1 - t0) * rng.uniform(-0.05, 1.05) for _ in range(2))
        if i == 0:
            a, b = t0, t1
        inside = [r for r in rows if a <= r[0] <= b]
        view = rollup.overview(conn, channel, a, b, max_buckets=rng.choice([20, 200, 2000]))
        _assert_same(view["stats"], inside)
        real = {(t, v, q) for t, v, q in inside}
        assert set(view["points"]) <= real
        if view["complete"]:
            assert view["points"] == inside
        for quality in {q for *_, q in inside}:
            of_quality = [v for _, v, q in inside if q == quality and v is not None]
            drawn = [v for _, v, q in view["points"] if q == quality and v is not None]
            if of_quality:
                assert (min(drawn), max(drawn)) == (min(of_quality), max(of_quality))

        edges = sorted({a, b, *(a + (b - a) * rng.random() for _ in range(3))})
        for keep in MODES:
            table = rollup.report(conn, [channel], edges, keep)[channel]
            for slot, (lo, hi) in zip(table, zip(edges, edges[1:]), strict=True):
                _assert_same(slot, [r for r in rows if lo <= r[0] < hi and (keep is None or r[2] in keep)])


def _insert(conn, channel: int, offsets_ms, rng: random.Random) -> None:
    value_repository.insert_scalar_values(
        conn,
        channel,
        [
            {
                "timestamp": (START + timedelta(milliseconds=m)).replace(tzinfo=timezone.utc),
                "value": None if rng.random() < 0.02 else rng.gauss(0, 10),
                "quality_code": rng.choice([None, None, None, 1, 2, 3]),
            }
            for m in offsets_ms
        ],
    )


@pytest.mark.parametrize("seed", range(4))
def test_exact_after_any_mix_of_writes(engine, channel, seed) -> None:
    rng = random.Random(seed)
    step = [1000, 60_000, 137, 900_000][seed]
    n = 9000
    with engines.session() as conn:
        _insert(conn, channel, (i * step for i in range(n) if i % 1000 < 900), rng)
        _check(conn, channel, rng, 2)  # before any refresh
        assert rollup.refresh(conn, channel) > 0
        assert (
            conn.execute("SELECT COUNT(*) FROM [dbo].[ScalarRollup] WHERE [Channel_ID] = ?", channel).fetchone()[0] > 0
        )
    for _ in range(8):
        with engines.session() as conn:
            at = rng.randrange(-n // 10, n)
            span = (
                START + timedelta(milliseconds=at * step),
                START + timedelta(milliseconds=(at + rng.randrange(1, 400)) * step),
            )
            write = rng.choice(["insert", "flag", "correct", "delete", "move"])
            chosen = "SELECT [Observation_ID] FROM [dbo].[Observation] WHERE [Channel_ID] = ? AND [Timestamp] >= ? AND [Timestamp] <= ?"
            if write == "insert":
                _insert(conn, channel, (at * step + step // 2 + i * step for i in range(rng.choice([1, 300]))), rng)
            elif write == "flag":
                value_repository.bulk_set_quality_code(
                    conn,
                    channel_id=channel,
                    value_kind_id=1,
                    from_dt=span[0],
                    to_dt=span[1],
                    quality_code=rng.choice([2, 3]),
                )
            elif write == "correct":
                conn.execute(
                    f"UPDATE [dbo].[Value] SET [Value] = [Value] * 3 WHERE [Observation_ID] IN ({chosen})",
                    channel,
                    *span,
                )
            elif write == "delete":
                conn.execute(f"DELETE FROM [dbo].[Value] WHERE [Observation_ID] IN ({chosen})", channel, *span)
                conn.execute(
                    "DELETE FROM [dbo].[Observation] WHERE [Channel_ID] = ? AND [Timestamp] >= ? AND [Timestamp] <= ?",
                    channel,
                    *span,
                )
            else:
                last = conn.execute(
                    "SELECT MAX([Timestamp]) FROM [dbo].[Observation] WHERE [Channel_ID] = ?", channel
                ).fetchone()[0]
                conn.execute(
                    "UPDATE [dbo].[Observation] SET [Timestamp] = ? WHERE [Channel_ID] = ? AND [Timestamp] = ?",
                    last + timedelta(milliseconds=step * 50), channel, last,
                )  # fmt: skip
        with engines.session() as conn:
            _check(conn, channel, rng, 2)
            if rng.random() < 0.6:
                rollup.refresh(conn, channel)
                _check(conn, channel, rng, 2)


def test_refresh_leaves_what_a_full_rebuild_would(engine, channel) -> None:
    rng = random.Random(5)
    with engines.session() as conn:
        _insert(conn, channel, range(0, 6_000_000, 1000), rng)
        rollup.refresh(conn, channel)
        for at in (100, 3000, 5990):
            _insert(conn, channel, (at * 1000 + 500 + i for i in range(7)), rng)
        rollup.refresh(conn, channel)
        assert rollup.refresh(conn, channel) == 0

        def stored():
            return conn.execute(
                "SELECT [WidthMs], [BucketStart], [QualityKey], [ReadingCount], [MissingCount], [MinValue], [MinTime], [MaxValue],"
                " [MaxTime], [FirstValue], [FirstTime], [LastValue], [LastTime] FROM [dbo].[ScalarRollup] WHERE [Channel_ID] = ?"
                " ORDER BY [WidthMs], [BucketStart], [QualityKey]",
                channel,
            ).fetchall()

        patched = [tuple(r) for r in stored()]
        base = conn.execute(
            "SELECT [BaseWidthMs] FROM [dbo].[ScalarRollupChannel] WHERE [Channel_ID] = ?", channel
        ).fetchone()[0]
        conn.execute("DELETE FROM [dbo].[ScalarRollup] WHERE [Channel_ID] = ?", channel)
        conn.execute("UPDATE [dbo].[Value] SET [Value] = [Value] WHERE [Observation_ID] IN (SELECT [Observation_ID] FROM [dbo].[Observation] WHERE [Channel_ID] = ?)", channel)  # fmt: skip
        rollup.refresh(conn, channel)
        assert (
            base
            == conn.execute(
                "SELECT [BaseWidthMs] FROM [dbo].[ScalarRollupChannel] WHERE [Channel_ID] = ?", channel
            ).fetchone()[0]
        )
        assert [tuple(r) for r in stored()] == patched


def test_a_borrower_sees_the_shared_window_and_nothing_past_it(engine, channel) -> None:
    rng = random.Random(9)
    with engines.session() as conn:
        _insert(conn, channel, range(0, 8_000_000, 1000), rng)
        rollup.refresh(conn, channel)
        shared = (START + timedelta(seconds=1234), START + timedelta(seconds=6789))
        cursor = conn.cursor()
        dataset = cursor.insert(
            "Dataset", {"Name": f"d{channel}", "StartDateTime": shared[0], "EndDateTime": shared[1]}, ["Dataset_ID"]
        ).fetchall()[0][0]
        cursor.insert("DatasetChannel", {"Dataset_ID": dataset, "Channel_ID": channel})
        cursor.insert("DatasetShare", {"Dataset_ID": dataset, "Organization_ID": 2})
        visible = [r for r in _readings(conn, channel) if shared[0] <= r[0] <= shared[1]]
    with engines.session(org_id=2) as conn:
        view = rollup.overview(conn, channel, START, START + timedelta(hours=5))
        _assert_same(view["stats"], visible)
        assert set(view["points"]) <= set(visible)
        for table in ("ScalarRollup", "ScalarRollupChannel", "ScalarRollupStale"):
            assert conn.execute(f"SELECT COUNT(*) FROM [dbo].[{table}]").fetchone()[0] == 0


def test_a_change_committed_during_a_refresh_stays_recorded(engine, channel) -> None:
    rng = random.Random(2)
    with engines.session() as conn:
        _insert(conn, channel, range(0, 6_000_000, 1000), rng)
        rollup.refresh(conn, channel)
    writer = engines.database.get_connection(1)
    try:
        _insert(writer, channel, [10_000_500], rng)
        if engine == "postgres":  # SQL Server makes the refresh wait for the writer instead
            with engines.session() as conn:
                assert rollup.refresh(conn, channel) == 0
        writer.commit()
    finally:
        writer.close()
    with engines.session() as conn:
        _check(conn, channel, rng, 3)
        assert rollup.refresh(conn, channel) == 1
        _check(conn, channel, rng, 3)
