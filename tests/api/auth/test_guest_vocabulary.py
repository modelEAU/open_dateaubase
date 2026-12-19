"""Campaign guests read the shared vocabulary their forms need, and nothing else outside the campaign."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.endpoints.auth import get_current_user

GUEST = {
    "user_id": 3,
    "email": "guest@example.com",
    "full_name": "Guest",
    "is_active": True,
    "is_verified": True,
    "is_platform_admin": False,
    "created_at": "2024-01-01T00:00:00",
    "updated_at": "2024-01-01T00:00:00",
    "org_id": 4,
    "role": "guest",
}

SHARED_READS = [
    "/parameters",
    "/ingest/lookup/units",
    "/sample-kinds",
    "/sample-material-kinds",
    "/sample-collection-kinds",
    "/quality-codes",
    "/annotation-kinds",
    "/event-kinds",
    "/process-unit-kinds",
    "/treatment-stages",
]

ORG_DATA = [
    "/sites",
    "/ingest/lookup/samples",
    "/ingest/lookup/sampling-points",
    "/persons",
    "/ingest/lookup/laboratories",
    "/vocab/procedures",
    "/vocab/watersheds",
    "/value-binning-axes",
]


@pytest.fixture
def guest_client():
    app.dependency_overrides[get_current_user] = lambda: GUEST
    app.dependency_overrides[get_db] = lambda: MagicMock()
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize("path", SHARED_READS)
def test_guest_reads_shared_vocabulary(guest_client, path):
    assert guest_client.get(f"/api/v1{path}").status_code != 403


@pytest.mark.parametrize("path", SHARED_READS)
def test_guest_cannot_write_shared_vocabulary(guest_client, path):
    assert guest_client.post(f"/api/v1{path}", json={}).status_code in (403, 405)


@pytest.mark.parametrize("path", ORG_DATA)
def test_guest_still_refused_org_data(guest_client, path):
    assert guest_client.get(f"/api/v1{path}").status_code == 403


def test_every_write_guests_can_reach_outside_campaigns_needs_a_platform_admin():
    from fastapi.routing import APIRoute

    from api.v1.dependencies import require_platform_admin
    from api.v1.router import shared_vocab

    def endpoints(router):
        # Included routers are lazy wrappers; their routes live on original_router.
        for route in router.routes:
            if hasattr(route, "original_router"):
                yield from endpoints(route.original_router)
            elif isinstance(route, APIRoute):
                yield route

    writes = [r for r in endpoints(shared_vocab) if (r.methods or set()) - {"GET", "HEAD"}]
    assert writes
    for route in writes:
        deps = [d.call for d in route.dependant.dependencies]
        assert require_platform_admin in deps, route.path
