"""Calibration readings and curves of an event, and a channel's calibration history.

Routers registered in api/v1/router.py:
  - router                  -> prefix /events    (readings and curve of an event)
  - channel_history_router  -> prefix /channels  (calibration history of a channel)
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from api.database import get_db, transaction
from ..dependencies import caller_person_id, get_current_user
from ..repositories import calibration_repository, event_repository, reconstruction_repository
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..schemas.common import UtcDatetime
from ..schemas.calibration import (
    CalibrationCurveIn,
    CalibrationCurveOut,
    CalibrationHistoryOut,
    CalibrationReadingIn,
    CalibrationReadingOut,
    EventRecordIn,
    EventRecordOut,
    EventRecordPatch,
)
from ..schemas.events import EventOut
from ..schemas.reconstruction import ReconstructedRunOut, ReconstructedSeriesIn, ReconstructedSeriesOut
from ..services import calibration_rules as rules
from ..services import reconstruction_service

router = APIRouter()
channel_history_router = APIRouter()


def _get_event(conn, event_id: int) -> dict:
    event = event_repository.get_event_by_id(conn, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found.")
    return event


def _unprocessable(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _target_channel_ids(conn, event: dict) -> set[int]:
    """Channels an event may hold readings for: its target channel or its equipment's channels."""
    if event.get("channel_id") is not None:
        return {event["channel_id"]}
    if event.get("equipment_id") is not None:
        return calibration_repository.get_equipment_channel_ids(
            conn, event["equipment_id"], event["start_datetime"]
        )
    raise ValueError(
        "Readings and curves can only be recorded on an event that targets a channel or an equipment."
    )


@router.get("/{event_id}/readings", response_model=list[CalibrationReadingOut])
def get_event_readings(event_id: int, conn=Depends(get_db)):
    """Return the readings recorded during an event."""
    _get_event(conn, event_id)
    return calibration_repository.get_readings(conn, event_id)


def _check_record(conn, event: dict, readings, curves) -> None:
    """Raise ValueError unless the event may carry these readings and curves."""
    if readings:
        rules.check_readings_allowed(event["event_kind_id"])
        rules.check_references(event["event_kind_id"], readings)
        rules.check_unique_readings(readings)
    if curves:
        rules.check_curve_allowed(event["event_kind_id"])
        rules.check_one_curve_per_channel(curves)
    if readings or curves:
        rules.check_channels(
            [r.channel_id for r in readings] + [c.channel_id for c in curves],
            _target_channel_ids(conn, event),
        )


