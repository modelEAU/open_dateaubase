"""PATCH /sites/{id} returns the updated site."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app

UPDATED = {
    "id": 1,
    "name": "renamed",
    "site_kind_id": None,
    "site_kind_name": None,
    "watershed_id": None,
    "description": None,
    "lat_wgs84": None,
    "long_wgs84": None,
    "city": None,
    "province": None,
    "country": None,
}


def test_patch_returns_the_updated_site():
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        with patch("api.v1.repositories.site_repository.patch_site", return_value=UPDATED):
            resp = TestClient(app).patch("/api/v1/sites/1", json={"name": "renamed"})
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200
    assert resp.json()["name"] == "renamed"
