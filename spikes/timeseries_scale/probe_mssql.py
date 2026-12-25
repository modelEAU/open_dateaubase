"""Try SQL Server's own ways to speed up time series on the real schema. Prints what the server answers."""

from __future__ import annotations

import time

import pyodbc

from spikes.timeseries_scale import engines

DB = "spike_native"
ON_THE_SCHEMA = {
    "indexed view of hourly counts (security policy on)": """CREATE VIEW dbo.hourly WITH SCHEMABINDING AS
        SELECT o.Channel_ID, DATEDIFF(hour, 0, o.[Timestamp]) AS h, COUNT_BIG(*) AS n FROM dbo.Observation o
        GROUP BY o.Channel_ID, DATEDIFF(hour, 0, o.[Timestamp])""",
    "...its index": "CREATE UNIQUE CLUSTERED INDEX IX_hourly ON dbo.hourly (Channel_ID, h)",
    "clustered columnstore on Value": """ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF);
        ALTER TABLE dbo.Value DROP CONSTRAINT PK_Value;
        CREATE CLUSTERED COLUMNSTORE INDEX CCI_Value ON dbo.Value""",
}


def _try(conn: pyodbc.Connection, name: str, sql: str) -> None:
    try:
        conn.execute(sql)
        print(f"OK       {name}")
    except pyodbc.Error as exc:
        print(f"REFUSED  {name}\n         {str(exc.args[1]).split('[SQL Server]')[-1][:300]}")


def main() -> None:
    engines.drop("mssql", DB)
    engines.create("mssql", DB)
    conn = engines.mssql_admin(DB)
    for name, sql in ON_THE_SCHEMA.items():
        _try(conn, name, sql)
    conn.execute(
        "CREATE TABLE dbo.reading (channel_id int NOT NULL, ts datetime2(7) NOT NULL, value float, quality int)"
    )
    conn.execute(
        """INSERT INTO dbo.reading WITH (TABLOCK)
        SELECT c.value, DATEADD(second, i.value, '2025-03-01'), 20 + 5 * SIN(i.value / 13750.0 + c.value) + i.value / 200000.0
               + ABS(CHECKSUM(NEWID()) % 1000000) / 1e6, CASE WHEN ABS(CHECKSUM(NEWID()) % 100) = 0 THEN 3 END
        FROM GENERATE_SERIES(0, 999999) i CROSS JOIN GENERATE_SERIES(1, 5) c"""
    )
    size = "SELECT SUM(reserved_page_count) * 8192 / 5e6 FROM sys.dm_db_partition_stats WHERE object_id = OBJECT_ID('dbo.reading')"
    print("\nA table designed for it, 5 x 1,000,000 readings, no row-level security")
    conn.execute("CREATE CLUSTERED COLUMNSTORE INDEX CCI ON dbo.reading ORDER (channel_id, ts) WITH (MAXDOP = 1)")
    print("  bytes per reading, ordered columnstore:      ", round(conn.execute(size).fetchone()[0], 1))
    conn.execute("CREATE UNIQUE INDEX UQ ON dbo.reading (channel_id, ts) WITH (DATA_COMPRESSION = PAGE)")
    print("  bytes per reading, with the unique key as well:", round(conn.execute(size).fetchone()[0], 1))
    sql = """SELECT DATE_BUCKET(second, 900, ts), MIN(value), MAX(value) FROM dbo.reading WITH (INDEX(CCI))
             WHERE channel_id = 3 GROUP BY DATE_BUCKET(second, 900, ts)"""
    times = []
    for _ in range(7):
        began = time.perf_counter()
        conn.execute(sql).fetchall()
        times.append((time.perf_counter() - began) * 1000)
    print(f"  min/max per 900 s, whole series, from readings: {sorted(times)[3]:.0f} ms")
    conn.close()
    engines.drop("mssql", DB)


if __name__ == "__main__":
    main()
