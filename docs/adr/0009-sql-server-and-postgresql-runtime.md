# One query layer for SQL Server and PostgreSQL

## Status

accepted (extends [ADR-0008](0008-org-tenancy-row-level-security.md))

## Context

modelEAU runs the platform on SQL Server. Research groups outside modelEAU want to
run it on Linux with PostgreSQL. The schema dictionary already generates
PostgreSQL DDL, row-level security policies and views. The application does not
run on PostgreSQL yet:

- `api/database.py` builds a `mssql+pyodbc` engine and hands out raw `pyodbc`
  connections. Session tenancy is stamped with `sp_set_session_context` and
  cleared with `sp_reset_connection`.
- About 530 hand-written queries across the API and the core library use T-SQL:
  `[dbo].[...]` quoting, `?` placeholders, `OUTPUT INSERTED`, `SELECT TOP`,
  `GETUTCDATE()`, `@@IDENTITY`, temporary `#tables`, locking hints and
  `SAVE TRANSACTION`.
- Integrity errors are recognized by matching `pyodbc.IntegrityError` text.
- Demo seed files are T-SQL only, and there are no PostgreSQL migrations.

Data must move between a SQL Server instance and a PostgreSQL instance without
changing meaning, so the two must not drift.

## Decision

**Both databases are runtime targets. Queries stay hand-written SQL, run through
one SQLAlchemy connection layer that passes SQL Server text through unchanged and
translates the quoting and placeholders for PostgreSQL. Constructs whose meaning
differs go through dialect helpers.**

- **Drivers:** `pyodbc` for SQL Server, `psycopg` 3 for PostgreSQL. Only
  `api/database.py` and the dialect module import a driver.
- **Connection:** `get_db` yields a connection wrapper over a SQLAlchemy
  `Connection`. Repositories call `execute(sql, *params)` and read rows; they no
  longer see `pyodbc` cursors. The request remains the unit of work.
- **Portable SQL text:** queries keep `[bracket]` quoting and `?` placeholders.
  On SQL Server the text reaches the driver byte for byte. On PostgreSQL a
  translator rewrites brackets to double quotes and `?` to `%s`, skipping string
  literals. Anything else that differs is not translated: the query is written
  in the common subset (`COALESCE`, `OFFSET … FETCH NEXT`, `CASE`, standard
  joins) or calls a helper.
- **Dialect helpers** cover what the subset cannot say:
  - inserts, updates and deletes that return values (`OUTPUT` on SQL Server,
    `RETURNING` on PostgreSQL), built with SQLAlchemy Core;
  - row limits (`TOP` / `LIMIT`);
  - the current UTC time, savepoints and row locks;
  - bulk staging, replacing `#temp` tables;
  - integrity-error classification: unique, foreign-key, check and not-null
    violations with the constraint name. PostgreSQL reports both as fields of
    the error. SQL Server reports only a native error number (2601, 2627, 547,
    515) and puts the constraint name in the message text, so on SQL Server
    the name is read from that text. Every other refused statement is a plain
    database error, never a driver exception.
- `@@IDENTITY` is replaced by returned keys.
- **Guards:** a unit check fails on new driver imports outside the database
  layer and on T-SQL-only constructs the translator does not handle. Every
  query is exercised on both databases in CI.
- **Tenancy on PostgreSQL:** each checkout runs
  `set_config('app.org_id', …, false)` and `set_config('app.user_id', …, false)`;
  each return to the pool runs `DISCARD ALL`. The API connects as a role that
  neither owns the tables nor has `BYPASSRLS`, and every org-owned table has
  `FORCE ROW LEVEL SECURITY`.
- **No drift in stored values:** a database-computed value must be identical on
  both platforms. `ProcessingStep.MethodParametersHash` is SHA-256 of the UTF-8
  bytes of `MethodParameters` on both; SQL Server converts to a UTF-8 collation
  before hashing.
- **Migrations:** each release from the one that ships this decision has a
  migration and a rollback for both platforms. PostgreSQL migrations start from
  that release's schema as their baseline.
- **Seed data:** vocabulary seeds are generated per platform from the schema
  dictionary. Demo seeds are written once in the portable subset.

## Consequences

- SQL Server behaviour is unchanged where the SQL text is unchanged, which the
  pass-through makes checkable.
- A query written in T-SQL outside the subset fails the guard, not a PostgreSQL
  deployment.
- **The PostgreSQL org stamp is not read-only.** SQL Server rejects a second
  `sp_set_session_context` on a read-only key. PostgreSQL has no equivalent:
  code running inside a request could call `set_config('app.org_id', …)` and see
  another organization's rows. The guard forbids `app.org_id` outside the
  database layer, and the stamp is reapplied on every checkout. A direct
  PostgreSQL user can likewise set any organization; direct access must be
  granted only to roles that are trusted with every organization's data.
- CI runs the database-backed test suite against both platforms, which roughly
  doubles its time.

## Alternatives rejected

- **Rewrite every query with SQLAlchemy Core or the ORM:** one query language for
  both platforms, but about 530 queries to rewrite and re-verify, with no way to
  show the SQL Server behaviour is unchanged.
- **Generate PostgreSQL DDL only:** leaves the application tied to SQL Server, so
  external groups cannot run it.
- **A separate repository layer per platform:** two copies of every query to keep
  in step, which is the drift this decision exists to prevent.
- **Keep the hash per platform:** the same parameters would hash differently on
  each instance, so transferred processing steps would not deduplicate.
