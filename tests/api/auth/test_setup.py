"""A new install is set up once, with the code written to a restricted local file while no organization exists."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import settings
from api.main import app
from api.v1.endpoints import setup
from api.v1.services.auth_service import AuthService, JWT_AUDIENCE, JWT_ISSUER

BODY = {
    "email": "root@example.com",
    "first_name": "Root",
    "last_name": "Admin",
    "password": "password123",
    "org_name": "Acme Water",
}


def _user() -> dict:
    return {
        "user_id": 3,
        "email": "root@example.com",
        "first_name": "Root",
        "last_name": "Admin",
        "full_name": "Root Admin",
        "is_active": True,
        "is_verified": True,
        "token_version": 0,
        "is_platform_admin": False,
        "created_at": "2024-01-01T00:00:00",
        "updated_at": "2024-01-01T00:00:00",
    }


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """An install with no organization yet; yields the mocked service."""
    monkeypatch.setattr(setup, "_code", None)
    monkeypatch.setattr(setup, "_done", False)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
    uninitialized = MagicMock(return_value=True)
    service = MagicMock()
    service.set_up.return_value = {
        "access_token": "tok",
        "token_type": "bearer",
        "user": _user(),
        "org_id": 9,
    }
    with (
        patch.object(setup, "get_connection"),
        patch.object(setup, "_uninitialized", uninitialized),
        patch.object(setup, "AuthService", return_value=service),
        patch.object(setup, "AuditRepository") as audit,
        patch.object(setup, "load_demo") as load_demo,
    ):
        yield {"uninitialized": uninitialized, "service": service, "audit": audit, "load_demo": load_demo}


def _read_code_file() -> tuple[Path, str]:
    path = setup.setup_code_file()
    return path, path.read_text(encoding="utf-8").strip()


def test_fresh_install_reports_setup_and_writes_restricted_file_once(fresh, caplog):
    caplog.set_level(logging.WARNING, logger=setup.logger.name)
    client = TestClient(app)

    assert client.get("/api/v1/setup").json() == {"needed": True}
    assert client.get("/api/v1/setup").status_code == 200

    records = [r for r in caplog.records if r.name == setup.logger.name]
    assert len(records) == 1

    path, code = _read_code_file()
    assert code
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # Plaintext setup code must never appear in stdout/aggregated logs.
    assert code not in records[0].getMessage()
    assert str(path) in records[0].getMessage()


def test_wrong_code_is_refused(fresh, caplog):
    caplog.set_level(logging.WARNING, logger=setup.logger.name)
    client = TestClient(app)
    client.get("/api/v1/setup")

    resp = client.post("/api/v1/setup", json={**BODY, "code": "nope"})

    assert resp.status_code == 403
    fresh["service"].set_up.assert_not_called()


def test_correct_code_sets_up_once_and_audits(fresh, caplog):
    caplog.set_level(logging.WARNING, logger=setup.logger.name)
    client = TestClient(app)
    client.get("/api/v1/setup")
    path, code = _read_code_file()

    resp = client.post("/api/v1/setup", json={**BODY, "code": code})

    assert resp.status_code == 201
    assert resp.json()["access_token"] == "tok"
    fresh["service"].set_up.assert_called_once_with(
        email="root@example.com", first_name="Root", last_name="Admin", password="password123", org_name="Acme Water"
    )
    fresh["load_demo"].assert_not_called()
    assert fresh["audit"].return_value.log.call_args.kwargs["action"] == "SETUP_COMPLETE"
    # Spent: the wizard is gone, the bootstrap file is removed, and the code no longer works.
    assert not path.exists()
    assert client.get("/api/v1/setup").status_code == 404
    assert client.post("/api/v1/setup", json={**BODY, "code": code}).status_code == 404


def test_demo_data_loads_when_asked(fresh, caplog):
    caplog.set_level(logging.WARNING, logger=setup.logger.name)
    client = TestClient(app)
    client.get("/api/v1/setup")
    _, code = _read_code_file()

    resp = client.post("/api/v1/setup", json={**BODY, "code": code, "load_demo": True})

    assert resp.status_code == 201
    fresh["load_demo"].assert_called_once()


def test_install_with_an_organization_has_no_setup(fresh, caplog):
    caplog.set_level(logging.WARNING, logger=setup.logger.name)
    fresh["uninitialized"].return_value = False
    client = TestClient(app)

    assert client.get("/api/v1/setup").status_code == 404
    assert client.post("/api/v1/setup", json={**BODY, "code": "x"}).status_code == 404
    assert not [r for r in caplog.records if r.name == setup.logger.name]
    assert not setup.setup_code_file().exists()


def test_set_up_makes_a_platform_admin_who_administers_the_first_org():
    repo = MagicMock()
    repo.create_org.return_value = 9
    repo.create_user.return_value = _user()

    result = AuthService(repo).set_up(
        email="root@example.com", first_name="Root", last_name="Admin", password="password123", org_name="Acme Water"
    )

    repo.create_org.assert_called_once_with("Acme Water")
    repo.grant_platform_admin.assert_called_once_with(3)
    repo.join_org.assert_called_once_with(repo.create_user.return_value, 9, "admin")
    calls = [c[0] for c in repo.method_calls]
    assert calls.index("enter_org") < calls.index("join_org")
    assert result["user"]["is_platform_admin"] is True
    assert (result["user"]["org_id"], result["user"]["role"]) == (9, "admin")
    claims = jwt.decode(
        result["access_token"],
        settings.auth_secret,
        algorithms=["HS256"],
        issuer=JWT_ISSUER,
        audience=JWT_AUDIENCE,
    )
    assert claims["org"] == 9
