"""Pydantic schemas for Campaign resources."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import UtcDatetime, UtcDatetimeOut


class CampaignOut(BaseModel):
    campaign_id: int
    campaign_kind_id: int
    campaign_kind_name: str | None
    # Campaigns are multi-site; sites are derived from sampling-location membership.
    site_ids: list[int] = []
    site_names: list[str] = []
    name: str
    description: str | None
    start_date: UtcDatetimeOut | None
    end_date: UtcDatetimeOut | None
    responsible_person_id: int | None = None
    responsible_person_name: str | None = None


class CampaignIn(BaseModel):
    name: str
    campaign_kind_id: int
    description: str | None = None
    start_date: str | None = None  # ISO datetime string e.g. "2024-06-01T00:00:00"
    end_date: str | None = None
    responsible_person_id: int | None = None


class CampaignPatch(BaseModel):
    """Partial update schema for Campaign - all fields optional."""

    name: str | None = None
    campaign_kind_id: int | None = None
    description: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    responsible_person_id: int | None = None


class CampaignKindOut(BaseModel):
    """Campaign type info for dropdowns."""

    campaign_kind_id: int
    name: str
    description: str | None = None


class CampaignContextOut(BaseModel):
    """Full context for a campaign — locations, equipment, parameters, metadata."""

    campaign: CampaignOut
    sampling_locations: list[dict]
    equipment: list[dict]
    parameters: list[dict]
    metadata_count: int
    time_range_start: UtcDatetimeOut | None
    time_range_end: UtcDatetimeOut | None


class CampaignOverviewOut(BaseModel):
    """Read-only Campaign Report aggregate (see campaign_repository.get_campaign_overview)."""

    campaign: CampaignOut
    watershed: dict | None
    sampling_points: list[dict]
    data_acquisition_systems: list[dict]
    equipment: list[dict]
    lab_series: list[dict]
    lab_panels: list[dict]
    annotations: list[dict]
    freshness: list[dict]


class DeploymentOut(BaseModel):
    """A deployment pairs equipment with a sampling point for a campaign."""

    equipment_id: int
    equipment_identifier: str | None
    sampling_point_id: int | None
    sampling_point_name: str | None
    installation_id: int | None
    installed_date: UtcDatetimeOut | None


class DeploymentCreateIn(BaseModel):
    """Input for creating a deployment."""

    equipment_id: int
    sampling_point_id: int
    valid_from: UtcDatetime | None = None
    notes: str | None = None


class DeploymentCreateOut(BaseModel):
    """Output after creating a deployment."""

    installation_id: int




CampaignRole = Literal["admin", "editor", "viewer"]


class CollaboratorOut(BaseModel):
    user_id: int
    email: str
    full_name: str
    role: CampaignRole


class CampaignRoleIn(BaseModel):
    role: CampaignRole


class CampaignChannelOut(BaseModel):
    channel_id: int
    tag_name: str | None
    display_name: str
    parameter_id: int | None
    unit_id: int | None
    value_kind_id: int
    parameter_name: str | None
    unit_name: str | None


class CampaignLabSeriesOut(BaseModel):
    """A lab series of the campaign: linked to it, or measured for it."""

    analysis_series_id: int
    name: str
    parameter_name: str | None
    unit_name: str | None
    value_kind_id: int
    sampling_point_name: str | None
    laboratory_name: str | None
    linked: bool


class CampaignSamplingPointOut(BaseModel):
    sampling_point_id: int
    name: str
    site_id: int
    site_name: str | None
    role: str | None


class CampaignMemberIn(BaseModel):
    """The role a sampling point or a piece of equipment plays in a campaign."""

    role: str | None = Field(default=None, max_length=100)


class CampaignEquipmentOut(BaseModel):
    equipment_id: int
    identifier: str | None
    role: str | None


class CampaignSampleIn(BaseModel):
    """A sample taken for the campaign, at one of its sampling points and inside its dates."""

    sampling_point_id: int
    sample_datetime_start: UtcDatetime
    sample_datetime_end: UtcDatetime | None = None
    sampled_by_person_id: int | None = None
    sample_collection_kind_id: int | None = None
    sample_kind_id: int | None = None
    sample_material_kind_id: int | None = None
    sample_equipment_id: int | None = None
    replicate: int = 1
    description: str | None = None


class CampaignSamplePatch(BaseModel):
    """Partial update of a campaign's sample; it stays at its sampling point and in its campaign."""

    sample_datetime_start: UtcDatetime | None = None
    sample_datetime_end: UtcDatetime | None = None
    sampled_by_person_id: int | None = None
    sample_collection_kind_id: int | None = None
    sample_kind_id: int | None = None
    sample_material_kind_id: int | None = None
    replicate: int | None = None
    description: str | None = None

    @model_validator(mode="after")
    def _required_fields_stay_set(self) -> "CampaignSamplePatch":
        for name in ("sample_datetime_start", "replicate"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} can't be cleared")
        return self


class CampaignSampleOut(BaseModel):
    sample_id: int
    sampling_point_id: int
    sample_datetime_start: UtcDatetimeOut
    sample_datetime_end: UtcDatetimeOut | None
    sampled_by_person_id: int | None
    sample_collection_kind_id: int | None
    sample_kind_id: int | None
    sample_material_kind_id: int | None
    replicate: int | None
    description: str | None


class ObservationsWrittenOut(BaseModel):
    channel_id: int
    rows_written: int
