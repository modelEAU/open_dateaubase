"""Regression tests for UTC timestamp enforcement (DAT-08).

Verifies:
1. UtcDatetime rejects timezone-naive datetimes and ISO strings (ValidationError / HTTP 422).
2. UtcDatetime normalizes aware timestamps with offsets (-04:00, +02:00, Z) to UTC.
3. UtcDatetimeOut attaches UTC to naive DB datetimes and serializes explicit UTC (Z / +00:00).
4. to_utc_naive strips tzinfo after converting to UTC for pyodbc DATETIME2 binding.
5. /ingest/sensor, /ingest/lab, /ingest/samples, /events, and /timeseries/{id}/annotations
   reject naive timestamps with HTTP 422, convert -04:00 and +02:00 inputs to the identical
   naive-UTC datetime at SQL cursor execution, and emit explicit UTC on response timestamps.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from api.database import get_db
from api.main import app
from open_dateaubase.datetime_utils import UtcDatetime, UtcDatetimeOut, to_utc_naive
from tests.fake_db import fake_connection, recording_cursor


EXPECTED_AWARE_UTC = datetime(2025, 6, 1, 14, 0, 0, tzinfo=timezone.utc)
EXPECTED_NAIVE_UTC = datetime(2025, 6, 1, 14, 0, 0)
TS_MINUS_04 = "2025-06-01T10:00:00-04:00"
TS_PLUS_02 = "2025-06-01T16:00:00+02:00"
TS_Z = "2025-06-01T14:00:00Z"
TS_NAIVE = "2025-06-01T10:00:00"


class _InModel(BaseModel):
    ts: UtcDatetime


class _OutModel(BaseModel):
    ts: UtcDatetimeOut


def _has_explicit_utc(iso_str: str) -> bool:
    return iso_str.endswith("Z") or iso_str.endswith("+00:00")


# ---------------------------------------------------------------------------
# Unit tests for UtcDatetime, UtcDatetimeOut, and to_utc_naive
# ---------------------------------------------------------------------------


class TestUtcDatetimeType:
    @pytest.mark.parametrize(
        "raw",
        [
            TS_NAIVE,
            "2025-06-01 10:00:00",
            datetime(2025, 6, 1, 10, 0, 0),
        ],
    )
    def test_rejects_naive_timestamps(self, raw):
        with pytest.raises(ValidationError):
            _InModel(ts=raw)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        "raw",
        [
            TS_MINUS_04,
            TS_PLUS_02,
            TS_Z,
            datetime(2025, 6, 1, 10, 0, 0, tzinfo=timezone(timedelta(hours=-4))),
            datetime(2025, 6, 1, 16, 0, 0, tzinfo=timezone(timedelta(hours=2))),
            EXPECTED_AWARE_UTC,
        ],
    )
    def test_converts_aware_offsets_to_utc(self, raw):
        model = _InModel(ts=raw)  # type: ignore[arg-type]
        assert model.ts == EXPECTED_AWARE_UTC
        assert model.ts.tzinfo == timezone.utc

    def test_utc_datetime_out_attaches_utc_and_emits_explicit_utc(self):
        from_naive = _OutModel(ts=EXPECTED_NAIVE_UTC)
        assert from_naive.ts == EXPECTED_AWARE_UTC
        assert '"2025-06-01T14:00:00Z"' in from_naive.model_dump_json()

        from_offset = _OutModel(
            ts=datetime(2025, 6, 1, 10, 0, 0, tzinfo=timezone(timedelta(hours=-4)))
        )
        assert from_offset.ts == EXPECTED_AWARE_UTC
        assert '"2025-06-01T14:00:00Z"' in from_offset.model_dump_json()

    def test_to_utc_naive_converts_and_strips_tzinfo(self):
        minus_04 = datetime(2025, 6, 1, 10, 0, 0, tzinfo=timezone(timedelta(hours=-4)))
        plus_02 = datetime(2025, 6, 1, 16, 0, 0, tzinfo=timezone(timedelta(hours=2)))
        res_a = to_utc_naive(minus_04)
        res_b = to_utc_naive(plus_02)
        assert res_a == EXPECTED_NAIVE_UTC
        assert res_b == EXPECTED_NAIVE_UTC
        assert res_a is not None and res_a.tzinfo is None
        assert res_b is not None and res_b.tzinfo is None
        assert to_utc_naive(None) is None

    def test_to_utc_naive_strict_rejects_naive(self):
        with pytest.raises(ValueError, match="Timezone-naive"):
            to_utc_naive(EXPECTED_NAIVE_UTC, strict=True)


# ---------------------------------------------------------------------------
# Endpoint + pyodbc SQL parameter boundary tests
# ---------------------------------------------------------------------------


@pytest.fixture
def api_client():
    with TestClient(app) as c:
        yield c


def _install_mock_db(cursor: MagicMock):
    conn = fake_connection()
    conn.cursor.return_value = cursor
    app.dependency_overrides[get_db] = lambda: conn
    return conn


class TestEndpointUtcBoundary:
    @pytest.mark.parametrize("ts_str", [TS_MINUS_04, TS_PLUS_02])
    def test_ingest_sensor_passes_naive_utc_to_cursor(self, api_client, ts_str):
        cursor = recording_cursor()
        cursor.rowcount = 1
        _install_mock_db(cursor)
        try:
            with (
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_channel_kind_by_name", return_value=1),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_parameter_by_name", return_value=1),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_unit_by_name", return_value=1),
                patch("api.v1.services.ingestion_service.channel_repository.is_valid_parameter_unit", return_value=True),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_or_create_das", return_value=(10, False)),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_or_create_signal_interface", return_value=(20, False)),
                patch("api.v1.services.ingestion_service.ingestion_repository.find_or_create_sensor_metadata", return_value=42),
            ):
                resp = api_client.post(
                    "/api/v1/ingest/sensor",
                    json={
                        "das_name": "PlantSCADA",
                        "signal_interface_name": "PlantPLC",
                        "tag": "TIT-101",
                        "parameter_name": "temperature",
                        "unit_name": "degC",
                        "values": [{"timestamp": ts_str, "value": 7.2}],
                    },
                )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        stage_call = next(
            c for c in cursor.executemany.call_args_list if "INSERT INTO [#obs_stage]" in c.args[0]
        )
        rows = stage_call.args[1]
        passed_ts = rows[0][0]
        assert passed_ts == EXPECTED_NAIVE_UTC
        assert passed_ts.tzinfo is None

    def test_ingest_sensor_rejects_naive_timestamp_with_422(self, api_client):
        _install_mock_db(MagicMock())
        try:
            resp = api_client.post(
                "/api/v1/ingest/sensor",
                json={
                    "das_name": "PlantSCADA",
                    "signal_interface_name": "PlantPLC",
                    "tag": "TIT-101",
                    "parameter_name": "temperature",
                    "unit_name": "degC",
                    "values": [{"timestamp": TS_NAIVE, "value": 7.2}],
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 422

    @pytest.mark.parametrize("ts_str", [TS_MINUS_04, TS_PLUS_02])
    def test_ingest_samples_passes_naive_utc_to_cursor(self, api_client, ts_str):
        cursor = recording_cursor()
        cursor.fetchone.return_value = (55,)
        _install_mock_db(cursor)
        try:
            resp = api_client.post(
                "/api/v1/ingest/samples",
                json={
                    "sampling_point_id": 2,
                    "sample_datetime_start": ts_str,
                    "sample_datetime_end": ts_str,
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        assert resp.json()["sample_id"] == 55
        sql, *params = cursor.execute.call_args.args
        assert "INSERT INTO [dbo].[Sample]" in sql
        assert params[3] == EXPECTED_NAIVE_UTC and params[3].tzinfo is None
        assert params[4] == EXPECTED_NAIVE_UTC and params[4].tzinfo is None

    def test_ingest_samples_rejects_naive_timestamp_with_422(self, api_client):
        _install_mock_db(MagicMock())
        try:
            resp = api_client.post(
                "/api/v1/ingest/samples",
                json={
                    "sampling_point_id": 2,
                    "sample_datetime_start": TS_NAIVE,
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 422

    @pytest.mark.parametrize("ts_str", [TS_MINUS_04, TS_PLUS_02])
    def test_ingest_lab_passes_naive_utc_to_cursor(self, api_client, ts_str):
        cursor = recording_cursor()
        # fetchone sequence:
        # 1. insert_samples -> Sample_ID
        # 2. insert_lab_experiment -> LabExperiment_ID
        # 3. find_or_create_analysis_series SELECT -> existing (Stream_ID, Unit_ID)
        # 4. insert_lab_analysis binding check -> (sample_sp, series_id, series_sp, series_lab)
        # 5. insert_lab_analysis -> LabAnalysis_ID
        # 6. get_sample_collection_time -> (naive UTC SampleDateTimeStart,)
        # 7. insert_lab_observation -> Observation_ID
        cursor.fetchone.side_effect = [
            (77,),
            (11,),
            (42, 3),
            (2, 42, 2, None),
            (55,),
            (EXPECTED_NAIVE_UTC,),
            (300,),
        ]
        _install_mock_db(cursor)
        try:
            with patch(
                "api.v1.services.ingestion_service.channel_repository.is_valid_parameter_unit",
                return_value=True,
            ):
                resp = api_client.post(
                    "/api/v1/ingest/lab",
                    json={
                        "name": "UTC Lab Panel",
                        "experiment_datetime": ts_str,
                        "samples": [
                            {"sampling_point_id": 2, "sample_datetime_start": ts_str}
                        ],
                        "measurements": [
                            {
                                "parameter_id": 1,
                                "sampling_point_id": 2,
                                "unit_id": 3,
                                "series_name": "TSS",
                                "sample_index": 0,
                                "value": 12.4,
                                "analysis_datetime": ts_str,
                            }
                        ],
                    },
                )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        executed = {c.args[0]: c.args[1:] for c in cursor.execute.call_args_list}

        sample_params = next(p for s, p in executed.items() if "INSERT INTO [dbo].[Sample]" in s)
        exp_params = next(p for s, p in executed.items() if "INSERT INTO [dbo].[LabExperiment]" in s)
        analysis_params = next(p for s, p in executed.items() if "INSERT INTO [dbo].[LabAnalysis]" in s)
        obs_params = next(p for s, p in executed.items() if "INSERT INTO [dbo].[Observation]" in s)

        assert sample_params[3] == EXPECTED_NAIVE_UTC and sample_params[3].tzinfo is None
        assert exp_params[2] == EXPECTED_NAIVE_UTC and exp_params[2].tzinfo is None
        assert analysis_params[9] == EXPECTED_NAIVE_UTC and analysis_params[9].tzinfo is None
        # Channel_ID, LabAnalysis_ID, Timestamp, ValueKind_ID
        assert obs_params[2] == EXPECTED_NAIVE_UTC and obs_params[2].tzinfo is None

    def test_ingest_lab_rejects_naive_timestamp_with_422(self, api_client):
        _install_mock_db(MagicMock())
        try:
            resp = api_client.post(
                "/api/v1/ingest/lab",
                json={
                    "name": "UTC Lab Panel",
                    "experiment_datetime": TS_NAIVE,
                    "samples": [],
                    "measurements": [
                        {
                            "parameter_id": 1,
                            "sampling_point_id": 2,
                            "unit_id": 3,
                            "series_name": "TSS",
                            "sample_id": 1,
                            "value": 12.4,
                        }
                    ],
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 422

    @pytest.mark.parametrize("ts_str", [TS_MINUS_04, TS_PLUS_02])
    def test_create_event_passes_naive_utc_and_emits_explicit_utc(self, api_client, ts_str):
        cursor = recording_cursor()
        event_row = (
            9,
            1,
            "Calibration",
            False,
            EXPECTED_NAIVE_UTC,
            EXPECTED_NAIVE_UTC,
            None,
            None,
            "note",
            None,
            5,
            None,
            None,
            None,
            None,
            None,
            None,
        )
        # 1. INSERT INTO Event OUTPUT INSERTED.Event_ID -> (9,)
        # 2. get_event_by_id -> event_row
        cursor.fetchone.side_effect = [(9,), event_row]
        _install_mock_db(cursor)
        try:
            resp = api_client.post(
                "/api/v1/events",
                json={
                    "event_kind_id": 1,
                    "start_datetime": ts_str,
                    "end_datetime": ts_str,
                    "equipment_id": 5,
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        insert_call = next(
            c for c in cursor.execute.call_args_list if "INSERT INTO [dbo].[Event]" in c.args[0]
        )
        params = insert_call.args[1:]
        assert params[2] == EXPECTED_NAIVE_UTC and params[2].tzinfo is None
        assert params[3] == EXPECTED_NAIVE_UTC and params[3].tzinfo is None

        body = resp.json()
        assert _has_explicit_utc(body["start_datetime"])
        assert _has_explicit_utc(body["end_datetime"])
        assert body["start_datetime"].startswith("2025-06-01T14:00:00")

    def test_create_event_rejects_naive_timestamp_with_422(self, api_client):
        _install_mock_db(MagicMock())
        try:
            resp = api_client.post(
                "/api/v1/events",
                json={
                    "event_kind_id": 1,
                    "start_datetime": TS_NAIVE,
                    "equipment_id": 5,
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 422

    @pytest.mark.parametrize("ts_str", [TS_MINUS_04, TS_PLUS_02])
    def test_create_annotation_passes_naive_utc_and_emits_explicit_utc(self, api_client, ts_str):
        cursor = recording_cursor()
        # create_annotation calls cursor.fetchone() -> (annotation_id, CreatedDateTime)
        cursor.fetchone.return_value = (15, EXPECTED_NAIVE_UTC)
        _install_mock_db(cursor)
        try:
            with (
                patch(
                    "api.v1.services.annotation_service.channel_repository.get_channel_by_id",
                    return_value={"channel_id": 7},
                ),
                patch(
                    "api.v1.services.annotation_service.annotation_repository.get_annotation_kind_by_name",
                    return_value={
                        "annotation_kind_id": 1,
                        "annotation_type_name": "Fault",
                        "color": "#ff0000",
                    },
                ),
            ):
                resp = api_client.post(
                    "/api/v1/timeseries/7/annotations",
                    json={
                        "annotation_type": "Fault",
                        "start_time": ts_str,
                        "end_time": ts_str,
                        "title": "Drift",
                    },
                )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        insert_call = next(
            c for c in cursor.execute.call_args_list if "INSERT INTO [dbo].[Annotation]" in c.args[0]
        )
        params = insert_call.args[1:]
        assert params[2] == EXPECTED_NAIVE_UTC and params[2].tzinfo is None
        assert params[3] == EXPECTED_NAIVE_UTC and params[3].tzinfo is None

        body = resp.json()
        assert _has_explicit_utc(body["start_time"])
        assert _has_explicit_utc(body["end_time"])
        assert _has_explicit_utc(body["created_at"])
        assert body["start_time"].startswith("2025-06-01T14:00:00")

    def test_create_annotation_rejects_naive_timestamp_with_422(self, api_client):
        _install_mock_db(MagicMock())
        try:
            resp = api_client.post(
                "/api/v1/timeseries/7/annotations",
                json={
                    "annotation_type": "Fault",
                    "start_time": TS_NAIVE,
                },
            )
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 422
