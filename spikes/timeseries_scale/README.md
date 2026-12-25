# Thousands of million-point series on SQL Server and PostgreSQL

Can the project take in a time-series database such as TimescaleDB, on both of
its engines, so that exploring and reporting stay fast at thousands of series of
a million readings?

## Answer

**TimescaleDB: no, not as the shared stack.** It is a PostgreSQL extension, and no
SQL Server counterpart was found. On PostgreSQL it takes the `Observation` table
only after its keys and the 11 foreign keys pointing at it are dropped, and its
columnstore and continuous aggregates refuse any table under row-level security,
which is how organizations are kept apart here.

**The speed: mostly yes, without it.** A rollup table kept in the same database,
with the same query logic on both engines, draws any window of a million-reading series
in 19 to 47 ms (median, over HTTP). Raw readings, keys and tenancy are unchanged.

## Results

20 channels hold 1 million real readings each (1 Hz). 1,980 more hold a copied
rollup and no readings, so the rollup table has its full 2,000-channel size
(219 M rows) while the raw tables hold 20 M readings. Times are milliseconds over
HTTP, median / 95th percentile. "Today" is `GET /timeseries/{id}`, which returns
every reading.

| | PostgreSQL today | PostgreSQL rollup | SQL Server today | SQL Server rollup |
|---|---|---|---|---|
| Whole series | 5,958 / 6,032 | 24 / 86 | 3,237 / 4,456 | 39 / 114 |
| 10 % of it | 557 / 629 | 28 / 32 | 1,103 / 1,582 | 43 / 107 |
| 1 % | 61 / 137 | 19 / 25 | 483 / 962 | 37 / 50 |
| 0.1 % | **19 / 21** | 34 / 45 | 325 / 562 | 47 / 72 |
| Whole series, any of 2,000 | | 24 / 28 | | 36 / 44 |
| Report, 20 channels × 12 local days | | 15 / 16 | | 66 / 90 |
| Report, 200 channels × 12 local days | | **280 / 539** | | **521 / 591** |

A whole series is 106 MB today and 0.27 MB from the rollup.

Against a target of 100 ms for everything and 100 times faster than today:

- Medians are under 100 ms except for the 200-channel report. It takes about
  50 ms on PostgreSQL and 265 ms on SQL Server once its pages are in memory.
- SQL Server's 95th percentile is slightly over 100 ms for the two widest windows.
- 100 times faster holds for a whole series on PostgreSQL (about 250). It is about
  80 on SQL Server, 20 to 26 for a tenth of the series, and less below that. For the
  smallest window on PostgreSQL the present route is faster than the rollup.

| Cost | PostgreSQL | SQL Server |
|---|---|---|
| Append 60 readings, without / with the triggers | 13.6 / 14.9 ms | 23.2 / 22.6 ms |
| Refresh after one append | 19 ms | 36 ms |
| Whole-series read with 30 appends not refreshed / refreshed | 24 / 14 ms | 50 / 21 ms |
| First rollup of a million readings | 3 to 8 s | 5 to 8 s |
| Raw storage per reading, indexes included | 303 bytes | 155 bytes |
| Rollup for 2,000 channels | 38.4 GB | 20.8 GB |

Measured on one laptop: PostgreSQL 17.12 in a 2 GB container, SQL Server 2025 in a
3 GB container running **emulated** (amd64 on Apple silicon). The two engines
should not be ranked against each other from these figures.

## How it works

- `ScalarRollup` stores count, missing, sum, and the first, last, lowest and highest
  reading with their times, per channel, bucket width (10 ms to a week) and quality code.
- Triggers on `Value` and `Observation` record the time range of every change.
- A read covers its window with the widest buckets that fit, narrower ones towards
  the edges, and single readings at the very edges and in changed ranges. The answer is
  therefore exact whether or not `refresh` has run, and every drawn point is a real reading.
- Rollup rows are visible to the owning organization only. A borrower of a shared
  dataset reads the shared readings directly.

