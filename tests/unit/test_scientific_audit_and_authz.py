"""Scientific writes are audited atomically and guarded by object ownership."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import api.database as database
from api.main import app
from api.v1.dependencies import get_current_user
from api.v1.errors import EntityNotFoundError, ForbiddenError
from api.v1.repositories import channel_repository, ownership_repository
from api.v1.repositories.audit_repository import (
    AuditRepository,
    audit_actor,
    audit_actor_kwargs,
)
from api.v1.services.auth_service import service_principal

NOW = datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc)


def _human_user(role: str = "member", user_id: int = 42) -> dict:
    return {
        "user_id": user_id,
        "email": f"u{user_id}@example.org",
        "first_name": "Ada",
        "last_name": "Lovelace",
        "full_name": "Ada Lovelace",
        "person_id": 7,
        "is_active": True,
        "is_verified": True,
        "is_platform_admin": False,
        "created_at": NOW,
        "updated_at": NOW,
        "org_id": 1,
        "role": role,
    }


def _service_user(role: str = "member", service_token_id: int = 9) -> dict:
    principal = service_principal(
        {
            "service_token_id": service_token_id,
            "org_id": 1,
            "label": "importer",
            "created_at": NOW,
        }
    )
    principal["role"] = role
    return principal


def _mock_conn() -> MagicMock:
    conn = MagicMock()
    conn.cursor.return_value = MagicMock()
    return conn


@pytest.fixture
def api_env(monkeypatch):
    conn = _mock_conn()
    principal = _human_user("admin", user_id=42)
    # The real get_db runs, so the request's commit and rollback are observed.
    monkeypatch.setattr(database, "get_connection", lambda *_args, **_kwargs: conn)
    app.dependency_overrides[get_current_user] = lambda: principal
    yield TestClient(app), conn, principal
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Actor extraction
# ---------------------------------------------------------------------------


def test_audit_actor_human_user():
    uid, extra = audit_actor(_human_user(user_id=42))
    assert uid == 42
    assert extra == {}
    kwargs = audit_actor_kwargs(_human_user(user_id=42), {"k": "v"})
    assert kwargs == {"user_id": 42, "details": {"k": "v"}}


def test_audit_actor_service_token_avoids_fk_zero():
    uid, extra = audit_actor(_service_user(service_token_id=9))
    assert uid is None
    assert extra == {"service_token_id": 9}
    kwargs = audit_actor_kwargs(_service_user(service_token_id=9), {"k": "v"})
    assert kwargs == {"user_id": None, "details": {"k": "v", "service_token_id": 9}}


# ---------------------------------------------------------------------------
# Atomic audit logging & rollback on audit failure
# ---------------------------------------------------------------------------


_EVENT_ROW = {
    "event_id": 10,
    "event_kind_id": 1,
    "event_kind_name": "Calibration",
    "is_instantaneous": False,
    "start_datetime": NOW.replace(tzinfo=None),
    "end_datetime": None,
    "performed_by_person_id": None,
    "recorded_by_person_id": None,
    "notes": "initial",
    "channel_id": 5,
    "equipment_id": None,
    "signal_interface_id": None,
    "data_acquisition_system_id": None,
    "sampling_point_id": None,
    "process_unit_id": None,
    "site_id": None,
    "campaign_id": None,
}

_CURVE_ROW = {
    "calibration_curve_id": 33,
    "event_id": 10,
    "channel_id": 5,
    "input_unit_id": 2,
    "input_unit_name": "mV",
    "input_min": None,
    "input_max": None,
    "coefficients": [{"power": 0, "value": 0.0}, {"power": 1, "value": 1.0}],
}

_ANN_ROW = {
    "annotation_id": 15,
    "stream_id": 5,
    "stream_kind_id": 1,
    "observation_id": None,
    "annotation_kind_id": 1,
    "annotation_type_name": "Fault",
    "color": "#ff0000",
    "start_time": NOW.replace(tzinfo=None),
    "end_time": None,
    "title": "Drift",
    "comment": "Check",
    "author_person_id": None,
    "author_name": None,
    "campaign_id": None,
    "campaign_name": None,
    "event_id": None,
    "created_datetime": NOW.replace(tzinfo=None),
    "modified_at": None,
}

_CHANNEL_ROW = {
    "channel_id": 5,
    "signal_interface_id": 1,
    "signal_interface_name": "SI",
    "signal_interface_port_id": None,
    "signal_interface_port_identifier": None,
    "tag_name": "T1",
    "display_name": "T1",
    "parent_channel_id": None,
    "parent_channel_tag_name": None,
    "channel_kind_id": 1,
    "channel_kind_name": "Value",
    "parameter_id": 1,
    "parameter_name": "pH",
    "data_provenance_kind_id": 1,
    "data_provenance_kind_name": "Raw",
    "produced_by_step_id": None,
    "value_kind_id": 1,
    "value_kind_name": "Scalar",
    "unit_id": 1,
    "unit_name": "pH",
    "equipment_id": None,
    "equipment_identifier": None,
}


def _assert_atomic_audit(
    client: TestClient,
    conn: MagicMock,
    method: str,
    path: str,
    expected_status: int,
    expected_action: str,
    expected_resource_type: str,
    expected_resource_id: str,
    json_body: object | None = None,
) -> dict:
    """Invoke endpoint twice: once checking AuditRepository.log + commit, once checking rollback."""
    kwargs = {"json": json_body} if json_body is not None else {}

    conn.reset_mock()
    with patch.object(AuditRepository, "log", autospec=True) as mock_log:
        resp = getattr(client, method)(path, **kwargs)
    assert resp.status_code == expected_status, resp.text
    mock_log.assert_called_once()
    call_kwargs = mock_log.call_args.kwargs
    assert call_kwargs["action"] == expected_action
    assert call_kwargs["resource_type"] == expected_resource_type
    assert call_kwargs["resource_id"] == expected_resource_id
    assert call_kwargs["user_id"] == 42
    # The request commits once and never rolls back on success.
    conn.commit.assert_called_once()
    conn.rollback.assert_not_called()

    # Now simulate AuditRepository.log raising -> the request must roll back & not commit.
    conn.reset_mock()
    failing_client = TestClient(app, raise_server_exceptions=False)
    with patch.object(AuditRepository, "log", side_effect=RuntimeError("audit down")):
        fail_resp = getattr(failing_client, method)(path, **kwargs)
    assert fail_resp.status_code == 500
    conn.rollback.assert_called()
    conn.commit.assert_not_called()

    return dict(call_kwargs)


class TestAtomicAuditScientificWrites:
    def test_delete_event_is_audited_and_rolls_back_on_audit_failure(self, api_env):
        client, conn, _ = api_env
        with patch("api.v1.endpoints.events.event_repository.delete_event", return_value=True):
            _assert_atomic_audit(
                client, conn, "delete", "/api/v1/events/10", 204, "DELETE", "Event", "10"
            )

    def test_update_event_is_audited_and_rolls_back_on_audit_failure(self, api_env):
        client, conn, _ = api_env
        updated = {**_EVENT_ROW, "notes": "edited"}
        with (
            patch("api.v1.endpoints.events.event_repository.get_event_by_id", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.events.calibration_repository.has_record", return_value=False),
            patch("api.v1.endpoints.events.event_repository.update_event", return_value=updated),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/events/10",
                200,
                "UPDATE",
                "Event",
                "10",
                json_body={"notes": "edited"},
            )
        assert call_kw["details"] == {"fields": ["notes"]}

    def test_put_event_readings_is_audited_and_rolls_back_on_audit_failure(self, api_env):
        client, conn, _ = api_env
        saved = [
            {
                "calibration_reading_id": 1,
                "event_id": 10,
                "channel_id": 5,
                "reference_observation_id": 100,
                "as_found_value": 7.1,
                "as_left_value": 7.0,
                "raw_signal": None,
                "raw_signal_unit_id": None,
            }
        ]
        with (
            patch("api.v1.endpoints.calibration.event_repository.get_event_by_id", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.calibration.calibration_repository.replace_readings", return_value=saved),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/events/10/readings",
                200,
                "UPDATE",
                "CalibrationReading",
                "10",
                json_body=[{"channel_id": 5, "reference_observation_id": 100, "as_found_value": 7.1, "as_left_value": 7.0}],
            )
        assert call_kw["details"] == {"event_id": 10, "reading_count": 1, "channel_ids": [5]}

    def test_put_event_record_is_audited_and_rolls_back_on_audit_failure(self, api_env):
        client, conn, _ = api_env
        with (
            patch("api.v1.endpoints.calibration.event_repository.get_event_by_id", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.calibration.event_repository.update_event", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.calibration.calibration_repository.replace_readings", return_value=[]),
            patch("api.v1.endpoints.calibration.calibration_repository.replace_curves", return_value=[_CURVE_ROW]),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/events/10/record",
                200,
                "UPDATE",
                "Event",
                "10",
                json_body={
                    "readings": [],
                    "curves": [
                        {
                            "channel_id": 5,
                            "input_unit_id": 2,
                            "coefficients": [{"power": 0, "value": 0.0}, {"power": 1, "value": 1.0}],
                        }
                    ],
                },
            )
        assert call_kw["details"]["curve_count"] == 1

    def test_put_and_delete_event_curve_are_audited_and_roll_back_on_failure(self, api_env):
        client, conn, _ = api_env
        with (
            patch("api.v1.endpoints.calibration.event_repository.get_event_by_id", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.calibration.calibration_repository.upsert_curve", return_value=_CURVE_ROW),
        ):
            _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/events/10/curve",
                200,
                "UPDATE",
                "CalibrationCurve",
                "33",
                json_body={
                    "channel_id": 5,
                    "input_unit_id": 2,
                    "coefficients": [{"power": 0, "value": 0.0}, {"power": 1, "value": 1.0}],
                },
            )

        with (
            patch("api.v1.endpoints.calibration.event_repository.get_event_by_id", return_value=_EVENT_ROW),
            patch("api.v1.endpoints.calibration.calibration_repository.delete_curve", return_value=True),
        ):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/events/10/curve?channel_id=5",
                204,
                "DELETE",
                "CalibrationCurve",
                "10",
            )

    def test_update_and_delete_annotation_are_audited_and_roll_back_on_failure(self, api_env):
        client, conn, _ = api_env
        with (
            patch("api.v1.services.annotation_service.annotation_repository.get_annotation_by_id", return_value=_ANN_ROW),
            patch("api.v1.services.annotation_service.annotation_repository.update_annotation", return_value=_ANN_ROW),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/annotations/15",
                200,
                "UPDATE",
                "Annotation",
                "15",
                json_body={"title": "Updated"},
            )
        assert call_kw["details"] == {"stream_id": 5, "fields": ["title"]}

        with (
            patch("api.v1.services.annotation_service.annotation_repository.get_annotation_by_id", return_value=_ANN_ROW),
            patch("api.v1.services.annotation_service.annotation_repository.delete_annotation", return_value=True),
        ):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/annotations/15",
                204,
                "DELETE",
                "Annotation",
                "15",
            )

    def test_bulk_quality_code_is_audited_and_rolls_back_on_failure(self, api_env):
        client, conn, _ = api_env
        with (
            patch("api.v1.endpoints.timeseries.channel_repository.get_channel_by_id", return_value=_CHANNEL_ROW),
            patch("api.v1.endpoints.timeseries.value_repository.bulk_set_quality_code", return_value=125),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "patch",
                "/api/v1/timeseries/5/quality-code",
                200,
                "UPDATE",
                "Channel",
                "5",
                json_body={
                    "start_time": "2026-05-01T00:00:00Z",
                    "end_time": "2026-05-02T00:00:00Z",
                    "quality_code_id": 3,
                },
            )
        assert call_kw["details"]["channel_id"] == 5
        assert call_kw["details"]["quality_code_id"] == 3
        assert call_kw["details"]["updated_count"] == 125

    def test_lineage_step_is_audited_and_rolls_back_on_failure(self, api_env):
        client, conn, _ = api_env
        with (
            patch("api.v1.endpoints.lineage.lineage_service.persist_processing", return_value=77),
            patch("api.v1.endpoints.lineage.channel_repository.set_produced_by_step", return_value=None),
        ):
            call_kw = _assert_atomic_audit(
                client,
                conn,
                "post",
                "/api/v1/lineage/steps",
                201,
                "CREATE",
                "ProcessingStep",
                "77",
                json_body={
                    "output_channel_id": 5,
                    "source_stream_ids": [1, 2],
                    "method_name": "despike",
                    "operation_kind_id": 1,
                },
            )
        assert call_kw["details"]["output_channel_id"] == 5
        assert call_kw["details"]["source_stream_ids"] == [1, 2]

    def test_service_token_actor_recorded_in_audit_details(self, api_env):
        client, conn, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _service_user("member", service_token_id=11)
        with (
            patch("api.v1.dependencies.ensure_owner_or_admin"),
            patch("api.v1.endpoints.timeseries.channel_repository.get_channel_by_id", return_value=_CHANNEL_ROW),
            patch("api.v1.endpoints.timeseries.value_repository.bulk_set_quality_code", return_value=4),
            patch.object(AuditRepository, "log", autospec=True) as mock_log,
        ):
            resp = client.patch(
                "/api/v1/timeseries/5/quality-code",
                json={
                    "start_time": "2026-05-01T00:00:00Z",
                    "end_time": "2026-05-02T00:00:00Z",
                    "quality_code_id": 2,
                },
            )
        assert resp.status_code == 200
        assert mock_log.call_args.kwargs["user_id"] is None
        assert mock_log.call_args.kwargs["details"]["service_token_id"] == 11


class TestAtomicAuditMetadataDeletesAndUpdates:
    def test_site_and_sampling_point_delete_audited_and_rollback(self, api_env):
        client, conn, _ = api_env
        with patch("api.v1.endpoints.sites.site_repository.delete_site", return_value=True):
            _assert_atomic_audit(client, conn, "delete", "/api/v1/sites/3", 204, "DELETE", "Site", "3")

        with patch("api.v1.endpoints.sites.site_repository.delete_sampling_location", return_value=True):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/sites/sampling-locations/8",
                204,
                "DELETE",
                "SamplingPoint",
                "8",
            )

    def test_process_unit_put_and_delete_audited_and_rollback(self, api_env):
        client, conn, _ = api_env
        pu_out = {
            "id": 4,
            "site_id": 1,
            "tag": "R-100",
            "name": "Reactor",
            "description": None,
            "process_unit_kind_id": None,
            "process_unit_kind_name": None,
            "treatment_stage_id": None,
            "treatment_stage_name": None,
            "parent_id": None,
            "parent_name": None,
        }
        with patch("api.v1.endpoints.process_units.process_unit_repository.update_process_unit", return_value=pu_out):
            _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/process-units/4",
                200,
                "UPDATE",
                "ProcessUnit",
                "4",
                json_body={"site_id": 1, "tag": "R-100", "name": "Reactor"},
            )
        with patch("api.v1.endpoints.process_units.process_unit_repository.delete_process_unit", return_value=True):
            _assert_atomic_audit(
                client, conn, "delete", "/api/v1/process-units/4", 204, "DELETE", "ProcessUnit", "4"
            )

    def test_das_and_signal_interface_delete_audited_and_rollback(self, api_env):
        client, conn, _ = api_env
        with patch("api.v1.endpoints.signal_interfaces.signal_interface_repository.delete_das", return_value=True):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/signal-interfaces/das/2",
                204,
                "DELETE",
                "DataAcquisitionSystem",
                "2",
            )
        with patch(
            "api.v1.endpoints.signal_interfaces.signal_interface_repository.delete_signal_interface",
            return_value=True,
        ):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/signal-interfaces/6",
                204,
                "DELETE",
                "SignalInterface",
                "6",
            )

    def test_lab_panel_patch_and_delete_audited_and_rollback(self, api_env):
        client, conn, _ = api_env
        panel = {"lab_panel_id": 9, "name": "Weekly", "description": None, "series_count": 0}
        with patch("api.v1.endpoints.lab.ingestion_repository.patch_lab_panel", return_value=panel):
            _assert_atomic_audit(
                client,
                conn,
                "patch",
                "/api/v1/ingest/lab/templates/9",
                200,
                "UPDATE",
                "LabPanel",
                "9",
                json_body={"name": "Weekly"},
            )
        with (
            patch("api.v1.endpoints.lab.ingestion_repository.list_lab_panels", return_value=[panel]),
            patch("api.v1.endpoints.lab.ingestion_repository.delete_lab_panel", return_value=None),
        ):
            _assert_atomic_audit(
                client,
                conn,
                "delete",
                "/api/v1/ingest/lab/templates/9",
                204,
                "DELETE",
                "LabPanel",
                "9",
            )

    def test_person_put_and_delete_audited_and_rollback(self, api_env):
        client, conn, _ = api_env
        person_out = {
            "person_id": 3,
            "first_name": "Marie",
            "last_name": "Curie",
            "company": None,
            "person_role_id": None,
            "person_role_name": None,
            "assigned_functions": None,
            "email": None,
            "phone": None,
            "linkedin": None,
            "website": None,
            "is_active": True,
        }
        with patch("api.v1.endpoints.persons.person_repository.update_person", return_value=person_out):
            _assert_atomic_audit(
                client,
                conn,
                "put",
                "/api/v1/persons/3",
                200,
                "UPDATE",
                "Person",
                "3",
                json_body={"first_name": "Marie", "last_name": "Curie"},
            )
        with patch("api.v1.endpoints.persons.person_repository.delete_person", return_value=True):
            _assert_atomic_audit(
                client, conn, "delete", "/api/v1/persons/3", 204, "DELETE", "Person", "3"
            )


# ---------------------------------------------------------------------------
# Channel.ProducedByStep_ID lineage overwrite protection
# ---------------------------------------------------------------------------


class TestProducedByStepProtection:
    def test_repository_allows_initial_set_and_rejects_overwrite_for_non_admin(self):
        conn = _mock_conn()
        cursor = conn.cursor.return_value

        # Initially unset (None) -> allowed with allow_overwrite=False
        cursor.fetchone.return_value = (None,)
        prev = channel_repository.set_produced_by_step(conn, 5, 101, allow_overwrite=False)
        assert prev is None
        assert "UPDATE [dbo].[Channel] SET [ProducedByStep_ID] = ?" in cursor.execute.call_args_list[1].args[0]

        # Already set (101) -> rejected with allow_overwrite=False
        cursor.reset_mock()
        cursor.fetchone.return_value = (101,)
        with pytest.raises(ForbiddenError, match="ProducedByStep_ID=101"):
            channel_repository.set_produced_by_step(conn, 5, 202, allow_overwrite=False)
        assert cursor.execute.call_count == 1  # SELECT only, no UPDATE

        # Already set (101) -> allowed with allow_overwrite=True
        cursor.reset_mock()
        cursor.fetchone.return_value = (101,)
        prev = channel_repository.set_produced_by_step(conn, 5, 202, allow_overwrite=True)
        assert prev == 101
        assert cursor.execute.call_count == 2

        # Missing channel -> EntityNotFoundError
        cursor.reset_mock()
        cursor.fetchone.return_value = None
        with pytest.raises(EntityNotFoundError):
            channel_repository.set_produced_by_step(conn, 999, 202, allow_overwrite=True)

    def test_post_lineage_steps_blocks_non_admin_overwrite_and_rolls_back(self, api_env):
        client, conn, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)
        conn.cursor.return_value.fetchone.return_value = (101,)

        with (
            patch("api.v1.endpoints.lineage.lineage_service.persist_processing", return_value=202),
            patch.object(AuditRepository, "log", autospec=True) as mock_log,
        ):
            resp = client.post(
                "/api/v1/lineage/steps",
                json={
                    "output_channel_id": 5,
                    "source_stream_ids": [1],
                    "method_name": "smooth",
                    "operation_kind_id": 1,
                },
            )
        assert resp.status_code == 403
        conn.rollback.assert_called()
        conn.commit.assert_not_called()
        mock_log.assert_not_called()

    def test_post_lineage_steps_allows_admin_overwrite_with_audit(self, api_env):
        client, conn, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("admin", user_id=1)
        conn.cursor.return_value.fetchone.return_value = (101,)

        with (
            patch("api.v1.endpoints.lineage.lineage_service.persist_processing", return_value=202),
            patch.object(AuditRepository, "log", autospec=True) as mock_log,
        ):
            resp = client.post(
                "/api/v1/lineage/steps",
                json={
                    "output_channel_id": 5,
                    "source_stream_ids": [1],
                    "method_name": "smooth",
                    "operation_kind_id": 1,
                },
            )
        assert resp.status_code == 201
        conn.commit.assert_called_once()
        mock_log.assert_called_once()
        assert mock_log.call_args.kwargs["details"]["previous_produced_by_step_id"] == 101

    def test_put_channel_blocks_non_admin_overwriting_produced_by_step(self, api_env):
        client, conn, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)
        existing = {**_CHANNEL_ROW, "produced_by_step_id": 101}

        with (
            patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(42,)),
            patch("api.v1.endpoints.channels.channel_repository.get_channel_by_id", return_value=existing),
            patch("api.v1.endpoints.channels.channel_repository.update_channel") as mock_upd,
        ):
            resp = client.put(
                "/api/v1/channels/5",
                json={
                    "signal_interface_id": None,
                    "tag_name": None,
                    "parameter_id": 1,
                    "unit_id": 1,
                    "produced_by_step_id": 202,
                },
            )
        assert resp.status_code == 403
        mock_upd.assert_not_called()
        conn.rollback.assert_called()

    def test_put_channel_allows_admin_overwriting_produced_by_step_with_audit(self, api_env):
        client, conn, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("admin", user_id=1)
        updated = {**_CHANNEL_ROW, "produced_by_step_id": 202}

        with (
            patch("api.v1.endpoints.channels.channel_repository.update_channel", return_value=updated),
            patch.object(AuditRepository, "log", autospec=True) as mock_log,
        ):
            resp = client.put(
                "/api/v1/channels/5",
                json={
                    "signal_interface_id": None,
                    "tag_name": None,
                    "parameter_id": 1,
                    "unit_id": 1,
                    "produced_by_step_id": 202,
                },
            )
        assert resp.status_code == 200
        conn.commit.assert_called_once()
        mock_log.assert_called_once()
        assert mock_log.call_args.kwargs["details"]["produced_by_step_id"] == 202


# ---------------------------------------------------------------------------
# Object-level owner_or_admin authorization (including Site children)
# ---------------------------------------------------------------------------


class TestObjectLevelAuthorization:
    def test_site_child_owner_lookup_joins_site_table(self):
        conn = _mock_conn()
        conn.cursor.return_value.execute.return_value.fetchone.return_value = (42,)
        owner = ownership_repository.get_row_owner(
            conn, "SamplingPoint", "SamplingPoint_ID", 8, parent=("Site", "Site_ID")
        )
        assert owner == (42,)
        sql = conn.cursor.return_value.execute.call_args.args[0]
        assert "JOIN dbo.[Site]" in sql
        assert "dbo.[SamplingPoint]" in sql
        assert "c.[OwnerAccount_ID]" not in sql

    @pytest.mark.parametrize(
        "method, path, body",
        [
            ("put", "/api/v1/sites/3", {"name": "X"}),
            ("patch", "/api/v1/sites/3", {"name": "X"}),
            ("delete", "/api/v1/sites/3", None),
            ("put", "/api/v1/equipment/3", {"identifier": "E1"}),
            ("patch", "/api/v1/equipment/3", {"identifier": "E1"}),
            ("delete", "/api/v1/equipment/3", None),
            ("put", "/api/v1/channels/3", {"parameter_id": 1, "unit_id": 1}),
            ("delete", "/api/v1/channels/3", None),
            ("put", "/api/v1/campaigns/3", {"name": "C1"}),
            ("patch", "/api/v1/campaigns/3", {"name": "C1"}),
            ("delete", "/api/v1/campaigns/3", None),
            ("patch", "/api/v1/datasets/3", {"name": "D1"}),
        ],
    )
    def test_non_owner_member_rejected_on_owned_entities(self, api_env, method, path, body):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)
        kwargs = {"json": body} if body is not None else {}

        with patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(99,)):
            resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 403

    @pytest.mark.parametrize(
        "method, path, body",
        [
            ("put", "/api/v1/sites/sampling-locations/8", {"name": "Inlet"}),
            ("delete", "/api/v1/sites/sampling-locations/8", None),
            ("post", "/api/v1/sites/3/sampling-locations", {"name": "Inlet"}),
            ("put", "/api/v1/process-units/4", {"site_id": 3, "tag": "R-1", "name": "R"}),
            ("patch", "/api/v1/process-units/4", {"name": "R2"}),
            ("delete", "/api/v1/process-units/4", None),
        ],
    )
    def test_non_owner_member_rejected_on_site_children(self, api_env, method, path, body):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)
        kwargs = {"json": body} if body is not None else {}

        with patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(99,)):
            resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 403

    @pytest.mark.parametrize(
        "method, path, body",
        [
            ("put", "/api/v1/events/3", {"notes": "x"}),
            ("delete", "/api/v1/events/3", None),
            ("put", "/api/v1/events/3/readings", []),
            ("put", "/api/v1/events/3/record", {}),
            ("put", "/api/v1/events/3/curve", {}),
            ("delete", "/api/v1/events/3/curve", None),
            ("put", "/api/v1/annotations/3", {"title": "x"}),
            ("delete", "/api/v1/annotations/3", None),
            ("patch", "/api/v1/ingest/lab/templates/3", {"name": "x"}),
            ("post", "/api/v1/ingest/lab/templates/3/series", {"analysis_series_id": 1}),
            ("delete", "/api/v1/ingest/lab/templates/3/series/1", None),
            ("delete", "/api/v1/ingest/lab/templates/3", None),
            ("put", "/api/v1/signal-interfaces/das/3", {"name": "x"}),
            ("delete", "/api/v1/signal-interfaces/das/3", None),
            ("patch", "/api/v1/signal-interfaces/3", {"description": "x"}),
            ("delete", "/api/v1/signal-interfaces/3", None),
            ("post", "/api/v1/signal-interfaces/3/ports", {"port_identifier": "AI1"}),
            ("post", "/api/v1/signal-interface-ports", {"signal_interface_id": 3, "port_identifier": "AI1"}),
            ("patch", "/api/v1/signal-interface-ports/3", {"description": "x"}),
            ("delete", "/api/v1/signal-interface-ports/3", None),
            (
                "patch",
                "/api/v1/timeseries/3/quality-code",
                {"start_time": "2026-05-01T00:00:00Z", "end_time": "2026-05-02T00:00:00Z", "quality_code_id": 2},
            ),
            (
                "post",
                "/api/v1/lineage/steps",
                {"source_stream_ids": [1], "output_channel_id": 3, "method_name": "m", "operation_kind_id": 1},
            ),
        ],
    )
    def test_non_owner_member_rejected_on_records_and_acquisition(self, api_env, method, path, body):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)
        kwargs = {"json": body} if body is not None else {}

        with patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(99,)) as owner:
            resp = getattr(client, method)(path, **kwargs)
        assert resp.status_code == 403, resp.text
        assert int(owner.call_args.args[3]) == 3

    def test_port_owner_is_its_signal_interface(self, api_env):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)

        with patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(99,)) as owner:
            client.delete("/api/v1/signal-interface-ports/3")
        assert owner.call_args.kwargs["parent"] == ("SignalInterface", "SignalInterface_ID")

    def test_owner_member_may_edit_own_annotation(self, api_env):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)

        with (
            patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(42,)),
            patch("api.v1.endpoints.annotations.annotation_service.delete_annotation") as deleted,
        ):
            resp = client.delete("/api/v1/annotations/3")
        assert resp.status_code == 204
        deleted.assert_called_once()

    @pytest.mark.parametrize("method, body", [("put", {"first_name": "Ada"}), ("delete", None)])
    def test_member_may_change_only_their_own_person(self, api_env, method, body):
        client, _, _ = api_env
        member = {**_human_user("member", user_id=42), "person_id": 7}
        app.dependency_overrides[get_current_user] = lambda: member
        kwargs = {"json": body} if body is not None else {}

        resp = getattr(client, method)("/api/v1/persons/8", **kwargs)
        assert resp.status_code == 403

        with (
            patch("api.v1.endpoints.persons.person_repository.update_person", return_value=None),
            patch("api.v1.endpoints.persons.person_repository.delete_person", return_value=False),
        ):
            resp = getattr(client, method)("/api/v1/persons/7", **kwargs)
        assert resp.status_code == 404

    def test_owner_member_allowed_on_site_child(self, api_env):
        client, _, _ = api_env
        app.dependency_overrides[get_current_user] = lambda: _human_user("member", user_id=42)

        with (
            patch("api.v1.dependencies.ownership_repository.get_row_owner", return_value=(42,)),
            patch("api.v1.endpoints.sites.site_repository.delete_sampling_location", return_value=True),
            patch.object(AuditRepository, "log", autospec=True),
        ):
            resp = client.delete("/api/v1/sites/sampling-locations/8")
        assert resp.status_code == 204
