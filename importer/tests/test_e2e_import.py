"""End-to-end tests for the table_import system.

These tests verify that the import system can:
1. Read data from various file formats (CSV, TSDB, SCADA SQL)
2. Ingest data via the REST API
3. Store data correctly in the database

Requirements:
- Running MSSQL database (marked with @pytest.mark.db)
- API server running at the configured API_BASE_URL

Usage:
    # Start the database and apply migrations
    docker-compose up -d db

    # Start the API server (in another terminal)
    cd /path/to/project && uvicorn api.main:app --reload --port 8000

    # Run the e2e tests
    cd importer && pytest tests/test_e2e_import.py -v --db
"""

from __future__ import annotations

import os
import re
import secrets
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest
import yaml

project_root = Path(__file__).parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from .conftest import assert_scratch_db_name  # noqa: E402
from table_import.api_client import DateaubaseClient  # noqa: E402
from table_import.config import (  # noqa: E402
    ApiConfig,
    Config,
    FileStructure,
    PilEAUteSCADAConfig,
    PilEAUteSCADAStructure,
    PilEAUteSCADAVariable,
    TaglessFileConfig,
    TaglessFileVariable,
    TaglessTsdbConfig,
    TaglessTsdbVariable,
    TsdbFileStructure,
)
from table_import.import_script import main as import_main  # noqa: E402

# -----------------------------------------------------------------------------
# Test Data Paths
# -----------------------------------------------------------------------------

TEST_DATA_DIR = Path(__file__).parent.parent / "test_data"
RODTOX_DO_PATH = TEST_DATA_DIR / "rodtox" / "DO"
TSDB_PATH = TEST_DATA_DIR / "basestation"
SCADA_DB_PATH = TEST_DATA_DIR / "scada_sql" / "float_table.db"

_SCHEMA_VERSION = yaml.safe_load((project_root / "schema_dictionary" / "version.yaml").read_text(encoding="utf-8"))["schema_version"]
_SCRATCH_SQL_SCRIPTS = [
    project_root / "sql_generation_scripts" / f"v{_SCHEMA_VERSION}_{part}_mssql.sql"
    for part in ("create", "seed", "security")
]

# -----------------------------------------------------------------------------
# Test Configuration
# -----------------------------------------------------------------------------

TEST_DAS_NAME = "e2e_test_das"
TEST_SIGNAL_INTERFACE_NAME = "e2e_test_si"
TEST_TAG = "e2e/test/do"
TEST_EQUIPMENT_NAME = "e2e_test_equipment"
TEST_PARAMETER_NAME = "e2e_test_parameter"
TEST_UNIT_NAME = "e2e_test_unit"

# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _run_sql_script(conn, path: Path) -> None:
    text = path.read_text(encoding="utf-8-sig")
    cur = conn.cursor()
    for batch in re.split(r"^\s*GO\s*$", text, flags=re.M | re.I):
        if batch.strip():
            cur.execute(batch)
            while cur.nextset():
                pass
    cur.close()


