"""Shared vocabulary and organizations are maintained by platform admins only."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.dependencies import require_platform_admin
from api.v1.endpoints.auth import get_current_user

MEMBER = {
    "user_id": 1,
    "email": "alice@example.com",
    "full_name": "Alice",
    "is_active": True,
    "is_verified": True,
    "is_platform_admin": False,
    "created_at": "2024-01-01T00:00:00",
    "updated_at": "2024-01-01T00:00:00",
    "org_id": 4,
    "role": "admin",
}


def _crud(prefix: str) -> list[tuple[str, str]]:
    return [("post", prefix), ("put", f"{prefix}/1"), ("delete", f"{prefix}/1")]


SHARED_WRITES = [
    *_crud("/annotation-kinds"),
    *_crud("/campaigns/types"),
    *_crud("/equipment/event-types"),
    *_crud("/equipment/models"),
    ("post", "/equipment/models/1/parameters"),
    ("delete", "/equipment/models/1/parameters/1"),
    ("post", "/equipment/models/1/procedures"),
    ("delete", "/equipment/models/1/procedures/1"),
    *_crud("/event-kinds"),
    *_crud("/ingest/lookup/laboratories"),
    *_crud("/ingest/lookup/units"),
    *_crud("/sample-kinds"),
    *_crud("/sample-material-kinds"),
    *_crud("/sample-collection-kinds"),
    *_crud("/parameters"),
    ("post", "/parameters/1/units"),
    ("delete", "/parameters/1/units/1"),
    *_crud("/process-unit-kinds"),
    *_crud("/quality-codes"),
    *_crud("/sites/site-kinds"),
    ("post", "/value-binning-axes"),
    ("patch", "/value-binning-axes/1"),
    ("delete", "/value-binning-axes/1"),
    *_crud("/vocab/procedure-kinds"),
    *_crud("/vocab/procedures"),
    *_crud("/vocab/watersheds"),
    ("put", "/vocab/watersheds/1/land-use"),
    ("post", "/orgs"),
]


@pytest.fixture
def org_admin_client():
    app.dependency_overrides[get_current_user] = lambda: MEMBER
    app.dependency_overrides[get_db] = lambda: MagicMock()
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize("method, path", SHARED_WRITES)
def test_org_admin_cannot_write_shared_tables(org_admin_client, method, path):
    kwargs = {} if method == "delete" else {"json": {}}
    resp = getattr(org_admin_client, method)(f"/api/v1{path}", **kwargs)
    assert resp.status_code == 403


def test_platform_admin_passes_the_guard():
    user = {**MEMBER, "is_platform_admin": True}
    assert require_platform_admin(user) is user


def test_member_fails_the_guard():
    with pytest.raises(HTTPException) as exc:
        require_platform_admin(MEMBER)
    assert exc.value.status_code == 403
