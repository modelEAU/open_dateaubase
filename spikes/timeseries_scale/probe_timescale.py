"""Try TimescaleDB on the real schema, then on a table designed for it. Prints what the server answers."""

from __future__ import annotations

import time

import psycopg

from spikes.timeseries_scale import engines

DB = "spike_timescale"
ON_THE_SCHEMA = {
    "Observation as a hypertable": """SELECT create_hypertable('dbo."Observation"', by_range('Timestamp'))""",
    "...with Timestamp added to every key": """
        ALTER TABLE dbo."Observation" DROP CONSTRAINT "PK_Observation" CASCADE,
            DROP CONSTRAINT "UQ_Observation_Obs_Kind" CASCADE, DROP CONSTRAINT "UQ_Observation_LabAnalysisKey" CASCADE,
            DROP CONSTRAINT "UQ_Observation_Org" CASCADE;
        DROP INDEX dbo."UQ_Obs_Lab";
        SELECT create_hypertable('dbo."Observation"', by_range('Timestamp'))""",
    "columnstore on it (row-level security on)": """
        ALTER TABLE dbo."Observation" SET (timescaledb.enable_columnstore, timescaledb.segmentby = '"Channel_ID"')""",
    "continuous aggregate on it (row-level security on)": """
        CREATE MATERIALIZED VIEW hourly WITH (timescaledb.continuous) AS
        SELECT "Channel_ID", time_bucket('1 hour', "Timestamp") AS b, count(*) FROM dbo."Observation" GROUP BY 1, 2""",
}
PLAIN = """
CREATE TABLE reading (channel_id int NOT NULL, ts timestamp NOT NULL, value float8, quality int, UNIQUE (channel_id, ts));
SELECT create_hypertable('reading', by_range('ts', INTERVAL '1 day'));
ALTER TABLE reading SET (timescaledb.enable_columnstore, timescaledb.segmentby = 'channel_id', timescaledb.orderby = 'ts');
INSERT INTO reading
SELECT c, TIMESTAMP '2025-03-01' + i * INTERVAL '1 second',
       20 + 5 * sin(i / 13750.0 + c) + i / 200000.0 + random(), CASE WHEN random() < 0.01 THEN 3 END
FROM generate_series(0, 999999) i CROSS JOIN generate_series(1, 5) c;
"""


def _refused(conn: psycopg.Connection, name: str, sql: str) -> None:
    try:
        conn.execute(sql)  # type: ignore[arg-type]
        print(f"OK       {name}")
    except psycopg.Error as exc:
        print(f"REFUSED  {name}\n         {exc.diag.message_primary}")


def main() -> None:
    engines.drop("postgres", DB)
    engines.create("postgres", DB)
    with engines.pg_admin(DB) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        print(
            *conn.execute(
                "SELECT extversion, current_setting('timescaledb.license') FROM pg_extension WHERE extname = 'timescaledb'"
            ).fetchall()[0]
        )
        keys = "SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND confrelid = 'dbo.\"Observation\"'::regclass"
        print("foreign keys that point at Observation:", conn.execute(keys).fetchall()[0][0])  # type: ignore[arg-type]
        for name, sql in ON_THE_SCHEMA.items():
            _refused(conn, name, sql)
        print("foreign keys left after the keys were changed:", conn.execute(keys).fetchall()[0][0])  # type: ignore[arg-type]

    engines.drop("postgres", DB)
    with engines.pg_admin() as conn:
        conn.execute(f"CREATE DATABASE {DB}")
    with engines.pg_admin(DB) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
        conn.execute(PLAIN)
        size = "SELECT hypertable_size('reading')"
        print("\nA table designed for it, 5 x 1,000,000 readings, no row-level security")
        print("  bytes per reading, row store:  ", round(conn.execute(size).fetchall()[0][0] / 5e6, 1))
        began = time.perf_counter()
        for (chunk,) in conn.execute("SELECT format('%s', c) FROM show_chunks('reading') c").fetchall():
            conn.execute("CALL convert_to_columnstore(%s::regclass)", (chunk,))
        print(
            f"  bytes per reading, columnstore: {conn.execute(size).fetchall()[0][0] / 5e6:.1f} ({time.perf_counter() - began:.0f} s to convert)"
        )
        conn.execute("VACUUM ANALYZE reading")
        for label, sql in {
            "min/max/first/last per 900 s, whole series, from readings": """SELECT time_bucket('900 seconds', ts), min(value), max(value),
                first(value, ts), last(value, ts) FROM reading WHERE channel_id = 3 GROUP BY 1""",
            "1,000 raw readings": "SELECT * FROM reading WHERE channel_id = 3 AND ts >= '2025-03-06' AND ts < '2025-03-06 00:16:40'",
        }.items():
            times = []
            for _ in range(7):
                began = time.perf_counter()
                conn.execute(sql).fetchall()  # type: ignore[arg-type]
                times.append((time.perf_counter() - began) * 1000)
            print(f"  {label}: {sorted(times)[3]:.0f} ms")
        _refused(
            conn,
            "row-level security on a table that already has the columnstore",
            "ALTER TABLE reading ENABLE ROW LEVEL SECURITY",
        )
    engines.drop("postgres", DB)


if __name__ == "__main__":
    main()
