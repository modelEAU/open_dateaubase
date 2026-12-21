"""The demo data loads through the API into a new install, once per organization."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.main import app
from api.v1.endpoints import setup
from open_dateaubase import demo
from open_dateaubase.demo import calibration
from open_dateaubase.client import APIError, DateaubaseClient
from tests.tenancy.conftest import (
    _SCHEMA_SCRIPTS,
    _dispose_api_engine,
    _ensure_mssql_reachable,
    assert_safe_test_db,
    pyodbc,
)
from tests.tenancy.test_migration import _run

pytestmark = pytest.mark.no_auth_override

ADMIN = {"email": "demo@example.com", "first_name": "Demo", "last_name": "Admin", "password": "password123"}

STATUS = 2  # ChannelKind
WEATHER_EVENT = 16  # EventKind

# Tables the demo writes to; a second load must leave every count as it was.
COUNTED = [
    "Watershed", "HydrologicalCharacteristics", "LandUse", "Laboratory", "Person", "Site", "ProcessUnit", "SamplingPoint", "Campaign",
    "CampaignSamplingLocation", "DataAcquisitionSystem", "SignalInterface", "EquipmentModel", "Equipment",
    "EquipmentWiringHistory", "EquipmentLocationHistory", "Channel", "AnalysisSeries", "AnalysisSeriesAxis",
    "ValueBinningAxis", "ValueBin", "LabPanel", "LabPanelSeries", "LabExperiment", "Sample", "LabAnalysis", "Observation", "ValueVector", "ValueMatrix", "ValueImage",
    "ProcessingStep", "ProcessingLineage", "Value", "CampaignEquipment", "Event", "Annotation", "CalibrationReading",
    "CalibrationCurve", "CalibrationCurveCoefficient",
]


@pytest.fixture(scope="module")
def empty_install(tmp_path_factory) -> Iterator[str]:
    """A scratch database holding the schema and vocabulary but no organization."""
    master_str = _ensure_mssql_reachable()
    name = assert_safe_test_db(f"scratch_demo_{uuid.uuid4().hex[:8]}")
    master = pyodbc.connect(master_str, autocommit=True)
    original = settings.db_name, settings.upload_dir
    created = False
    try:
        master.execute(f"CREATE DATABASE [{name}]")
        created = True
        db_str = re.sub(r"DATABASE=[^;]*;", f"DATABASE={name};", master_str, flags=re.IGNORECASE)
        raw = pyodbc.connect(db_str, autocommit=True)
        try:
            for script in _SCHEMA_SCRIPTS:
                _run(raw, script)
        finally:
            raw.close()
        _dispose_api_engine()
        settings.db_name = name
        settings.upload_dir = str(tmp_path_factory.mktemp("uploads") / "images")
        yield db_str
    finally:
        _dispose_api_engine()
        settings.db_name, settings.upload_dir = original
        try:
            if created:
                master.execute(f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                master.execute(f"DROP DATABASE [{name}]")
        finally:
            master.close()


def _counts(db_str: str, org_id: int) -> dict[str, int]:
    raw = pyodbc.connect(db_str, autocommit=True)
    try:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)
        return {t: raw.execute(f"SELECT COUNT(*) FROM dbo.[{t}]").fetchone()[0] for t in COUNTED}
    finally:
        raw.close()


@pytest.fixture(scope="module")
def http(empty_install) -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="module")
def admin(http) -> tuple[DateaubaseClient, int]:
    """The install's first platform admin, signed in to the organization setup created."""
    setup._code, setup._done = None, False
    assert http.get("/api/v1/setup").status_code == 200, "a new install offers setup"
    code = setup.setup_code_file().read_text(encoding="utf-8").strip()
    reply = http.post("/api/v1/setup", json={"code": code, "org_name": "modelEAU", **ADMIN})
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


def test_the_upkeep_year_is_recorded_once_per_real_thing(empty_install, admin):
    """Each reading and curve of the simulation is on record; shared references are not copied."""
    _, org_id = admin
    runs = calibration.simulate().runs
    raw = pyodbc.connect(empty_install, autocommit=True)
    try:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)

        def scalar(sql: str, *args: object) -> int:
            return raw.execute(sql, *args).fetchone()[0]

        assert scalar("SELECT COUNT(*) FROM dbo.CalibrationReading") == sum(
            len(e.readings) for r in runs for e in r.upkeep
        )
        assert scalar("SELECT COUNT(*) FROM dbo.CalibrationCurve") == sum(
            1 for r in runs for e in r.upkeep if e.curve
        )
        assert scalar("SELECT COUNT(*) FROM dbo.AnalysisSeries WHERE Name = ?", calibration.GRAB_SERIES) == 1
        assert scalar(
            "SELECT COUNT(*) FROM dbo.Sample WHERE Identifier IN (?, ?)", *calibration.STANDARD_LOTS.values()
        ) == 2, "a standard bottle is one sample, whichever calibrations use it"
    finally:
        raw.close()


