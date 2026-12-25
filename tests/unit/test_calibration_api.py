"""Calibration readings and curves: request validation and endpoint behaviour.

Endpoint functions are called directly with the repositories replaced by an
in-memory fake.
"""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import count
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from api.v1.endpoints import calibration as endpoints
from api.v1.errors import ConflictError
from api.v1.schemas.calibration import (
    CalibrationCoefficient,
    CalibrationCurveIn,
    CalibrationReadingIn,
    EventRecordIn,
    EventRecordPatch,
    ReferenceIn,
)
from api.v1.services import calibration_rules as rules
from api.v1.services import event_recording

_USER = {"user_id": 1, "role": "member"}

CALIBRATION, CLEANING, REPAIR, VALIDATION = 1, 2, 3, 7
START = datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc)


class FakeCalibrationRepository:
    """In-memory stand-in for api.v1.repositories.calibration_repository."""

    def __init__(self, equipment_channels: dict[int, set[int]] | None = None) -> None:
        self.readings: dict[int, list[dict]] = {}
        self.curves: dict[tuple[int, int], dict] = {}
        self.equipment_channels = equipment_channels or {}
        self._ids = count(1)

    def replace_readings(self, conn, event, readings):
        event_id = event["event_id"]
        self.readings[event_id] = [
            {"calibration_reading_id": next(self._ids), "event_id": event_id, **r}
            for r in readings
        ]
        return self.readings[event_id]

    def replace_curves(self, conn, event_id, curves):
        self.curves = {k: v for k, v in self.curves.items() if k[0] != event_id}
        return [self.upsert_curve(conn, event_id, c) for c in curves]

    def has_record(self, conn, event_id):
        return bool(self.readings.get(event_id)) or any(e == event_id for e, _ in self.curves)

    def get_readings(self, conn, event_id):
        return self.readings.get(event_id, [])

    def upsert_curve(self, conn, event_id, curve):
        key = (event_id, curve["channel_id"])
        previous = self.curves.get(key)
        self.curves[key] = {
            "calibration_curve_id": previous["calibration_curve_id"] if previous else next(self._ids),
            "event_id": event_id,
            "input_unit_name": None,
            **curve,
            "coefficients": sorted(curve["coefficients"], key=lambda c: c["power"]),
        }
        return self.curves[key]

    def get_curves(self, conn, event_id):
        return [c for (e, _), c in self.curves.items() if e == event_id]

    def delete_curve(self, conn, event_id, channel_id):
        return self.curves.pop((event_id, channel_id), None) is not None

    def get_equipment_channel_ids(self, conn, equipment_id, at):
        return self.equipment_channels.get(equipment_id, set())


def _event(kind: int, **target) -> dict:
    return {
        "event_id": 10,
        "event_kind_id": kind,
        "start_datetime": START,
        **({"channel_id": 5} if not target else target),
    }


@pytest.fixture
def repo(monkeypatch) -> FakeCalibrationRepository:
    fake = FakeCalibrationRepository(equipment_channels={3: {5, 6}})
    monkeypatch.setattr(endpoints, "calibration_repository", fake)
    monkeypatch.setattr(event_recording, "calibration_repository", fake)
    return fake


def _use_event(monkeypatch, event: dict | None) -> None:
    events = MagicMock()
    events.get_event_by_id.return_value = event
    monkeypatch.setattr(endpoints, "event_repository", events)
    monkeypatch.setattr(event_recording, "event_repository", events)


def _reading(**kw) -> CalibrationReadingIn:
    return CalibrationReadingIn(
        **{"channel_id": 5, "reference_observation_id": 100, "as_found_value": 7.4, **kw}
    )


def _curve(**kw) -> CalibrationCurveIn:
    return CalibrationCurveIn(
        **{
            "channel_id": 5,
            "input_unit_id": 2,
            "coefficients": [CalibrationCoefficient(power=0, value=0.1), CalibrationCoefficient(power=1, value=0.98)],
            **kw,
        }
    )


def _status(exc: pytest.ExceptionInfo[HTTPException]) -> tuple[int, str]:
    return exc.value.status_code, str(exc.value.detail)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra", [{"raw_signal": 12.0}, {"raw_signal_unit_id": 4}], ids=["value-only", "unit-only"]
)
def test_reading_rejects_half_set_raw_signal(extra: dict) -> None:
    with pytest.raises(ValidationError, match="both be given or both be omitted"):
        _reading(**extra)


