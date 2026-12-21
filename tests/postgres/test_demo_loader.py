"""The demo data loads through the API into a new PostgreSQL install, once per organization."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from fastapi.testclient import TestClient

from api import database
from api.config import settings
from api.main import app
from api.v1.endpoints import setup
from open_dateaubase import demo
from open_dateaubase.client import DateaubaseClient
from tests.demo_install import DEMO_ADMIN
from tests.postgres.conftest import _HOST, _PORT, _connect, _schema_scripts
from tests.tenancy.test_demo_loader import COUNTED
from tools.schema_migrate.render import APP_ROLE

pytestmark = pytest.mark.no_auth_override

_SETTINGS = ("db_platform", "db_host", "db_port", "db_name", "db_user", "db_password", "upload_dir")


@pytest.fixture(scope="module")
def empty_install(pg_scratch, tmp_path_factory) -> Iterator[dict]:
    """A scratch database holding the schema and vocabulary but no organization, served by the API."""
    tag = uuid.uuid4().hex[:8]
    dbname, login, password = f"scratch_demo_{tag}", f"demo_{tag}", uuid.uuid4().hex
    owner = _connect("postgres", autocommit=True)
    original = {name: getattr(settings, name) for name in _SETTINGS}
    owner.execute(f'CREATE DATABASE "{dbname}"')
    try:
        with _connect(dbname, autocommit=True) as conn:
            for script in _schema_scripts():
                conn.execute(script)
        owner.execute(f"CREATE ROLE \"{login}\" LOGIN PASSWORD '{password}' IN ROLE {APP_ROLE}")
        settings.db_platform, settings.db_host, settings.db_port = "postgres", _HOST, _PORT
        settings.db_name, settings.db_user, settings.db_password = dbname, login, password
        settings.upload_dir = str(tmp_path_factory.mktemp("uploads") / "images")
        database._engine = None
        yield {"host": _HOST, "port": _PORT, "dbname": dbname, "user": login, "password": password}
    finally:
        if database._engine is not None:
            database._engine.dispose()
        database._engine = None
        for name, value in original.items():
            setattr(settings, name, value)
        owner.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        owner.execute(f'DROP ROLE IF EXISTS "{login}"')
        owner.close()


def _counts(install: dict, org_id: int) -> dict[str, int]:
    """Rows per demo table that the organization sees through row-level security."""
    with psycopg.connect(**install) as conn:
        conn.execute("SELECT set_config('app.org_id', %s, false)", (str(org_id),))
        counts = {}
        for table in COUNTED:
            row = conn.execute(
                sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier("dbo", table))
            ).fetchone()
            assert row is not None
            counts[table] = row[0]
        return counts


@pytest.fixture(scope="module")
def http(empty_install) -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def admin(http) -> tuple[DateaubaseClient, int]:
    setup._code, setup._done = None, False
    assert http.get("/api/v1/setup").status_code == 200, "a new install offers setup"
    code = setup.setup_code_file().read_text(encoding="utf-8").strip()
    reply = http.post("/api/v1/setup", json={"code": code, "org_name": "modelEAU", **DEMO_ADMIN})
    setup._code, setup._done = None, False
    assert reply.status_code == 201, reply.text
    body = reply.json()
    client = DateaubaseClient("http://testserver/api/v1", token=body["access_token"], transport=http._transport)
    return client, body["org_id"]


def test_demo_loads_once_per_organization(empty_install, admin):
    client, org_id = admin
    assert demo.load(client) is True
    loaded = _counts(empty_install, org_id)
    assert all(n > 0 for n in loaded.values()), loaded

    assert demo.load(client) is False
    assert _counts(empty_install, org_id) == loaded


def test_demo_loads_into_a_second_organization(empty_install, admin, http):
    client, first_org = admin
    first = _counts(empty_install, first_org)
    org_id = client.org.create(f"demo-second-{uuid.uuid4().hex[:6]}")["org_id"]
    token = client.auth.switch_org(org_id)["access_token"]
    second = DateaubaseClient("http://testserver/api/v1", token=token, transport=http._transport)

    assert demo.load(second) is True

    assert _counts(empty_install, first_org) == first
    loaded = _counts(empty_install, org_id)
    assert {t: n for t, n in loaded.items() if t != "Person"} == {t: n for t, n in first.items() if t != "Person"}
    assert loaded["Person"] == first["Person"] - 1, "setup files the first admin in the first organization only"
