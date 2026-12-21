"""First-run setup against the dev database, which already has an organization."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app
from api.v1.endpoints import setup


def test_install_with_an_organization_offers_no_setup(odbc_str, monkeypatch):
    monkeypatch.setattr(setup, "_code", None)
    monkeypatch.setattr(setup, "_done", False)
    client = TestClient(app)

    assert client.get("/api/v1/setup").status_code == 404
    body = {"code": "x", "email": "a@b.c", "first_name": "A", "last_name": "B", "password": "password123", "org_name": "X"}
    assert client.post("/api/v1/setup", json=body).status_code == 404

