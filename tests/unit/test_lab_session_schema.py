"""Request rules of a lab session, and the storage rules of its picture files."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from api.config import settings
from api.v1.repositories import ingestion_repository
from api.v1.services import image_storage
from api.v1.schemas.ingestion import (
    LabIngestRequest,
    LabMeasurementItem,
    LabPictureItem,
    SampleCreateRequest,
)
from tests.fake_db import recording_cursor

_TS = datetime(2026, 6, 3, 12, 0, tzinfo=timezone.utc)
_MEASUREMENT = {
    "parameter_id": 1,
    "sampling_point_id": 1,
    "unit_id": 1,
    "series_name": "TSS@Effluent",
    "sample_index": 0,
    "value": 12.4,
}


def _request(**fields) -> dict:
    return {"name": "Run", "experiment_datetime": _TS, "samples": [{"sampling_point_id": 1, "sample_datetime_start": _TS}], **fields}


def test_a_measurement_may_name_its_series():
    assert LabMeasurementItem(**_MEASUREMENT).analysis_series_id is None
    assert LabMeasurementItem(**_MEASUREMENT, analysis_series_id=9).analysis_series_id == 9


def test_pictures_alone_make_a_session():
    request = LabIngestRequest(**_request(pictures=[{"analysis_series_id": 3, "image_index": 0, "sample_index": 0}]))

    assert request.measurements == []
    assert request.pictures[0].replicate is None


def test_a_session_needs_a_result_or_a_picture():
    with pytest.raises(ValueError, match="at least one measurement or picture"):
        LabIngestRequest(**_request())


def test_a_picture_names_its_sample_once():
    with pytest.raises(ValueError, match="exactly one of sample_id or sample_index"):
        LabPictureItem(analysis_series_id=3, image_index=0)
    with pytest.raises(ValueError, match="exactly one of sample_id or sample_index"):
        LabPictureItem(analysis_series_id=3, image_index=0, sample_id=1, sample_index=0)


def test_a_picture_points_at_a_sample_of_the_request():
    with pytest.raises(ValueError, match="sample_index 2 is outside"):
        LabIngestRequest(**_request(pictures=[{"analysis_series_id": 3, "image_index": 0, "sample_index": 2}]))


def test_each_file_belongs_to_one_picture():
    pictures = [{"analysis_series_id": 3, "image_index": 0, "sample_index": 0}] * 2
    with pytest.raises(ValueError, match="image_index"):
        LabIngestRequest(**_request(pictures=pictures))


def test_a_replicate_counts_from_one():
    with pytest.raises(ValueError):
        LabPictureItem(analysis_series_id=3, image_index=0, sample_id=1, replicate=0)


@pytest.fixture
def uploads(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path / "images"))
    return tmp_path


def _store(analysis: int, data: bytes) -> str:
    return image_storage.save_lab_image(
        data, lab_experiment_id=4, lab_analysis_id=analysis, timestamp=_TS, file_ext="png"
    )


def test_two_pictures_of_one_experiment_get_two_files(uploads):
    first, second = _store(10, b"one"), _store(11, b"two")

    assert first != second
    assert (uploads / first).read_bytes() == b"one"
    assert (uploads / second).read_bytes() == b"two"


def test_a_stored_picture_is_kept_when_its_analysis_id_is_used_again(uploads):
    """Ids repeat after a database reset or restore; the files are still there."""
    first = _store(10, b"recorded")
    second = _store(10, b"other")

    assert first != second
    assert (uploads / first).read_bytes() == b"recorded"
    assert (uploads / second).read_bytes() == b"other"


def test_a_write_that_fails_leaves_no_partial_file(uploads, monkeypatch):
    real_open = Path.open

    class HalfWritten:
        def __init__(self, handle):
            self._handle = handle

        def __enter__(self):
            self._handle.__enter__()
            return self

        def __exit__(self, *exc):
            return self._handle.__exit__(*exc)

        def write(self, data):
            self._handle.write(data[:2])
            self._handle.flush()
            raise OSError("disk full")

    monkeypatch.setattr(Path, "open", lambda self, mode="r", *a, **k: HalfWritten(real_open(self, mode, *a, **k)))

    with pytest.raises(OSError, match="disk full"):
        _store(10, b"picture bytes")

    assert [p for p in uploads.rglob("*") if p.is_file()] == []


def test_a_sample_label_and_description_fit_their_columns():
    def build(identifier: str, description: str) -> SampleCreateRequest:
        return SampleCreateRequest(
            sampling_point_id=1,
            sample_datetime_start=_TS,
            identifier=identifier,
            description=description,
        )

    build("x" * 100, "y" * 500)
    for identifier, description in (("x" * 101, "d"), ("x", "y" * 501)):
        with pytest.raises(ValueError):
            build(identifier, description)


def _analysis_conn(series_lab: int | None):
    conn = MagicMock()
    cursor = recording_cursor()
    cursor.fetchone.side_effect = [(1, 42, 1, series_lab), (55,)]
    conn.cursor.return_value = cursor
    return conn, cursor


def _insert_values(cursor) -> dict:
    return cursor.insert.call_args.args[1] if cursor.insert.called else {}


def test_a_series_without_laboratory_takes_the_one_given():
    conn, cursor = _analysis_conn(series_lab=None)

    ingestion_repository.insert_lab_analysis(
        conn, lab_experiment_id=1, analysis_series_id=42, sample_id=7, laboratory_id=5
    )

    assert _insert_values(cursor)["Laboratory_ID"] == 5


def test_a_laboratory_that_contradicts_the_series_is_refused():
    conn, _ = _analysis_conn(series_lab=3)

    with pytest.raises(ValueError, match="does not match"):
        ingestion_repository.insert_lab_analysis(
            conn, lab_experiment_id=1, analysis_series_id=42, sample_id=7, laboratory_id=5
        )


def test_an_analysis_takes_the_laboratory_of_its_series_when_none_is_given():
    conn, cursor = _analysis_conn(series_lab=3)

    ingestion_repository.insert_lab_analysis(conn, lab_experiment_id=1, analysis_series_id=42, sample_id=7)

    assert _insert_values(cursor)["Laboratory_ID"] == 3
