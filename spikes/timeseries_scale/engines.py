"""Build a throwaway database holding the current schema plus the spike's tables, on either engine.

The servers come from ``SPIKE_PG_PORT``, ``SPIKE_MSSQL_PORT`` and
``SPIKE_PASSWORD`` (the administrator's password, reused for the API login).
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pyodbc
import yaml

from api import database
from api.config import settings
from api.dialect import Connection, Platform
from api.v1.repositories import ingestion_repository

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PASSWORD = os.environ["SPIKE_PASSWORD"]
PORTS = {
    "postgres": int(os.environ.get("SPIKE_PG_PORT", "25432")),
    "mssql": int(os.environ.get("SPIKE_MSSQL_PORT", "25433")),
}
TOKEN = "spike-service-token"
LOGIN = "spike_api"
VERSION = yaml.safe_load((ROOT / "schema_dictionary" / "version.yaml").read_text())["schema_version"]


def _scripts(platform: Platform) -> list[str]:
    generated = [
        ROOT / "sql_generation_scripts" / f"v{VERSION}_{part}_{platform}.sql" for part in ("create", "seed", "security")
    ]
    return [p.read_text(encoding="utf-8-sig") for p in [*generated, HERE / f"schema_{platform}.sql"]]


def pg_admin(dbname: str = "postgres") -> psycopg.Connection:
    return psycopg.connect(
        host="127.0.0.1", port=PORTS["postgres"], dbname=dbname, user="postgres", password=PASSWORD, autocommit=True
    )


def mssql_admin(dbname: str = "master") -> pyodbc.Connection:
    return pyodbc.connect(
        f"DRIVER={{{settings.db_driver}}};SERVER=127.0.0.1,{PORTS['mssql']};DATABASE={dbname};UID=sa;PWD={PASSWORD};"
        "Encrypt=yes;TrustServerCertificate=yes;",
        autocommit=True,
    )


def create(platform: Platform, dbname: str) -> None:
    """Create ``dbname`` with two organizations and a service token for the first."""
    digest = hashlib.sha256(TOKEN.encode()).hexdigest()
    rows = [
        "INSERT INTO [dbo].[Organization] ([Name]) VALUES ('Owner'), ('Borrower')",
        f"INSERT INTO [dbo].[ServiceToken] ([Organization_ID], [Label], [TokenHash]) VALUES (1, 'spike', '{digest}')",
    ]
    if platform == "postgres":
        with pg_admin() as admin:
            admin.execute(f'CREATE DATABASE "{dbname}"')
            if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (LOGIN,)).fetchone():
                admin.execute(f"CREATE ROLE {LOGIN} LOGIN PASSWORD '{PASSWORD}'")
        with pg_admin(dbname) as conn:
            for script in _scripts(platform):
                conn.execute(script)  # type: ignore[arg-type]
            for row in rows:
                conn.execute(re.sub(r"\[(\w+)\]", r'"\1"', row))  # type: ignore[arg-type]
            conn.execute(f"GRANT dateaubase_app TO {LOGIN}")
        return
    master = mssql_admin()
    master.execute(f"CREATE DATABASE [{dbname}]")
    master.execute(f"ALTER DATABASE [{dbname}] SET RECOVERY SIMPLE")
    master.execute(f"IF SUSER_ID(N'{LOGIN}') IS NULL CREATE LOGIN [{LOGIN}] WITH PASSWORD = N'{PASSWORD}'")
    master.close()
    conn = mssql_admin(dbname)
    cursor = conn.cursor()
    for script in [*_scripts(platform), "\nGO\n".join(rows)]:
        for batch in re.split(r"^\s*GO\s*$", script, flags=re.M | re.I):
            if batch.strip():
                cursor.execute(batch)
                while cursor.nextset():
                    pass
    cursor.execute(f"CREATE USER [{LOGIN}] FOR LOGIN [{LOGIN}]")
    cursor.execute(f"ALTER ROLE [dateaubase_app] ADD MEMBER [{LOGIN}]")
    conn.close()


def drop(platform: Platform, dbname: str) -> None:
    if platform == "postgres":
        with pg_admin() as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        return
    master = mssql_admin()
    master.execute(
        f"IF DB_ID(N'{dbname}') IS NOT NULL BEGIN"
        f" ALTER DATABASE [{dbname}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{dbname}]; END"
    )
    master.close()


def point_api_at(platform: Platform, dbname: str) -> None:
    """Make ``api.database`` serve ``dbname`` through the API's own login."""
    if database._engine is not None:
        database._engine.dispose()
        database._engine = None
    settings.db_platform = platform
    settings.db_host, settings.db_port, settings.db_name = "127.0.0.1", PORTS[platform], dbname
    settings.db_user, settings.db_password = LOGIN, PASSWORD
    settings.db_trust_server_cert = "yes"


@contextmanager
def session(org_id: int = 1) -> Iterator[Connection]:
    """One committed unit of work, held to row-level security as ``org_id``."""
    conn = database.get_connection(org_id)
    try:
        with database.transaction(conn):
            yield conn
    finally:
        conn.close()


def new_channel(conn: Connection) -> int:
    """A sensor channel measuring ammonium in mg/L."""
    cursor, tag = conn.cursor(), uuid.uuid4().hex[:8]
    stream = ingestion_repository._insert_stream(cursor, ingestion_repository._STREAM_KIND_SENSOR)
    das = cursor.insert("DataAcquisitionSystem", {"Name": f"DAS-{tag}"}, ["DataAcquisitionSystem_ID"]).fetchall()[0][0]
    interface = cursor.insert(
        "SignalInterface", {"DataAcquisitionSystem_ID": das, "Name": f"SI-{tag}"}, ["SignalInterface_ID"]
    ).fetchall()[0][0]
    cursor.insert(
        "Channel",
        {
            "Stream_ID": stream,
            "SignalInterface_ID": interface,
            "TagName": f"NH4-{tag}",
            "Parameter_ID": 11,
            "Unit_ID": 1,
        },
    )
    return stream
