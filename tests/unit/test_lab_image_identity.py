"""A lab image is recorded once per sample and analysis series.

ValueImage stores the SHA-256 of every image and, for lab images, copies of the
lab analysis identity held consistent by composite foreign keys, so a unique
index can refuse the same bytes recorded twice for one sample in one series.
Uploading an experiment again is answered with the recorded experiment; any
other overlap is a conflict. These tests pin the dictionary, the generated DDL
and the ingest path.
"""

from __future__ import annotations

import hashlib
import io
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pyodbc
import pytest
from fastapi import Response
from PIL import Image as PILImage

from api.config import settings
from api.v1.endpoints import ingest as ingest_endpoint
from api.v1.errors import ConflictError, ValidationError
from api.v1.repositories import value_repository
from api.v1.services import ingestion_service
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import render_create_script

_ROOT = Path(__file__).parent.parent.parent
_EXPERIMENT_TIME = "2026-07-14T16:00:00Z"
_EXPERIMENT_TIME_NAIVE = datetime(2026, 7, 14, 16, 0, 0)


@pytest.fixture(scope="module")
def schema():
    return load_schema(_ROOT / "schema_dictionary" / "tables")


def _png(color: str) -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (2, 2), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _recorded(data: bytes, *, experiment_id: int = 7, replicate: int = 1, name: str = "Floc") -> dict:
    return {
        "lab_experiment_id": experiment_id,
        "name": name,
        "experiment_datetime": _EXPERIMENT_TIME_NAIVE,
        "replicate": replicate,
        "storage_path": f"lab_images/{experiment_id}/{replicate}.png",
        "image_sha256": _digest(data),
    }


@pytest.fixture
def repos(monkeypatch, tmp_path):
    upload_dir = tmp_path / "uploads" / "images"
    upload_dir.mkdir(parents=True)
    monkeypatch.setattr(settings, "upload_dir", str(upload_dir))
    ingestion = MagicMock()
    ingestion.get_sample_sampling_point_id.return_value = 6
    ingestion.find_or_create_analysis_series.return_value = 22
    ingestion.insert_lab_experiment.return_value = 9
    ingestion.insert_lab_analysis.side_effect = [30, 31, 32]
    ingestion.get_sample_collection_time.return_value = datetime(2026, 7, 14, tzinfo=timezone.utc)
    values = MagicMock()
    values.find_lab_images_by_digest.return_value = []
    monkeypatch.setattr(ingestion_service, "ingestion_repository", ingestion)
    monkeypatch.setattr(ingestion_service, "value_repository", values)
    return ingestion, values, tmp_path / "uploads"


def _ingest(images: list[bytes], *, name: str = "Floc", conn=None) -> dict:
    return ingestion_service.ingest_lab_image(
        conn or MagicMock(),
        name=name,
        experiment_datetime=_EXPERIMENT_TIME,
        sample_id=32,
        parameter_id=16,
        sampling_point_id=6,
        unit_id=11,
        series_name="floc morphology",
        campaign_id=None,
        description=None,
        created_by_person_id=None,
        laboratory_id=None,
        analyst_person_id=None,
        procedure_id=None,
        quality_code=None,
        notes=None,
        images=[(None, data) for data in images],
    )


class TestDictionary:
    def test_lab_identity_copies_are_held_by_composite_foreign_keys(self, schema):
        image = schema["ValueImage"]["table"]
        fks = {fk["name"]: fk for fk in image["foreign_keys"]}
        assert fks["FK_ValueImage_ObservationSource"]["columns"] == ["Observation_ID", "LabAnalysisKey"]
        assert fks["FK_ValueImage_ObservationSource"]["ref_columns"] == ["Observation_ID", "LabAnalysisKey"]
        assert fks["FK_ValueImage_LabAnalysis"]["columns"] == ["LabAnalysis_ID", "AnalysisSeries_ID", "Sample_ID"]

        observation = schema["Observation"]["table"]
        assert any(u["columns"] == ["Observation_ID", "LabAnalysisKey"] for u in observation["unique_constraints"])
        lab_analysis = schema["LabAnalysis"]["table"]
        assert any(
            u["columns"] == ["LabAnalysis_ID", "AnalysisSeries_ID", "Sample_ID"]
            for u in lab_analysis["unique_constraints"]
        )

    def test_rules_are_in_the_generated_ddl(self, schema):
        ddl = render_create_script(schema, "2.11.0", "mssql")
        assert (
            "CREATE UNIQUE INDEX [UQ_ValueImage_LabImage] ON [dbo].[ValueImage] "
            "([AnalysisSeries_ID], [Sample_ID], [ImageSha256]) "
            "WHERE [LabAnalysis_ID] IS NOT NULL AND [ImageSha256] IS NOT NULL;"
        ) in ddl
        assert "[LabAnalysisKey] AS (CAST(ISNULL([LabAnalysis_ID], 0) AS INT)) PERSISTED NOT NULL" in ddl
        assert "CONSTRAINT [CK_ValueImage_LabIdentity] CHECK" in ddl
        assert "CONSTRAINT [CK_ValueImage_Sha256Length] CHECK (DATALENGTH([ImageSha256]) = 32)" in ddl


