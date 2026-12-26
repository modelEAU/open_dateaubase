"""The demo data loads through the API into a new install, once per organization."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from api.config import settings
from api.main import app
from api.v1.endpoints import setup
from open_dateaubase import demo
from open_dateaubase.demo import _vocab as v
from open_dateaubase.demo import pilot_plant, surveillance, town_plant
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

DEMO_CONFIGS = Path(__file__).resolve().parents[2] / "importer" / "configs" / "demo"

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


@pytest.fixture()
def rows(empty_install, admin) -> Iterator:
    """Run a query as the demo organization."""
    raw = pyodbc.connect(empty_install, autocommit=True)
    try:
        raw.execute("EXEC sp_set_session_context N'OrgId', ?", admin[1])
        yield lambda sql, *args: raw.execute(sql, *args).fetchall()
    finally:
        raw.close()


def test_every_adjustment_leaves_one_curve(rows):
    pilot = pilot_plant.simulate().probe_run.checks
    town = [c for run in town_plant.simulate().runs.values() for c in run.checks]
    [(curves,)] = rows("SELECT COUNT(*) FROM dbo.CalibrationCurve")
    [(calibrations,)] = rows("SELECT COUNT(*) FROM dbo.Event WHERE EventKind_ID = ?", v.CALIBRATION)
    assert 0 < curves == calibrations <= sum(c.curve is not None for c in [*town, *pilot])


def test_a_bottle_is_one_sample_whichever_bench_analyses_it(rows):
    bottles = rows(
        "SELECT Identifier, COUNT(*) FROM dbo.Sample WHERE Identifier LIKE 'PSR-26%' GROUP BY Identifier"
    )
    collected = [s for s in surveillance.simulate().samples if s.place == "port"]
    assert 0 < len(bottles) <= len(collected)
    assert {n for _, n in bottles} == {1}


def test_the_travelling_probe_keeps_one_tag_and_a_history_of_places(rows):
    places = rows(
        "SELECT sp.SamplingPoint FROM dbo.EquipmentLocationHistory h"
        " JOIN dbo.Equipment e ON e.Equipment_ID = h.Equipment_ID"
        " JOIN dbo.SamplingPoint sp ON sp.SamplingPoint_ID = h.SamplingPoint_ID"
        " WHERE e.Identifier = 'NH4-IQ-01' ORDER BY h.ValidFrom"
    )
    assert len({p for (p,) in places}) == len(places) == 4
    assert rows("SELECT COUNT(*) FROM dbo.Channel WHERE TagName = 'S01.NH4-N'")[0][0] == 1


def test_the_importer_configurations_name_the_channels_the_demo_records(rows):
    known = {
        tuple(row)
        for row in rows(
            "SELECT d.Name, si.Name, c.TagName, p.Parameter, u.Unit, k.Name FROM dbo.Channel c"
            " JOIN dbo.SignalInterface si ON si.SignalInterface_ID = c.SignalInterface_ID"
            " JOIN dbo.DataAcquisitionSystem d ON d.DataAcquisitionSystem_ID = si.DataAcquisitionSystem_ID"
            " JOIN dbo.Parameter p ON p.Parameter_ID = c.Parameter_ID"
            " JOIN dbo.Unit u ON u.Unit_ID = c.Unit_ID"
            " JOIN dbo.DataProvenanceKind k ON k.DataProvenanceKind_ID = c.DataProvenanceKind_ID"
        )
    }
    named = {
        (
            source["das_name"], source["signal_interface_name"], variable["tag"],
            variable["parameter_name"], variable["destination_unit_name"], variable["data_provenance"],
        )
        for path in DEMO_CONFIGS.glob("*.yaml")
        for key, sources in yaml.safe_load(path.read_text(encoding="utf-8")).items()
        if key != "api_config"
        for source in sources
        for variable in source["variables"]
    }  # fmt: skip
    assert named and named <= known, named - known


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
