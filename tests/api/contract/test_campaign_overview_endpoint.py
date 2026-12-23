"""Contract tests for campaign report endpoints and org member lookup.

Covers:
- GET /api/v1/campaigns/{id}/overview (org members + guest-scoped reports)
- GET /api/v1/campaigns/{id}/equipment/{eid}/report (campaign-scoped equipment report)
- GET /api/v1/org/members/lookup (read-only member directory for org members)
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.dependencies import get_current_user

_CAMPAIGN_REPO = "api.v1.repositories.campaign_repository"
_EQUIPMENT_REPO = "api.v1.repositories.equipment_repository"
_ORG_REPO = "api.v1.repositories.org_repository"


@pytest.fixture
def client():
    conn = MagicMock()
    conn.cursor.return_value = MagicMock()

    def _override():
        yield conn

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _as_role(role: str, user_id: int = 42, org_id: int = 1):
    principal = {
        "user_id": user_id,
        "email": f"{role}@example.com",
        "full_name": role.title(),
        "org_id": org_id,
        "role": role,
        "is_platform_admin": False,
    }
    return patch.dict(app.dependency_overrides, {get_current_user: lambda: principal})


def _campaign(*, start_date=None, end_date=None):
    return {
        "campaign_id": 7, "campaign_kind_id": 2, "campaign_kind_name": "Monitoring",
        "site_id": 3, "site_name": "Verdun WRRF", "name": "Verdun CSO Monitoring",
        "description": None, "start_date": start_date, "end_date": end_date,
        "responsible_person_id": None, "responsible_person_name": None,
    }


def _overview():
    return {
        "watershed": {"id": 1, "name": "Rivière St-Pierre"},
        "sampling_points": [{"id": 1, "name": "Inlet", "lat": 45.45, "lon": -73.57, "role": "Inlet"}],
        "data_acquisition_systems": [{"id": 1, "name": "CommCube-A", "kind": "Logger", "valid_from": None}],
        "equipment": [{
            "equipment_id": 12, "identifier": "EXO2 #A12", "model": "YSI EXO2",
            "role": "Primary sonde", "location": "Inlet", "is_active": True,
            "ongoing_event": None,
        }],
        "lab_series": [{
            "stream_id": 481, "name": "COD at Inlet", "parameter_name": "COD",
            "unit_name": "mg/L", "value_kind_name": "Scalar", "sampling_point_label": "Inlet",
        }],
        "lab_panels": [{"id": 1, "name": "Winter influent panel", "series_count": 3}],
        "annotations": [{
            "id": 1, "kind": "Fault", "color": "#DC2626", "title": "Lamp failure",
            "comment": "Spectro offline", "start_time": "2026-06-18T00:00:00", "end_time": None,
            "anchor": "TEST_ COD at Influent",
        }],
        "freshness": [
            {"stream_id": 101, "kind": "sensor", "label": "pH",
             "first_point": "2026-01-06T00:00:00", "last_point": "2026-06-22T08:40:00"},
            {"stream_id": 481, "kind": "lab", "label": "COD at Inlet",
             "first_point": "2026-02-01T09:00:00", "last_point": "2026-06-19T14:10:00"},
        ],
    }


def _equipment_report():
    return {
        "equipment": {
            "equipment_id": 12, "identifier": "EXO2 #A12", "serial_number": "18C103456",
            "model": "YSI EXO2", "manufacturer": "YSI", "owner": "modelEAU",
            "purchase_date": "2019-03-14", "is_active": True, "current_location": "Inlet",
        },
        "campaigns": [{
            "id": 7, "name": "Verdun CSO Monitoring", "kind": "Monitoring",
            "role": "Primary sonde", "start": "2026-01-05T00:00:00", "end": "2026-06-30T00:00:00",
        }],
        "location_history": [{
            "location": "Inlet", "valid_from": "2026-01-05T00:00:00",
            "valid_to": None, "campaign": "Verdun CSO Monitoring", "notes": None,
        }],
        "events": [{
            "id": 1, "kind": "Calibration", "start": "2026-03-10T00:00:00",
            "end": None, "instantaneous": True, "notes": "Mid-campaign cal",
        }],
        "streams": [{
            "stream_id": 101, "parameter_name": "pH", "unit_name": "pH",
            "channel_kind": "Value", "point_count": 42,
        }],
        "annotations": [{
            "id": 1, "kind": "Fault", "color": "#DC2626", "title": "Drift",
            "comment": "masked", "start_time": "2026-04-02T00:00:00",
            "end_time": None, "anchor": "pH",
        }],
    }


def test_overview_returns_assembled_story(client):
    with (
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("admin",)),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_by_id", return_value=_campaign()),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_overview", return_value=_overview()) as mock_ov,
    ):
        resp = client.get("/api/v1/campaigns/7/overview")

    assert resp.status_code == 200
    body = resp.json()
    assert body["campaign"]["campaign_id"] == 7
    assert body["watershed"]["name"] == "Rivière St-Pierre"
    assert body["equipment"][0]["identifier"] == "EXO2 #A12"
    assert {f["kind"] for f in body["freshness"]} == {"sensor", "lab"}
    assert body["lab_panels"][0]["series_count"] == 3
    assert mock_ov.call_args.kwargs == {}


def test_overview_404_for_unknown_campaign(client):
    with patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=None):
        resp = client.get("/api/v1/campaigns/999/overview")
    assert resp.status_code == 404


def test_guest_overview_uses_guest_scope_and_campaign_window(client):
    start = datetime(2026, 1, 5, 0, 0, 0)
    end = datetime(2026, 6, 30, 0, 0, 0)
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("viewer",)),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_by_id", return_value=_campaign(start_date=start, end_date=end)),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_overview", return_value=_overview()) as mock_ov,
    ):
        resp = client.get("/api/v1/campaigns/7/overview")

    assert resp.status_code == 200
    assert mock_ov.call_args.kwargs == {"guest_scope": True, "window": (start, end)}


def test_guest_overview_409_when_campaign_has_no_start_date(client):
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("viewer",)),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_by_id", return_value=_campaign(start_date=None)),
    ):
        resp = client.get("/api/v1/campaigns/7/overview")
    assert resp.status_code == 409


def test_guest_overview_404_when_guest_not_on_campaign(client):
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=(None,)),
    ):
        resp = client.get("/api/v1/campaigns/7/overview")
    assert resp.status_code == 404


def test_guest_campaign_equipment_report_returns_scoped_report(client):
    start = datetime(2026, 1, 5, 0, 0, 0)
    end = datetime(2026, 6, 30, 0, 0, 0)
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("viewer",)),
        patch(f"{_CAMPAIGN_REPO}.campaign_has_equipment", return_value=True),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_by_id", return_value=_campaign(start_date=start, end_date=end)),
        patch(f"{_EQUIPMENT_REPO}.get_campaign_equipment_report", return_value=_equipment_report()) as mock_rep,
    ):
        resp = client.get("/api/v1/campaigns/7/equipment/12/report")

    assert resp.status_code == 200
    body = resp.json()
    assert body["equipment"]["equipment_id"] == 12
    assert [c["id"] for c in body["campaigns"]] == [7]
    assert mock_rep.call_args.kwargs == {"window": (start, end)}


def test_campaign_equipment_report_404_for_equipment_not_in_campaign(client):
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("viewer",)),
        patch(f"{_CAMPAIGN_REPO}.campaign_has_equipment", return_value=False),
    ):
        resp = client.get("/api/v1/campaigns/7/equipment/999/report")
    assert resp.status_code == 404


def test_campaign_equipment_report_409_for_undated_campaign_as_guest(client):
    with (
        _as_role("guest"),
        patch(f"{_CAMPAIGN_REPO}.collaborator_role", return_value=("viewer",)),
        patch(f"{_CAMPAIGN_REPO}.campaign_has_equipment", return_value=True),
        patch(f"{_CAMPAIGN_REPO}.get_campaign_by_id", return_value=_campaign(start_date=None)),
    ):
        resp = client.get("/api/v1/campaigns/7/equipment/12/report")
    assert resp.status_code == 409


def test_org_members_lookup_allowed_for_member_and_refused_for_guest(client):
    rows = [{"user_id": 2, "full_name": "Bo Test", "role": "member"}]
    with (
        _as_role("member"),
        patch(f"{_ORG_REPO}.list_members_lookup", return_value=rows),
    ):
        ok = client.get("/api/v1/org/members/lookup")
    assert ok.status_code == 200
    assert ok.json() == rows
    assert "email" not in ok.json()[0]

    with _as_role("guest"):
        denied = client.get("/api/v1/org/members/lookup")
    assert denied.status_code == 403