class TestRepository:
    def test_lab_image_insert_writes_digest_and_lab_identity(self):
        conn = MagicMock()
        conn.cursor.return_value.fetchone.return_value = (400,)
        value_repository.insert_lab_image_value(
            conn,
            lab_analysis_id=55,
            analysis_series_id=22,
            sample_id=32,
            timestamp=datetime(2026, 7, 14, tzinfo=timezone.utc),
            image_width=2,
            image_height=2,
            number_of_channels=3,
            image_format="PNG",
            file_size_bytes=10,
            storage_path="lab_images/9/1.png",
            image_sha256=b"\x01" * 32,
            quality_code=None,
        )
        insert = next(
            c for c in conn.cursor.return_value.execute.call_args_list
            if "INSERT INTO [dbo].[ValueImage]" in c.args[0]
        )
        assert "[ImageSha256], [LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID]" in insert.args[0]
        assert insert.args[1:][7:11] == (b"\x01" * 32, 55, 22, 32)

    def test_sensor_image_insert_writes_digest(self):
        conn = MagicMock()
        conn.cursor.return_value.fetchone.return_value = (400,)
        value_repository.insert_image_value(
            conn,
            channel_id=3,
            timestamp=datetime(2026, 7, 14, tzinfo=timezone.utc),
            image_width=2,
            image_height=2,
            number_of_channels=3,
            image_format="PNG",
            file_size_bytes=10,
            storage_path="images/3/a.png",
            image_sha256=b"\x02" * 32,
            quality_code=None,
        )
        insert = next(
            c for c in conn.cursor.return_value.execute.call_args_list
            if "INSERT INTO [dbo].[ValueImage]" in c.args[0]
        )
        assert b"\x02" * 32 in insert.args[1:]


class TestIngest:
    def test_new_upload_records_each_digest(self, repos):
        _, values, _ = repos
        a, b = _png("blue"), _png("red")
        result = _ingest([a, b])
        assert result["rows_written"] == 2
        written = [c.kwargs for c in values.insert_lab_image_value.call_args_list]
        assert [w["image_sha256"] for w in written] == [_digest(a), _digest(b)]
        assert {(w["analysis_series_id"], w["sample_id"]) for w in written} == {(22, 32)}

    def test_exact_repeat_returns_the_recorded_experiment(self, repos):
        ingestion, values, _ = repos
        a, b = _png("blue"), _png("red")
        values.find_lab_images_by_digest.return_value = [
            _recorded(a, replicate=1),
            _recorded(b, replicate=2),
        ]
        values.count_lab_images.return_value = 2

        result = _ingest([b, a])

        ingestion.insert_lab_experiment.assert_not_called()
        values.insert_lab_image_value.assert_not_called()
        assert result["lab_experiment_id"] == 7
        assert result["rows_written"] == 0
        assert result["storage_paths"] == ["lab_images/7/2.png", "lab_images/7/1.png"]
        assert result["sha256_digests"] == [_digest(b).hex(), _digest(a).hex()]

    def test_partial_overlap_is_a_conflict(self, repos):
        ingestion, values, _ = repos
        a, b = _png("blue"), _png("red")
        values.find_lab_images_by_digest.return_value = [_recorded(a)]
        values.count_lab_images.return_value = 1
        with pytest.raises(ConflictError, match="1 of the 2 images"):
            _ingest([a, b])
        ingestion.insert_lab_experiment.assert_not_called()

    def test_subset_of_a_recorded_experiment_is_a_conflict(self, repos):
        _, values, _ = repos
        a = _png("blue")
        values.find_lab_images_by_digest.return_value = [_recorded(a)]
        values.count_lab_images.return_value = 2
        with pytest.raises(ConflictError):
            _ingest([a])

    def test_same_images_under_another_name_is_a_conflict(self, repos):
        _, values, _ = repos
        a = _png("blue")
        values.find_lab_images_by_digest.return_value = [_recorded(a, name="Other run")]
        values.count_lab_images.return_value = 1
        with pytest.raises(ConflictError):
            _ingest([a])

    def test_same_image_twice_in_one_upload_is_rejected(self, repos):
        ingestion, _, _ = repos
        a = _png("blue")
        with pytest.raises(ValidationError, match="more than once"):
            _ingest([a, a])
        ingestion.find_or_create_analysis_series.assert_not_called()

    def test_failure_leaves_the_transaction_to_the_request_and_removes_written_files(self, repos):
        _, values, uploads = repos
        values.insert_lab_image_value.side_effect = [400, RuntimeError("db down")]
        conn = MagicMock()
        with pytest.raises(RuntimeError):
            _ingest([_png("blue"), _png("red")], conn=conn)
        conn.rollback.assert_not_called()
        conn.commit.assert_not_called()
        assert not [p for p in uploads.rglob("*") if p.is_file()]

    def test_concurrent_duplicate_is_a_conflict(self, repos):
        _, values, uploads = repos
        values.insert_lab_image_value.side_effect = pyodbc.IntegrityError(
            "23000", "Cannot insert duplicate key row with unique index 'UQ_ValueImage_LabImage'."
        )
        with pytest.raises(ConflictError):
            _ingest([_png("blue")])
        assert not [p for p in uploads.rglob("*") if p.is_file()]


def test_replay_answers_200(monkeypatch):
    replay = {"lab_experiment_id": 7, "rows_written": 0, "storage_paths": ["p"], "sha256_digests": ["d"]}
    monkeypatch.setattr(ingestion_service, "ingest_lab_image", lambda *_, **__: replay)
    response = Response(status_code=201)
    ingest_endpoint.ingest_lab_image(
        response=response,
        name="Floc",
        experiment_datetime=_EXPERIMENT_TIME,
        sample_id=32,
        parameter_id=16,
        sampling_point_id=6,
        unit_id=11,
        series_name="floc morphology",
        images=[],
        conn=MagicMock(),
    )
    assert response.status_code == 200
