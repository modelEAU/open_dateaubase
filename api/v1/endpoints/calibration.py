"""Calibration readings and curves of an event, and a channel's calibration history.

Routers registered in api/v1/router.py:
  - router                  -> prefix /events    (readings and curve of an event)
  - channel_history_router  -> prefix /channels  (calibration history of a channel)
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.database import get_db
from ..repositories import calibration_repository, event_repository, reconstruction_repository
from ..schemas.calibration import (
    CalibrationCurveIn,
    CalibrationCurveOut,
    CalibrationHistoryOut,
    CalibrationReadingIn,
    CalibrationReadingOut,
    ReferenceObservationIn,
    ReferenceObservationOut,
)
from ..schemas.reconstruction import ReconstructedSeriesIn, ReconstructedSeriesOut
from ..services import calibration_rules as rules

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


@router.put("/{event_id}/readings", response_model=list[CalibrationReadingOut])
def put_event_readings(event_id: int, body: list[CalibrationReadingIn], conn=Depends(get_db)):
    """Replace the event's whole set of readings."""
    event = _get_event(conn, event_id)
    try:
        rules.check_readings_allowed(event["event_kind_id"])
        rules.check_references(event["event_kind_id"], body)
        rules.check_channels((r.channel_id for r in body), _target_channel_ids(conn, event))
    except ValueError as exc:
        raise _unprocessable(exc) from exc
    return calibration_repository.replace_readings(
        conn, event_id, [r.model_dump() for r in body]
    )


@router.post(
    "/{event_id}/reference-observations", response_model=ReferenceObservationOut, status_code=201
)
def create_reference_observation(
    event_id: int, body: ReferenceObservationIn, conn=Depends(get_db)
):
    """Record a standard bottle or meter value as a lab observation to use as a reading's reference."""
    event = _get_event(conn, event_id)
    try:
        rules.check_readings_allowed(event["event_kind_id"])
        return calibration_repository.create_reference_observation(
            conn, event, body.model_dump()
        )
    except ValueError as exc:
        raise _unprocessable(exc) from exc


@router.get("/{event_id}/curve", response_model=list[CalibrationCurveOut])
def get_event_curves(event_id: int, conn=Depends(get_db)):
    """Return the curves recorded at an event, one per channel."""
    _get_event(conn, event_id)
    return calibration_repository.get_curves(conn, event_id)


@router.put("/{event_id}/curve", response_model=CalibrationCurveOut)
def put_event_curve(event_id: int, body: CalibrationCurveIn, conn=Depends(get_db)):
    """Create or replace the event's curve for the body's channel."""
    event = _get_event(conn, event_id)
    try:
        rules.check_curve_allowed(event["event_kind_id"])
        rules.check_channels([body.channel_id], _target_channel_ids(conn, event))
    except ValueError as exc:
        raise _unprocessable(exc) from exc
    return calibration_repository.upsert_curve(conn, event_id, body.model_dump())


@router.delete("/{event_id}/curve", status_code=204)
def delete_event_curve(event_id: int, channel_id: int = Query(...), conn=Depends(get_db)):
    """Remove the event's curve for a channel, with its coefficients."""
    _get_event(conn, event_id)
    if not calibration_repository.delete_curve(conn, event_id, channel_id):
        raise HTTPException(
            status_code=404,
            detail=f"Event {event_id} has no curve for channel {channel_id}.",
        )
    return Response(status_code=204)


@channel_history_router.get(
    "/{channel_id}/calibration-history",
    response_model=CalibrationHistoryOut,
    summary="Calibration, cleaning and validation history of a channel",
)
def get_channel_calibration_history(
    channel_id: int,
    from_: datetime | None = Query(None, alias="from"),
    to: datetime | None = Query(None),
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
    summary="Create or replace the channel's reconstructed series",
)
def put_channel_reconstructed(
    channel_id: int, body: ReconstructedSeriesIn, conn=Depends(get_db)
):
    """The channel with its calibration adjustments undone, as one derived channel.

    A channel has a single reconstructed series: a repeat call replaces its
    values and step parameters in place, and changes nothing if they are the same.
    """
    return reconstruction_repository.upsert_reconstructed_series(
        conn,
        channel_id,
        body.method_parameters,
        [v.model_dump() for v in body.values],
    )
