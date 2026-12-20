"""First-run setup against the dev database, which already has an organization."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from api import database
from api.main import app
from api.v1.endpoints import setup


def test_install_with_an_organization_offers_no_setup(odbc_str, monkeypatch):
    monkeypatch.setattr(setup, "_code", None)
    monkeypatch.setattr(setup, "_done", False)
    client = TestClient(app)

    assert client.get("/api/v1/setup").status_code == 404
    body = {"code": "x", "email": "a@b.c", "first_name": "A", "last_name": "B", "password": "password123", "org_name": "X"}
    assert client.post("/api/v1/setup", json=body).status_code == 404


def test_demo_data_loads_into_the_new_organization(odbc_str):
    conn = database.get_connection()
    try:
        cursor = conn.cursor()
        org_id = cursor.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"setup-{uuid.uuid4().hex[:8]}",
        ).fetchone()[0]
        database.stamp_org(conn, org_id)

        setup.load_demo(conn)

        sites = cursor.execute("SELECT COUNT(*) FROM dbo.Site WHERE OrgId = ?", org_id).fetchone()[0]
        others = cursor.execute("SELECT COUNT(*) FROM dbo.Site WHERE OrgId <> ?", org_id).fetchone()[0]
        assert sites > 0
        assert others == 0
        assert cursor.execute("SELECT COUNT(*) FROM dbo.Organization WHERE Name = N'modelEAU'").fetchone()[0] == 1
    finally:
        conn.rollback()
        conn.close()


def test_every_demo_seed_loads_into_a_second_organization(odbc_str):
    conn = database.get_connection()
    try:
        cursor = conn.cursor()
        org_id = cursor.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"setup-{uuid.uuid4().hex[:8]}",
        ).fetchone()[0]
        database.stamp_org(conn, org_id)
        models = cursor.execute("SELECT COUNT(*) FROM dbo.EquipmentModel").fetchone()[0]

        setup.load_demo(conn)
        for seed in ("seed_presentation.sql", "seed_calibration_demo.sql"):
            cursor.execute((setup.DEMO_SEED.parent / seed).read_text(encoding="utf-8"))
            while cursor.nextset():
                pass

        assert cursor.execute("SELECT COUNT(*) FROM dbo.Equipment WHERE OrgId = ?", org_id).fetchone()[0] > 0
        assert cursor.execute("SELECT COUNT(*) FROM dbo.EquipmentModel").fetchone()[0] == models
    finally:
        conn.rollback()
        conn.close()
