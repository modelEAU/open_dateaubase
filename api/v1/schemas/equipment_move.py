"""Pydantic schemas for equipment move endpoints."""

from __future__ import annotations

from pydantic import BaseModel

from .common import UtcDatetime, UtcDatetimeOut


# ---------------------------------------------------------------------------
# Rewire (close current wiring + open new)
# ---------------------------------------------------------------------------


class EquipmentRewireRequest(BaseModel):
    """Replace the signal interface behind a piece of equipment."""

    signal_interface_id: int
    signal_interface_port_id: int | None = None
    valid_from: UtcDatetime
    note: str | None = None


class EquipmentRewireResponse(BaseModel):
    equipment_id: int
    new_wiring_history_id: int
    closed_wiring_history_id: int | None


# ---------------------------------------------------------------------------
# Register interface (first wiring row — no active row must exist)
# ---------------------------------------------------------------------------


class EquipmentRegisterInterfaceRequest(BaseModel):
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


class EquipmentRelocateRequest(BaseModel):
    """Move equipment to a new sampling point."""

    sampling_point_id: int
    valid_from: UtcDatetime
    notes: str | None = None
    campaign_id: int | None = None


class EquipmentRelocateResponse(BaseModel):
    equipment_id: int
    new_location_history_id: int
    closed_location_history_id: int | None


class EquipmentPeriodEndRequest(BaseModel):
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
