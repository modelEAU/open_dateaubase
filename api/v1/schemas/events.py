"""Pydantic models for Event and EventKind request/response shapes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ._generated import EventKindBase
from .common import UtcDatetime, UtcDatetimeOut


def _cmp_utc(dt: datetime) -> datetime:
    """Normalize tz-aware datetimes to naive UTC for comparison."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo is not None else dt


# ---------------------------------------------------------------------------
# EventKind schemas
# ---------------------------------------------------------------------------


class EventKindOut(BaseModel):
    event_kind_id: int
    name: str
    description: Optional[str] = None


class EventKindIn(EventKindBase):
    pass


# ---------------------------------------------------------------------------
# Event schemas
# ---------------------------------------------------------------------------

# The 8 exclusive-arc FK field names (Python snake_case).
_ARC_FIELDS = (
    "channel_id",
    "equipment_id",
    "signal_interface_id",
    "data_acquisition_system_id",
    "sampling_point_id",
    "process_unit_id",
    "site_id",
    "campaign_id",
)


class EventOut(BaseModel):
    event_id: int
    event_kind_id: int
    event_kind_name: Optional[str] = None
    is_instantaneous: bool
    start_datetime: UtcDatetimeOut
    end_datetime: Optional[UtcDatetimeOut] = None
    performed_by_person_id: Optional[int] = None
    recorded_by_person_id: Optional[int] = None
    notes: Optional[str] = None
    # Exclusive-arc target FKs (exactly one non-NULL in a valid row)
    channel_id: Optional[int] = None
    equipment_id: Optional[int] = None
    signal_interface_id: Optional[int] = None
    data_acquisition_system_id: Optional[int] = None
    sampling_point_id: Optional[int] = None
    process_unit_id: Optional[int] = None
    site_id: Optional[int] = None
    campaign_id: Optional[int] = None


class EventIn(BaseModel):
    event_kind_id: int
    is_instantaneous: bool = False
    start_datetime: UtcDatetime
    end_datetime: Optional[UtcDatetime] = None
    performed_by_person_id: Optional[int] = None
    notes: Optional[str] = None
    # Exclusive-arc target FKs — exactly one must be provided
    channel_id: Optional[int] = None
    equipment_id: Optional[int] = None
    signal_interface_id: Optional[int] = None
    data_acquisition_system_id: Optional[int] = None
    sampling_point_id: Optional[int] = None
    process_unit_id: Optional[int] = None
    site_id: Optional[int] = None
    campaign_id: Optional[int] = None

    @model_validator(mode="after")
    def exactly_one_target(self) -> "EventIn":
        count = sum(
            1 for field in _ARC_FIELDS if getattr(self, field) is not None
        )
        if count != 1:
            raise ValueError(
                f"exactly one target required — {count} arc FK(s) provided "
                f"(must be exactly 1 of: {', '.join(_ARC_FIELDS)})"
            )
        return self

    @model_validator(mode="after")
    def valid_interval(self) -> "EventIn":
        if self.is_instantaneous and self.end_datetime is not None:
            raise ValueError(
                "end_datetime must be None when is_instantaneous is True"
            )
        if (
            self.end_datetime is not None
            and _cmp_utc(self.end_datetime) < _cmp_utc(self.start_datetime)
        ):
            raise ValueError(
                "end_datetime must be greater than or equal to start_datetime"
            )
        return self


ArcField = Literal[
    "channel_id",
    "equipment_id",
    "signal_interface_id",
    "data_acquisition_system_id",
    "sampling_point_id",
    "process_unit_id",
    "site_id",
    "campaign_id",
]


class EventContextTarget(BaseModel):
    """One thing a stream was part of, and the stretch of time it was part of it.

    ``valid_from``/``valid_to`` bound the membership; an end left out is open."""

    arc: ArcField
    id: int
    valid_from: Optional[UtcDatetime] = None
    valid_to: Optional[UtcDatetime] = None


class EventContextQuery(BaseModel):
    """Events filed on any of ``targets`` while that target was in force, inside
    the ``window_start``..``window_end`` view."""

    targets: list[EventContextTarget] = Field(min_length=1, max_length=200)
    window_start: Optional[UtcDatetime] = None
    window_end: Optional[UtcDatetime] = None


class EventPatch(BaseModel):
    """Partial update — all fields optional, arc-FK invariant re-checked if any FK provided."""

    event_kind_id: Optional[int] = None
    is_instantaneous: Optional[bool] = None
    start_datetime: Optional[UtcDatetime] = None
    end_datetime: Optional[UtcDatetime] = None
    performed_by_person_id: Optional[int] = None
    notes: Optional[str] = None
    channel_id: Optional[int] = None
    equipment_id: Optional[int] = None
    signal_interface_id: Optional[int] = None
    data_acquisition_system_id: Optional[int] = None
    sampling_point_id: Optional[int] = None
    process_unit_id: Optional[int] = None
    site_id: Optional[int] = None
    campaign_id: Optional[int] = None

    @model_validator(mode="after")
    def valid_interval(self) -> "EventPatch":
        if self.is_instantaneous is True and self.end_datetime is not None:
            raise ValueError(
                "end_datetime must be None when is_instantaneous is True"
            )
        if (
            self.start_datetime is not None
            and self.end_datetime is not None
            and _cmp_utc(self.end_datetime) < _cmp_utc(self.start_datetime)
        ):
            raise ValueError(
                "end_datetime must be greater than or equal to start_datetime"
            )
        return self
