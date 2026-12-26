"""Recording an event together with its calibration readings and curves."""

from __future__ import annotations

from ..repositories import calibration_repository, event_repository
from ..schemas.calibration import (
    CalibrationCurveIn,
    CalibrationCurveOut,
    CalibrationReadingIn,
    CalibrationReadingOut,
    EventRecordIn,
    EventRecordOut,
)
from ..schemas.events import EventOut
from . import calibration_rules as rules


def target_channel_ids(conn, event: dict) -> set[int]:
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


def check_record(
    conn,
    event: dict,
    readings: list[CalibrationReadingIn],
    curves: list[CalibrationCurveIn],
) -> None:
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
            target_channel_ids(conn, event),
        )


def write_record(
    conn,
    event: dict,
    readings: list[CalibrationReadingIn],
    curves: list[CalibrationCurveIn],
) -> EventRecordOut:
    """Replace the event's readings and curves with these; the caller owns the transaction."""
    check_record(conn, event, readings, curves)
    saved_readings = calibration_repository.replace_readings(
        conn, event, [r.model_dump() for r in readings]
    )
    saved_curves = calibration_repository.replace_curves(
        conn, event["event_id"], [c.model_dump() for c in curves]
    )
    return EventRecordOut(
        event=EventOut(**event),
        readings=[CalibrationReadingOut(**r) for r in saved_readings],
        curves=[CalibrationCurveOut(**c) for c in saved_curves],
    )


def record_event(conn, body: EventRecordIn) -> EventRecordOut:
    """Create the event with its readings, references and curves; the caller owns the transaction."""
    event = event_repository.insert_event(conn, body.event.model_dump())
    return write_record(conn, event, body.readings, body.curves)
