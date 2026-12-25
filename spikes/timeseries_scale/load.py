"""Fill a database with interleaved 1 Hz channels, as a plant's data acquisition writes them.

``python -m spikes.timeseries_scale.load postgres --channels 20 --readings 1000000``

``--copies N`` then gives N more channels the same rollup rows without readings,
to measure reads of a rollup the size of N more channels.
"""

from __future__ import annotations

import argparse
import re
import time

from spikes.timeseries_scale import engines, rollup

DB = "spike_scale"
START = "2025-03-01T00:00:00"

# A daily cycle, a slow drift, noise, rare spikes; 1 % of readings rejected.
_PG = """
INSERT INTO dbo."Observation" ("Observation_ID", "Channel_ID", "Timestamp", "ValueKind_ID", "OrgId")
SELECT {base} + (i - {lo}) * {k} + c.n, c.id, TIMESTAMP '{start}' + i * INTERVAL '1 second', 1, 1
FROM generate_series({lo}, {hi} - 1) i CROSS JOIN bench_channel c ORDER BY i, c.n;
INSERT INTO dbo."Value" ("Observation_ID", "Value", "QualityCode")
SELECT {base} + (i - {lo}) * {k} + c.n,
       20 + 5 * sin(i / 13750.0 + c.n) + i / 200000.0 + random() + CASE WHEN random() < 0.00001 THEN 40 ELSE 0 END,
       CASE WHEN random() < 0.01 THEN 3 END
FROM generate_series({lo}, {hi} - 1) i CROSS JOIN bench_channel c ORDER BY i, c.n;
"""
_MS = """
SET IDENTITY_INSERT dbo.Observation ON;
INSERT INTO dbo.Observation WITH (TABLOCK) (Observation_ID, Channel_ID, [Timestamp], ValueKind_ID, OrgId)
SELECT {base} + (i.value - {lo}) * {k} + c.n, c.id, DATEADD(second, i.value, CAST('{start}' AS datetime2(7))), 1, 1
FROM GENERATE_SERIES({lo}, {hi} - 1) i CROSS JOIN dbo.bench_channel c ORDER BY i.value, c.n;
SET IDENTITY_INSERT dbo.Observation OFF;
INSERT INTO dbo.Value WITH (TABLOCK) (Observation_ID, Value, QualityCode)
SELECT {base} + (i.value - {lo}) * {k} + c.n,
       20 + 5 * SIN(i.value / 13750.0 + c.n) + i.value / 200000.0 + ABS(CHECKSUM(NEWID()) % 1000000) / 1e6
           + CASE WHEN ABS(CHECKSUM(NEWID()) % 100000) = 0 THEN 40 ELSE 0 END,
       CASE WHEN ABS(CHECKSUM(NEWID()) % 100) = 0 THEN 3 END
FROM GENERATE_SERIES({lo}, {hi} - 1) i CROSS JOIN dbo.bench_channel c ORDER BY i.value, c.n;
"""
_TABLES = ("Observation", "Value", "ScalarRollup")


def _admin(platform):
    return engines.pg_admin(DB) if platform == "postgres" else engines.mssql_admin(DB)


def sizes(platform) -> dict[str, tuple[int, int]]:
    """Rows and bytes of each table, indexes included."""
    with _admin(platform) as conn:
        if platform == "postgres":
            return {
                t: conn.execute(
                    f'SELECT (SELECT COUNT(*) FROM dbo."{t}"), pg_total_relation_size(\'dbo."{t}"\')'  # type: ignore[arg-type]
                ).fetchone()
                for t in _TABLES
            }  # type: ignore[return-value]
        return {
            t: tuple(
                conn.execute(
                    "SELECT SUM(CASE WHEN index_id < 2 THEN row_count ELSE 0 END), SUM(reserved_page_count) * 8192"
                    f" FROM sys.dm_db_partition_stats WHERE object_id = OBJECT_ID('dbo.{t}')"
                ).fetchone()
            )
            for t in _TABLES
        }


