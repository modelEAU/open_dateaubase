"""Unit tests for what the /ingest/lab endpoints hand to the repositories."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

from api.v1.endpoints import ingest as ingest_module
from api.v1.repositories import ingestion_repository
from api.v1.schemas.ingestion import LabIngestRequest, LabMeasurementItem
from api.v1.services import ingestion_service

_SAMPLE_TIME = datetime(2026, 5, 18, 8, 15, tzinfo=timezone.utc)
_ANALYSIS_TIME = datetime(2026, 5, 21, 14, 0, tzinfo=timezone.utc)


def test_a_session_is_recorded_in_one_call_whatever_its_number_of_results(monkeypatch):
    repo = MagicMock()
    repo.LabResult = ingestion_repository.LabResult
    repo.insert_lab_experiment.return_value = 11
    repo.find_or_create_analysis_series.return_value = 42
    repo.insert_lab_results.return_value = 3
    repo.get_sample_sampling_point_id.return_value = 1
    monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
    units = MagicMock(return_value={(1, 1)})
    monkeypatch.setattr(ingestion_service.channel_repository, "get_parameter_units", units)

    response = ingest_module.ingest_lab(
        LabIngestRequest(
            name="Weekly panel",
            experiment_datetime=_ANALYSIS_TIME,
            measurements=[
                LabMeasurementItem(
                    parameter_id=1,
                    sampling_point_id=1,
                    unit_id=1,
                    value_kind_id=1,
                    series_name="TSS@Effluent",
                    sample_id=7,
                    value=12.4 + replicate,
                    analysis_datetime=_ANALYSIS_TIME,
                    replicate=replicate,
                )
                for replicate in (1, 2, 3)
            ],
        ),
        conn=MagicMock(),
    )

    units.assert_called_once()
    repo.insert_lab_results.assert_called_once()
    stored = repo.insert_lab_results.call_args.kwargs
    assert stored["lab_experiment_id"] == 11
    assert [(r.analysis_series_id, r.sample_id, r.replicate, r.value) for r in stored["results"]] == [
        (42, 7, 1, 13.4),
        (42, 7, 2, 14.4),
        (42, 7, 3, 15.4),
    ]
    assert {r.analysis_datetime for r in stored["results"]} == {_ANALYSIS_TIME}
    assert response.rows_written == 3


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