def test_reading_accepts_complete_raw_signal() -> None:
    assert _reading(raw_signal=12.0, raw_signal_unit_id=4).raw_signal == 12.0


def test_reading_requires_as_found_value() -> None:
    with pytest.raises(ValidationError):
        CalibrationReadingIn(channel_id=5)  # type: ignore[call-arg]


def test_curve_rejects_duplicate_powers() -> None:
    with pytest.raises(ValidationError, match="powers must be unique"):
        _curve(coefficients=[CalibrationCoefficient(power=1, value=1), CalibrationCoefficient(power=1, value=2)])


def test_curve_rejects_negative_power() -> None:
    with pytest.raises(ValidationError):
        CalibrationCoefficient(power=-1, value=1)


def test_curve_requires_a_coefficient() -> None:
    with pytest.raises(ValidationError):
        _curve(coefficients=[])


@pytest.mark.parametrize("lo, hi", [(5.0, 5.0), (6.0, 1.0)])
def test_curve_span_must_be_increasing(lo: float, hi: float) -> None:
    with pytest.raises(ValidationError, match="input_min must be less than input_max"):
        _curve(input_min=lo, input_max=hi)


def test_curve_accepts_a_single_span_bound() -> None:
    assert _curve(input_min=0.0).input_max is None


# ---------------------------------------------------------------------------
# Rejections by event kind
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [VALIDATION, CLEANING])
def test_curve_rejected_unless_calibration(monkeypatch, repo, kind: int) -> None:
    _use_event(monkeypatch, _event(kind))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_curve(10, _curve(), user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "Calibration" in detail
    assert repo.curves == {}


def test_readings_rejected_on_other_kinds(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(REPAIR))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, [_reading()], user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "Calibration, Cleaning or Validation" in detail
    assert repo.readings == {}


@pytest.mark.parametrize("kind", [CALIBRATION, VALIDATION])
def test_reference_required_on_calibration_and_validation(monkeypatch, repo, kind: int) -> None:
    _use_event(monkeypatch, _event(kind))
    body = [_reading(), _reading(reference_observation_id=None)]
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, body, user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "reference_observation_id" in detail and "reading 2" in detail


def test_reference_optional_on_cleaning(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CLEANING))
    out = endpoints.put_event_readings(10, [_reading(reference_observation_id=None)], user=_USER, conn=MagicMock())
    assert len(out) == 1


def test_unknown_event_is_404(monkeypatch, repo) -> None:
    _use_event(monkeypatch, None)
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, [_reading()], user=_USER, conn=MagicMock())
    assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# Channel must belong to the event's target
# ---------------------------------------------------------------------------


def test_reading_channel_must_be_the_target_channel(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION, channel_id=5))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, [_reading(channel_id=6)], user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "channel 6" in detail


def test_reading_channel_may_belong_to_target_equipment(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION, equipment_id=3))
    out = endpoints.put_event_readings(10, [_reading(channel_id=6)], user=_USER, conn=MagicMock())
    assert out[0]["channel_id"] == 6


def test_reading_channel_outside_target_equipment_rejected(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION, equipment_id=3))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, [_reading(channel_id=99)], user=_USER, conn=MagicMock())
    assert exc.value.status_code == 422


def test_event_on_another_kind_of_target_cannot_hold_readings(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION, site_id=1))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, [_reading()], user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "channel or an equipment" in detail


def test_curve_channel_must_belong_to_target(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION, channel_id=5))
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_curve(10, _curve(channel_id=6), user=_USER, conn=MagicMock())
    assert exc.value.status_code == 422


# ---------------------------------------------------------------------------
# Round trip: two-point calibration with a degree-1 curve
# ---------------------------------------------------------------------------


def test_two_point_calibration_with_linear_curve_round_trips(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION))
    conn = MagicMock()
    readings = [
        _reading(reference_observation_id=100, as_found_value=4.1, as_left_value=4.0, raw_signal=-170.0, raw_signal_unit_id=9),
        _reading(reference_observation_id=101, as_found_value=9.3, as_left_value=10.0),
    ]
    endpoints.put_event_readings(10, readings, user=_USER, conn=conn)
    endpoints.put_event_curve(
        10,
        _curve(
            input_min=0.0,
            input_max=14.0,
            coefficients=[CalibrationCoefficient(power=1, value=1.04), CalibrationCoefficient(power=0, value=-0.2)],
        ),
        user=_USER, conn=conn,
    )

    got_readings = endpoints.get_event_readings(10, conn=conn)
    assert [r["as_found_value"] for r in got_readings] == [4.1, 9.3]
    assert [r["reference_observation_id"] for r in got_readings] == [100, 101]
    assert got_readings[0]["raw_signal"] == -170.0 and got_readings[1]["raw_signal"] is None

    (curve,) = endpoints.get_event_curves(10, conn=conn)
    assert [(c["power"], c["value"]) for c in curve["coefficients"]] == [(0, -0.2), (1, 1.04)]
    assert (curve["input_min"], curve["input_max"]) == (0.0, 14.0)


