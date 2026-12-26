"""The move, rewire and deploy requests: unknown fields are refused and refusals are explained."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.errors import ConflictError, ValidationError

WHEN = "2026-01-01T00:00:00Z"
_REPOS = "api.v1.repositories."

REQUESTS = [
    ("/equipment/1/rewire", {"signal_interface_id": 1, "valid_from": WHEN}),
    ("/equipment/1/relocate", {"sampling_point_id": 1, "valid_from": WHEN}),
    ("/equipment/1/register-interface", {"signal_interface_id": 1}),
    ("/equipment/1/end-wiring", {"valid_to": WHEN}),
    ("/equipment/1/end-location", {"valid_to": WHEN}),
    ("/das/1/deploy", {"site_id": 1, "valid_from": WHEN}),
]


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = lambda: MagicMock()
    with patch("api.v1.endpoints.signal_interface_ports.ensure_owner_or_admin"):
        yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize(("path", "body"), REQUESTS, ids=[r[0] for r in REQUESTS])
def test_a_field_the_api_does_not_know_is_refused(client, path, body):
    response = client.post("/api/v1" + path, json={**body, "notes_typo": "lost"})
    assert response.status_code == 422
    assert "notes_typo" in response.text


def test_a_rewire_with_the_relocate_field_name_for_its_note_is_refused(client):
    response = client.post(
        "/api/v1/equipment/1/rewire",
        json={"signal_interface_id": 1, "valid_from": WHEN, "notes": "wrong name"},
    )
    assert response.status_code == 422


def test_an_event_with_an_unknown_field_is_refused(client):
    response = client.post(
        "/api/v1/equipment/1/relocate",
        json={"sampling_point_id": 1, "valid_from": WHEN, "event": {"event_kind_id": 1, "start_datetime": WHEN}},
    )
    assert response.status_code == 422
    assert "start_datetime" in response.text


_READING = {
    "channel_id": 1,
    "as_found_value": 1.0,
    "reference": {"parameter_id": 1, "unit_id": 1, "value": 1.0, "lot": "L1"},
}
_CURVE = {"channel_id": 1, "input_unit_id": 1, "coefficients": [{"power": 1, "value": 1.0}]}


def _event_with(**changes):
    return {"event_kind_id": 1, "readings": [_READING], "curves": [_CURVE], **changes}


@pytest.mark.parametrize(
    ("event", "unknown"),
    [
        (_event_with(readings=[{**_READING, "as_lefft_value": 3}]), "as_lefft_value"),
        (_event_with(readings=[{**_READING, "reference": {**_READING["reference"], "lott": "x"}}]), "lott"),
        (_event_with(curves=[{**_CURVE, "input_unitt": 2}]), "input_unitt"),
        (_event_with(curves=[{**_CURVE, "coefficients": [{"power": 1, "value": 1.0, "weight": 2}]}]), "weight"),
    ],
    ids=["reading", "reference", "curve", "coefficient"],
)
@pytest.mark.parametrize(
    ("path", "body"), REQUESTS[:2], ids=["rewire", "relocate"]
)
def test_an_unknown_field_inside_an_events_readings_or_curves_is_refused(client, path, body, event, unknown):
    response = client.post("/api/v1" + path, json={**body, "event": event})
    assert response.status_code == 422
    assert unknown in response.text


def test_the_known_fields_of_readings_and_curves_are_accepted(client):
    with patch(_REPOS + "temporal_history_repository.rewire_equipment", return_value=(1, None)), patch(
        "api.v1.endpoints.equipment_move.event_recording.record_event"
    ) as record:
        client.post("/api/v1/equipment/1/rewire", json={**REQUESTS[0][1], "event": _event_with()})
    sent = record.call_args.args[1]
    assert [r.channel_id for r in sent.readings] == [1] and [c.channel_id for c in sent.curves] == [1]


@pytest.mark.parametrize(
    ("write", "path", "body"),
    [
        ("rewire_equipment", "/equipment/1/rewire", REQUESTS[0][1]),
        ("relocate_equipment", "/equipment/1/relocate", REQUESTS[1][1]),
    ],
)
def test_an_interface_or_sampling_point_that_does_not_exist_is_a_422_with_the_explanation(client, write, path, body):
    refusal = ValidationError("Signal interface 1 does not exist.")
    with patch(_REPOS + f"temporal_history_repository.{write}", side_effect=refusal):
        response = client.post("/api/v1" + path, json=body)
    assert response.status_code == 422
    assert response.json()["detail"] == str(refusal)


def test_an_event_cannot_end_before_the_change_it_goes_with(client):
    response = client.post(
        "/api/v1/equipment/1/relocate",
        json={
            "sampling_point_id": 1,
            "valid_from": "2026-01-05T00:00:00Z",
            "event": {"event_kind_id": 1, "end_datetime": "2026-01-04T00:00:00Z"},
        },
    )
    assert response.status_code == 422
    assert "cannot end before" in response.text


def test_an_instantaneous_event_has_no_end(client):
    response = client.post(
        "/api/v1/equipment/1/rewire",
        json={
            "signal_interface_id": 1,
            "valid_from": WHEN,
            "event": {"event_kind_id": 1, "is_instantaneous": True, "end_datetime": WHEN},
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("write", "path", "body"),
    [
        ("rewire_equipment", "/equipment/1/rewire", REQUESTS[0][1]),
        ("relocate_equipment", "/equipment/1/relocate", REQUESTS[1][1]),
        ("register_equipment_at_interface", "/equipment/1/register-interface", REQUESTS[2][1]),
        ("deploy_das", "/das/1/deploy", REQUESTS[5][1]),
    ],
)
def test_a_refused_date_is_a_409_with_the_explanation(client, write, path, body):
    refusal = ConflictError("This sensor is at Inlet since 2026-01-04 00:00 UTC, so a change must be dated after that.")
    with patch(_REPOS + f"temporal_history_repository.{write}", side_effect=refusal):
        response = client.post("/api/v1" + path, json=body)
    assert response.status_code == 409
    assert response.json()["detail"] == str(refusal)


@pytest.mark.parametrize("table", ["end-wiring", "end-location"])
def test_ending_a_period_that_is_not_open_is_a_409(client, table):
    refusal = ConflictError("This sensor has no open period to end.")
    with patch(_REPOS + "temporal_history_repository.end_active_period", side_effect=refusal):
        response = client.post(f"/api/v1/equipment/1/{table}", json={"valid_to": WHEN})
    assert response.status_code == 409
    assert response.json()["detail"] == str(refusal)