def test_the_demo_files_each_record_under_what_it_is(empty_install, admin):
    _, org_id = admin
    raw = pyodbc.connect(empty_install, autocommit=True)
    try:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)
        fault_kinds = raw.execute(
            "SELECT c.ChannelKind_ID FROM dbo.Channel c JOIN dbo.ProcessingStep s"
            " ON s.ProcessingStep_ID = c.ProducedByStep_ID WHERE s.Name = N'TEST_ Turbidity fault detection'"
        ).fetchall()
        assert [k for (k,) in fault_kinds] == [STATUS], "fault flags are a status channel"
        storms = raw.execute("SELECT EventKind_ID FROM dbo.Event WHERE Notes LIKE N'Storm event%'").fetchall()
        assert storms and {k for (k,) in storms} == {WEATHER_EVENT}
        sonde_tags = raw.execute(
            "SELECT c.TagName FROM dbo.Channel c JOIN dbo.SignalInterface si"
            " ON si.SignalInterface_ID = c.SignalInterface_ID WHERE si.Name = N'TEST_ basestation-SI-03'"
        ).fetchall()
        assert sorted(t for (t,) in sonde_tags) == ["TEST_Sonde-01/DO", "TEST_Sonde-01/Temperature", "TEST_Sonde-01/pH"]
        sonde = "SELECT Equipment_ID FROM dbo.Equipment WHERE Identifier = N'TEST_Sonde-01'"
        assert raw.execute(f"SELECT COUNT(*) FROM dbo.EquipmentWiringHistory WHERE Equipment_ID = ({sonde})").fetchone()[0] == 1
        located = raw.execute(
            f"SELECT sp.SamplingPoint FROM dbo.EquipmentLocationHistory h JOIN dbo.SamplingPoint sp"
            f" ON sp.SamplingPoint_ID = h.SamplingPoint_ID WHERE h.Equipment_ID = ({sonde})"
        ).fetchall()
        assert [p for (p,) in located] == ["TEST_ Aerobic zone outlet"]
    finally:
        raw.close()


def test_the_writes_the_demo_uses_keep_one_row_per_real_thing(empty_install, admin):
    """Campaign roles and hydrological characteristics are set, not appended; a period ends once."""
    client, org_id = admin
    raw = pyodbc.connect(empty_install, autocommit=True)
    try:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", org_id)

        def scalar(sql: str, *args: object):
            return raw.execute(sql, *args).fetchone()[0]

        campaign = scalar("SELECT MIN(Campaign_ID) FROM dbo.Campaign")
        point = scalar("SELECT MIN(SamplingPoint_ID) FROM dbo.SamplingPoint")
        equipment = scalar("SELECT MIN(Equipment_ID) FROM dbo.Equipment")
        watershed = scalar("SELECT MIN(Watershed_ID) FROM dbo.Watershed")

        for role in ("Inlet", "Outlet"):
            client.campaigns.set_sampling_point(campaign, point, role)
            client.campaigns.set_equipment(campaign, equipment, role)
        for table, key, member in (
            ("CampaignSamplingLocation", "SamplingPoint_ID", point),
            ("CampaignEquipment", "Equipment_ID", equipment),
        ):
            rows = raw.execute(
                f"SELECT Role FROM dbo.{table} WHERE Campaign_ID = ? AND {key} = ?", campaign, member
            ).fetchall()
            assert [r for (r,) in rows] == ["Outlet"], table

        for urban in (10.0, 12.5):
            client.lookups.upsert_hydrological_characteristics(watershed, {"urban_area": urban, "forest": 40.0})
        assert scalar("SELECT COUNT(*) FROM dbo.HydrologicalCharacteristics WHERE Watershed_ID = ?", watershed) == 1
        assert client.lookups.get_hydrological_characteristics(watershed)["urban_area"] == 12.5

        located = scalar(
            "SELECT TOP 1 Equipment_ID FROM dbo.EquipmentLocationHistory WHERE ValidTo IS NULL ORDER BY Equipment_ID"
        )
        client.equipment.end_location(located, "2027-01-01T00:00:00Z")
        with pytest.raises(APIError) as refused:
            client.equipment.end_location(located, "2027-02-01T00:00:00Z")
        assert refused.value.status_code == 409
        assert scalar(
            "SELECT COUNT(*) FROM dbo.EquipmentLocationHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", located
        ) == 0
    finally:
        raw.close()


def test_demo_loads_into_a_second_organization(empty_install, admin, http):
    client, first_org = admin
    first = _counts(empty_install, first_org)
    org_id = client.org.create(f"demo-second-{uuid.uuid4().hex[:6]}")["org_id"]
    token = client.auth.switch_org(org_id)["access_token"]
    second = DateaubaseClient("http://testserver/api/v1", token=token, transport=http._transport)

    assert demo.load(second) is True

    assert _counts(empty_install, first_org) == first
    loaded = _counts(empty_install, org_id)
    assert loaded["EquipmentModel"] == first["EquipmentModel"], "catalog models are shared, not copied"
    # Setup files the first admin as a Person of the first organization only.
    assert loaded == {**first, "Person": first["Person"] - 1}