def load(platform, channels: int, readings: int, step: int = 250_000) -> list[int]:
    engines.drop(platform, DB)
    engines.create(platform, DB)
    engines.point_api_at(platform, DB)
    with engines.session() as conn:
        ids = [engines.new_channel(conn) for _ in range(channels)]
    began = time.perf_counter()
    with _admin(platform) as admin:
        listed = ", ".join(f"({n}, {ch})" for n, ch in enumerate(ids, 1))
        if platform == "postgres":
            admin.execute("CREATE TABLE bench_channel (n int, id int)")
            admin.execute(f"INSERT INTO bench_channel VALUES {listed}")  # type: ignore[arg-type]
            admin.execute("SET session_replication_role = replica")
        else:
            admin.execute("CREATE TABLE dbo.bench_channel (n int, id int)")
            admin.execute(f"INSERT INTO dbo.bench_channel VALUES {listed}")
            admin.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
            admin.execute("DISABLE TRIGGER ALL ON dbo.Value")
        for lo in range(0, readings, step):
            text = _PG if platform == "postgres" else _MS
            sql = text.format(base=lo * channels, lo=lo, hi=min(lo + step, readings), k=channels, start=START)
            cursor = admin.cursor()
            cursor.execute(sql)  # type: ignore[arg-type]
            while cursor.nextset():
                pass
            print(
                f"  {min(lo + step, readings) * channels:,} readings in {time.perf_counter() - began:.0f} s", flush=True
            )
        mark = (
            "INSERT INTO [dbo].[ScalarRollupStale] ([Channel_ID], [OrgId], [FromTime], [ToTime])"
            " SELECT [Channel_ID], 1, MIN([Timestamp]), MAX([Timestamp]) FROM [dbo].[Observation] GROUP BY [Channel_ID]"
        )
        if platform == "postgres":
            admin.execute(re.sub(r"\[(\w+)\]", r'"\1"', mark))  # type: ignore[arg-type]
            admin.execute("SET session_replication_role = origin")
            admin.execute(
                "SELECT setval(pg_get_serial_sequence('dbo.\"Observation\"', 'Observation_ID'), %s)",
                (channels * readings + 1,),
            )
            admin.execute("VACUUM ANALYZE")
        else:
            admin.execute("ENABLE TRIGGER ALL ON dbo.Value")
            admin.execute("EXEC sp_set_session_context N'OrgId', 1")
            admin.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")
            admin.execute(mark)
            admin.execute("UPDATE STATISTICS dbo.Observation; UPDATE STATISTICS dbo.Value")
    return ids


def copy_rollups(platform, ids: list[int], copies: int) -> None:
    with engines.session() as conn:
        for i in range(copies):
            source, target = ids[i % len(ids)], engines.new_channel(conn)
            conn.execute(
                "INSERT INTO [dbo].[ScalarRollupChannel] ([Channel_ID], [BaseWidthMs])"
                " SELECT ?, [BaseWidthMs] FROM [dbo].[ScalarRollupChannel] WHERE [Channel_ID] = ?", target, source,
            )  # fmt: skip
            conn.execute(
                f"INSERT INTO [dbo].[ScalarRollup] ([Channel_ID], [WidthMs], [BucketStart], [QualityKey], {rollup._COLUMNS})"
                f" SELECT ?, [WidthMs], [BucketStart], [QualityKey], {rollup._COLUMNS} FROM [dbo].[ScalarRollup]"
                " WHERE [Channel_ID] = ?", target, source,
            )  # fmt: skip
            conn.commit()
            if i % 200 == 199:
                print(f"  {i + 1} copies", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("postgres", "mssql"))
    parser.add_argument("--channels", type=int, default=20)
    parser.add_argument("--readings", type=int, default=1_000_000)
    parser.add_argument("--copies", type=int, default=0)
    args = parser.parse_args()
    ids = load(args.platform, args.channels, args.readings)
    for ch in ids:
        began = time.perf_counter()
        with engines.session() as conn:
            rollup.refresh(conn, ch)
        print(f"  rollup of channel {ch} built in {time.perf_counter() - began:.1f} s", flush=True)
    print(sizes(args.platform))
    if args.copies:
        copy_rollups(args.platform, ids, args.copies)
        print(sizes(args.platform))


if __name__ == "__main__":
    main()