def test_putting_readings_again_replaces_the_set(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION))
    endpoints.put_event_readings(10, [_reading(), _reading(reference_observation_id=101)], user=_USER, conn=MagicMock())
    endpoints.put_event_readings(10, [_reading(as_found_value=1.0)], user=_USER, conn=MagicMock())
    assert [r["as_found_value"] for r in endpoints.get_event_readings(10, conn=MagicMock())] == [1.0]


def test_putting_a_curve_again_replaces_its_coefficients(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION))
    first = endpoints.put_event_curve(10, _curve(), user=_USER, conn=MagicMock())
    second = endpoints.put_event_curve(
        10, _curve(coefficients=[CalibrationCoefficient(power=0, value=3.0)]), user=_USER, conn=MagicMock()
    )
    assert second["calibration_curve_id"] == first["calibration_curve_id"]
    assert len(endpoints.get_event_curves(10, conn=MagicMock())) == 1
    assert [c["power"] for c in second["coefficients"]] == [0]


def test_delete_curve_by_channel(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION))
    endpoints.put_event_curve(10, _curve(), user=_USER, conn=MagicMock())
    endpoints.delete_event_curve(10, channel_id=5, user=_USER, conn=MagicMock())
    assert endpoints.get_event_curves(10, conn=MagicMock()) == []
    with pytest.raises(HTTPException) as exc:
        endpoints.delete_event_curve(10, channel_id=5, user=_USER, conn=MagicMock())
    assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# HTTP surface
# ---------------------------------------------------------------------------


def test_routes_are_registered() -> None:
    from api.main import app

    paths = app.openapi()["paths"]
    routes = {(m.upper(), p.removeprefix("/api/v1")) for p, ops in paths.items() for m in ops}
    for method, path in [
        ("PUT", "/events/{event_id}/readings"),
        ("GET", "/events/{event_id}/readings"),
        ("PUT", "/events/{event_id}/curve"),
        ("GET", "/events/{event_id}/curve"),
        ("DELETE", "/events/{event_id}/curve"),
        ("GET", "/channels/{channel_id}/calibration-history"),
        ("POST", "/events/record"),
        ("PUT", "/events/{event_id}/record"),
        ("PUT", "/channels/{channel_id}/reconstructed"),
        ("GET", "/channels/{channel_id}/reconstructed"),
    ]:
        assert (method, path) in routes, (method, path)


def test_query_parameters_are_exposed() -> None:
    from api.main import app

    paths = app.openapi()["paths"]

    def params(path: str, method: str) -> dict[str, bool]:
        op = paths["/api/v1" + path][method]
        return {p["name"]: p["required"] for p in op["parameters"] if p["in"] == "query"}

    assert params("/events/{event_id}/curve", "delete") == {"channel_id": True}
    assert params("/channels/{channel_id}/calibration-history", "get") == {"from": False, "to": False}


# ---------------------------------------------------------------------------
# References carried by a reading
# ---------------------------------------------------------------------------

BOTTLE = {"parameter_id": 11, "unit_id": 1, "value": 100.0, "lot": "LOT-1"}
METER = {"parameter_id": 11, "unit_id": 1, "value": 98.0, "sampling_point_id": 4}


def test_reading_takes_an_id_or_a_reference_not_both() -> None:
    with pytest.raises(ValidationError, match="not both"):
        _reading(reference=ReferenceIn(**BOTTLE))


