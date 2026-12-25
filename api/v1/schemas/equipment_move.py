"""Pydantic schemas for equipment move endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from .calibration import CalibrationCurveIn, EventRecordOut, CalibrationReadingIn
from .common import UtcDatetime, UtcDatetimeOut, to_utc_naive


class _Request(BaseModel):
    """A request body: a field the API does not know is refused, not ignored."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# The event that goes with a change, saved in the same request
# ---------------------------------------------------------------------------


class EquipmentChangeEventIn(_Request):
    """An event that happened to the equipment when it was moved or rewired.

    It starts at the moment of the change and targets the equipment. Its
    readings and curves belong to the equipment's channels at that moment,
    that is, with the wiring in force from the change on.
    """

    event_kind_id: int
    is_instantaneous: bool = False
    end_datetime: UtcDatetime | None = None
    performed_by_person_id: int | None = None
    notes: str | None = None
    readings: list[CalibrationReadingIn] = []
    curves: list[CalibrationCurveIn] = []

    @model_validator(mode="after")
    def instant_has_no_end(self) -> "EquipmentChangeEventIn":
        if self.is_instantaneous and self.end_datetime is not None:
            raise ValueError("an instantaneous event has no end")
        return self


def _event_ends_after_change(valid_from: UtcDatetime, event: EquipmentChangeEventIn | None) -> None:
    if (
        event is not None
        and event.end_datetime is not None
        and to_utc_naive(event.end_datetime) < to_utc_naive(valid_from)
    ):
        raise ValueError("the event cannot end before the change it goes with")


# ---------------------------------------------------------------------------
# Rewire (close current wiring + open new)
# ---------------------------------------------------------------------------


class EquipmentRewireRequest(_Request):
    """Replace the signal interface behind a piece of equipment, optionally with an event."""

    signal_interface_id: int
    signal_interface_port_id: int | None = None
    valid_from: UtcDatetime
    note: str | None = None
    event: EquipmentChangeEventIn | None = None

    @model_validator(mode="after")
    def event_follows_change(self) -> "EquipmentRewireRequest":
        _event_ends_after_change(self.valid_from, self.event)
        return self


class EquipmentRewireResponse(BaseModel):
    equipment_id: int
    new_wiring_history_id: int
    closed_wiring_history_id: int | None
    event: EventRecordOut | None = None


# ---------------------------------------------------------------------------
# Register interface (first wiring row — no active row must exist)
# ---------------------------------------------------------------------------


class EquipmentRegisterInterfaceRequest(_Request):
    """Open a first EquipmentWiringHistory row for equipment."""

    signal_interface_id: int
    signal_interface_port_id: int | None = None
    valid_from: UtcDatetime | None = None
    note: str | None = None


class EquipmentRegisterInterfaceResponse(BaseModel):
    equipment_id: int
    wiring_history_id: int


# ---------------------------------------------------------------------------
# Relocate (close current location + open new)
# ---------------------------------------------------------------------------


class EquipmentRelocateRequest(_Request):
    """Move equipment to a new sampling point, optionally with an event."""

    sampling_point_id: int
    valid_from: UtcDatetime
    notes: str | None = None
    campaign_id: int | None = None
    event: EquipmentChangeEventIn | None = None

    @model_validator(mode="after")
    def event_follows_change(self) -> "EquipmentRelocateRequest":
        _event_ends_after_change(self.valid_from, self.event)
        return self


class EquipmentRelocateResponse(BaseModel):
    equipment_id: int
    new_location_history_id: int
    closed_location_history_id: int | None
    event: EventRecordOut | None = None


class EquipmentPeriodEndRequest(_Request):
    """End the equipment's current wiring or location without opening another."""

    valid_to: UtcDatetime


class EquipmentPeriodEndResponse(BaseModel):
    equipment_id: int
    closed_history_id: int


# ---------------------------------------------------------------------------
# Point-in-time queries
# ---------------------------------------------------------------------------


class WiringAtTimeResponse(BaseModel):
    equipment_id: int
    at_time: UtcDatetimeOut
    history_id: int | None
    signal_interface_id: int | None
    signal_interface_port_id: int | None
    signal_interface_port_identifier: str | None = None
    signal_interface_name: str | None
    equipment_identifier: str | None
    valid_from: UtcDatetimeOut | None
    valid_to: UtcDatetimeOut | None


class LocationAtTimeResponse(BaseModel):
    equipment_id: int
    at_time: UtcDatetimeOut
    history_id: int | None
    sampling_point_id: int | None
    sampling_point_name: str | None
    valid_from: UtcDatetimeOut | None
    valid_to: UtcDatetimeOut | None


class ActiveCampaignDeploymentResponse(BaseModel):
    """The still-running campaign whose deployment placed this equipment, if any
    (consistency audit F13). ``campaign_id`` is None when no open campaign row
    exists — reconfiguring then closes no running campaign's deployment."""

    equipment_id: int
    campaign_id: int | None
    campaign_name: str | None
    equipment_location_history_id: int | None
    sampling_point_id: int | None
    sampling_point_name: str | None


# ---------------------------------------------------------------------------
# What a change would do to stored readings
# ---------------------------------------------------------------------------


class ChangedChannel(BaseModel):
    """A channel whose stored readings are affected, with how many of them."""

    channel_id: int
    name: str | None
    observations: int


class ChannelOffer(BaseModel):
    """A channel readings recorded with the change can be given for."""

    channel_id: int
    name: str | None
    parameter_id: int | None
    unit_id: int | None


class EquipmentChangePreview(BaseModel):
    """The effect of a move or rewire on readings already stored, before it is made.

    Nothing about the readings is rewritten by the change: which sensor and
    which place a reading belongs to is worked out from the history periods
    whenever it is read. The counts are of the readings stamped from
    ``effective_from`` on that will be read differently afterwards.

    ``kind`` is ``move``: ``changing_place`` are the sensor's readings that
    change place. ``kind`` is ``rewire``: ``leaving`` stop being this sensor's
    and ``joining`` start to be. ``undetermined`` are readings that the stored
    wiring does not tie to one sensor, before or after the change (the interface
    is shared and the channel has no port); they are in none of the other
    counts. Processed series derived from these channels follow the sensor
    but are not counted. ``event_channels`` are the channels readings
    recorded with the change can be given for: the ones connected to the sensor
    from the moment of the change.
    """

    equipment_id: int
    kind: Literal["move", "rewire"]
    effective_from: UtcDatetimeOut
    changing_place: list[ChangedChannel]
    leaving: list[ChangedChannel]
    joining: list[ChangedChannel]
    undetermined: list[ChangedChannel]
    event_channels: list[ChannelOffer]
