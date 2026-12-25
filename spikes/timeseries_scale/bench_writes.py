"""Time an append of one minute of 1 Hz readings to a loaded channel, and what the rollup adds to it."""

from __future__ import annotations

import statistics
import sys
import time
from datetime import timedelta, timezone

from api.v1.repositories import value_repository
from spikes.timeseries_scale import engines, load, rollup

RUNS = 30


def main() -> None:
    platform = sys.argv[1]
    engines.point_api_at(platform, load.DB)
    with load._admin(platform) as admin:
        channel = admin.execute("SELECT MIN(id) FROM bench_channel").fetchone()[0]
    triggers = {
        "postgres": ('ALTER TABLE dbo."Value" DISABLE TRIGGER USER', 'ALTER TABLE dbo."Value" ENABLE TRIGGER USER'),
        "mssql": (
            "DISABLE TRIGGER dbo.TR_Value_Rollup ON dbo.Value",
            "ENABLE TRIGGER dbo.TR_Value_Rollup ON dbo.Value",
        ),
    }[platform]

    def append() -> float:
        with engines.session() as conn:
            last = rollup.extent(conn, channel)[1].replace(tzinfo=timezone.utc)
            batch = [{"timestamp": last + timedelta(seconds=i + 1), "value": float(i)} for i in range(60)]
            began = time.perf_counter()
            value_repository.insert_scalar_values(conn, channel, batch)
            conn.commit()
            return (time.perf_counter() - began) * 1000

    def refresh() -> float:
        with engines.session() as conn:
            began = time.perf_counter()
            assert rollup.refresh(conn, channel) > 0
            conn.commit()
            return (time.perf_counter() - began) * 1000

    append(), refresh()
    for label, off in (("without the trigger", True), ("with the trigger", False)):
        if off:
            with load._admin(platform) as admin:
                admin.execute(triggers[0])
        samples = [append() for _ in range(RUNS)]
        if off:
            with load._admin(platform) as admin:
                admin.execute(triggers[1])
        print(f"append 60 readings, {label}: {statistics.median(samples):.1f} ms")

    def read() -> float:
        with engines.session() as conn:
            began = time.perf_counter()
            rollup.overview(conn, channel)
            return (time.perf_counter() - began) * 1000

    print(f"whole-series read, {RUNS} appends not refreshed: {statistics.median(read() for _ in range(10)):.1f} ms")
    refresh()
    print(f"whole-series read, refreshed: {statistics.median(read() for _ in range(10)):.1f} ms")
    samples = []
    for _ in range(RUNS):
        append()
        samples.append(refresh())
    print(f"refresh after one append: {statistics.median(samples):.1f} ms")


if __name__ == "__main__":
    main()