@pytest.mark.parametrize(
    "ref, message",
    [
        ({**BOTTLE, "sampling_point_id": 4}, "not both"),
        ({"parameter_id": 11, "unit_id": 1, "value": 1.0}, "needs a lot"),
        ({**METER, "certificate_date": START}, "only applies to a standard bottle"),
    ],
)
def test_reference_is_a_bottle_xor_a_meter_value(ref: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        ReferenceIn(**ref)


def test_reading_with_an_inline_reference_satisfies_the_reference_rule(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(VALIDATION))
    body = [_reading(reference_observation_id=None, reference=ReferenceIn(**METER))]
    assert len(endpoints.put_event_readings(10, body, user=_USER, conn=MagicMock())) == 1


def test_a_channel_has_one_reading_per_reference(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CLEANING))
    body = [_reading(reference_observation_id=None), _reading(reference_observation_id=None)]
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_readings(10, body, user=_USER, conn=MagicMock())
    status, detail = _status(exc)
    assert status == 422 and "reading 2" in detail


def test_two_curves_for_one_channel_are_rejected(monkeypatch, repo) -> None:
    _use_event(monkeypatch, _event(CALIBRATION))
    endpoints.event_repository.update_event.return_value = {**EVENT_ROW, "is_instantaneous": False}
    with pytest.raises(HTTPException) as exc:
        endpoints.put_event_record(
            10, EventRecordPatch(readings=[], curves=[_curve(), _curve()]), user=_USER, conn=MagicMock()
        )
    assert exc.value.status_code == 422 and "more than one curve" in _status(exc)[1]


# ---------------------------------------------------------------------------
# Changing an event that holds a record
# ---------------------------------------------------------------------------

EVENT_ROW = {"event_id": 10, "event_kind_id": CALIBRATION, "start_datetime": START.replace(tzinfo=None), "channel_id": 5}


@pytest.mark.parametrize(
    "change", [{"event_kind_id": CLEANING}, {"channel_id": 6}, {"start_datetime": datetime(2026, 3, 2)}]
)
def test_event_with_a_record_cannot_change_kind_target_or_start(change: dict) -> None:
    with pytest.raises(ConflictError, match="delete its readings"):
        rules.check_event_change(EVENT_ROW, change, has_record=True)


@pytest.mark.parametrize(
    "changes, has_record",
    [
        ({"event_kind_id": CLEANING}, False),
        ({"notes": "x", "event_kind_id": CALIBRATION, "start_datetime": START}, True),
    ],
)
def test_event_changes_that_orphan_nothing_are_accepted(changes: dict, has_record: bool) -> None:
    rules.check_event_change(EVENT_ROW, changes, has_record)


def test_update_event_endpoint_refuses_a_kind_change_when_readings_exist(monkeypatch, repo) -> None:
    from api.v1.endpoints import events
    from api.v1.schemas.events import EventPatch

    monkeypatch.setattr(events.event_repository, "get_event_by_id", lambda conn, eid: EVENT_ROW)
    monkeypatch.setattr(events.calibration_repository, "has_record", lambda conn, eid: True)
    with pytest.raises(ConflictError):
        events.update_event(10, EventPatch(event_kind_id=CLEANING), conn=MagicMock())


# ---------------------------------------------------------------------------
# Atomic record
# ---------------------------------------------------------------------------


def test_record_creates_the_event_and_saves_its_readings(monkeypatch, repo) -> None:
    monkeypatch.setattr(
        endpoints.event_repository, "insert_event", lambda conn, data: {**EVENT_ROW, **data, "event_id": 10, "is_instantaneous": False}
    )
    body = EventRecordIn.model_validate({
        "event": {"event_kind_id": CALIBRATION, "start_datetime": START, "channel_id": 5},
        "readings": [_reading()],
        "curves": [_curve()],
    })
    out = endpoints.post_event_record(body, conn=MagicMock())
    assert out.event.event_id == 10 and len(out.readings) == 1 and len(out.curves) == 1


def test_record_that_fails_validation_is_422_and_commits_nothing(monkeypatch, repo) -> None:
    monkeypatch.setattr(
        endpoints.event_repository, "insert_event", lambda conn, data: {**EVENT_ROW, **data, "event_id": 10, "is_instantaneous": False}
    )
    conn = MagicMock()
    body = EventRecordIn.model_validate({
        "event": {"event_kind_id": CALIBRATION, "start_datetime": START, "channel_id": 5},
        "readings": [_reading(reference_observation_id=None)],
    })
    with pytest.raises(HTTPException) as exc:
        endpoints.post_event_record(body, conn=conn)
    assert exc.value.status_code == 422
    conn.commit.assert_not_called()
    assert repo.readings == {}


def _reconstruction_body(**overrides):
    from api.v1.schemas.reconstruction import ReconstructedSeriesIn

    return ReconstructedSeriesIn.model_validate(overrides)


