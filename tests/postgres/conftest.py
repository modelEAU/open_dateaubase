"""Fixtures for checks against a PostgreSQL server.

The server comes from ``PG_HOST``, ``PG_PORT``, ``PG_USER`` and ``PG_PASSWORD``
(a superuser). Each session loads the generated schema, seed and security
scripts into a scratch database, then connects as a login holding only the
application role. The directory skips when the server is unreachable.
"""

from __future__ import annotations

import os
import socket
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

psycopg = pytest.importorskip("psycopg")

from api import database  # noqa: E402
from api.config import settings  # noqa: E402
from tools.ontology_query import build_parameter_has_unit_inserts  # noqa: E402
from tools.schema_migrate.loader import load_schema, load_views  # noqa: E402
from tools.schema_migrate.render import (  # noqa: E402
    POSTGRES_APP_ROLE,
    render_create_script_with_views,
    render_security_policy_script,
    render_seed_script,
)

_ROOT = Path(__file__).resolve().parents[2]
_HOST = os.environ.get("PG_HOST", "127.0.0.1")
_PORT = int(os.environ.get("PG_PORT", "5432"))
_USER = os.environ.get("PG_USER", "postgres")
_PASSWORD = os.environ.get("PG_PASSWORD", "")


def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/postgres/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.postgres)


def _connect(dbname: str, user: str = _USER, password: str = _PASSWORD, **kwargs):
    return psycopg.connect(host=_HOST, port=_PORT, dbname=dbname, user=user, password=password, **kwargs)


def _schema_scripts() -> list[str]:
    tables = _ROOT / "schema_dictionary" / "tables"
    schema = load_schema(tables)
    views = load_views(_ROOT / "schema_dictionary" / "views")
    version = str(yaml.safe_load((_ROOT / "schema_dictionary" / "version.yaml").read_text())["schema_version"])
    seed = render_seed_script(schema, version, "postgres")
    seed += "\n" + build_parameter_has_unit_inserts(schema, "postgres")
    return [
        render_create_script_with_views(schema, views, version, "postgres"),
        seed,
        render_security_policy_script(schema, platform="postgres"),
    ]


@pytest.fixture(scope="session")
def pg_scratch() -> Iterator[dict]:
    """A scratch database holding the current schema, and an application login.

    Yields keyword arguments for ``psycopg.connect`` as that login.
    """
    try:
        with socket.create_connection((_HOST, _PORT), timeout=3):
            pass
    except OSError as exc:
        pytest.skip(f"PostgreSQL unreachable: {exc}")

    tag = uuid.uuid4().hex[:8]
    dbname, login, password = f"scratch_pg_{tag}", f"app_{tag}", uuid.uuid4().hex
    admin = _connect("postgres", autocommit=True)
    admin.execute(f'CREATE DATABASE "{dbname}"')
    try:
        with _connect(dbname, autocommit=True) as conn:
            for script in _schema_scripts():
                conn.execute(script)
        admin.execute(f"CREATE ROLE \"{login}\" LOGIN PASSWORD '{password}' IN ROLE {POSTGRES_APP_ROLE}")
        yield {"host": _HOST, "port": _PORT, "dbname": dbname, "user": login, "password": password}
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        admin.execute(f'DROP ROLE IF EXISTS "{login}"')
        admin.close()


@pytest.fixture(scope="session")
def pg_owner(pg_scratch) -> Iterator:
    """A superuser connection to the scratch database, for setup that bypasses row-level security."""
    conn = _connect(pg_scratch["dbname"], autocommit=True)
    yield conn
    conn.close()


@pytest.fixture
def pg_app(pg_scratch):
    """Open a connection as the application login, stamped with an organization when given."""
    opened = []

    def connect(org_id: int | None = None, user_id: int | None = None):
        conn = psycopg.connect(**pg_scratch)
        if org_id is not None:
            conn.execute("SELECT set_config('app.org_id', %s, false)", (str(org_id),))
        if user_id is not None:
            conn.execute("SELECT set_config('app.user_id', %s, false)", (str(user_id),))
        conn.commit()
        opened.append(conn)
        return conn

    yield connect
    for conn in opened:
        conn.close()


@pytest.fixture
def api_db(pg_scratch, monkeypatch):
    """Point ``api.database`` at the scratch database as the application login."""
    for attr, value in {
        "db_platform": "postgres",
        "db_host": pg_scratch["host"],
        "db_port": pg_scratch["port"],
        "db_name": pg_scratch["dbname"],
        "db_user": pg_scratch["user"],
        "db_password": pg_scratch["password"],
    }.items():
        monkeypatch.setattr(settings, attr, value)
    monkeypatch.setattr(database, "_engine", None)
    yield database
    if database._engine is not None:
        database._engine.dispose()


@pytest.fixture
def sites(pg_owner):
    """One site in each of two organizations: ``{org_id: site_name}``."""
    tag = uuid.uuid4().hex[:8]
    out: dict[int, str] = {}
    for key in ("a", "b"):
        org_id = pg_owner.execute(
            'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"', (f"cl-{key}-{tag}",)
        ).fetchone()[0]
        name = f"site-{key}-{tag}"
        pg_owner.execute('INSERT INTO "dbo"."Site" ("Name", "OrgId") VALUES (%s, %s)', (name, org_id))
        out[org_id] = name
    yield out
    pg_owner.execute('DELETE FROM "dbo"."Site" WHERE "OrgId" = ANY(%s)', (list(out),))
    pg_owner.execute('DELETE FROM "dbo"."Organization" WHERE "Organization_ID" = ANY(%s)', (list(out),))
