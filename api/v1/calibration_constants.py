"""Calibration rules constants shared by repositories and services."""

from __future__ import annotations

from .vocabulary import EVENT_KIND_CALIBRATION as CALIBRATION
from .vocabulary import EVENT_KIND_CLEANING as CLEANING
from .vocabulary import EVENT_KIND_VALIDATION as VALIDATION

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