def test_a_reconstruction_is_recorded_as_run_by_the_caller(monkeypatch):
    from fastapi import Response

    reconstruct = MagicMock(
        return_value={"channel_id": 99, "processing_step_id": 7, "rows_written": 2, "left_out": 0, "status": "created"}
    )
    monkeypatch.setattr(endpoints.reconstruction_service, "reconstruct_channel", reconstruct)

    endpoints.put_channel_reconstructed(5, Response(), _reconstruction_body(), person_id=12, conn=MagicMock())

    assert reconstruct.call_args.kwargs["executed_by_person_id"] == 12


def test_a_reconstruction_request_cannot_name_who_ran_it_or_supply_values():
    from api.v1.schemas.reconstruction import ReconstructedSeriesIn

    assert "executed_by_person_id" not in ReconstructedSeriesIn.model_fields
    assert "values" not in ReconstructedSeriesIn.model_fields
    assert "method_parameters" not in ReconstructedSeriesIn.model_fields

    default_req = ReconstructedSeriesIn.model_validate({})
    assert default_req.method_name == "undo_adjustments"
    assert default_req.method_version == "2.0.0"
    assert default_req.start is None
    assert default_req.end is None

    with pytest.raises(ValidationError):
        ReconstructedSeriesIn.model_validate({"values": [{"timestamp": START, "value": 1.0}]})

    with pytest.raises(ValidationError):
        ReconstructedSeriesIn.model_validate({"method_parameters": {"a": 1}})

    with pytest.raises(ValidationError, match="start must not be after end"):
        ReconstructedSeriesIn.model_validate(
            {
                "start": datetime(2026, 3, 2, tzinfo=timezone.utc),
                "end": datetime(2026, 3, 1, tzinfo=timezone.utc),
            }
        )


def test_put_channel_reconstructed_http_contract(monkeypatch):
    from fastapi.testclient import TestClient

    from api.database import get_db
    from api.main import app
    from api.v1.errors import EntityNotFoundError

    conn = MagicMock()
    app.dependency_overrides[get_db] = lambda: conn
    try:
        with TestClient(app) as client:
            # 1) Empty body {} is valid and returns 201 + left_out on created
            mock_recon = MagicMock(
                return_value={
                    "channel_id": 99,
                    "processing_step_id": 7,
                    "rows_written": 10,
                    "left_out": 2,
                    "status": "created",
                }
            )
            monkeypatch.setattr(endpoints.reconstruction_service, "reconstruct_channel", mock_recon)
            resp = client.put("/api/v1/channels/5/reconstructed", json={})
            assert resp.status_code == 201
            assert resp.json() == {
                "channel_id": 99,
                "processing_step_id": 7,
                "rows_written": 10,
                "left_out": 2,
                "status": "created",
            }

            # 2) Unchanged returns 200 + left_out
            mock_recon.return_value["status"] = "unchanged"
            mock_recon.return_value["rows_written"] = 0
            resp2 = client.put("/api/v1/channels/5/reconstructed", json={})
            assert resp2.status_code == 200
            assert resp2.json()["left_out"] == 2

            # 3) Client-supplied values rejected with 422
            resp_bad = client.put(
                "/api/v1/channels/5/reconstructed",
                json={"values": [{"timestamp": START.isoformat(), "value": 1.0}]},
            )
            assert resp_bad.status_code == 422

            # 4) Unknown method/version (ValueError) -> 422
            monkeypatch.setattr(
                endpoints.reconstruction_service,
                "reconstruct_channel",
                MagicMock(side_effect=ValueError("Unknown reconstruction method")),
            )
            resp_unknown = client.put(
                "/api/v1/channels/5/reconstructed",
                json={"method_name": "nope", "method_version": "0.0.1"},
            )
            assert resp_unknown.status_code == 422

            # 5) Missing channel (EntityNotFoundError) -> 404
            monkeypatch.setattr(
                endpoints.reconstruction_service,
                "reconstruct_channel",
                MagicMock(side_effect=EntityNotFoundError("Channel 999 not found.")),
            )
            resp_missing = client.put("/api/v1/channels/999/reconstructed", json={})
            assert resp_missing.status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_reconstruction_service_computes_server_side_with_bounds(monkeypatch):
    from api.v1.services import reconstruction_service

    history = {
        "channel_id": 5,
        "unit_id": 1,
        "events": [
            {
                "event_id": 4,
                "event_kind_name": "Calibration",
                "start_datetime": datetime(2026, 2, 1, 9, 0),
                "readings": [],
                "curve": {
                    "input_unit_id": 1,
                    "input_min": 0.0,
                    "input_max": 20.0,
                    "coefficients": [{"power": 0, "value": -0.5}, {"power": 1, "value": 1.0}],
                },
            }
        ],
    }
    scalar_rows = [
        {"timestamp": datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc), "value": 9.5, "quality_code": None, "observation_id": 1},
    ]
    start = datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 2, 10, 23, 59, tzinfo=timezone.utc)

    monkeypatch.setattr(reconstruction_service.reconstruction_repository, "assert_reconstructable_channel", MagicMock())
    get_hist = MagicMock(return_value=history)
    monkeypatch.setattr(reconstruction_service.calibration_repository, "get_channel_calibration_history", get_hist)
    get_vals = MagicMock(return_value=scalar_rows)
    monkeypatch.setattr(reconstruction_service.value_repository, "get_scalar_values", get_vals)
    upsert = MagicMock(return_value={"channel_id": 88, "processing_step_id": 12, "rows_written": 1, "left_out": 0, "status": "created"})
    monkeypatch.setattr(reconstruction_service.reconstruction_repository, "upsert_reconstructed_series", upsert)

    out = reconstruction_service.reconstruct_channel(
        MagicMock(), 5, start=start, end=end, executed_by_person_id=7
    )

    assert out["left_out"] == 0
    # Full calibration history loaded (no start/end filter on history)
    get_hist.assert_called_once()
    assert len(get_hist.call_args.args) == 2
    # Scalar values loaded with [start, end]
    assert get_vals.call_args.args[1:] == (5, start, end)
    # Persisted with FunctionInfo metadata + start/end ISO UTC bounds
    kwargs = upsert.call_args.kwargs
    assert kwargs["method_name"] == "undo_adjustments"
    assert kwargs["method_version"] == "2.0.0"
    assert kwargs["method_author"] == "modelEAU"
    assert kwargs["method_reference"] == "https://github.com/modelEAU/open_dateaubase"
    assert kwargs["requires_calibration"] is True
    assert kwargs["output_suffix"] == "RECON"
    assert kwargs["description"]
    params = upsert.call_args.args[2]
    assert params["start"] == "2026-02-01T00:00:00Z"
    assert params["end"] == "2026-02-10T23:59:00Z"
    assert params["adjustments"] == [{"event_id": 4, "basis": "reported"}]
    rebuilt_vals = upsert.call_args.args[3]
    assert rebuilt_vals == [{"timestamp": scalar_rows[0]["timestamp"], "value": pytest.approx(10.0)}]


