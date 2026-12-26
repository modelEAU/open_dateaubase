"""Pydantic schemas for Equipment resources."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from ._generated import EquipmentModelBase
from .common import UtcDatetime, UtcDatetimeOut


class EquipmentOut(BaseModel):
    equipment_id: int
    identifier: str
    serial_number: str | None
    model_id: int | None
    model_name: str | None
    manufacturer: str | None
    owner: str | None
    purchase_date: str | None
    manual_location: str | None = None


class SensorLastCalibrationOut(BaseModel):
    """A sensor in use, with its most recent calibration; the calibration fields are null when none is recorded.

    ``recorded_on_channel_*`` name the channel the calibration was recorded on, and are null when
    it was recorded on the sensor itself. ``shared_connection_calibration`` is true when a more
    recent calibration was recorded on a channel shared by several sensors and could not be tied to one.
    """

    equipment_id: int
    identifier: str
    model_name: str | None
    sampling_point_id: int
    sampling_point_name: str
    site_id: int
    site_name: str
    last_calibration_event_id: int | None
    last_calibration_at: UtcDatetimeOut | None
    performed_by_person_id: int | None
    performed_by_name: str | None
    recorded_on_channel_id: int | None
    recorded_on_channel_tag: str | None
    shared_connection_calibration: bool
    age_days: int | None


class SensorsLastCalibrationOut(BaseModel):
    """The sensors in use, and how many installed equipment are left out for want of a recorded kind."""

    sensors: list[SensorLastCalibrationOut]
    unclassified_count: int


class EquipmentEventOut(BaseModel):
    event_id: int
    event_type_id: int
    event_type_name: str | None
    is_instantaneous: bool
    start_datetime: UtcDatetimeOut
    end_datetime: UtcDatetimeOut | None
    performed_by_person_id: int | None
    performed_by_name: str | None
    recorded_by_person_id: int | None
    recorded_by_name: str | None
    notes: str | None


class InstallationOut(BaseModel):
    installation_id: int
    sampling_location_id: int
    location_name: str | None
    installed_date: UtcDatetimeOut
    removed_date: UtcDatetimeOut | None
    campaign_id: int | None
    campaign_name: str | None
    notes: str | None


class EquipmentIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=100)
    serial_number: str | None = None
    model_id: int | None = None
    owner: str | None = None
    purchase_date: str | None = None  # ISO date string, e.g. "2024-01-15"
    manual_location: str | None = Field(default=None, max_length=1000)


class EquipmentPatch(BaseModel):
    """Partial update schema for Equipment - all fields optional."""

    identifier: str | None = Field(default=None, min_length=1, max_length=100)
    serial_number: str | None = None
    model_id: int | None = None
    owner: str | None = None
    purchase_date: str | None = None
    manual_location: str | None = Field(default=None, max_length=1000)

    @field_validator("identifier")
    @classmethod
    def _identifier_cannot_be_cleared(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("an equipment keeps its identifier; send a new one or omit the field")
        return value


class EquipmentModelLookupOut(BaseModel):
    """Lightweight equipment model info for dropdowns."""

    model_id: int
    model_name: str
    manufacturer: str


class EquipmentModelIn(EquipmentModelBase):
    pass


class EquipmentModelOut(BaseModel):
    model_id: int
    equipment_model: str
    method: str | None = None
    functions: str | None = None
    manufacturer: str
    equipment_kind_id: int | None = None


class EquipmentLifecycleOut(BaseModel):
    equipment: EquipmentOut
    installations: list[InstallationOut]
    events: list[EquipmentEventOut]


class EquipmentEventKindOut(BaseModel):
    event_type_id: int
    event_type_name: str
    description: str | None = None


class EquipmentEventCreate(BaseModel):
    equipment_id: int
    event_type_id: int
    is_instantaneous: bool = False
    start_datetime: UtcDatetime
    end_datetime: UtcDatetime | None = None
    performed_by_person_id: int | None = None
    notes: str | None = None


class EquipmentLifecycleActionRequest(BaseModel):
    """Request body for commission / decommission endpoints."""

    notes: str | None = None
    performed_by_person_id: int | None = None


class EquipmentLifecycleActionResponse(BaseModel):
    """Response for commission / decommission endpoints."""

    equipment_id: int
    is_active: bool
    equipment_event_id: int


class EquipmentModelParameterIn(BaseModel):
    parameter_id: int


class EquipmentModelParameterOut(BaseModel):
    model_id: int
    parameter_id: int
    parameter_name: str | None = None


class EquipmentModelProcedureIn(BaseModel):
    procedure_id: int


class EquipmentModelProcedureOut(BaseModel):
    model_id: int
    procedure_id: int
    procedure_name: str | None = None
    curated: bool = Field(False, description="Shared by every organization; none may remove it")


class EquipmentStoryOut(BaseModel):
    """Read-only Equipment Report aggregate (see equipment_repository.get_equipment_story)."""

    equipment: dict
    campaigns: list[dict]
    location_history: list[dict]
    events: list[dict]
    streams: list[dict]
    annotations: list[dict]