`test_exact.py` compares every answer with one computed from all readings, after random
inserts, flags, corrections, deletions and moves, refreshed or not, on both engines.

## What the engines refused

TimescaleDB 2.32.3 (Community licence), on this schema (`probe_timescale.py`):

| Attempt | Reply |
|---|---|
| `Observation` as a hypertable | `cannot create a unique index without the column "Timestamp" (used in partitioning)` |
| Columnstore under row-level security | `columnstore cannot be used on table with row security` |
| Continuous aggregate under row-level security | `cannot create continuous aggregate on hypertable with row security` |
| Row-level security after the columnstore | `operation not supported on hypertables that have columnstore enabled` |

What it offers a table made for it, without row-level security, is storage: 8.8 bytes
per reading against 100.3 as plain rows. Columnstore and continuous aggregates are
in the [Community edition](https://www.tigerdata.com/docs/about/latest/timescaledb-editions)
only, which may be self-hosted but not sold as a service. See also its
[limitations](https://www.tigerdata.com/docs/use-timescale/latest/limitations).

SQL Server 2025's own features (`probe_mssql.py`):

| Attempt | Reply |
|---|---|
| Index on a view over `Observation` | Refused, error 33266: a [security policy](https://learn.microsoft.com/en-us/sql/relational-databases/security/row-level-security) references the table |
| Clustered columnstore on `Value` | Refused, error 35307: `ValueKind_ID` is a computed column |

A table made for it, without row-level security, takes 16.4 bytes per reading in an
ordered columnstore, 33.3 with a unique key.

## Limits

- **Two billion raw readings were never loaded.** From the sizes above they would take
  about 600 GB on PostgreSQL and 310 GB on SQL Server.
- **`Observation_ID` is a 32-bit integer.** The table can never hold more than
  2,147,483,647 readings: 2,000 series of a million use 93 % of that.
- Scalar sensor channels only. Lab series, vectors, matrices and images are not covered.
- The Streamlit explorer is not connected to the new routes. Browser drawing time is not measured.
- `refresh` has to be called by something. Without it answers stay exact and get slower.
- A channel's narrowest width is chosen once and does not follow a change of sampling rate.
- Two simultaneous first refreshes of one channel on PostgreSQL can fail with a duplicate key.
- Buckets need `DATE_BUCKET`, so [SQL Server 2022](https://learn.microsoft.com/en-us/sql/t-sql/functions/date-bucket-transact-sql) or later.

## Decisions before this becomes part of the schema

1. Adopt the rollup: three tables and their triggers in the schema dictionary, a
   scheduled refresh, and the explorer and reports reading from it.
2. Widen `Observation_ID` and the columns that reference it to 64 bits.
3. Decide whether raw storage is worth a redesign. Keys and indexes, not values, take
   most of it.

## Running it

```bash
export SPIKE_PASSWORD='<a throwaway password>' APP_AUTH_SECRET='<32 characters or more>'
docker run -d --name tsspike_pg -p 25432:5432 --memory 2g \
  -e POSTGRES_PASSWORD="$SPIKE_PASSWORD" timescale/timescaledb:latest-pg17 \
  -c shared_preload_libraries=timescaledb -c shared_buffers=512MB -c max_wal_size=8GB \
  -c work_mem=64MB -c maintenance_work_mem=256MB
docker run -d --name tsspike_ms -p 25433:1433 --memory 3g --platform linux/amd64 \
  -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD="$SPIKE_PASSWORD" mcr.microsoft.com/mssql/server:2025-CU11-GDR1-ubuntu-24.04

uv run pytest spikes/timeseries_scale/test_exact.py
uv run python -m spikes.timeseries_scale.probe_timescale
uv run python -m spikes.timeseries_scale.probe_mssql
uv run python -m spikes.timeseries_scale.load postgres --channels 20 --copies 1980   # about 45 GB
uv run python -m spikes.timeseries_scale.bench postgres
uv run python -m spikes.timeseries_scale.bench_writes postgres
```

`load`, `bench` and `bench_writes` also take `mssql` (about 25 GB).
