"""A rejected write says what the database refused, not "Internal Server Error"."""

from __future__ import annotations

from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dialect import IntegrityViolation
from api.main import _integrity_error_handler


def _client(error: Exception) -> TestClient:
    app = FastAPI()
    app.add_exception_handler(IntegrityViolation, cast(Any, _integrity_error_handler))

    @app.get("/boom")
    def boom():
        raise error

    return TestClient(app, raise_server_exceptions=False)


def test_a_duplicate_sample_is_a_409_explaining_itself():
    response = _client(IntegrityViolation("duplicate", "unique", "UQ_Sample_Identity")).get("/boom")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "sampling point" in detail and "field replicate" in detail
    assert "Internal Server Error" not in detail


def test_an_unmapped_constraint_still_names_itself():
    response = _client(IntegrityViolation("duplicate", "unique", "UQ_Whatever")).get("/boom")
    assert response.status_code == 409
    assert "UQ_Whatever" in response.json()["detail"]


def test_a_violation_without_a_constraint_name_is_still_a_409():
    response = _client(IntegrityViolation("null value", "not_null", None)).get("/boom")
    assert response.status_code == 409
    assert response.json()["detail"]


def test_a_duplicate_event_is_a_409_explaining_itself():
    response = _client(IntegrityViolation("duplicate", "unique", "UQ_Event_Identity")).get("/boom")
    assert response.status_code == 409
    assert "already recorded" in response.json()["detail"]


def test_a_processing_run_recorded_again_differently_is_a_409_explaining_itself():
    from api.main import app
    from open_dateaubase.meteaudata_bridge import ProcessingRunConflict

    handler = app.exception_handlers[ProcessingRunConflict]
    probe = FastAPI()
    probe.add_exception_handler(ProcessingRunConflict, handler)

    @probe.get("/boom")
    def boom():
        raise ProcessingRunConflict("already recorded as processing step 7")

    response = TestClient(probe, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 409
    assert "processing step 7" in response.json()["detail"]
