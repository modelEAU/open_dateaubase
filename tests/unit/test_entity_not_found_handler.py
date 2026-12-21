"""The app-level handlers that map domain errors -> HTTP status responses.

Repositories and services raise plain domain errors (no FastAPI dependency);
api.main registers handlers that turn them into JSON responses. This pins
those contracts by exercising the real handlers on the real app.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.v1.errors import (
    AuthenticationError,
    BadRequestError,
    ConflictError,
    EntityNotFoundError,
    ForbiddenError,
    PayloadTooLargeError,
    ValidationError,
)


@app.get("/_test_bad_request")
def _raise_bad_request():
    raise BadRequestError("bad input")


@app.get("/_test_authentication_error")
def _raise_authentication_error():
    raise AuthenticationError("invalid token")


@app.get("/_test_forbidden_error")
def _raise_forbidden_error():
    raise ForbiddenError("not allowed")


@app.get("/_test_entity_not_found")
def _raise_entity_not_found():
    raise EntityNotFoundError("widget 5 not found")


@app.get("/_test_conflict_error")
def _raise_conflict_error():
    raise ConflictError("already exists")


@app.get("/_test_payload_too_large")
def _raise_payload_too_large():
    raise PayloadTooLargeError("too large")


@app.get("/_test_validation_error")
def _raise_validation_error():
    raise ValidationError("invalid unit")


@pytest.mark.parametrize(
    ("path", "expected_status", "expected_detail"),
    [
        ("/_test_bad_request", 400, "bad input"),
        ("/_test_authentication_error", 401, "invalid token"),
        ("/_test_forbidden_error", 403, "not allowed"),
        ("/_test_entity_not_found", 404, "widget 5 not found"),
        ("/_test_conflict_error", 409, "already exists"),
        ("/_test_payload_too_large", 413, "too large"),
        ("/_test_validation_error", 422, "invalid unit"),
    ],
)
def test_domain_error_maps_to_http_status(path: str, expected_status: int, expected_detail: str):
    client = TestClient(app, raise_server_exceptions=False)
    resp = client.get(path)
    assert resp.status_code == expected_status
    assert resp.json() == {"detail": expected_detail}
