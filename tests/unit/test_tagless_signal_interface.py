"""Tagless sensor ingest requires a signal interface; the missing-field hint
names only what's actually empty; vector/matrix tagless payloads reach their
own endpoints rather than the tagged one."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app import api_client
from app.components.ingest_shapes import _missing_hint


def test_missing_hint_names_only_empty_fields():
    required = {
        "DAS": "foo",
        "Equipment": "",
        "Signal interface": None,
        "Parameter": "pH",
        "Unit": "mg/L",
    }
    assert _missing_hint(required) == "Missing: Equipment, Signal interface."


def test_missing_hint_empty_when_nothing_missing():
    assert _missing_hint({"DAS": "foo", "Equipment": "bar"}) == ""


def test_tagless_matrix_request_requires_signal_interface():
    from pydantic import ValidationError

    from api.v1.schemas.ingestion import TaglessMatrixSensorIngestRequest

    with pytest.raises(ValidationError):
        TaglessMatrixSensorIngestRequest(  # pyright: ignore[reportCallIssue]
            das_name="d",
            equipment_name="e",
            parameter_name="p",
            unit_name="u",
            row_axis_id=1,
            col_axis_id=2,
            observations=[{"timestamp": "2024-01-01T00:00:00Z", "matrix": [[1.0]]}],
        )


def test_tagless_matrix_request_accepts_signal_interface():
    from api.v1.schemas.ingestion import MatrixObservation, TaglessMatrixSensorIngestRequest

    req = TaglessMatrixSensorIngestRequest(
        das_name="d",
        equipment_name="e",
        parameter_name="p",
        unit_name="u",
        signal_interface_name="si1",
        row_axis_id=1,
        col_axis_id=2,
        observations=[MatrixObservation(timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc), matrix=[[1.0]])],
    )
    assert req.signal_interface_name == "si1"


def test_vector_tagless_client_fn_hits_its_own_endpoint(monkeypatch):
    calls = []
    monkeypatch.setattr(
        api_client, "_request", lambda method, path, **kw: calls.append((method, path))
    )
    api_client.ingest_sensor_vector_tagless({"das_name": "d"})
    assert calls == [("POST", "/ingest/sensor-vector-tagless")]


def test_matrix_tagless_client_fn_hits_its_own_endpoint(monkeypatch):
    calls = []
    monkeypatch.setattr(
        api_client, "_request", lambda method, path, **kw: calls.append((method, path))
    )
    api_client.ingest_sensor_matrix_tagless({"das_name": "d"})
    assert calls == [("POST", "/ingest/sensor-matrix-tagless")]
