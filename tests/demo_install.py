"""A new install set up through the API as organization 'modelEAU', holding the demo data."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app
from api.v1.dependencies import get_current_user
from api.v1.endpoints import setup
from open_dateaubase import demo
from open_dateaubase.client import DateaubaseClient

DEMO_ADMIN = {"email": "demo@example.com", "first_name": "Demo", "last_name": "Admin", "password": "password123"}


def load_demo_install() -> str:
    """Set up the install the API points at and enter the demo data; return the admin's access token."""
    override = app.dependency_overrides.pop(get_current_user, None)
    try:
        setup._code, setup._done = None, False
        http = TestClient(app)
        assert http.get("/api/v1/setup").status_code == 200, "a new install offers setup"
        code = setup.setup_code_file().read_text(encoding="utf-8").strip()
        reply = http.post("/api/v1/setup", json={"code": code, "org_name": "modelEAU", **DEMO_ADMIN})
        assert reply.status_code == 201, reply.text
        token = reply.json()["access_token"]
        client = DateaubaseClient("http://testserver/api/v1", token=token, transport=http._transport)
        assert demo.load(client) is True
        return token
    finally:
        setup._code, setup._done = None, False
        if override is not None:
            app.dependency_overrides[get_current_user] = override
