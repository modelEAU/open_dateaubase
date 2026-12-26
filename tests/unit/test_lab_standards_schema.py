"""Lab standards and in-situ references: schema, joins and API round trip.

A standard (synthetic, master, derived, blank) has no sampling point, so
``Sample.SamplingPoint_ID`` and ``AnalysisSeries.SamplingPoint_ID`` are
nullable; a CHECK keeps the NULL to those kinds. A purchased standard is told
apart by its lot (``Sample.Identifier``), and a measurement records the
instrument that made it (``LabAnalysis.Equipment_ID``).
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from api.v1.endpoints import ingest as ingest_module
from api.v1.services import ingestion_service
from api.v1.repositories import ingestion_repository
from api.v1.schemas.ingestion import (
    AnalysisSeriesCreateRequest,
    AnalysisSeriesLookupItem,
    LabIngestRequest,
    LabMeasurementItem,
    SampleCreateRequest,
)
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import render_create_script, render_seed_script, resolve_dialect
from tests.fake_db import fake_connection

_TABLES_DIR = Path(__file__).parent.parent.parent / "schema_dictionary" / "tables"
_WHEN = datetime(2026, 1, 5, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def schema():
    return load_schema(_TABLES_DIR)


@pytest.fixture(scope="module")
def ddl(schema):
    return render_create_script(schema, "2.7.0", "mssql")


def _col(schema, table: str, name: str) -> dict:
    return {c["name"]: c for c in schema[table]["table"]["columns"]}[name]


class TestDictionary:
    def test_sample_sampling_point_is_nullable(self, schema):
        assert _col(schema, "Sample", "SamplingPoint_ID")["nullable"] is True

    def test_analysis_series_sampling_point_is_nullable(self, schema):
        assert _col(schema, "AnalysisSeries", "SamplingPoint_ID")["nullable"] is True

    def test_null_sampling_point_is_described(self, schema):
        for table in ("Sample", "AnalysisSeries"):
            assert "NULL" in _col(schema, table, "SamplingPoint_ID")["description"]

    def test_sample_identifier_is_optional_text(self, schema):
        col = _col(schema, "Sample", "Identifier")
        assert col["logical_type"] == "string"
        assert col["nullable"] is True
        assert col["max_length"] == 100

    def test_identifier_is_part_of_sample_identity(self, schema):
        uqs = {
            u["name"]: u["columns"]
            for u in schema["Sample"]["table"]["unique_constraints"]
        }
        assert "Identifier" in uqs["UQ_Sample_Identity"]

    def test_lab_analysis_equipment_is_a_nullable_fk(self, schema):
        col = _col(schema, "LabAnalysis", "Equipment_ID")
        assert col["nullable"] is True
        assert col["foreign_key"] == {"table": "Equipment", "column": "Equipment_ID"}

    def test_in_situ_collection_kind_is_seeded(self, schema):
        seed = schema["SampleCollectionKind"]["table"]["seed_data"]
        rows = [r for r in seed if r["Name"] == "In situ"]
        assert len(rows) == 1
        assert "measured in place" in rows[0]["Description"].lower()
        ids = [r["SampleCollectionKind_ID"] for r in seed]
        assert len(ids) == len(set(ids))


class TestSamplingPointRule:
    @pytest.fixture
    def expression(self, schema) -> str:
        cks = {
            c["name"]: resolve_dialect(c["expression"], "mssql")
            for c in schema["Sample"]["table"].get("check_constraints", [])
        }
        assert "CK_Sample_KindOrSamplingPoint" in cks
        return cks["CK_Sample_KindOrSamplingPoint"]

    def test_rule_is_in_generated_ddl(self, ddl):
        assert "CK_Sample_KindOrSamplingPoint" in ddl
        assert (
            "FOREIGN KEY ([SampleKind_ID], [HasSamplingPoint]) "
            "REFERENCES [dbo].[SampleKindSamplingPoint] ([SampleKind_ID], [HasSamplingPoint])"
        ) in ddl

    def test_in_situ_seed_row_is_in_generated_seed(self, schema):
        assert "In situ" in render_seed_script(schema, "2.7.0", "mssql")

    def test_a_field_sample_needs_a_point_and_a_laboratory_standard_has_none(self, schema):
        kinds = {r["SampleKind_ID"]: r["Name"] for r in schema["SampleKind"]["table"]["seed_data"]}
        allowed: dict[str, set[int]] = {}
        for row in schema["SampleKindSamplingPoint"]["table"]["seed_data"]:
            allowed.setdefault(kinds[row["SampleKind_ID"]], set()).add(row["HasSamplingPoint"])
        assert allowed["Field"] == {1}
        for lab_kind in ("Synthetic", "Master Standard", "Derived Standard"):
            assert allowed[lab_kind] == {0}
        assert allowed["Blank"] == {0, 1}

    def test_every_sample_kind_has_a_rule(self, schema):
        kinds = {r["SampleKind_ID"] for r in schema["SampleKind"]["table"]["seed_data"]}
        ruled = {r["SampleKind_ID"] for r in schema["SampleKindSamplingPoint"]["table"]["seed_data"]}
        assert kinds == ruled

    @pytest.mark.parametrize(
        ("point", "kind", "accepted"),
        [
            (1, 1, True),
            (1, None, True),
            (None, 1, True),
            (None, None, False),
        ],
    )
    def test_a_sample_says_where_it_comes_from(self, expression, point, kind, accepted):
        """A CHECK rejects only FALSE, so the expression must never be UNKNOWN."""
        db = sqlite3.connect(":memory:")
        value = db.execute(
            f"SELECT {expression} FROM "
            "(SELECT ? AS SamplingPoint_ID, ? AS SampleKind_ID)",
            (point, kind),
        ).fetchone()[0]
        assert value is not None, "expression is UNKNOWN, so the CHECK would pass"
        assert bool(value) is accepted


class TestApiSchemas:
    def test_sample_request_needs_no_sampling_point(self):
        req = SampleCreateRequest(
            sample_datetime_start=_WHEN, sample_kind_id=3, identifier="LOT-2291"
        )
        assert req.sampling_point_id is None
        assert req.identifier == "LOT-2291"

    def test_series_request_needs_no_sampling_point(self):
        req = AnalysisSeriesCreateRequest(name="NH4 standards", parameter_id=1, unit_id=2)
        assert req.sampling_point_id is None

    def test_lookup_item_allows_a_series_without_location(self):
        item = AnalysisSeriesLookupItem(
            analysis_series_id=1,
            name="NH4 standards",
            parameter_id=1,
            parameter_name="NH4",
            sampling_point_id=None,
            sampling_point_label=None,
            unit_id=2,
            unit_name="mg/L",
            value_kind_id=1,
        )
        assert item.sampling_point_label is None

    def test_measurement_carries_the_instrument(self):
        item = LabMeasurementItem(
            parameter_id=1,
            unit_id=2,
            series_name="NH4 standards",
            sample_id=1,
            value=100.0,
            equipment_id=9,
        )
        assert item.sampling_point_id is None
        assert item.equipment_id == 9


class TestMasterStandardRoundTrip:
    def test_certificate_analysis_is_stored_without_a_sampling_point(self, monkeypatch):
        repo = MagicMock()
        repo.insert_samples.return_value = [70]
        repo.insert_lab_experiment.return_value = 11
        repo.find_or_create_analysis_series.return_value = 42
        repo.LabResult = ingestion_repository.LabResult
        repo.insert_lab_results.return_value = 1
        monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
        monkeypatch.setattr(ingestion_service.channel_repository, "get_parameter_units", lambda conn: {(1, 2)})

        data = LabIngestRequest(
            name="Standards received",
            experiment_datetime=_WHEN,
            samples=[
                SampleCreateRequest(
                    sample_datetime_start=_WHEN,
                    sample_kind_id=3,
                    identifier="LOT-2291",
                )
            ],
            measurements=[
                LabMeasurementItem(
                    parameter_id=1,
                    unit_id=2,
                    series_name="NH4 standards",
                    sample_index=0,
                    value=100.0,
                    procedure_id=5,
                    equipment_id=9,
                )
            ],
        )
        ingest_module.ingest_lab(data, conn=MagicMock())

        (_, stored), _ = repo.insert_samples.call_args
        assert stored[0]["sampling_point_id"] is None
        assert stored[0]["identifier"] == "LOT-2291"
        _, series = repo.find_or_create_analysis_series.call_args
        assert series["sampling_point_id"] is None
        [result] = repo.insert_lab_results.call_args.kwargs["results"]
        assert result.sample_id == 70
        assert result.equipment_id == 9
        assert result.procedure_id == 5

    def test_create_sample_endpoint_passes_identifier(self, monkeypatch):
        repo = MagicMock()
        repo.insert_sample.return_value = 3
        monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
        ingest_module.create_sample(
            SampleCreateRequest(
                sample_datetime_start=_WHEN, sample_kind_id=3, identifier="LOT-1"
            ),
            conn=MagicMock(),
        )
        _, kwargs = repo.insert_sample.call_args
        assert kwargs["sampling_point_id"] is None
        assert kwargs["identifier"] == "LOT-1"


def _capture_sql(call) -> str:
    conn = fake_connection()
    cursor = conn.cursor.return_value
    cursor.fetchall.return_value = []
    cursor.fetchone.return_value = (1,) * 12
    call(conn)
    return " ".join(str(c.args[0]) for c in cursor.execute.call_args_list)


class TestRepositorySql:
    @pytest.mark.parametrize(
        "call",
        [
            lambda c: ingestion_repository.list_analysis_series_lookup(c),
            lambda c: ingestion_repository.get_analysis_series_by_id(c, 1),
            lambda c: ingestion_repository.get_lab_experiment_series(c, 1),
            lambda c: ingestion_repository.get_template_series(c, 1),
        ],
    )
    def test_series_listings_keep_series_without_a_sampling_point(self, call):
        sql = _capture_sql(call)
        assert re.search(r"LEFT JOIN \[dbo\]\.\[SamplingPoint\]", sql)
        assert not re.search(r"(?<!LEFT )JOIN \[dbo\]\.\[SamplingPoint\]", sql)

    def test_series_lookup_matches_a_null_sampling_point(self):
        sql = _capture_sql(
            lambda c: ingestion_repository.find_or_create_analysis_series(
                c,
                parameter_id=1,
                sampling_point_id=None,
                value_kind_id=1,
                unit_id=1,
                name="x",
            )
        )
        assert "[SamplingPoint_ID] IS NULL" in sql

    def test_insert_sample_writes_identifier(self):
        sql = _capture_sql(
            lambda c: ingestion_repository.insert_sample(
                c,
                sampling_point_id=None,
                sampled_by_person_id=None,
                campaign_id=None,
                sample_datetime_start=datetime(2026, 1, 5),
                sample_datetime_end=None,
                description=None,
                identifier="LOT-1",
            )
        )
        assert "[Identifier]" in sql

    def test_insert_lab_analysis_writes_equipment(self):
        sql = _capture_sql(
            lambda c: ingestion_repository.insert_lab_analysis(
                c,
                lab_experiment_id=1,
                analysis_series_id=1,
                sample_id=1,
                equipment_id=9,
            )
        )
        assert "[Equipment_ID]" in sql
