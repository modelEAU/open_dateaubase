"""Real scratch-DB API endpoint tests (zero repository/service mocks).

Spins up a disposable ``scratch_api_<hex>`` database loaded with the v2.8.0
schema, vocabulary seeds, demo/presentation/calibration seeds, and RLS policy,
then exercises FastAPI endpoints through ``TestClient(app, raise_server_exceptions=True)``.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

pyodbc = pytest.importorskip("pyodbc")

from api import database  # noqa: E402
from api.config import settings  # noqa: E402
from api.main import app  # noqa: E402
from api.v1.repositories.auth_repository import AuthRepository  # noqa: E402
from api.v1.services.auth_service import AuthService  # noqa: E402

pytestmark = [pytest.mark.db, pytest.mark.no_auth_override]

ROOT = Path(__file__).resolve().parents[2]
_SQL_SCRIPTS = [
    ROOT / "sql_generation_scripts" / "v2.8.0_create_mssql.sql",
    ROOT / "sql_generation_scripts" / "v2.8.0_seed_mssql.sql",
    ROOT / "sql" / "seed_demo.sql",
    ROOT / "sql" / "seed_presentation.sql",
    ROOT / "sql" / "seed_calibration_demo.sql",
    ROOT / "sql_generation_scripts" / "v2.8.0_security_mssql.sql",
]

_PROTECTED_DB_NAMES = {"open_dateaubase", "dateaubase", "master", "model", "msdb", "tempdb"}


def _assert_disposable_db_name(name: str) -> None:
    assert name.startswith("scratch_api_") and name.lower() not in _PROTECTED_DB_NAMES, (
        f"Refusing to operate on non-scratch database {name!r}"
    )


def _run_sql_script(conn, path: Path) -> None:
    text = path.read_text(encoding="utf-8-sig")
    cur = conn.cursor()
    for batch in re.split(r"^\s*GO\s*$", text, flags=re.M | re.I):
        if batch.strip():
            cur.execute(batch)
            while cur.nextset():
                pass
    cur.close()


@pytest.fixture(scope="module")
def scratch_api_env():
    """Create, seed, configure, and tear down a disposable scratch_api_<hex> DB."""
    if not settings.db_host:
        pytest.skip("DB_HOST not configured")

    base_odbc = database._build_odbc_str()
    master_odbc = re.sub(
        r"DATABASE=[^;]*;", "DATABASE=master;", base_odbc, flags=re.IGNORECASE
    )
    probe_odbc = re.sub(
        r"Connection Timeout=[^;]*;",
        "Connection Timeout=3;",
        master_odbc,
        flags=re.IGNORECASE,
    )
    try:
        pyodbc.connect(probe_odbc, timeout=3).close()
    except pyodbc.Error as exc:
        sqlstate = exc.args[0] if exc.args else ""
        msg = str(exc)
        if sqlstate == "28000" or "18456" in msg or "Login failed" in msg:
            raise
        pytest.skip(f"SQL Server unreachable: {exc}")

    scratch_name = f"scratch_api_{uuid.uuid4().hex[:8]}"
    _assert_disposable_db_name(scratch_name)

    scratch_odbc = re.sub(
        r"DATABASE=[^;]*;",
        f"DATABASE={scratch_name};",
        base_odbc,
        flags=re.IGNORECASE,
    )

    master = pyodbc.connect(master_odbc, autocommit=True)
    original_db_name = settings.db_name

    try:
        master.execute(f"CREATE DATABASE [{scratch_name}]")
        seed_conn = pyodbc.connect(scratch_odbc, autocommit=True)
        try:
            for script in _SQL_SCRIPTS:
                _run_sql_script(seed_conn, script)

            # Query seeded OrgId and representative IDs for endpoint tests.
            org_id = seed_conn.execute(
                "SELECT [Organization_ID] FROM [dbo].[Organization] WHERE [Name] = N'modelEAU'"
            ).fetchone()[0]
            seed_conn.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)

            channel_row = seed_conn.execute(
                "SELECT TOP 1 c.[Stream_ID], c.[Parameter_ID] "
                "FROM [dbo].[Channel] c "
                "WHERE EXISTS (SELECT 1 FROM [dbo].[Observation] o WHERE o.[Channel_ID] = c.[Stream_ID]) "
                "ORDER BY c.[Stream_ID]"
            ).fetchone()
            analysis_series_row = seed_conn.execute(
                "SELECT TOP 1 a.[Stream_ID] "
                "FROM [dbo].[AnalysisSeries] a "
                "WHERE EXISTS ("
                "    SELECT 1 FROM [dbo].[LabAnalysis] la "
                "    JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID] "
                "    WHERE la.[AnalysisSeries_ID] = a.[Stream_ID]"
                ") "
                "ORDER BY a.[Stream_ID]"
            ).fetchone()
            campaign_row = seed_conn.execute(
                "SELECT TOP 1 [Campaign_ID] FROM [dbo].[Campaign] ORDER BY [Campaign_ID]"
            ).fetchone()
            equipment_row = seed_conn.execute(
                "SELECT TOP 1 e.[Equipment_ID] FROM [dbo].[Equipment] e "
                "WHERE EXISTS (SELECT 1 FROM [dbo].[EquipmentWiringHistory] ewh WHERE ewh.[Equipment_ID] = e.[Equipment_ID]) "
                "ORDER BY e.[Equipment_ID]"
            ).fetchone()
            assert channel_row and analysis_series_row and campaign_row and equipment_row

            ids = {
                "org_id": org_id,
                "channel_id": channel_row[0],
                "parameter_id": channel_row[1],
                "analysis_series_id": analysis_series_row[0],
                "campaign_id": campaign_row[0],
                "equipment_id": equipment_row[0],
            }
        finally:
            seed_conn.close()

        # Point API engine at scratch DB and create a real platform-admin user + JWT.
        if database._engine is not None:
            database._engine.dispose()
            database._engine = None
        settings.db_name = scratch_name

        auth_conn = database.get_connection()
        try:
            with database.transaction(auth_conn) as tx:
                repo = AuthRepository(tx)
                svc = AuthService(repo)
                user = repo.create_user(
                    email="scratch-admin@test.modeleau.ca",
                    first_name="Scratch",
                    last_name="Admin",
                    password_hash=svc._hash_password("ScratchPass!123"),
                )
                repo.grant_platform_admin(user["user_id"])
                repo.enter_org(ids["org_id"])
                repo.join_org(user, ids["org_id"], "admin")
                token = svc._generate_token(user["user_id"], user["email"], ids["org_id"])
        finally:
            auth_conn.close()

        yield {"db_name": scratch_name, "token": token, "ids": ids}
    finally:
        if database._engine is not None:
            database._engine.dispose()
            database._engine = None
        settings.db_name = original_db_name
        try:
            master.execute(
                f"IF DB_ID(N'{scratch_name}') IS NOT NULL "
                f"BEGIN ALTER DATABASE [{scratch_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                f"DROP DATABASE [{scratch_name}]; END"
            )
        finally:
            master.close()


@pytest.fixture(scope="module")
def api_client(scratch_api_env):
    headers = {"Authorization": f"Bearer {scratch_api_env['token']}"}
    with TestClient(app, raise_server_exceptions=True, headers=headers) as client:
        yield client, scratch_api_env["ids"]


# ---------------------------------------------------------------------------
# Healthy v2.8.0 endpoints against real scratch DB
# ---------------------------------------------------------------------------


def test_health(api_client):
    client, _ = api_client
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db"] == "connected"
    assert body["schema_version"] == "2.8.0"


def test_sites_list(api_client):
    client, _ = api_client
    r = client.get("/api/v1/sites")
    assert r.status_code == 200
    sites = r.json()
    assert isinstance(sites, list) and len(sites) >= 1


def test_channels_list_and_get(api_client):
    client, ids = api_client
    r = client.get("/api/v1/channels")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 1 and len(body["items"]) >= 1

    r_one = client.get(f"/api/v1/channels/{ids['channel_id']}")
    assert r_one.status_code == 200
    assert r_one.json()["channel_id"] == ids["channel_id"]


def test_timeseries_read_stats_and_by_context(api_client):
    client, ids = api_client
    cid = ids["channel_id"]

    r_ts = client.get(f"/api/v1/timeseries/{cid}")
    assert r_ts.status_code == 200
    ts_body = r_ts.json()
    assert ts_body["channel_id"] == cid
    assert ts_body["row_count"] >= 1

    r_stats = client.get(f"/api/v1/timeseries/{cid}/stats")
    assert r_stats.status_code == 200
    assert r_stats.json()["row_count"] >= 1

    r_ctx = client.get(
        "/api/v1/timeseries/by-context/search",
        params={"equipment_id": ids["equipment_id"], "parameter_id": ids["parameter_id"]},
    )
    assert r_ctx.status_code == 200
    assert isinstance(r_ctx.json(), list)


def test_analysis_series_timeseries(api_client):
    client, ids = api_client
    as_id = ids["analysis_series_id"]
    r = client.get(f"/api/v1/analysis-series/{as_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["analysis_series_id"] == as_id
    assert body["row_count"] >= 1


def test_campaigns_list_get_and_overview(api_client):
    client, ids = api_client
    camp_id = ids["campaign_id"]

    r_list = client.get("/api/v1/campaigns")
    assert r_list.status_code == 200
    assert len(r_list.json()) >= 1

    r_one = client.get(f"/api/v1/campaigns/{camp_id}")
    assert r_one.status_code == 200
    assert r_one.json()["campaign_id"] == camp_id

    r_over = client.get(f"/api/v1/campaigns/{camp_id}/overview")
    assert r_over.status_code == 200
    assert r_over.json()["campaign"]["campaign_id"] == camp_id


def test_equipment_list_and_story(api_client):
    client, ids = api_client
    eq_id = ids["equipment_id"]

    r_list = client.get("/api/v1/equipment")
    assert r_list.status_code == 200
    assert len(r_list.json()) >= 1

    r_story = client.get(f"/api/v1/equipment/{eq_id}/story")
    assert r_story.status_code == 200
    assert r_story.json()["equipment"]["equipment_id"] == eq_id


def test_stream_pedigree(api_client):
    client, ids = api_client
    r = client.get(f"/api/v1/lineage/streams/{ids['channel_id']}/pedigree")
    assert r.status_code == 200
    assert r.json()["stream_id"] == ids["channel_id"]


def test_annotations_list_and_timeseries_annotations(api_client):
    client, ids = api_client
    r_all = client.get("/api/v1/annotations")
    assert r_all.status_code == 200
    assert "annotations" in r_all.json()

    r_ts = client.get(
        f"/api/v1/timeseries/{ids['channel_id']}/annotations",
        params={"from": "2024-01-01T00:00:00", "to": "2027-01-01T00:00:00"},
    )
    assert r_ts.status_code == 200
    assert "annotations" in r_ts.json()


def test_vocab_and_lookup_endpoints(api_client):
    client, _ = api_client

    r_params = client.get("/api/v1/parameters")
    assert r_params.status_code == 200
    assert len(r_params.json()) >= 1

    r_qc = client.get("/api/v1/quality-codes")
    assert r_qc.status_code == 200
    assert len(r_qc.json()) >= 1

    r_events = client.get("/api/v1/events")
    assert r_events.status_code == 200
    assert isinstance(r_events.json(), list)

    r_dt = client.get("/api/v1/deployment-traces/lookup")
    assert r_dt.status_code == 200
    assert isinstance(r_dt.json(), list) and len(r_dt.json()) >= 1


def test_data_health_views(api_client):
    client, _ = api_client
    for path in (
        "/api/v1/data-health/unlinked-channels",
        "/api/v1/data-health/inactive-parent-references",
        "/api/v1/data-health/unclassified-equipment",
    ):
        r = client.get(path)
        assert r.status_code == 200, f"{path} failed: {r.text}"
        assert "count" in r.json()


def test_site_write_and_read_roundtrip(api_client):
    client, _ = api_client
    site_name = f"Scratch Smoke Site {uuid.uuid4().hex[:6]}"
    r_post = client.post(
        "/api/v1/sites",
        json={"name": site_name, "city": "Quebec", "country": "Canada"},
    )
    assert r_post.status_code == 201
    created = r_post.json()
    assert created["name"] == site_name

    r_get = client.get(f"/api/v1/sites/{created['id']}")
    assert r_get.status_code == 200
    assert r_get.json()["name"] == site_name


# ---------------------------------------------------------------------------
# Known drifted route groups against v2.8.0 (tracked in #103)
# ---------------------------------------------------------------------------


@pytest.mark.xfail(reason="Known schema drift against v2.8.0 tracked in #103", strict=True)
def test_drifted_timeseries_full_context(api_client):
    client, ids = api_client
    r = client.get(f"/api/v1/timeseries/{ids['channel_id']}/full-context")
    assert r.status_code == 200


@pytest.mark.xfail(reason="Known schema drift against v2.8.0 tracked in #103", strict=True)
def test_drifted_campaign_context(api_client):
    client, ids = api_client
    r = client.get(f"/api/v1/campaigns/{ids['campaign_id']}/context")
    assert r.status_code == 200


@pytest.mark.xfail(reason="Known schema drift against v2.8.0 tracked in #103", strict=True)
@pytest.mark.parametrize(
    "path_builder",
    [
        pytest.param(lambda ids: ("/api/v1/status-codes", {}), id="status-codes"),
        pytest.param(
            lambda ids: (f"/api/v1/equipment/{ids['equipment_id']}/status", {}),
            id="equipment-status",
        ),
        pytest.param(
            lambda ids: (
                f"/api/v1/equipment/{ids['equipment_id']}/status/history",
                {"from_dt": "2024-01-01T00:00:00", "to_dt": "2027-01-01T00:00:00"},
            ),
            id="equipment-status-history",
        ),
        pytest.param(
            lambda ids: (
                f"/api/v1/timeseries/{ids['channel_id']}/status",
                {"from_dt": "2024-01-01T00:00:00", "to_dt": "2027-01-01T00:00:00"},
            ),
            id="timeseries-status",
        ),
    ],
)
def test_drifted_sensor_status_routes(api_client, path_builder):
    client, ids = api_client
    path, params = path_builder(ids)
    r = client.get(path, params=params)
    assert r.status_code == 200
