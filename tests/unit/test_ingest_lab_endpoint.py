"""Unit tests for the /ingest/lab endpoint's time-anchor behavior.

ADR 0002: a lab Observation.Timestamp is the sample collection time
(Sample.SampleDateTimeStart), NOT the analysis time. These tests call the
endpoint function directly with the repository layer mocked, and assert which
timestamp is handed to insert_lab_observation.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

from api.v1.endpoints import ingest as ingest_module
from api.v1.schemas.ingestion import LabIngestRequest, LabMeasurementItem
from api.v1.services import ingestion_service

_SAMPLE_TIME = datetime(2026, 5, 18, 8, 15, tzinfo=timezone.utc)
_ANALYSIS_TIME = datetime(2026, 5, 21, 14, 0, tzinfo=timezone.utc)


def _measurement(sample_id: int = 7) -> LabMeasurementItem:
    return LabMeasurementItem(
        parameter_id=1,
        sampling_point_id=1,
        unit_id=1,
        value_kind_id=1,
        series_name="TSS@Effluent",
        sample_id=sample_id,
        value=12.4,
        analysis_datetime=_ANALYSIS_TIME,
    )


def test_lab_observation_anchored_on_sample_collection_time(monkeypatch):
    repo = MagicMock()
    repo.insert_lab_experiment.return_value = 11
    repo.find_or_create_analysis_series.return_value = 42
    repo.insert_lab_analysis.return_value = 55
    repo.get_sample_collection_time.return_value = _SAMPLE_TIME
    repo.get_sample_sampling_point_id.return_value = 1
    repo.insert_lab_observation.return_value = 300
    monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)

    data = LabIngestRequest(
        name="Weekly panel",
        experiment_datetime=_ANALYSIS_TIME,
        measurements=[_measurement()],
    )

    ingest_module.ingest_lab(data, conn=MagicMock())

    # The collection time was looked up for the measurement's sample.
    _, gsct_kwargs = repo.get_sample_collection_time.call_args
    assert gsct_kwargs == {"sample_id": 7}
    # The observation timestamp must be the sample collection time, not analysis.
    _, kwargs = repo.insert_lab_observation.call_args
    assert kwargs["timestamp"] == _SAMPLE_TIME
    assert kwargs["timestamp"] != _ANALYSIS_TIME
    # AnalysisDateTime is still recorded on the LabAnalysis row (metadata).
    _, la_kwargs = repo.insert_lab_analysis.call_args
    assert la_kwargs["analysis_datetime"] == _ANALYSIS_TIME


def test_sample_collection_time_looked_up_once_per_sample(monkeypatch):
    repo = MagicMock()
    repo.insert_lab_experiment.return_value = 11
    repo.find_or_create_analysis_series.return_value = 42
    repo.insert_lab_analysis.return_value = 55
    repo.get_sample_collection_time.return_value = _SAMPLE_TIME
    repo.get_sample_sampling_point_id.return_value = 1
    repo.insert_lab_observation.return_value = 300
    monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)

    data = LabIngestRequest(
        name="Weekly panel",
        experiment_datetime=_ANALYSIS_TIME,
        measurements=[_measurement(sample_id=7), _measurement(sample_id=7)],
    )

    ingest_module.ingest_lab(data, conn=MagicMock())

    # Two measurements share one sample_id -> a single collection-time lookup.
    assert repo.get_sample_collection_time.call_count == 1
    assert repo.insert_lab_observation.call_count == 2


def test_lab_image_written_where_the_read_path_looks_for_it(monkeypatch, tmp_path):
    """StoragePath is resolved against upload_base_dir by the image read endpoints,
    so the file has to be written under that same root — writing it under
    upload_dir instead made every full-size lab image 404."""
    from io import BytesIO

    from fastapi import Response, UploadFile
    from PIL import Image as PILImage

    from api.config import settings

    repo = MagicMock()
    repo.insert_lab_experiment.return_value = 7
    repo.find_or_create_analysis_series.return_value = 22
    repo.insert_lab_analysis.return_value = 30
    repo.get_sample_collection_time.return_value = _SAMPLE_TIME
    repo.get_sample_sampling_point_id.return_value = 6
    values = MagicMock()
    values.find_lab_images_by_digest.return_value = []
    monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
    monkeypatch.setattr(ingestion_service, "value_repository", values)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "uploads" / "images"))

    buf = BytesIO()
    PILImage.new("RGB", (2, 2), color="blue").save(buf, format="PNG")
    buf.seek(0)
    upload = UploadFile(filename="floc.png", file=buf)
    ingest_module.ingest_lab_image(
        response=Response(),
        name="Floc microscopy",
        experiment_datetime="2026-07-14T16:00:00Z",
        sample_id=32,
        parameter_id=16,
        sampling_point_id=6,
        unit_id=11,
        series_name="floc morphology",
        images=[upload],
        conn=MagicMock(),
    )

    rel_path = values.insert_lab_image_value.call_args.kwargs["storage_path"]
    assert (Path(settings.upload_base_dir) / rel_path).exists(), (
        f"{rel_path} not readable from upload_base_dir {settings.upload_base_dir}"
    )
