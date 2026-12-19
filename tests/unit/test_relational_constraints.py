"""Unit tests for Ticket #101 (DAT-09): Relational & temporal constraints.

Covers:
1. Schema YAML + generated DDL + migration/rollback SQL for:
   - Value*.QualityCode FKs -> QualityCode.QualityCode_ID
   - Temporal interval & instantaneous-event CHECK constraints
   - TPT / ValueKind composite FKs & supertype unique constraints
   - Persisted computed discriminator columns excluded from UI forms
2. EventIn / EventPatch / PUT /events/{id} interval and instantaneous validation
3. /ingest/lab, /ingest/lab-image, and insert_lab_analysis Sample/AnalysisSeries
   SamplingPoint_ID and Laboratory_ID consistency
4. LabAnalysis.QualityCode_ID sync on insert_lab_observation & insert_lab_image_value
5. ChannelPortHistory _assert_valid_from_ok guard & POST /channels/{id}/port-history 422
6. delete_channel deleting both Channel and parent Stream rows
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Response, UploadFile
from fastapi.testclient import TestClient
from pydantic import ValidationError

import api.database as database
from api.main import app
from api.v1.endpoints import channels as channels_endpoint
from api.v1.endpoints import events as events_endpoint
from api.v1.endpoints import ingest as ingest_endpoint
from api.v1.errors import ValidationError as DomainValidationError
from api.v1.services import ingestion_service
from api.v1.repositories import (
    channel_repository,
    ingestion_repository,
    value_repository,
)
from api.v1.schemas.channel import ChannelPortHistoryIn
from api.v1.schemas.events import EventIn, EventPatch
from api.v1.schemas.ingestion import (
    LabIngestRequest,
    LabMeasurementItem,
    SampleCreateRequest,
)
from app.components.schema_registry import load_table
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import render_create_script, resolve_dialect
from tools.schema_migrate.validate import validate_schema
from tests.fake_db import fake_connection, recording_cursor

_ROOT = Path(__file__).resolve().parents[2]
_TABLES_DIR = _ROOT / "schema_dictionary" / "tables"
_GEN_SQL = _ROOT / "sql_generation_scripts" / "v2.10.0_create_mssql.sql"
_MIG_FWD = _ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql.sql"
_MIG_RBK = _ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql_rollback.sql"


@pytest.fixture(scope="module")
def schema():
    return load_schema(_TABLES_DIR)


@pytest.fixture(scope="module")
def rendered_ddl(schema):
    return render_create_script(schema, version="2.9.0", platform="mssql")


@pytest.fixture
def mock_conn(monkeypatch):
    conn = MagicMock()
    cursor = recording_cursor()
    conn.cursor.return_value = cursor
    # The real get_db runs, so the request's commit and rollback are observed.
    monkeypatch.setattr(database, "get_connection", lambda *_args, **_kwargs: conn)
    yield conn, cursor


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


# ---------------------------------------------------------------------------
# 1. Schema YAML, Generated SQL & Migration / Rollback assertions
# ---------------------------------------------------------------------------


class TestSchemaDictionaryAndSQL:
    def test_schema_validates_with_no_errors(self, schema):
        assert validate_schema(schema) == []

    @pytest.mark.parametrize(
        "table_name,fk_name",
        [
            ("Value", "FK_Value_QualityCode"),
            ("ValueVector", "FK_ValueVector_QualityCode"),
            ("ValueMatrix", "FK_ValueMatrix_QualityCode"),
            ("ValueImage", "FK_ValueImage_QualityCode"),
        ],
    )
    def test_value_tables_have_quality_code_fk(
        self, schema, rendered_ddl, table_name, fk_name
    ):
        cols = {c["name"]: c for c in schema[table_name]["table"]["columns"]}
        assert cols["QualityCode"]["foreign_key"] == {
            "table": "QualityCode",
            "column": "QualityCode_ID",
        }
        expected_sql = (
            f"ALTER TABLE [dbo].[{table_name}] ADD CONSTRAINT [{fk_name}] "
            "FOREIGN KEY ([QualityCode]) REFERENCES [dbo].[QualityCode] ([QualityCode_ID]);"
        )
        assert expected_sql in rendered_ddl
        assert expected_sql in _GEN_SQL.read_text(encoding="utf-8")

    @pytest.mark.parametrize(
        "table_name,ck_name,expr_fragment",
        [
            ("EquipmentLocationHistory", "CK_EquipmentLocationHistory_ValidRange", "[ValidTo] > [ValidFrom]"),
            ("EquipmentWiringHistory", "CK_EquipmentWiringHistory_ValidRange", "[ValidTo] > [ValidFrom]"),
            ("ChannelPortHistory", "CK_ChannelPortHistory_ValidRange", "[ValidTo] > [ValidFrom]"),
            ("DASLocationHistory", "CK_DASLocationHistory_ValidRange", "[ValidTo] > [ValidFrom]"),
            ("ControlLoopApplication", "CK_ControlLoopApplication_TimeRange", "[EndTime] > [StartTime]"),
            ("Event", "CK_Event_TimeRange", "[EventDateTimeEnd] >= [EventDateTimeStart]"),
            ("Event", "CK_Event_InstantaneousNoEnd", "[IsInstantaneous] = 0 OR [EventDateTimeEnd] IS NULL"),
            ("Annotation", "CK_Annotation_TimeRange", "[EndTime] >= [StartTime]"),
            ("Sample", "CK_Sample_TimeRange", "[SampleDateTimeEnd] >= [SampleDateTimeStart]"),
            ("ProcessingLineage", "CK_ProcessingLineage_TimeRange", "[EndTime] >= [StartTime]"),
            ("SamplingPoint", "CK_SamplingPoint_ValidRange", "[ValidTo] >= [ValidFrom]"),
            ("Campaign", "CK_Campaign_DateRange", "[CampaignEndDateTime] >= [CampaignStartDateTime]"),
        ],
    )
    def test_interval_and_instantaneous_check_constraints(
        self, schema, rendered_ddl, table_name, ck_name, expr_fragment
    ):
        checks = {
            c["name"]: resolve_dialect(c["expression"], "mssql")
            for c in schema[table_name]["table"].get("check_constraints", [])
        }
        assert ck_name in checks
        assert expr_fragment in checks[ck_name]
        assert f"CONSTRAINT [{ck_name}] CHECK" in rendered_ddl
        assert f"CONSTRAINT [{ck_name}] CHECK" in _GEN_SQL.read_text(encoding="utf-8")

    def test_stream_and_observation_unique_kind_constraints(self, schema, rendered_ddl):
        stream_uqs = {
            u["name"]: u["columns"]
            for u in schema["Stream"]["table"].get("unique_constraints", [])
        }
        assert stream_uqs["UQ_Stream_Stream_Kind"] == ["Stream_ID", "StreamKind_ID"]
        assert "CONSTRAINT [UQ_Stream_Stream_Kind] UNIQUE ([Stream_ID], [StreamKind_ID])" in rendered_ddl

        obs_uqs = {
            u["name"]: u["columns"]
            for u in schema["Observation"]["table"].get("unique_constraints", [])
        }
        assert obs_uqs["UQ_Observation_Obs_Kind"] == ["Observation_ID", "ValueKind_ID"]
        assert "CONSTRAINT [UQ_Observation_Obs_Kind] UNIQUE ([Observation_ID], [ValueKind_ID])" in rendered_ddl

    @pytest.mark.parametrize(
        "table_name,col_name,const_val,fk_name,ref_table,ref_cols",
        [
            ("Channel", "StreamKind_ID", "1", "FK_Channel_StreamKind", "Stream", ["Stream_ID", "StreamKind_ID"]),
            ("AnalysisSeries", "StreamKind_ID", "2", "FK_AnalysisSeries_StreamKind", "Stream", ["Stream_ID", "StreamKind_ID"]),
            ("Value", "ValueKind_ID", "1", "FK_Value_ObservationKind", "Observation", ["Observation_ID", "ValueKind_ID"]),
            ("ValueVector", "ValueKind_ID", "2", "FK_ValueVector_ObservationKind", "Observation", ["Observation_ID", "ValueKind_ID"]),
            ("ValueMatrix", "ValueKind_ID", "3", "FK_ValueMatrix_ObservationKind", "Observation", ["Observation_ID", "ValueKind_ID"]),
            ("ValueImage", "ValueKind_ID", "4", "FK_ValueImage_ObservationKind", "Observation", ["Observation_ID", "ValueKind_ID"]),
        ],
    )
    def test_tpt_and_value_kind_computed_columns_and_composite_fks(
        self, schema, rendered_ddl, table_name, col_name, const_val, fk_name, ref_table, ref_cols
    ):
        tbl = schema[table_name]["table"]
        cols = {c["name"]: c for c in tbl["columns"]}
        col = cols[col_name]
        assert col["computed"] == const_val
        assert col["persisted"] is True
        assert col["nullable"] is False

        fks = {f["name"]: f for f in tbl.get("foreign_keys", [])}
        assert fk_name in fks
        assert fks[fk_name]["ref_table"] == ref_table
        assert fks[fk_name]["ref_columns"] == ref_cols

        assert f"[{col_name}] AS (CAST({const_val} AS INT)) PERSISTED NOT NULL" in rendered_ddl
        assert f"CONSTRAINT [{fk_name}] FOREIGN KEY" in rendered_ddl
        assert f"CONSTRAINT [{fk_name}] FOREIGN KEY" in _GEN_SQL.read_text(encoding="utf-8")

        # Excluded from UI form metadata via is_computed
        meta = load_table(table_name)
        form_names = {c.name for c in meta.form_columns()}
        assert col_name not in form_names

    def test_v29_migration_and_rollback_include_all_dat09_objects(self):
        fwd = _MIG_FWD.read_text(encoding="utf-8")
        rbk = _MIG_RBK.read_text(encoding="utf-8")
        for ident in (
            "UQ_Stream_Stream_Kind",
            "UQ_Observation_Obs_Kind",
            "FK_Value_QualityCode",
            "FK_ValueVector_QualityCode",
            "FK_ValueMatrix_QualityCode",
            "FK_ValueImage_QualityCode",
            "FK_Channel_StreamKind",
            "FK_AnalysisSeries_StreamKind",
            "FK_Value_ObservationKind",
            "FK_ValueVector_ObservationKind",
            "FK_ValueMatrix_ObservationKind",
            "FK_ValueImage_ObservationKind",
            "CK_EquipmentLocationHistory_ValidRange",
            "CK_EquipmentWiringHistory_ValidRange",
            "CK_ChannelPortHistory_ValidRange",
            "CK_DASLocationHistory_ValidRange",
            "CK_ControlLoopApplication_TimeRange",
            "CK_Event_TimeRange",
            "CK_Event_InstantaneousNoEnd",
            "CK_Annotation_TimeRange",
            "CK_Sample_TimeRange",
            "CK_ProcessingLineage_TimeRange",
            "CK_SamplingPoint_ValidRange",
            "CK_Campaign_DateRange",
        ):
            assert ident in fwd, f"{ident} missing from forward migration"
            assert ident in rbk, f"{ident} missing from rollback migration"


# ---------------------------------------------------------------------------
# 2. EventIn / EventPatch / PUT /events/{id} interval validation
# ---------------------------------------------------------------------------


class TestEventValidation:
    def test_event_in_rejects_inverted_interval(self):
        start = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        end = start - timedelta(minutes=1)
        with pytest.raises(ValidationError, match="end_datetime"):
            EventIn(
                event_kind_id=1,
                start_datetime=start,
                end_datetime=end,
                site_id=1,
            )

    def test_event_in_rejects_instantaneous_with_end_datetime(self):
        start = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        with pytest.raises(ValidationError, match="is_instantaneous"):
            EventIn(
                event_kind_id=1,
                is_instantaneous=True,
                start_datetime=start,
                end_datetime=start,
                site_id=1,
            )

    def test_event_in_allows_equal_bounds_and_instantaneous_without_end(self):
        start = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        evt_span = EventIn(
            event_kind_id=1,
            is_instantaneous=False,
            start_datetime=start,
            end_datetime=start,
            site_id=1,
        )
        assert evt_span.end_datetime == start

        evt_inst = EventIn(
            event_kind_id=1,
            is_instantaneous=True,
            start_datetime=start,
            end_datetime=None,
            site_id=1,
        )
        assert evt_inst.is_instantaneous is True

    def test_event_patch_rejects_inverted_and_instantaneous_with_end(self):
        start = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        with pytest.raises(ValidationError, match="end_datetime"):
            EventPatch(start_datetime=start, end_datetime=start - timedelta(seconds=1))
        with pytest.raises(ValidationError, match="is_instantaneous"):
            EventPatch(is_instantaneous=True, end_datetime=start)

    def test_update_event_rejects_partial_patch_violating_merged_bounds(self, monkeypatch):
        start = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        current = {
            "event_id": 10,
            "event_kind_id": 1,
            "event_kind_name": "Calibration",
            "is_instantaneous": False,
            "start_datetime": start,
            "end_datetime": start + timedelta(hours=1),
            "performed_by_person_id": None,
            "recorded_by_person_id": None,
            "notes": None,
            "channel_id": None,
            "equipment_id": None,
            "signal_interface_id": None,
            "data_acquisition_system_id": None,
            "sampling_point_id": None,
            "process_unit_id": None,
            "site_id": 1,
            "campaign_id": None,
        }
        repo = MagicMock()
        repo.get_event_by_id.return_value = current
        monkeypatch.setattr(events_endpoint, "event_repository", repo)

        with pytest.raises(HTTPException) as exc1:
            events_endpoint.update_event(
                10,
                EventPatch(end_datetime=start - timedelta(minutes=5)),
                conn=MagicMock(),
            )
        assert exc1.value.status_code == 422

        with pytest.raises(HTTPException) as exc2:
            events_endpoint.update_event(
                10,
                EventPatch(is_instantaneous=True),
                conn=MagicMock(),
            )
        assert exc2.value.status_code == 422
        repo.update_event.assert_not_called()

    def test_post_events_http_422_on_inverted_interval_and_instantaneous_end(self, client, mock_conn):
        r1 = client.post(
            "/api/v1/events",
            json={
                "event_kind_id": 1,
                "start_datetime": "2026-06-01T12:00:00Z",
                "end_datetime": "2026-06-01T11:00:00Z",
                "site_id": 1,
            },
        )
        assert r1.status_code == 422

        r2 = client.post(
            "/api/v1/events",
            json={
                "event_kind_id": 1,
                "is_instantaneous": True,
                "start_datetime": "2026-06-01T12:00:00Z",
                "end_datetime": "2026-06-01T12:00:00Z",
                "site_id": 1,
            },
        )
        assert r2.status_code == 422


# ---------------------------------------------------------------------------
# 3. Sample / AnalysisSeries SamplingPoint_ID & Laboratory_ID consistency
# ---------------------------------------------------------------------------


class TestLabBindingConsistency:
    def test_ingest_lab_rejects_mismatched_new_sample_sampling_point(self, monkeypatch):
        repo = MagicMock()
        monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
        monkeypatch.setattr(
            ingestion_service.channel_repository,
            "is_valid_parameter_unit",
            lambda conn, pid, uid: True,
        )

        req = LabIngestRequest(
            name="Mismatch run",
            experiment_datetime=datetime(2026, 5, 20, tzinfo=timezone.utc),
            samples=[
                SampleCreateRequest(
                    sampling_point_id=1,
                    sample_datetime_start=datetime(2026, 5, 19, tzinfo=timezone.utc),
                )
            ],
            measurements=[
                LabMeasurementItem(
                    parameter_id=1,
                    sampling_point_id=2,
                    unit_id=1,
                    series_name="TSS",
                    sample_index=0,
                    value=10.0,
                )
            ],
        )

        with pytest.raises(DomainValidationError) as exc:
            ingest_endpoint.ingest_lab(req, conn=MagicMock())
        assert "SamplingPoint_ID" in str(exc.value)
        repo.insert_samples.assert_not_called()
        repo.insert_lab_experiment.assert_not_called()

    def test_ingest_lab_rejects_mismatched_existing_sample_sampling_point(self, monkeypatch):
        repo = MagicMock()
        repo.get_sample_sampling_point_id.return_value = 99
        monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)
        monkeypatch.setattr(
            ingestion_service.channel_repository,
            "is_valid_parameter_unit",
            lambda conn, pid, uid: True,
        )

        req = LabIngestRequest(
            name="Mismatch existing sample",
            experiment_datetime=datetime(2026, 5, 20, tzinfo=timezone.utc),
            measurements=[
                LabMeasurementItem(
                    parameter_id=1,
                    sampling_point_id=2,
                    unit_id=1,
                    series_name="TSS",
                    sample_id=7,
                    value=10.0,
                )
            ],
        )

        with pytest.raises(DomainValidationError):
            ingest_endpoint.ingest_lab(req, conn=MagicMock())
        repo.insert_lab_experiment.assert_not_called()

    def test_ingest_lab_image_rejects_mismatched_sample_sampling_point(self, monkeypatch):
        repo = MagicMock()
        repo.get_sample_sampling_point_id.return_value = 10
        monkeypatch.setattr(ingestion_service, "ingestion_repository", repo)

        upload = UploadFile(filename="floc.png", file=io.BytesIO(b"\x89PNG"))
        with pytest.raises(DomainValidationError):
            ingest_endpoint.ingest_lab_image(
                response=Response(),
                name="Floc",
                experiment_datetime="2026-07-14T16:00:00",
                sample_id=32,
                parameter_id=16,
                sampling_point_id=6,
                unit_id=11,
                series_name="floc morphology",
                images=[upload],
                conn=MagicMock(),
            )
        repo.insert_lab_experiment.assert_not_called()

    def test_insert_lab_analysis_rejects_sampling_point_mismatch(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.return_value = (1, 42, 2, None)

        with pytest.raises(ValueError, match="SamplingPoint_ID"):
            ingestion_repository.insert_lab_analysis(
                conn,
                lab_experiment_id=11,
                analysis_series_id=42,
                sample_id=7,
            )
        conn.commit.assert_not_called()

    def test_insert_lab_analysis_rejects_laboratory_mismatch(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.return_value = (1, 42, 1, 5)

        with pytest.raises(ValueError, match="Laboratory_ID"):
            ingestion_repository.insert_lab_analysis(
                conn,
                lab_experiment_id=11,
                analysis_series_id=42,
                sample_id=7,
                laboratory_id=9,
            )
        conn.commit.assert_not_called()

    def test_insert_lab_analysis_derives_laboratory_from_series_when_omitted(self):
        conn = fake_connection()
        cursor = conn.cursor.return_value
        cursor.fetchone.side_effect = [(None, 42, None, 5), (77,)]

        la_id = ingestion_repository.insert_lab_analysis(
            conn,
            lab_experiment_id=11,
            analysis_series_id=42,
            sample_id=7,
            laboratory_id=None,
        )
        assert la_id == 77
        insert_call = cursor.execute.call_args_list[1]
        assert 5 in insert_call.args[1:]


# ---------------------------------------------------------------------------
# 4. LabAnalysis.QualityCode_ID sync
# ---------------------------------------------------------------------------


class TestQualityCodeSync:
    def test_insert_lab_observation_syncs_lab_analysis_quality_code(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.return_value = (300,)

        ingestion_repository.insert_lab_observation(
            conn,
            lab_analysis_id=55,
            analysis_series_id=42,
            timestamp=datetime(2026, 5, 20, tzinfo=timezone.utc),
            value_kind_id=1,
            value=12.3,
            quality_code=2,
        )

        statements = [c.args[0] for c in cursor.execute.call_args_list]
        assert any("UPDATE [dbo].[LabAnalysis]" in s and "[QualityCode_ID]" in s for s in statements)
        update_call = next(
            c for c in cursor.execute.call_args_list if "UPDATE [dbo].[LabAnalysis]" in c.args[0]
        )
        assert update_call.args[1:] == (2, 55, 2)

    def test_insert_lab_image_value_syncs_lab_analysis_quality_code(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.fetchone.return_value = (400,)

        value_repository.insert_lab_image_value(
            conn,
            lab_analysis_id=55,
            analysis_series_id=42,
            sample_id=7,
            timestamp=datetime(2026, 5, 20, tzinfo=timezone.utc),
            image_width=100,
            image_height=100,
            number_of_channels=3,
            image_format="PNG",
            file_size_bytes=1024,
            storage_path="lab_images/1/img.png",
            image_sha256=bytes(32),
            quality_code=3,
        )

        update_call = next(
            c for c in cursor.execute.call_args_list if "UPDATE [dbo].[LabAnalysis]" in c.args[0]
        )
        assert update_call.args[1:] == (3, 55, 3)


# ---------------------------------------------------------------------------
# 5. ChannelPortHistory interval guard
# ---------------------------------------------------------------------------


class TestChannelPortHistoryGuard:
    def test_set_channel_active_port_rejects_inverted_valid_from(self, monkeypatch):
        cursor = recording_cursor()
        # Active row exists on port 5; caller switches to port 7 at backdated time
        cursor.fetchone.side_effect = [
            (10, 5),
            (datetime(2026, 6, 1), None),
        ]
        with pytest.raises(ValueError, match="overlap or invert"):
            channel_repository.set_channel_active_port(
                cursor,
                channel_id=1,
                port_id=7,
                valid_from="2026-05-01T00:00:00Z",
            )
        # Only the active-row SELECT and the _assert_valid_from_ok SELECT ran — no UPDATE/INSERT
        stmts = " ".join(c.args[0] for c in cursor.execute.call_args_list)
        assert "UPDATE [dbo].[ChannelPortHistory]" not in stmts
        assert "INSERT INTO [dbo].[ChannelPortHistory]" not in stmts

    def test_open_channel_port_history_endpoint_maps_value_error_to_422(self, monkeypatch):
        conn = MagicMock()
        monkeypatch.setattr(
            channels_endpoint.channel_repository,
            "set_channel_active_port",
            MagicMock(side_effect=ValueError("valid_from conflicts with ChannelPortHistory")),
        )
        with pytest.raises(HTTPException) as exc:
            channels_endpoint.open_channel_port_history(
                channel_id=1,
                body=ChannelPortHistoryIn(
                    signal_interface_port_id=7,
                    valid_from="2026-05-01T00:00:00Z",
                ),
                conn=conn,
            )
        assert exc.value.status_code == 422
        conn.commit.assert_not_called()


# ---------------------------------------------------------------------------
# 6. delete_channel deletes both Channel and parent Stream
# ---------------------------------------------------------------------------


class TestDeleteChannelCleansUpStream:
    def test_delete_channel_deletes_channel_then_stream(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.rowcount = 1

        ok = channel_repository.delete_channel(conn, 20)
        assert ok is True
        stmts = [c.args[0] for c in cursor.execute.call_args_list]
        assert stmts == [
            "DELETE FROM [dbo].[Channel] WHERE [Stream_ID]=?",
            "DELETE FROM [dbo].[Stream] WHERE [Stream_ID]=?",
        ]
        assert cursor.execute.call_args_list[0].args[1] == 20
        assert cursor.execute.call_args_list[1].args[1] == 20
        conn.commit.assert_not_called()

    def test_delete_channel_not_found_does_not_delete_stream(self):
        conn = MagicMock()
        cursor = conn.cursor.return_value
        cursor.rowcount = 0

        ok = channel_repository.delete_channel(conn, 999)
        assert ok is False
        stmts = [c.args[0] for c in cursor.execute.call_args_list]
        assert stmts == ["DELETE FROM [dbo].[Channel] WHERE [Stream_ID]=?"]
        conn.commit.assert_not_called()
