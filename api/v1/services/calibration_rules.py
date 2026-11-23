"""Which events may carry calibration readings or curves, and what they must contain."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone

from ..errors import ConflictError
from ..schemas.calibration import CalibrationCurveIn, CalibrationReadingIn
from ..vocabulary import EVENT_KIND_CALIBRATION as CALIBRATION
from ..vocabulary import EVENT_KIND_CLEANING as CLEANING
from ..vocabulary import EVENT_KIND_VALIDATION as VALIDATION

#: Event columns a recorded calibration depends on.
LOCKED_EVENT_FIELDS = (
    "event_kind_id",
    "start_datetime",
    "channel_id",
    "equipment_id",
    "signal_interface_id",
    "data_acquisition_system_id",
    "sampling_point_id",
    "process_unit_id",
    "site_id",
    "campaign_id",
)

READING_KINDS = frozenset({CALIBRATION, CLEANING, VALIDATION})
CURVE_KINDS = frozenset({CALIBRATION})
REFERENCE_REQUIRED_KINDS = frozenset({CALIBRATION, VALIDATION})


def check_readings_allowed(event_kind_id: int) -> None:
    """Raise ValueError unless the event kind can carry readings."""
    if event_kind_id not in READING_KINDS:
        raise ValueError(
            "Readings can only be recorded on a Calibration, Cleaning or Validation event."
        )


def check_curve_allowed(event_kind_id: int) -> None:
    """Raise ValueError unless the event kind can carry a curve."""
    if event_kind_id not in CURVE_KINDS:
        raise ValueError("A calibration curve can only be recorded on a Calibration event.")


def check_references(event_kind_id: int, readings: Iterable[CalibrationReadingIn]) -> None:
    """Raise ValueError when a reading lacks the reference its event kind requires."""
    if event_kind_id not in REFERENCE_REQUIRED_KINDS:
        return
    for position, reading in enumerate(readings, start=1):
        if reading.reference_observation_id is None and reading.reference is None:
            raise ValueError(
                f"reading {position} needs a reference_observation_id or a reference: Calibration and "
                "Validation readings must be compared against a reference."
            )


def check_channels(channel_ids: Iterable[int], allowed_channel_ids: set[int]) -> None:
    """Raise ValueError for a channel that is not among the event target's channels."""
    for channel_id in dict.fromkeys(channel_ids):
        if channel_id not in allowed_channel_ids:
            raise ValueError(
                f"channel {channel_id} is not the event's target channel nor a channel "
                "of its target equipment."
            )


def _naive_utc(value):
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def check_event_change(event: dict, changes: dict, has_record: bool) -> None:
    """Raise ConflictError when a change would orphan the event's readings or curves."""
    if not has_record:
        return
    changed = [
        field
        for field in LOCKED_EVENT_FIELDS
        if changes.get(field) is not None and _naive_utc(changes[field]) != _naive_utc(event.get(field))
    ]
    if changed:
        raise ConflictError(
            f"Event {event['event_id']} has readings or a curve, so {', '.join(changed)} "
            "cannot change; delete its readings and curves first."
        )


def check_one_curve_per_channel(curves: Iterable[CalibrationCurveIn]) -> None:
    """Raise ValueError when two curves are given for one channel."""
    seen: set[int] = set()
    for curve in curves:
        if curve.channel_id in seen:
            raise ValueError(f"more than one curve for channel {curve.channel_id}")
        seen.add(curve.channel_id)


def check_unique_readings(readings: Iterable[CalibrationReadingIn]) -> None:
    """Raise ValueError when a channel has two readings against the same (or no) reference."""
    seen: set[tuple[int, int | None]] = set()
    for position, reading in enumerate(readings, start=1):
        if reading.reference is not None:
            continue
        key = (reading.channel_id, reading.reference_observation_id)
        if key in seen:
            raise ValueError(
                f"reading {position} repeats channel {reading.channel_id} against the same "
                "reference; a channel has one reading per reference."
            )
        seen.add(key)
