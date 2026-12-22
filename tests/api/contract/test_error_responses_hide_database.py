"""An error response never carries the database driver's own words.

The client gets a message about its request; the driver's text goes to the log,
next to the request's id.
"""

from __future__ import annotations

import json
import logging
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from api import database
from api.database import get_db
from api.dialect import DatabaseError, IntegrityViolation
from api.logging_config import JsonFormatter
from api.main import app

DRIVER_TEXT = (
    "[Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Violation of UNIQUE KEY constraint 'UQ_X'. "
    "Cannot insert duplicate key in object 'dbo.Secret'. (2627) (SQLExecDirectW)"
)
LEAKS = ("pyodbc", "odbc", "sql server", "database error", "dbo.", "sqlexec", "sqlalche")
WHEN = "2026-01-01T00:00:00Z"
_REPOS = "api.v1.repositories."


def assert_no_leak(body: str) -> None:
    assert [word for word in LEAKS if word in body.lower()] == []


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = lambda: MagicMock()
    # ensure_owner_or_admin reads the row's organization from the mocked connection.
    with patch("api.v1.endpoints.signal_interface_ports.ensure_owner_or_admin"):
        yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)


WRITES = [
    ("control_loop_repository.add_loop_port", "/control-loops/1/ports", {"stream_id": 2, "role_id": 1}),
    ("signal_interface_repository.insert_das", "/signal-interfaces/das", {"name": "plc"}),
    (
        "signal_interface_repository.create_signal_interface",
        "/signal-interfaces",
        {"name": "si", "data_acquisition_system_id": 1},
    ),
    (
        "signal_interface_repository.create_signal_interface_port",
        "/signal-interfaces/1/ports",
        {"port_identifier": "AI0"},
    ),
    (
        "signal_interface_repository.create_signal_interface_port",
        "/signal-interface-ports",
        {"signal_interface_id": 1, "port_identifier": "AI0"},
    ),
    (
        "temporal_history_repository.rewire_equipment",
        "/equipment/1/rewire",
        {"signal_interface_id": 1, "valid_from": WHEN},
    ),
    (
        "temporal_history_repository.relocate_equipment",
        "/equipment/1/relocate",
        {"sampling_point_id": 1, "valid_from": WHEN},
    ),
    ("temporal_history_repository.deploy_das", "/das/1/deploy", {"site_id": 1, "valid_from": WHEN}),
]


@pytest.mark.parametrize(("write", "path", "body"), WRITES, ids=[w[1] for w in WRITES])
def test_a_duplicate_is_a_409_without_driver_text(client, write, path, body):
    error = IntegrityViolation(DRIVER_TEXT, "unique", "UQ_X")
    with patch(_REPOS + write, side_effect=error) as repository:
        response = client.post("/api/v1" + path, json=body)
    repository.assert_called_once()
    assert response.status_code == 409
    assert response.json()["detail"]
    assert_no_leak(response.text)


@pytest.mark.parametrize(("write", "path", "body"), WRITES, ids=[w[1] for w in WRITES])
def test_any_other_database_failure_is_a_bare_500(client, write, path, body):
    with patch(_REPOS + write, side_effect=DatabaseError(DRIVER_TEXT)):
        response = client.post("/api/v1" + path, json=body)
    assert response.status_code == 500
    assert_no_leak(response.text)


def test_a_move_to_a_time_already_used_says_so(client):
    error = IntegrityViolation(DRIVER_TEXT, "unique", "UQ_EquipmentLocationHistory_Start")
    with patch(_REPOS + "temporal_history_repository.relocate_equipment", side_effect=error):
        response = client.post("/api/v1/equipment/1/relocate", json={"sampling_point_id": 1, "valid_from": WHEN})
    assert response.status_code == 409
    assert "already starts at this time" in response.json()["detail"]


def test_a_degraded_health_check_logs_the_reason_and_withholds_it(client, caplog):
    with patch(_REPOS + "health_repository.get_schema_version", side_effect=DatabaseError(DRIVER_TEXT)):
        response = client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["db"] == "unavailable"
    assert_no_leak(response.text)
    assert DRIVER_TEXT in caplog.text


def test_an_unreachable_database_is_a_503_logged_under_the_request_id(monkeypatch, capsys):
    engine = MagicMock()
    engine.connect.side_effect = OperationalError("SELECT 1", {}, Exception(DRIVER_TEXT))
    monkeypatch.setattr(database, "_assert_configured", lambda: None)
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    lines: list[str] = []
    handler = logging.Handler()
    handler.setFormatter(JsonFormatter())
    monkeypatch.setattr(handler, "emit", lambda record: lines.append(handler.format(record)))
    database.logger.addHandler(handler)
    try:
        response = TestClient(app).get("/api/v1/sites")
    finally:
        database.logger.removeHandler(handler)

    assert response.status_code == 503
    assert_no_leak(response.text)
    logged = json.loads(lines[0])
    assert DRIVER_TEXT in logged["traceback"]
    timing = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert logged["request_id"] == next(r["request_id"] for r in timing if r.get("status") == 503)
