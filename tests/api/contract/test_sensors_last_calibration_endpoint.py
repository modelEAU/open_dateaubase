"""Contract test for GET /equipment/last-calibrations (sensors by last calibration).

Repository layer patched: asserts the route, its filters and the response shape.
The SQL is exercised against a database in tests/tenancy/test_sensors_last_calibration.py.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app

_REPO = "api.v1.endpoints.equipment.calibration_repository.list_sensors_by_last_calibration"

_NEVER = {
    "equipment_id": 1, "identifier": "NH4-A", "model_name": None, "sampling_point_id": 4,
    "sampling_point_name": "Inlet", "site_id": 2, "site_name": "Plant",
    "last_calibration_event_id": None, "last_calibration_at": None,
    "performed_by_person_id": None, "performed_by_name": None, "recorded_on_channel_id": None,
    "recorded_on_channel_tag": None, "shared_connection_calibration": False, "age_days": None,
}
_DONE = _NEVER | {
    "equipment_id": 2, "identifier": "NH4-B", "last_calibration_event_id": 9,
    "last_calibration_at": datetime(2026, 1, 5, 9, 30), "performed_by_person_id": 3,
    "performed_by_name": "Ada Lovelace", "age_days": 150,
}


@pytest.fixture
def client():
    def _override():
        yield MagicMock()

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_the_route_is_not_taken_for_an_equipment_id(client) -> None:
    with patch(_REPO, return_value={"sensors": [_NEVER, _DONE], "unclassified_count": 3}) as listed:
        response = client.get("/api/v1/equipment/last-calibrations")

    assert response.status_code == 200
    never, done = response.json()["sensors"]
    assert response.json()["unclassified_count"] == 3
    assert never["last_calibration_at"] is None and never["age_days"] is None
    assert done["last_calibration_at"] == "2026-01-05T09:30:00Z" and done["performed_by_name"] == "Ada Lovelace"
    kwargs = listed.call_args.kwargs
    assert (kwargs["site_id"], kwargs["campaign_id"]) == (None, None)
    assert kwargs["now"].tzinfo is timezone.utc


def test_site_and_campaign_narrow_the_list(client) -> None:
    with patch(_REPO, return_value={"sensors": [], "unclassified_count": 0}) as listed:
        response = client.get("/api/v1/equipment/last-calibrations", params={"site_id": 7, "campaign_id": 5})

    assert response.json() == {"sensors": [], "unclassified_count": 0}
    assert (listed.call_args.kwargs["site_id"], listed.call_args.kwargs["campaign_id"]) == (7, 5)
