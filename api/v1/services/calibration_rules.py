"""Which events may carry calibration readings or curves, and what they must contain."""

from __future__ import annotations

from collections.abc import Iterable

from ..schemas.calibration import CalibrationReadingIn

CALIBRATION = 1
CLEANING = 2
VALIDATION = 7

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
        if reading.reference_observation_id is None:
            raise ValueError(
                f"reading {position} needs a reference_observation_id: Calibration and "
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