def test_reconstruction_service_raises_when_no_values_in_range(monkeypatch):
    from api.v1.services import reconstruction_service

    monkeypatch.setattr(reconstruction_service.reconstruction_repository, "assert_reconstructable_channel", MagicMock())
    monkeypatch.setattr(
        reconstruction_service.calibration_repository,
        "get_channel_calibration_history",
        MagicMock(return_value={"channel_id": 5, "unit_id": 1, "events": []}),
    )
    monkeypatch.setattr(reconstruction_service.value_repository, "get_scalar_values", MagicMock(return_value=[]))

    with pytest.raises(ValueError, match="no signal values"):
        reconstruction_service.reconstruct_channel(MagicMock(), 5)


def test_the_callers_person_is_the_one_their_membership_names():
    from api.v1.dependencies import caller_person_id

    assert caller_person_id({"user_id": 1, "person_id": 12}) == 12
    assert caller_person_id({"user_id": 0, "person_id": None}) is None


def test_an_event_is_recorded_as_entered_by_the_caller(monkeypatch):
    from api.v1.endpoints import events
    from api.v1.schemas.events import EventIn

    insert = MagicMock(side_effect=lambda conn, data: {"event_id": 1, "event_kind_id": 1, "is_instantaneous": False,
                                                       "start_datetime": START, **data})
    monkeypatch.setattr(events.event_repository, "insert_event", insert)

    events.create_event(EventIn(event_kind_id=1, start_datetime=START, site_id=2), person_id=12, conn=MagicMock())

    assert insert.call_args.args[1]["recorded_by_person_id"] == 12


def test_who_entered_an_event_is_not_the_requests_to_say():
    from api.v1.schemas.equipment import EquipmentEventCreate
    from api.v1.schemas.events import EventIn, EventPatch

    for schema in (EventIn, EventPatch, EquipmentEventCreate):
        assert "recorded_by_person_id" not in schema.model_fields