@router.put("/{event_id}/readings", response_model=list[CalibrationReadingOut])
def put_event_readings(
    event_id: int,
    body: list[CalibrationReadingIn],
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Replace the event's whole set of readings, recording the references they carry.

    Meter references belong to the event and are replaced with its readings;
    standard bottles are shared and kept. The save is all-or-nothing.
    """
    event = _get_event(conn, event_id)
    try:
        _check_record(conn, event, body, [])
        with transaction(conn) as tx:
            saved = calibration_repository.replace_readings(
                tx, event, [r.model_dump() for r in body]
            )
            AuditRepository(tx).log(
                action="UPDATE",
                resource_type="CalibrationReading",
                resource_id=str(event_id),
                **audit_actor_kwargs(
                    user,
                    {
                        "event_id": event_id,
                        "reading_count": len(saved),
                        "channel_ids": sorted({r["channel_id"] for r in saved}),
                    },
                ),
            )
            return saved
    except ValueError as exc:
        raise _unprocessable(exc) from exc


def _write_record(tx, event: dict, readings, curves) -> EventRecordOut:
    _check_record(tx, event, readings, curves)
    saved_readings = calibration_repository.replace_readings(
        tx, event, [r.model_dump() for r in readings]
    )
    saved_curves = calibration_repository.replace_curves(
        tx, event["event_id"], [c.model_dump() for c in curves]
    )
    return EventRecordOut(
        event=EventOut(**event),
        readings=[CalibrationReadingOut(**r) for r in saved_readings],
        curves=[CalibrationCurveOut(**c) for c in saved_curves],
    )


@router.post("/record", response_model=EventRecordOut, status_code=201)
def post_event_record(body: EventRecordIn, conn=Depends(get_db)):
    """Create an event with its readings, references and curves, all or nothing."""
    try:
        with transaction(conn) as tx:
            event = event_repository.insert_event(tx, body.event.model_dump())
            return _write_record(tx, event, body.readings, body.curves)
    except ValueError as exc:
        raise _unprocessable(exc) from exc


@router.put("/{event_id}/record", response_model=EventRecordOut)
def put_event_record(
    event_id: int,
    body: EventRecordPatch,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Replace an event's readings, references and curves, and optionally edit the event."""
    _get_event(conn, event_id)
    event_changes = body.event.model_dump(exclude_none=True) if body.event else {}
    try:
        with transaction(conn) as tx:
            event = event_repository.update_event(tx, event_id, event_changes)
            assert event is not None
            out = _write_record(tx, event, body.readings, body.curves)
            AuditRepository(tx).log(
                action="UPDATE",
                resource_type="Event",
                resource_id=str(event_id),
                **audit_actor_kwargs(
                    user,
                    {
                        "event_fields": sorted(event_changes.keys()),
                        "reading_count": len(out.readings),
                        "curve_count": len(out.curves),
                    },
                ),
            )
            return out
    except ValueError as exc:
        raise _unprocessable(exc) from exc


@router.get("/{event_id}/curve", response_model=list[CalibrationCurveOut])
def get_event_curves(event_id: int, conn=Depends(get_db)):
    """Return the curves recorded at an event, one per channel."""
    _get_event(conn, event_id)
    return calibration_repository.get_curves(conn, event_id)


@router.put("/{event_id}/curve", response_model=CalibrationCurveOut)
def put_event_curve(
    event_id: int,
    body: CalibrationCurveIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Create or replace the event's curve for the body's channel."""
    event = _get_event(conn, event_id)
    try:
        rules.check_curve_allowed(event["event_kind_id"])
        rules.check_channels([body.channel_id], _target_channel_ids(conn, event))
    except ValueError as exc:
        raise _unprocessable(exc) from exc
    with transaction(conn) as tx:
        saved = calibration_repository.upsert_curve(tx, event_id, body.model_dump())
        AuditRepository(tx).log(
            action="UPDATE",
            resource_type="CalibrationCurve",
            resource_id=str(saved.get("calibration_curve_id") or event_id),
            **audit_actor_kwargs(
                user,
                {
                    "event_id": event_id,
                    "channel_id": body.channel_id,
                    "coefficient_count": len(body.coefficients),
                },
            ),
        )
        return saved


@router.delete("/{event_id}/curve", status_code=204)
def delete_event_curve(
    event_id: int,
    channel_id: int = Query(...),
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Remove the event's curve for a channel, with its coefficients."""
    _get_event(conn, event_id)
    with transaction(conn) as tx:
        if not calibration_repository.delete_curve(tx, event_id, channel_id):
            raise HTTPException(
                status_code=404,
                detail=f"Event {event_id} has no curve for channel {channel_id}.",
            )
        AuditRepository(tx).log(
            action="DELETE",
            resource_type="CalibrationCurve",
            resource_id=str(event_id),
            **audit_actor_kwargs(user, {"event_id": event_id, "channel_id": channel_id}),
        )
    return Response(status_code=204)


@channel_history_router.get(
    "/{channel_id}/calibration-history",
    response_model=CalibrationHistoryOut,
    summary="Calibration, cleaning and validation history of a channel",
)
def get_channel_calibration_history(
    channel_id: int,
    from_: UtcDatetime | None = Query(None, alias="from"),
    to: UtcDatetime | None = Query(None),
    conn=Depends(get_db),
):
    """Events with readings or a curve for the channel, oldest first, references resolved."""
    history = calibration_repository.get_channel_calibration_history(
        conn, channel_id, from_, to
    )
    if history is None:
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} not found.")
    return history


@channel_history_router.put(
    "/{channel_id}/reconstructed",
    response_model=ReconstructedSeriesOut,
    summary="Record a reconstruction run of the channel",
)
def put_channel_reconstructed(
    channel_id: int,
    response: Response,
    body: ReconstructedSeriesIn = Body(default_factory=ReconstructedSeriesIn),
    person_id: int | None = Depends(caller_person_id),
    conn=Depends(get_db),
):
    """Reconstruct the channel server-side with its calibration adjustments undone.

    A run is identified by its recipe. The same recipe again returns the
    existing run (200); a changed recipe or calibration history creates a new
    run with its own step and channel (201), and earlier runs stay. The caller's
    person in the organization is recorded as who ran it.
    """
    try:
        out = reconstruction_service.reconstruct_channel(
            conn,
            channel_id,
            method_name=body.method_name,
            method_version=body.method_version,
            start=body.start,
            end=body.end,
            executed_by_person_id=person_id,
        )
    except ValueError as exc:
        raise _unprocessable(exc) from exc
    response.status_code = 201 if out["status"] == "created" else 200
    return out


@channel_history_router.get(
    "/{channel_id}/reconstructed",
    response_model=list[ReconstructedRunOut],
    summary="Reconstruction runs of the channel, newest first",
)
def get_channel_reconstructed(channel_id: int, conn=Depends(get_db)):
    """The runs recorded for the channel; the first is the current one."""
    return reconstruction_repository.list_runs(conn, channel_id)