def _insert_test_parameter(db_connection, parameter_name: str, unit_name: str) -> None:
    cur = db_connection.cursor()
    param_id = cur.execute(
        "INSERT INTO [dbo].[Parameter] ([Parameter]) OUTPUT INSERTED.[Parameter_ID] VALUES (?)",
        (parameter_name,),
    ).fetchone()[0]
    unit_id = cur.execute(
        "SELECT [Unit_ID] FROM [dbo].[Unit] WHERE [Unit] = ?",
        (unit_name,),
    ).fetchone()[0]
    cur.execute(
        "INSERT INTO [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]) VALUES (?, ?)",
        (param_id, unit_id),
    )
    db_connection.commit()
    cur.close()


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def scratch_importer_db(mssql_available, tmp_path_factory):
    """An isolated scratch database set up as the demo organization, with a service token of it."""
    import pyodbc
    from api import database
    from api.config import settings
    from fastapi.testclient import TestClient

    from api.main import app
    from open_dateaubase.client import DateaubaseClient as Client
    import importlib.util

    spec = importlib.util.spec_from_file_location("demo_install", project_root / "tests" / "demo_install.py")
    demo_install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo_install)
    load_demo_install = demo_install.load_demo_install

    scratch_name = assert_scratch_db_name(f"scratch_importer_{uuid.uuid4().hex[:8]}")

    def _build_conn_str(db_name: str) -> str:
        return (
            f"DRIVER={{{settings.db_driver}}};"
            f"SERVER={settings.db_host},{settings.db_port};"
            f"DATABASE={db_name};"
            f"UID={settings.db_user};"
            f"PWD={settings.db_password};"
            "Encrypt=no;"
            "TrustServerCertificate=yes;"
        )

    master_conn_str = _build_conn_str("master")
    scratch_conn_str = _build_conn_str(scratch_name)

    master = pyodbc.connect(master_conn_str, autocommit=True)
    created = False
    original_db_name, original_upload_dir = settings.db_name, settings.upload_dir
    original_auth_secret = settings.auth_secret
    try:
        master.execute(f"CREATE DATABASE [{scratch_name}]")
        created = True
        setup_conn = pyodbc.connect(scratch_conn_str, autocommit=True)
        try:
            for script in _SCRATCH_SQL_SCRIPTS:
                _run_sql_script(setup_conn, script)
        finally:
            setup_conn.close()

        if len(settings.auth_secret) < 32:
            settings.auth_secret = secrets.token_urlsafe(48)
        if database._engine is not None:
            database._engine.dispose()
            database._engine = None
        settings.db_name = assert_scratch_db_name(scratch_name)
        settings.upload_dir = str(tmp_path_factory.mktemp("uploads") / "images")

        admin_token = load_demo_install()
        http = TestClient(app)
        with Client("http://testserver/api/v1", token=admin_token, transport=http._transport) as admin:
            org_id = admin.auth.me()["org_id"]
            raw_token = admin.org.create_service_token("e2e-importer")["token"]

        yield {
            "db_name": scratch_name,
            "db_conn_str": scratch_conn_str,
            "org_id": org_id,
            "token": raw_token,
        }
    finally:
        if database._engine is not None:
            database._engine.dispose()
            database._engine = None
        settings.db_name, settings.upload_dir = original_db_name, original_upload_dir
        settings.auth_secret = original_auth_secret
        try:
            if created:
                master.execute(
                    f"ALTER DATABASE [{scratch_name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
                )
                master.execute(f"DROP DATABASE [{scratch_name}]")
        finally:
            master.close()


@pytest.fixture(scope="module")
def api_server(scratch_importer_db):
    """Run the FastAPI app in-process against scratch_importer_<hex> on an ephemeral port."""
    import uvicorn
    from api.config import settings
    from api.main import app

    assert_scratch_db_name(settings.db_name)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    old_token = os.environ.get("API_SERVICE_TOKEN")
    os.environ["API_SERVICE_TOKEN"] = scratch_importer_db["token"]

    try:
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if not thread.is_alive():
                raise RuntimeError("In-process uvicorn server exited unexpectedly")
            try:
                resp = httpx.get(f"{base_url}/api/v1/health", timeout=1.0)
                if resp.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        else:
            raise TimeoutError(f"In-process API server did not become healthy at {base_url}")

        yield base_url
    finally:
        if old_token is None:
            os.environ.pop("API_SERVICE_TOKEN", None)
        else:
            os.environ["API_SERVICE_TOKEN"] = old_token
        server.should_exit = True
        thread.join(timeout=5.0)
        sock.close()


@pytest.fixture(scope="module")
def api_client(api_server, scratch_importer_db):
    with DateaubaseClient(api_server, token=scratch_importer_db["token"]) as client:
        yield client


@pytest.fixture(scope="module")
def db_connection(scratch_importer_db):
    import pyodbc
    from api.config import settings

    assert_scratch_db_name(scratch_importer_db["db_name"])
    assert_scratch_db_name(settings.db_name)

    conn = pyodbc.connect(scratch_importer_db["db_conn_str"])
    cur = conn.cursor()
    cur.execute("EXEC sp_set_session_context N'OrgId', ?", (scratch_importer_db["org_id"],))
    cur.close()
    conn.commit()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture(scope="module", autouse=True)
def setup_test_data(db_connection):
    cursor = db_connection.cursor()
    cleanup_test_data(cursor)

    cursor.execute("INSERT INTO Unit (Unit) VALUES (?)", (TEST_UNIT_NAME,))
    db_connection.commit()

    _insert_test_parameter(db_connection, TEST_PARAMETER_NAME, TEST_UNIT_NAME)

    yield

    cleanup_test_data(cursor)
    db_connection.commit()
    cursor.close()


