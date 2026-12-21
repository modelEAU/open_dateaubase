"""Pydantic schemas for processing lineage resources."""

from __future__ import annotations

from pydantic import BaseModel

from .common import UtcDatetime, UtcDatetimeOut


class ProcessingStepDetailOut(BaseModel):
    processing_step_id: int
    name: str
    description: str | None
    method_name: str | None
    method_version: str | None
    operation_kind_id: int | None
    method_parameters: str | None
    executed_at: UtcDatetimeOut | None
    executed_by_person_id: int | None


class LineageEdgeOut(BaseModel):
    """A single directed edge in the processing DAG."""

    channel_id: int
    processing_step: ProcessingStepDetailOut
    output_channel_ids: list[int]


class ProcessingStepCreate(BaseModel):
    source_channel_ids: list[int]
    output_channel_id: int
    name: str | None = None
    description: str | None = None
    method_name: str
    method_version: str | None = None
    operation_kind_id: int
    method_parameters: dict = {}
    executed_at: UtcDatetime | None = None
    executed_by_person_id: int | None = None


class ProcessingStepOut(BaseModel):
    processing_step_id: int


class LineageTreeOut(BaseModel):
    """Complete lineage tree rooted at a given Channel node."""

    channel_id: int
    parents: list[dict]
    children: list[dict]


class ProvenanceTraitOut(BaseModel):
    operation_kind_id: int
    name: str


class ProvenanceNodeOut(BaseModel):
    """A measurement stream in a provenance graph, fully resolved for display
    and ready to drop onto the Explorer plot (deployment-trace-shaped keys)."""

    stream_id: int
    kind: str  # "channel" | "series"
    label: str
    parameter_name: str | None = None
    unit_name: str | None = None
    value_kind_id: int | None = None
    equipment_identifier: str | None = None
    sampling_point_label: str | None = None
    campaign_name: str | None = None
    provenance_kind_name: str | None = None
    channel_kind_name: str | None = None  # Value / Status / Alarm / Uncertainty
    tag_name: str | None = None
    traits: list[ProvenanceTraitOut] = []
    is_derived: bool = False
    is_root: bool = False
    # carry the original id under the key the Explorer expects per kind
    channel_id: int | None = None
    analysis_series_id: int | None = None


class ProvenanceStepOut(BaseModel):
    """A processing step (edge group) in a provenance graph, with full detail."""

    processing_step_id: int
    name: str | None = None
    operation_kind_id: int | None = None
    operation_kind_name: str | None = None
    method_name: str | None = None
    method_version: str | None = None
    method_parameters: str | None = None
    executed_at: UtcDatetimeOut | None = None
    executed_by_name: str | None = None
    input_stream_ids: list[int] = []
    output_stream_ids: list[int] = []


class ProvenanceGraphOut(BaseModel):
    """A resolved provenance graph rooted at one stream: nodes + ancestor and
    descendant processing steps."""

    root_id: int
    nodes: list[ProvenanceNodeOut]
    ancestors: list[ProvenanceStepOut]
    descendants: list[ProvenanceStepOut]




class StreamStoryOut(BaseModel):
    """Read-only Stream Story summary (see channel_repository.get_stream_story)."""

    stream_id: int
    record: dict
    location_history: list[dict]
    annotations: list[dict]


class SamplingLocationOut(BaseModel):
    sampling_point_id: int
    name: str | None = None
    latitude: float | None = None
    longitude: float | None = None


class ProcessUnitPedigreeOut(BaseModel):
    process_unit_id: int
    tag: str | None = None
    name: str | None = None
    kind: str | None = None


class SitePedigreeOut(BaseModel):
    site_id: int
    name: str | None = None
    city: str | None = None
    province: str | None = None
    country: str | None = None


class CampaignPedigreeOut(BaseModel):
    campaign_id: int
    name: str | None = None
    kind: str | None = None
    start: UtcDatetimeOut | None = None
    end: UtcDatetimeOut | None = None


class ResponsiblePersonOut(BaseModel):
    person_id: int
    name: str | None = None
    email: str | None = None
    role: str | None = None
    company: str | None = None


class PedigreeNodeOut(BaseModel):
    """A named thing a recording can be pinned to (ADR-0006 arc target)."""

    id: int
    name: str | None = None


class DeploymentSegmentOut(BaseModel):
    """One slice of a stream's life with a stable location + campaign. Sensor
    streams have one per EquipmentLocationHistory they spanned; a lab series has
    a single open segment (valid_from/valid_to null)."""

    valid_from: UtcDatetimeOut | None = None
    valid_to: UtcDatetimeOut | None = None
    equipment_id: int | None = None
    equipment_identifier: str | None = None
    sampling_location: SamplingLocationOut | None = None
    process_unit: ProcessUnitPedigreeOut | None = None
    site: SitePedigreeOut | None = None
    campaign: CampaignPedigreeOut | None = None
    responsible_person: ResponsiblePersonOut | None = None


class StreamPedigreeOut(BaseModel):
    """Organizational/spatial pedigree of a stream (see
    channel_repository.get_stream_pedigree). Distinct from provenance: the
    who/where/why, not the processing how. Identity is time-invariant; location,
    campaign and responsible person are a time-bound deployment timeline. Powers
    the data-export metadata YAML."""

    stream_id: int
    kind: str  # "sensor" | "lab"
    parameter: str | None = None
    unit: str | None = None
    value_kind: str | None = None
    label: str | None = None
    # Time-invariant acquisition arms: columns on the Channel, so they belong to
    # the root, not to a deployment segment. Null for a lab series.
    signal_interface: PedigreeNodeOut | None = None
    data_acquisition_system: PedigreeNodeOut | None = None
    deployments: list[DeploymentSegmentOut] = []
