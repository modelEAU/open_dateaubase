"""Calibration readings and curves of an event, and a channel's calibration history.

Routers registered in api/v1/router.py:
  - router                  -> prefix /events    (readings and curve of an event)
  - channel_history_router  -> prefix /channels  (calibration history of a channel)
"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response

from api.database import get_db
from ..dependencies import caller_person_id, get_current_user, owner_or_admin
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
from ..schemas.reconstruction import ReconstructedRunOut, ReconstructedSeriesIn, ReconstructedSeriesOut
from ..services import calibration_rules as rules
from ..services import event_recording, reconstruction_service

router = APIRouter()
channel_history_router = APIRouter()
_event_owner = owner_or_admin("Event", "Event_ID", "event_id")


def _get_event(conn, event_id: int) -> dict:
    event = event_repository.get_event_by_id(conn, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found.")
    return event


def _unprocessable(exc: ValueError) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("/{event_id}/readings", response_model=list[CalibrationReadingOut])
def get_event_readings(event_id: int, conn=Depends(get_db, scope="function")):
    """Return the readings recorded during an event."""
    _get_event(conn, event_id)
    return calibration_repository.get_readings(conn, event_id)


@router.put("/{event_id}/readings", response_model=list[CalibrationReadingOut], dependencies=[Depends(_event_owner)])
def put_event_readings(
    event_id: int,
    body: list[CalibrationReadingIn],
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Replace the event's whole set of readings, recording the references they carry.

    Meter references belong to the event and are replaced with its readings;
    standard bottles are shared and kept. The save is all-or-nothing.
    """
    event = _get_event(conn, event_id)
    try:
        event_recording.check_record(conn, event, body, [])
        saved = calibration_repository.replace_readings(
            conn, event, [r.model_dump() for r in body]
        )
        AuditRepository(conn).log(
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


@router.post("/record", response_model=EventRecordOut, status_code=201)
def post_event_record(body: EventRecordIn, conn=Depends(get_db, scope="function")):
    """Create an event with its readings, references and curves, all or nothing."""
    try:
        return event_recording.record_event(conn, body)
    except ValueError as exc:
        raise _unprocessable(exc) from exc


@router.put("/{event_id}/record", response_model=EventRecordOut, dependencies=[Depends(_event_owner)])
def put_event_record(
    event_id: int,
    body: EventRecordPatch,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Replace an event's readings, references and curves, and optionally edit the event."""
    _get_event(conn, event_id)
    event_changes = body.event.model_dump(exclude_none=True) if body.event else {}
    try:
        event = event_repository.update_event(conn, event_id, event_changes)
        assert event is not None
        out = event_recording.write_record(conn, event, body.readings, body.curves)
        AuditRepository(conn).log(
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
def get_event_curves(event_id: int, conn=Depends(get_db, scope="function")):
    """Return the curves recorded at an event, one per channel."""
    _get_event(conn, event_id)
    return calibration_repository.get_curves(conn, event_id)


@router.put("/{event_id}/curve", response_model=CalibrationCurveOut, dependencies=[Depends(_event_owner)])
def put_event_curve(
    event_id: int,
    body: CalibrationCurveIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Create or replace the event's curve for the body's channel."""
    event = _get_event(conn, event_id)
    try:
        rules.check_curve_allowed(event["event_kind_id"])
        rules.check_channels([body.channel_id], event_recording.target_channel_ids(conn, event))
    except ValueError as exc:
        raise _unprocessable(exc) from exc
    saved = calibration_repository.upsert_curve(conn, event_id, body.model_dump())
    AuditRepository(conn).log(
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


@router.delete("/{event_id}/curve", status_code=204, dependencies=[Depends(_event_owner)])
def delete_event_curve(
    event_id: int,
    channel_id: int = Query(...),
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Remove the event's curve for a channel, with its coefficients."""
    _get_event(conn, event_id)
    if not calibration_repository.delete_curve(conn, event_id, channel_id):
        raise HTTPException(
            status_code=404,
            detail=f"Event {event_id} has no curve for channel {channel_id}.",
        )
    AuditRepository(conn).log(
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
    conn=Depends(get_db, scope="function"),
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
    conn=Depends(get_db, scope="function"),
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
def get_channel_reconstructed(channel_id: int, conn=Depends(get_db, scope="function")):
    """The runs recorded for the channel; the first is the current one."""
    return reconstruction_repository.list_runs(conn, channel_id)