def _das_channels_subquery(das_name_placeholder: str = "?") -> str:
    return f"""
        SELECT c.Stream_ID FROM Channel c
        JOIN SignalInterface si ON c.SignalInterface_ID = si.SignalInterface_ID
        JOIN DataAcquisitionSystem das ON si.DataAcquisitionSystem_ID = das.DataAcquisitionSystem_ID
        WHERE das.Name = {das_name_placeholder}
    """


def _das_signal_interfaces_subquery(das_name_placeholder: str = "?") -> str:
    return f"""
        SELECT si.SignalInterface_ID FROM SignalInterface si
        JOIN DataAcquisitionSystem das ON si.DataAcquisitionSystem_ID = das.DataAcquisitionSystem_ID
        WHERE das.Name = {das_name_placeholder}
    """


def cleanup_test_data(cursor):
    # Delete leaf rows first, working up the FK chain.
    cursor.execute(f"""
        DELETE FROM Value WHERE Observation_ID IN (
            SELECT o.Observation_ID FROM Observation o
            WHERE o.Channel_ID IN ({_das_channels_subquery()})
        )
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM Observation WHERE Channel_ID IN ({_das_channels_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM ChannelPortHistory WHERE Channel_ID IN ({_das_channels_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM ChannelTrait WHERE Stream_ID IN ({_das_channels_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM Channel WHERE Stream_ID IN ({_das_channels_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM EquipmentWiringHistory WHERE SignalInterface_ID IN ({_das_signal_interfaces_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute(f"""
        DELETE FROM SignalInterfacePort WHERE SignalInterface_ID IN ({_das_signal_interfaces_subquery()})
    """, (TEST_DAS_NAME,))
    cursor.execute("""
        DELETE FROM SignalInterface WHERE DataAcquisitionSystem_ID IN (
            SELECT DataAcquisitionSystem_ID FROM DataAcquisitionSystem WHERE Name = ?
        )
    """, (TEST_DAS_NAME,))
    cursor.execute("DELETE FROM DataAcquisitionSystem WHERE Name = ?", (TEST_DAS_NAME,))
    cursor.execute("""
        DELETE FROM ParameterHasUnit WHERE Parameter_ID IN (
            SELECT Parameter_ID FROM Parameter WHERE Parameter = ?
        )
    """, (TEST_PARAMETER_NAME,))
    cursor.execute("DELETE FROM Parameter WHERE Parameter = ?", (TEST_PARAMETER_NAME,))
    cursor.execute("DELETE FROM Unit WHERE Unit = ?", (TEST_UNIT_NAME,))


def cleanup_parameter_and_channels(cursor, parameter_name: str) -> None:
    """Delete a test parameter and all channels (plus their dependents) that reference it."""
    cursor.execute("""
        DELETE FROM Value WHERE Observation_ID IN (
            SELECT o.Observation_ID FROM Observation o
            JOIN Channel c ON o.Channel_ID = c.Stream_ID
            JOIN Parameter p ON c.Parameter_ID = p.Parameter_ID
            WHERE p.Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("""
        DELETE FROM Observation WHERE Channel_ID IN (
            SELECT c.Stream_ID FROM Channel c
            JOIN Parameter p ON c.Parameter_ID = p.Parameter_ID
            WHERE p.Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("""
        DELETE FROM ChannelPortHistory WHERE Channel_ID IN (
            SELECT c.Stream_ID FROM Channel c
            JOIN Parameter p ON c.Parameter_ID = p.Parameter_ID
            WHERE p.Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("""
        DELETE FROM ChannelTrait WHERE Stream_ID IN (
            SELECT c.Stream_ID FROM Channel c
            JOIN Parameter p ON c.Parameter_ID = p.Parameter_ID
            WHERE p.Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("""
        DELETE FROM Channel WHERE Parameter_ID IN (
            SELECT Parameter_ID FROM Parameter WHERE Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("""
        DELETE FROM ParameterHasUnit WHERE Parameter_ID IN (
            SELECT Parameter_ID FROM Parameter WHERE Parameter = ?
        )
    """, (parameter_name,))
    cursor.execute("DELETE FROM Parameter WHERE Parameter = ?", (parameter_name,))


# -----------------------------------------------------------------------------
# Helper Functions
# -----------------------------------------------------------------------------


def count_values_for_channel(db_connection, channel_id: int) -> int:
    cursor = db_connection.cursor()
    cursor.execute(
        "SELECT COUNT(*) FROM Value v"
        " JOIN Observation o ON v.Observation_ID = o.Observation_ID"
        " WHERE o.Channel_ID = ?",
        (channel_id,),
    )
    result = cursor.fetchone()
    return result[0] if result else 0


def resolve_channel_id(api_client: DateaubaseClient, *, mode: str, **kwargs) -> int:
    """Resolve a channel_id via the API for a given set of stream-identity kwargs."""
    if mode == "tagless":
        channel_id, _ = api_client.resolve_channel_tagless(**kwargs)
    else:
        channel_id, _ = api_client.resolve_channel(**kwargs)
    return channel_id


# -----------------------------------------------------------------------------
# E2E Tests — tagless file (Rodtox CSV)
# -----------------------------------------------------------------------------


@pytest.mark.db
def test_e2e_rodtox_csv_import(api_client, db_connection):
    """Tagless file source: import Rodtox CSV and verify row count."""
    cfg = Config(
        api_config=ApiConfig(api_url=api_client._base),
        file_configs=[
            TaglessFileConfig(
                name="rodtox",
                mode="tagless",
                das_name=TEST_DAS_NAME,
                signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
                file_structure=FileStructure(
                    extension=".csv",
                    separator=";",
                    encoding="UTF-8",
                    dt_format="%d.%m.%Y %H:%M:%S",
                    time_column="TimeString",
                    timezone="US/Eastern",
                    value_column="VarValue",
                    variable_column="VarName",
                    status_map=None,
                    first_valid_row_idx=1,
                    last_valid_row_idx=-2,
                    header_row_idx=0,
                ),
                variables=[
                    TaglessFileVariable(
                        name="do",
                        directory_path=str(RODTOX_DO_PATH),
                        source_variable_name="HMI_DO",
                        equipment_name=TEST_EQUIPMENT_NAME,
                        parameter_name=TEST_PARAMETER_NAME,
                        source_unit_name=TEST_UNIT_NAME,
                        destination_unit_name=TEST_UNIT_NAME,
                    )
                ],
            )
        ],
    )

    import_main(cfg, dry_run=False)

    channel_id = resolve_channel_id(
        api_client,
        mode="tagless",
        das_name=TEST_DAS_NAME,
        signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
        equipment_name=TEST_EQUIPMENT_NAME,
        parameter_name=TEST_PARAMETER_NAME,
        unit_name=TEST_UNIT_NAME,
    )
    count = count_values_for_channel(db_connection, channel_id)
    assert count > 0, f"Expected values to be inserted, got {count}"
    print(f"✓ Rodtox CSV: {count} values imported")


# -----------------------------------------------------------------------------
# E2E Tests — tagless TSDB (basestation)
# -----------------------------------------------------------------------------


@pytest.mark.db
def test_e2e_tsdb_import(api_client, db_connection):
    """Tagless TSDB source: import basestation TSDB file and verify row count."""
    test_param = TEST_PARAMETER_NAME + "_tsdb"
    _insert_test_parameter(db_connection, test_param, TEST_UNIT_NAME)

    try:
        cfg = Config(
            api_config=ApiConfig(api_url=api_client._base),
            tsdb_configs=[
                TaglessTsdbConfig(
                    name="tsdb",
                    mode="tagless",
                    das_name=TEST_DAS_NAME,
                    signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
                    tsdb_structure=TsdbFileStructure(timezone="America/Montreal"),
                    variables=[
                        TaglessTsdbVariable(
                            name="turb",
                            directory_path=str(TSDB_PATH),
                            equipment_name=TEST_EQUIPMENT_NAME,
                            parameter_name=test_param,
                            source_unit_name=TEST_UNIT_NAME,
                            destination_unit_name=TEST_UNIT_NAME,
                        )
                    ],
                )
            ],
        )

        import_main(cfg, dry_run=False)

        channel_id = resolve_channel_id(
            api_client,
            mode="tagless",
            das_name=TEST_DAS_NAME,
            signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
            equipment_name=TEST_EQUIPMENT_NAME,
            parameter_name=test_param,
            unit_name=TEST_UNIT_NAME,
        )
        count = count_values_for_channel(db_connection, channel_id)
        assert count > 0, f"Expected values to be inserted, got {count}"
        print(f"✓ TSDB: {count} values imported")

    finally:
        cur = db_connection.cursor()
        cleanup_parameter_and_channels(cur, test_param)
        db_connection.commit()
        cur.close()


# -----------------------------------------------------------------------------
# E2E Tests — tagged SCADA SQL (pilEAUte fixture)
# -----------------------------------------------------------------------------


@pytest.mark.db
def test_e2e_scada_sql_import(api_client, db_connection):
    """Tagged SCADA SQL source: import from SQLite fixture and verify row count."""
    test_param = TEST_PARAMETER_NAME + "_scada"
    _insert_test_parameter(db_connection, test_param, TEST_UNIT_NAME)

    try:
        cfg = Config(
            api_config=ApiConfig(api_url=api_client._base),
            scada_sql_configs=[
                PilEAUteSCADAConfig(
                    name="scada",
                    das_name=TEST_DAS_NAME,
                    signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
                    scada_structure=PilEAUteSCADAStructure(
                        sqlite_path=str(SCADA_DB_PATH),
                        timezone="America/Montreal",
                    ),
                    variables=[
                        PilEAUteSCADAVariable(
                            name="do",
                            tag="HMI_DO",
                            parameter_name=test_param,
                            source_unit_name=TEST_UNIT_NAME,
                            destination_unit_name=TEST_UNIT_NAME,
                        )
                    ],
                )
            ],
        )

        import_main(cfg, dry_run=False)

        channel_id = resolve_channel_id(
            api_client,
            mode="tagged",
            das_name=TEST_DAS_NAME,
            signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
            tag="HMI_DO",
            parameter_name=test_param,
            unit_name=TEST_UNIT_NAME,
        )
        count = count_values_for_channel(db_connection, channel_id)
        assert count > 0, f"Expected values to be inserted, got {count}"
        print(f"✓ SCADA SQL: {count} values imported")

    finally:
        cur = db_connection.cursor()
        cleanup_parameter_and_channels(cur, test_param)
        db_connection.commit()
        cur.close()


# -----------------------------------------------------------------------------
# E2E Tests — watermark deduplication
# -----------------------------------------------------------------------------


@pytest.mark.db
def test_e2e_idempotent_import(api_client, db_connection):
    """Importing the same data twice must not create duplicate values."""
    test_param = TEST_PARAMETER_NAME + "_idempotent"
    _insert_test_parameter(db_connection, test_param, TEST_UNIT_NAME)

    try:
        cfg = Config(
            api_config=ApiConfig(api_url=api_client._base),
            file_configs=[
                TaglessFileConfig(
                    name="rodtox",
                    mode="tagless",
                    das_name=TEST_DAS_NAME,
                    signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
                    file_structure=FileStructure(
                        extension=".csv",
                        separator=";",
                        encoding="UTF-8",
                        dt_format="%d.%m.%Y %H:%M:%S",
                        time_column="TimeString",
                        timezone="US/Eastern",
                        value_column="VarValue",
                        variable_column="VarName",
                        validity_column="Validity",
                        validity_flag=1,
                        first_valid_row_idx=1,
                        last_valid_row_idx=-2,
                        header_row_idx=0,
                    ),
                    variables=[
                        TaglessFileVariable(
                            name="do",
                            directory_path=str(RODTOX_DO_PATH),
                            source_variable_name="HMI_DO",
                            equipment_name=TEST_EQUIPMENT_NAME,
                            parameter_name=test_param,
                            source_unit_name=TEST_UNIT_NAME,
                            destination_unit_name=TEST_UNIT_NAME,
                        )
                    ],
                )
            ],
        )

        import_main(cfg, dry_run=False)
        channel_id = resolve_channel_id(
            api_client,
            mode="tagless",
            das_name=TEST_DAS_NAME,
            signal_interface_name=TEST_SIGNAL_INTERFACE_NAME,
            equipment_name=TEST_EQUIPMENT_NAME,
            parameter_name=test_param,
            unit_name=TEST_UNIT_NAME,
        )
        count_first = count_values_for_channel(db_connection, channel_id)
        assert count_first > 0

        import_main(cfg, dry_run=False)
        count_second = count_values_for_channel(db_connection, channel_id)

        assert count_first == count_second, (
            f"Expected same count after second import, "
            f"got {count_first} then {count_second}"
        )
        print(f"✓ Idempotent import: {count_first} values, no duplicates")

    finally:
        cur = db_connection.cursor()
        cleanup_parameter_and_channels(cur, test_param)
        db_connection.commit()
        cur.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
