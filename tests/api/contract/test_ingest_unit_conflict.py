"""Contract tests for HTTP 409 unit/value_kind conflicts and 422 ParameterHasUnit
validation across sensor and lab ingest endpoints (Issue #89 / DAT-01).
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.errors import ConflictError

_REPO = "api.v1.services.ingestion_service.signal_interface_repository"
_CHAN_REPO = "api.v1.services.ingestion_service.channel_repository"
_ING_REPO = "api.v1.services.ingestion_service.ingestion_repository"
_LAB_CHAN_REPO = "api.v1.endpoints.lab.channel_repository"


@pytest.fixture
def mock_conn():
    conn = MagicMock()
    cursor = MagicMock()
    conn.cursor.return_value = cursor

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    yield conn, cursor
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


_SENSOR_PAYLOAD = {
    "das_name": "PlantSCADA",
    "signal_interface_name": "PlantPLC",
    "tag": "TIT-101",
    "channel_kind": "value",
    "parameter_name": "temperature",
    "unit_name": "degC",
    "data_provenance_kind_id": 1,
    "values": [{"timestamp": "2024-01-01T00:00:00Z", "value": 22.5}],
}

_TAGLESS_PAYLOAD = {
    "das_name": "DirectStation",
    "equipment_name": "Probe_A",
    "signal_interface_name": "DirectSI",
    "parameter_name": "temperature",
    "unit_name": "degC",
    "data_provenance_kind_id": 1,
    "values": [{"timestamp": "2024-01-01T00:00:00Z", "value": 22.5}],
}


class TestParameterHasUnit422OnIngest:
    def test_tagged_sensor_rejects_invalid_unit_before_writes(self, client, mock_conn):
        with (
            patch(f"{_REPO}.find_channel_kind_by_name", return_value=1),
            patch(f"{_REPO}.find_parameter_by_name", return_value=9),
            patch(f"{_REPO}.find_unit_by_name", return_value=1),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=False),
            patch(f"{_REPO}.find_or_create_das") as mock_das,
            patch(f"{_ING_REPO}.find_or_create_sensor_metadata") as mock_chan,
        ):
            resp = client.post("/api/v1/ingest/sensor", json=_SENSOR_PAYLOAD)

        assert resp.status_code == 422
        assert "ParameterHasUnit" in resp.json()["detail"]
        mock_das.assert_not_called()
        mock_chan.assert_not_called()

    def test_tagless_sensor_rejects_invalid_unit_before_writes(self, client, mock_conn):
        with (
            patch(f"{_REPO}.find_parameter_by_name", return_value=9),
            patch(f"{_REPO}.find_unit_by_name", return_value=1),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=False),
            patch(f"{_REPO}.find_or_create_das") as mock_das,
            patch(f"{_REPO}.find_or_create_equipment_by_identifier") as mock_eq,
            patch(f"{_ING_REPO}.find_or_create_sensor_metadata") as mock_chan,
        ):
            resp = client.post("/api/v1/ingest/sensor-tagless", json=_TAGLESS_PAYLOAD)

        assert resp.status_code == 422
        assert "ParameterHasUnit" in resp.json()["detail"]
        mock_das.assert_not_called()
        mock_eq.assert_not_called()
        mock_chan.assert_not_called()

    def test_sensor_vector_rejects_invalid_unit_before_writes(self, client, mock_conn):
        payload = {
            "das_name": "PlantSCADA",
            "signal_interface_name": "PlantPLC",
            "tag": "SPEC-101",
            "channel_kind": "value",
            "parameter_name": "absorbance",
            "unit_name": "mg/L",
            "data_provenance_kind_id": 1,
            "binning_axis_id": 1,
            "observations": [{"timestamp": "2024-01-01T00:00:00Z", "bin_values": [0.1]}],
        }
        with (
            patch(f"{_REPO}.find_channel_kind_by_name", return_value=1),
            patch(f"{_REPO}.find_parameter_by_name", return_value=15),
            patch(f"{_REPO}.find_unit_by_name", return_value=1),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=False),
            patch(f"{_REPO}.find_or_create_das") as mock_das,
        ):
            resp = client.post("/api/v1/ingest/sensor-vector", json=payload)

        assert resp.status_code == 422
        mock_das.assert_not_called()

    def test_lab_ingest_rejects_invalid_unit_before_writes(self, client, mock_conn):
        payload = {
            "name": "Lab run",
            "experiment_datetime": datetime(2026, 5, 20, tzinfo=timezone.utc).isoformat(),
            "measurements": [
                {
                    "parameter_id": 9,
                    "sampling_point_id": 1,
                    "unit_id": 1,
                    "value_kind_id": 1,
                    "series_name": "Turbidity in mg/L",
                    "sample_id": 1,
                    "value": 5.0,
                }
            ],
        }
        with (
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=False),
            patch(f"{_ING_REPO}.insert_samples") as mock_samples,
            patch(f"{_ING_REPO}.insert_lab_experiment") as mock_exp,
        ):
            resp = client.post("/api/v1/ingest/lab", json=payload)

        assert resp.status_code == 422
        assert "ParameterHasUnit" in resp.json()["detail"]
        mock_samples.assert_not_called()
        mock_exp.assert_not_called()

    def test_create_analysis_series_rejects_invalid_unit_with_422(self, client, mock_conn):
        with (
            patch(f"{_LAB_CHAN_REPO}.is_valid_parameter_unit", return_value=False),
            patch("api.v1.endpoints.lab.ingestion_repository.create_analysis_series") as mock_create,
        ):
            resp = client.post(
                "/api/v1/ingest/lab/analysis-series",
                json={
                    "parameter_id": 9,
                    "sampling_point_id": 1,
                    "unit_id": 1,
                    "value_kind_id": 1,
                    "name": "Invalid Turbidity",
                },
            )
        assert resp.status_code == 422
        mock_create.assert_not_called()

    def test_sensor_image_exempt_from_parameter_has_unit_check(
        self, client, mock_conn, monkeypatch, tmp_path
    ):
        from PIL import Image as PILImage

        from api.config import settings

        monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads" / "images"))
        img_buf = io.BytesIO()
        PILImage.new("RGB", (2, 2), color="green").save(img_buf, format="PNG")
        img_buf.seek(0)

        with (
            patch(f"{_REPO}.find_channel_kind_by_name", return_value=1),
            patch(f"{_REPO}.find_parameter_by_name", return_value=16),
            patch(f"{_REPO}.find_unit_by_name", return_value=11),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=False) as mock_check,
            patch(f"{_REPO}.find_or_create_das", return_value=(1, False)),
            patch(f"{_REPO}.find_signal_interface_by_das_and_name", return_value=2),
            patch(f"{_ING_REPO}.find_or_create_sensor_metadata", return_value=42),
            patch("api.v1.services.ingestion_service.value_repository.insert_image_value", return_value=99),
        ):
            resp = client.post(
                "/api/v1/ingest/sensor-image",
                data={
                    "das_name": "PlantSCADA",
                    "signal_interface_name": "CamSI",
                    "tag": "CAM-01",
                    "parameter_name": "floc_morphology",
                    "unit_name": "-",
                    "timestamp": "2026-01-01T00:00:00Z",
                },
                files={"image": ("img.png", img_buf, "image/png")},
            )
        assert resp.status_code == 201
        mock_check.assert_not_called()


class TestConflict409OnIngest:
    def test_sensor_ingest_returns_409_on_unit_or_value_kind_mismatch(self, client, mock_conn):
        with (
            patch(f"{_REPO}.find_channel_kind_by_name", return_value=1),
            patch(f"{_REPO}.find_parameter_by_name", return_value=7),
            patch(f"{_REPO}.find_unit_by_name", return_value=3),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=True),
            patch(f"{_REPO}.find_or_create_das", return_value=(10, False)),
            patch(f"{_REPO}.find_signal_interface_by_das_and_name", return_value=20),
            patch(
                f"{_ING_REPO}.find_or_create_sensor_metadata",
                side_effect=ConflictError("Unit mismatch for Channel 42"),
            ),
        ):
            resp = client.post("/api/v1/ingest/sensor", json=_SENSOR_PAYLOAD)

        assert resp.status_code == 409
        assert "Unit mismatch" in resp.json()["detail"]

    def test_sensor_vector_returns_409_on_value_kind_mismatch(self, client, mock_conn):
        payload = {
            "das_name": "PlantSCADA",
            "signal_interface_name": "PlantPLC",
            "tag": "TIT-101",
            "channel_kind": "value",
            "parameter_name": "temperature",
            "unit_name": "degC",
            "data_provenance_kind_id": 1,
            "binning_axis_id": 1,
            "observations": [{"timestamp": "2024-01-01T00:00:00Z", "bin_values": [1.0]}],
        }
        with (
            patch(f"{_REPO}.find_channel_kind_by_name", return_value=1),
            patch(f"{_REPO}.find_parameter_by_name", return_value=7),
            patch(f"{_REPO}.find_unit_by_name", return_value=3),
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=True),
            patch(f"{_REPO}.find_or_create_das", return_value=(10, False)),
            patch(f"{_REPO}.find_signal_interface_by_das_and_name", return_value=20),
            patch(
                f"{_ING_REPO}.find_or_create_sensor_metadata",
                side_effect=ConflictError("ValueKind mismatch for Channel 42"),
            ),
        ):
            resp = client.post("/api/v1/ingest/sensor-vector", json=payload)

        assert resp.status_code == 409
        assert "ValueKind mismatch" in resp.json()["detail"]

    def test_lab_ingest_returns_409_on_unit_mismatch(self, client, mock_conn):
        payload = {
            "name": "Lab run",
            "experiment_datetime": datetime(2026, 5, 20, tzinfo=timezone.utc).isoformat(),
            "measurements": [
                {
                    "parameter_id": 1,
                    "sampling_point_id": 1,
                    "unit_id": 5,
                    "value_kind_id": 1,
                    "series_name": "TSS",
                    "sample_id": 1,
                    "value": 10.0,
                }
            ],
        }
        with (
            patch(f"{_CHAN_REPO}.is_valid_parameter_unit", return_value=True),
            patch(f"{_ING_REPO}.get_sample_sampling_point_id", return_value=1),
            patch(f"{_ING_REPO}.insert_samples", return_value=[]),
            patch(f"{_ING_REPO}.insert_lab_experiment", return_value=1),
            patch(
                f"{_ING_REPO}.find_or_create_analysis_series",
                side_effect=ConflictError("Unit mismatch for AnalysisSeries 42"),
            ),
        ):
            resp = client.post("/api/v1/ingest/lab", json=payload)

        assert resp.status_code == 409
        assert "Unit mismatch" in resp.json()["detail"]
