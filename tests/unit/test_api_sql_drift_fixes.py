"""Unit tests for #103 API SQL drift repairs, retired routes, and Site.Watershed_ID."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from api.main import app
from api.v1.repositories import campaign_repository, site_repository
from api.v1.schemas.campaigns import CampaignContextOut, CampaignOut
from api.v1.services import timeseries_service


def test_get_campaign_context_uses_v29_sql_and_maps_into_response_model():
    """get_campaign_context uses EquipmentWiringHistory/Observation/Stream_ID and builds CampaignContextOut."""
    t_start = datetime(2026, 1, 1, 0, 0, 0)
    t_end = datetime(2026, 1, 2, 0, 0, 0)

    cursor = MagicMock()
    cursor.fetchall.side_effect = [
        [(10, "Influent")],
        [(20, "SENSOR-A")],
        [(30, "TSS")],
    ]
    cursor.fetchone.return_value = (2, t_start, t_end)

    conn = MagicMock()
    conn.cursor.return_value = cursor

    context = campaign_repository.get_campaign_context(conn, campaign_id=7)

    sql_statements = [call.args[0] for call in cursor.execute.call_args_list]
    joined_sql = "\n".join(sql_statements)

    assert "EquipmentWiringHistory" in joined_sql
    assert "ch.[Stream_ID]" in joined_sql
    assert "[dbo].[Observation]" in joined_sql
    assert "v.[Observation_ID] = o.[Observation_ID]" in joined_sql
    assert "ch.[Equipment_ID]" not in joined_sql
    assert "ch.[Channel_ID]" not in joined_sql
    assert "v.[Channel_ID]" not in joined_sql
    assert "v.[Timestamp]" not in joined_sql

    campaign = CampaignOut(
        campaign_id=7,
        campaign_kind_id=1,
        campaign_kind_name="Monitoring",
        site_ids=[1],
        site_names=["Site A"],
        name="Winter 2026",
        description=None,
        start_date=t_start,
        end_date=t_end,
    )
    model = CampaignContextOut(campaign=campaign, **context)

    assert model.sampling_locations == [{"id": 10, "name": "Influent"}]
    assert model.equipment == [{"id": 20, "identifier": "SENSOR-A"}]
    assert model.parameters == [{"id": 30, "name": "TSS"}]
    assert model.metadata_count == 2
    assert model.time_range_start == t_start.replace(tzinfo=timezone.utc)
    assert model.time_range_end == t_end.replace(tzinfo=timezone.utc)


def test_get_full_context_uses_v29_sql_and_maps_rows():
    """get_full_context resolves equipment via EquipmentWiringHistory and counts Observations."""
    from_dt = datetime(2026, 1, 1, 0, 0, 0)
    to_dt = datetime(2026, 1, 2, 0, 0, 0)

    cursor = MagicMock()
    cursor.fetchall.return_value = [
        (101, None, 42),
        (102, 5, 40),
    ]
    conn = MagicMock()
    conn.cursor.return_value = cursor

    fake_channel = {
        "channel_id": 101,
        "equipment_id": 20,
        "parameter_id": 30,
    }
    fake_events = [{"event_id": 1, "event_kind_name": "Calibration"}]
    fake_lineage = {"channel_id": 101, "parents": [], "children": []}

    with (
        patch(
            "api.v1.repositories.channel_repository.get_channel_by_id",
            return_value=fake_channel,
        ),
        patch(
            "api.v1.repositories.equipment_repository.get_equipment_events",
            return_value=fake_events,
        ),
        patch(
            "open_dateaubase.lineage.get_full_lineage_tree",
            return_value=fake_lineage,
        ),
    ):
        result = timeseries_service.get_full_context(conn, 101, from_dt, to_dt)

    sql = cursor.execute.call_args.args[0]
    assert "c.[Stream_ID]" in sql
    assert "EquipmentWiringHistory" in sql
    assert "[dbo].[Observation]" in sql
    assert "v.[Observation_ID] = o.[Observation_ID]" in sql
    assert "c.[Equipment_ID]" not in sql
    assert "v.[Channel_ID]" not in sql
    assert "v.[Timestamp]" not in sql

    assert result["channel"] == fake_channel
    assert result["all_processing_degrees"] == [
        {"channel_id": 101, "produced_by_step_id": None, "value_count": 42},
        {"channel_id": 102, "produced_by_step_id": 5, "value_count": 40},
    ]
    assert result["equipment_events"] == fake_events
    assert result["lineage"] == fake_lineage


def test_update_site_persists_watershed_id():
    """site_repository.update_site must include Watershed_ID in UPDATE SQL and params."""
    cursor = MagicMock()
    conn = MagicMock()
    conn.cursor.return_value = cursor

    payload = {
        "name": "WRRF North",
        "site_kind_id": 2,
        "watershed_id": 9,
        "description": "Updated site",
        "lat_wgs84": 46.8,
        "long_wgs84": -71.2,
        "city": "Quebec",
        "province": "QC",
        "country": "Canada",
    }

    with patch(
        "api.v1.repositories.site_repository.get_site_by_id",
        return_value={"id": 3, **payload},
    ):
        site_repository.update_site(conn, 3, payload)

    sql, *params = cursor.execute.call_args.args
    assert "UPDATE [dbo].[Site]" in sql
    assert "[Watershed_ID]=?" in sql
    assert params == [
        "WRRF North",
        2,
        9,
        "Updated site",
        46.8,
        -71.2,
        "Quebec",
        "QC",
        "Canada",
        3,
    ]
    conn.commit.assert_called_once()


def test_retired_sensor_status_routes_are_unmounted():
    """Retired v3 sensor_status endpoints must not appear in OpenAPI paths."""
    with TestClient(app) as client:
        paths = set(client.get("/openapi.json").json()["paths"].keys())

    retired = {
        "/api/v1/status-codes",
        "/api/v1/equipment/{equipment_id}/status",
        "/api/v1/equipment/{equipment_id}/status/history",
        "/api/v1/timeseries/{channel_id}/status",
    }
    assert retired.isdisjoint(paths)
