"""Unit tests for Issue #89 (DAT-01): Channel.Unit_ID immutability,
ParameterHasUnit validation, ConflictError on ingest mismatch, and audit script.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import _CONSTRAINT_MEANINGS, app
from api.v1.errors import ConflictError
from api.v1.repositories import channel_repository, ingestion_repository
from api.v1.schemas.channel import ChannelIn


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


class TestChannelSchemaAndRepository:
    def test_channel_in_accepts_unit_id(self):
        body = ChannelIn(signal_interface_id=1, tag_name="T1", parameter_id=9, unit_id=2)
        assert body.unit_id == 2
        assert ChannelIn().unit_id is None

    def test_update_channel_never_writes_unit_id(self):
        conn = MagicMock()
        cursor = MagicMock()
        # First execute is UPDATE, second is get_channel_by_id SELECT
        cursor.fetchone.return_value = (
            10, 1, "SI", "T1-new", None, None, None, None, 1, "Value",
            9, "Turbidity", 1, "Sensor", None, 1, "Scalar", 2, "NTU", None, None, "T1-new",
        )
        conn.cursor.return_value = cursor

        result = channel_repository.update_channel(
            conn,
            10,
            {
                "signal_interface_id": 1,
                "tag_name": "T1-new",
                "parameter_id": 9,
                "unit_id": 999,  # must be ignored!
            },
        )

        update_sql = cursor.execute.call_args_list[0].args[0]
        update_params = cursor.execute.call_args_list[0].args[1:]
        assert "[Unit_ID]" not in update_sql
        assert 999 not in update_params
        assert result is not None
        assert result["unit_id"] == 2

    def test_is_valid_parameter_unit_true_and_false(self):
        conn = MagicMock()
        cursor = MagicMock()
        conn.cursor.return_value = cursor

        cursor.fetchone.return_value = (1,)
        assert channel_repository.is_valid_parameter_unit(conn, 9, 2) is True
        sql = cursor.execute.call_args.args[0]
        assert "ParameterHasUnit" in sql

        cursor.fetchone.return_value = None
        assert channel_repository.is_valid_parameter_unit(conn, 9, 1) is False


class TestChannelEndpointsUnitIntegrity:
    def test_put_channel_preserves_unit_id_even_if_omitted_or_changed(self, client, mock_conn):
        preserved = {
            "channel_id": 10,
            "signal_interface_id": 1,
            "signal_interface_name": "SI",
            "signal_interface_port_id": None,
            "signal_interface_port_identifier": None,
            "tag_name": "T1-edited",
            "display_name": "T1-edited",
            "parent_channel_id": None,
            "parent_channel_tag_name": None,
            "channel_kind_id": 1,
            "channel_kind_name": "Value",
            "parameter_id": 9,
            "parameter_name": "Turbidity",
            "data_provenance_kind_id": 1,
            "data_provenance_kind_name": "Sensor",
            "produced_by_step_id": None,
            "value_kind_id": 1,
            "value_kind_name": "Scalar",
            "unit_id": 2,
            "unit_name": "NTU",
            "equipment_id": None,
            "equipment_identifier": None,
        }
        _, cursor = mock_conn
        cursor.fetchone.return_value = (
            10, 1, "SI", "T1-edited", None, None, None, None, 1, "Value",
            9, "Turbidity", 1, "Sensor", None, 1, "Scalar", 2, "NTU", None, None, "T1-edited",
        )
        with patch("api.v1.dependencies.owner_or_admin", return_value=lambda: None):
            resp = client.put(
                "/api/v1/channels/10",
                json={"signal_interface_id": 1, "tag_name": "T1-edited", "parameter_id": 9, "unit_id": 1},
            )
        assert resp.status_code == 200
        assert resp.json()["unit_id"] == preserved["unit_id"]
        update_sql = cursor.execute.call_args_list[0].args[0]
        assert "[Unit_ID]" not in update_sql

    def test_post_channel_rejects_invalid_parameter_unit_with_422(self, client, mock_conn):
        with (
            patch("api.v1.endpoints.channels.channel_repository.is_valid_parameter_unit", return_value=False),
            patch("api.v1.endpoints.channels.channel_repository.insert_channel") as mock_insert,
        ):
            resp = client.post(
                "/api/v1/channels",
                json={"signal_interface_id": 1, "tag_name": "T1", "parameter_id": 9, "unit_id": 1},
            )
        assert resp.status_code == 422
        assert "ParameterHasUnit" in resp.json()["detail"]
        mock_insert.assert_not_called()

    @pytest.mark.parametrize(
        "extra",
        [
            {"value_kind_id": 4},  # Image stream exempt
            {"channel_kind_id": 2},  # Status channel exempt
            {"channel_kind_id": 3},  # Alarm channel exempt
        ],
    )
    def test_post_channel_exempts_image_status_alarm(self, client, mock_conn, extra):
        fake_out = {
            "channel_id": 11,
            "signal_interface_id": 1,
            "signal_interface_name": "SI",
            "signal_interface_port_id": None,
            "signal_interface_port_identifier": None,
            "tag_name": "T1",
            "display_name": "T1",
            "parent_channel_id": None,
            "parent_channel_tag_name": None,
            "channel_kind_id": extra.get("channel_kind_id", 1),
            "channel_kind_name": "Status",
            "parameter_id": 9,
            "parameter_name": "Turbidity",
            "data_provenance_kind_id": None,
            "data_provenance_kind_name": None,
            "produced_by_step_id": None,
            "value_kind_id": extra.get("value_kind_id", 1),
            "value_kind_name": "Scalar",
            "unit_id": 11,
            "unit_name": "-",
            "equipment_id": None,
            "equipment_identifier": None,
        }
        with (
            patch("api.v1.endpoints.channels.channel_repository.is_valid_parameter_unit", return_value=False) as mock_check,
            patch("api.v1.endpoints.channels.channel_repository.insert_channel", return_value=fake_out),
        ):
            resp = client.post(
                "/api/v1/channels",
                json={"signal_interface_id": 1, "tag_name": "T1", "parameter_id": 9, "unit_id": 11, **extra},
            )
        assert resp.status_code == 201
        mock_check.assert_not_called()

    def test_provision_channel_rejects_invalid_parameter_unit_with_422(self, client, mock_conn):
        with (
            patch("api.v1.endpoints.channels.signal_interface_repository.find_parameter_by_name", return_value=9),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_unit_by_name", return_value=1),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_channel_kind_by_name", return_value=1),
            patch("api.v1.endpoints.channels.channel_repository.find_channel_by_signal_interface_tag", return_value=None),
            patch("api.v1.endpoints.channels.channel_repository.is_valid_parameter_unit", return_value=False),
            patch("api.v1.endpoints.channels.channel_repository.insert_channel") as mock_insert,
        ):
            resp = client.post(
                "/api/v1/channels/provision",
                json={
                    "signal_interface_id": 1,
                    "tag_name": "Turb-bad",
                    "parameter_name": "Turbidity",
                    "unit_name": "mg/L",
                },
            )
        assert resp.status_code == 422
        mock_insert.assert_not_called()


    def test_post_measurement_channel_without_unit_is_422(self, client, mock_conn):
        with patch("api.v1.endpoints.channels.channel_repository.insert_channel") as mock_insert:
            resp = client.post(
                "/api/v1/channels",
                json={"signal_interface_id": 1, "tag_name": "T1", "parameter_id": 9},
            )
        assert resp.status_code == 422
        assert "needs a unit" in resp.json()["detail"]
        mock_insert.assert_not_called()

    def test_provision_measurement_channel_without_unit_is_422(self, client, mock_conn):
        with (
            patch("api.v1.endpoints.channels.signal_interface_repository.find_parameter_by_name", return_value=9),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_channel_kind_by_name", return_value=1),
            patch("api.v1.endpoints.channels.channel_repository.find_channel_by_signal_interface_tag", return_value=None),
            patch("api.v1.endpoints.channels.channel_repository.insert_channel") as mock_insert,
        ):
            resp = client.post(
                "/api/v1/channels/provision",
                json={"signal_interface_id": 1, "tag_name": "Turb", "parameter_name": "Turbidity"},
            )
        assert resp.status_code == 422
        mock_insert.assert_not_called()

    def test_resolve_create_missing_without_unit_is_422(self, client, mock_conn):
        with (
            patch("api.v1.endpoints.channels.signal_interface_repository.find_signal_interface_by_name", return_value=1),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_parameter_by_name", return_value=9),
            patch("api.v1.endpoints.channels.channel_repository.find_channel_by_signal_interface_tag", return_value=None),
            patch("api.v1.endpoints.channels.channel_repository.find_or_create_channel") as mock_create,
        ):
            resp = client.post(
                "/api/v1/channels/resolve",
                json={
                    "signal_interface_name": "SI",
                    "tag_name": "Turb",
                    "parameter_name": "Turbidity",
                    "create_missing": True,
                },
            )
        assert resp.status_code == 422
        mock_create.assert_not_called()

    def test_resolve_create_missing_stores_the_unit(self, client, mock_conn):
        with (
            patch("api.v1.endpoints.channels.signal_interface_repository.find_signal_interface_by_name", return_value=1),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_parameter_by_name", return_value=9),
            patch("api.v1.endpoints.channels.signal_interface_repository.find_unit_by_name", return_value=5),
            patch("api.v1.endpoints.channels.channel_repository.find_channel_by_signal_interface_tag", return_value=None),
            patch("api.v1.endpoints.channels.channel_repository.is_valid_parameter_unit", return_value=True),
            patch(
                "api.v1.endpoints.channels.channel_repository.find_or_create_channel",
                return_value={"channel_id": 42},
            ) as mock_create,
        ):
            resp = client.post(
                "/api/v1/channels/resolve",
                json={
                    "signal_interface_name": "SI",
                    "tag_name": "Turb",
                    "parameter_name": "Turbidity",
                    "unit_name": "NTU",
                    "create_missing": True,
                },
            )
        assert resp.status_code == 200, resp.text
        assert resp.json()["channel_id"] == 42
        assert mock_create.call_args.kwargs["unit_id"] == 5


class TestRepositoryConflictDetection:
    def test_sensor_metadata_raises_conflict_on_unit_mismatch(self):
        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchone.return_value = (42, 2, 1)  # stored Unit_ID=2, ValueKind_ID=1
        conn.cursor.return_value = cursor

        with pytest.raises(ConflictError, match="Unit mismatch"):
            ingestion_repository.find_or_create_sensor_metadata(
                conn,
                signal_interface_id=1,
                tag_name="T1",
                parameter_id=9,
                unit_id=1,  # mismatch
                data_provenance_id=1,
                value_kind_id=1,
            )

    def test_sensor_metadata_raises_conflict_when_stored_unit_is_null(self):
        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchone.return_value = (42, None, 1)
        conn.cursor.return_value = cursor

        with pytest.raises(ConflictError, match="Unit mismatch"):
            ingestion_repository.find_or_create_sensor_metadata(
                conn,
                signal_interface_id=1,
                tag_name="T1",
                parameter_id=9,
                unit_id=2,
                data_provenance_id=1,
                value_kind_id=1,
            )

    def test_sensor_metadata_raises_conflict_on_value_kind_mismatch(self):
        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchone.return_value = (42, 2, 1)  # stored ValueKind_ID=1 (Scalar)
        conn.cursor.return_value = cursor

        with pytest.raises(ConflictError, match="ValueKind mismatch"):
            ingestion_repository.find_or_create_sensor_metadata(
                conn,
                signal_interface_id=1,
                tag_name="T1",
                parameter_id=9,
                unit_id=2,
                data_provenance_id=1,
                value_kind_id=2,  # Vector mismatch
            )

    def test_analysis_series_raises_conflict_on_unit_mismatch(self):
        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchone.return_value = (88, 1)  # stored Unit_ID=1
        conn.cursor.return_value = cursor

        with pytest.raises(ConflictError, match="Unit mismatch"):
            ingestion_repository.find_or_create_analysis_series(
                conn,
                parameter_id=1,
                sampling_point_id=3,
                value_kind_id=1,
                unit_id=5,  # mismatch
                name="TSS",
            )


def test_constraint_meanings_include_parameter_has_unit_fks():
    assert "FK_Channel_ParameterHasUnit" in _CONSTRAINT_MEANINGS
    assert "FK_AnalysisSeries_ParameterHasUnit" in _CONSTRAINT_MEANINGS
    assert "CK_Channel_MeasurementHasUnit" in _CONSTRAINT_MEANINGS


class TestAuditScript:
    def test_audit_channel_units_collects_all_three_violation_categories(self):
        from scripts.maintenance.audit_channel_units import audit_channel_units

        conn = MagicMock()
        cursor = MagicMock()
        cursor.fetchall.side_effect = [
            [(1,)],  # organizations
            [(1, 10, "T-null", 9, "Turbidity", 1, 1)],  # null unit channels
            [(1, 11, "T-bad", 9, "Turbidity", 1, "mg/L", 1, 1)],  # invalid channel pair
            [(1, 20, "AS-bad", 9, "Turbidity", 1, "mg/L", 1)],  # invalid series pair
        ]
        conn.cursor.return_value = cursor

        report = audit_channel_units(conn)
        assert len(report.null_unit_channels) == 1
        assert len(report.invalid_channel_pairs) == 1
        assert len(report.invalid_series_pairs) == 1
        assert report.blocking_count == 2
        assert report.total_violations == 3

    def test_audit_cli_apply_requires_explicit_mapping(self):
        from scripts.maintenance.audit_channel_units import main

        with pytest.raises(SystemExit) as exc_info:
            main(["--apply"])
        assert exc_info.value.code == 2
