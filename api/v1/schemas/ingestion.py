"""Pydantic schemas for data ingestion requests and responses."""

from __future__ import annotations

from pydantic import BaseModel, field_validator, model_validator

from .common import UtcDatetime, UtcDatetimeOut

from open_dateaubase.ingestion_schemas import (
    LabIngestRequest,
    LabMeasurementItem,
    LabPictureItem,
    SampleCreateRequest,
    SensorIngestRequest,
    TaglessSensorIngestRequest,
    ValueItem,
)

__all__ = [
    "LabIngestRequest",
    "LabMeasurementItem",
    "LabPictureItem",
    "SampleCreateRequest",
    "SensorIngestRequest",
    "TaglessSensorIngestRequest",
    "ValueItem",
]


class ProcessingInfo(BaseModel):
    name: str | None = None
    description: str | None = None
    method_name: str
    method_version: str | None = None
    operation_kind_id: int
    method_parameters: dict = {}
    executed_at: UtcDatetime | None = None
    executed_by_person_id: int | None = None


class ProcessedOutputSpec(BaseModel):
    """The step's output channel: a value channel in the source's unit unless told otherwise."""

    channel_kind_id: int = 1
    unit_id: int | None = None
    values: list[ValueItem]


class ProcessedIngestRequest(BaseModel):
    """Ingest processed data with full lineage tracking."""

    source_stream_ids: list[int]
    processing: ProcessingInfo
    output: ProcessedOutputSpec

    @field_validator("source_stream_ids")
    @classmethod
    def sources_not_empty(cls, v: list) -> list:
        if not v:
            raise ValueError("source_stream_ids must not be empty")
        return v


class IngestResponse(BaseModel):
    channel_id: int
    rows_written: int
    processing_step_id: int | None = None
    warnings: list[str] = []


class LabIngestResponse(BaseModel):
    lab_experiment_id: int
    rows_written: int
    storage_paths: list[str] = []


class ImageIngestResponse(BaseModel):
    channel_id: int
    value_image_id: int
    storage_path: str
    sha256: str | None = None


class LabImageIngestResponse(BaseModel):
    lab_experiment_id: int
    rows_written: int
    storage_paths: list[str]
    sha256_digests: list[str] | None = None


class SeriesCampaign(BaseModel):
    """A campaign linked to a lab series, or that had measurements made in it."""

    campaign_id: int
    name: str


class AnalysisSeriesLookupItem(BaseModel):
    """Brief AnalysisSeries info for dropdowns."""

    analysis_series_id: int
    name: str
    parameter_id: int
    parameter_name: str
    sampling_point_id: int | None = None
    sampling_point_label: str | None = None
    unit_id: int
    unit_name: str
    value_kind_id: int
    laboratory_id: int | None = None
    laboratory_name: str | None = None
    campaigns: list[SeriesCampaign] = []


class AnalysisSeriesCreateRequest(BaseModel):
    """Request to create a new AnalysisSeries."""

    name: str
    parameter_id: int
    sampling_point_id: int | None = None
    unit_id: int
    value_kind_id: int = 1
    laboratory_id: int | None = None
    binning_axis_id: int | None = None
    row_axis_id: int | None = None
    col_axis_id: int | None = None

    @model_validator(mode="after")
    def axes_match_value_kind(self) -> AnalysisSeriesCreateRequest:
        given = {
            name
            for name in ("binning_axis_id", "row_axis_id", "col_axis_id")
            if getattr(self, name) is not None
        }
        required = {2: {"binning_axis_id"}, 3: {"row_axis_id", "col_axis_id"}}.get(
            self.value_kind_id, set()
        )
        if given != required:
            expected = ", ".join(sorted(required)) or "no binning axis"
            raise ValueError(f"ValueKind {self.value_kind_id} takes {expected}.")
        if self.value_kind_id == 3 and self.row_axis_id == self.col_axis_id:
            raise ValueError("row_axis_id and col_axis_id must be different")
        return self

    def axis_roles(self) -> dict[int, int]:
        """AxisRole → ValueBinningAxis_ID for the series' binning axes."""
        if self.binning_axis_id is not None:
            return {0: self.binning_axis_id}
        if self.row_axis_id is not None and self.col_axis_id is not None:
            return {0: self.row_axis_id, 1: self.col_axis_id}
        return {}


class LabExperimentLookupItem(BaseModel):
    """Brief LabExperiment info for dropdowns."""

    lab_experiment_id: int
    name: str
    experiment_datetime: UtcDatetimeOut
    series_count: int


class LabPanelCreateRequest(BaseModel):
    """Request to create a new LabPanel."""

    name: str
    description: str | None = None
    created_by_person_id: int | None = None
    default_sample_collection_kind_id: int | None = None
    default_sample_equipment_id: int | None = None
    default_sample_kind_id: int | None = None
    default_sample_material_kind_id: int | None = None
    series_ids: list[int]


class LabPanelPatchRequest(BaseModel):
    """Partial update for a LabPanel. Only sent fields are updated."""

    name: str | None = None
    description: str | None = None
    default_sample_collection_kind_id: int | None = None
    default_sample_equipment_id: int | None = None
    default_sample_kind_id: int | None = None
    default_sample_material_kind_id: int | None = None
    series_ids: list[int] | None = None


class LabPanelSeriesAddRequest(BaseModel):
    """Request to add a series to an existing panel."""

    analysis_series_id: int


class LabPanelResponse(BaseModel):
    """Panel info returned by lookup endpoints."""

    lab_panel_id: int
    name: str
    description: str | None = None
    created_by_person_id: int | None = None
    default_sample_collection_kind_id: int | None = None
    default_sample_equipment_id: int | None = None
    default_sample_kind_id: int | None = None
    default_sample_material_kind_id: int | None = None
    series_count: int
    last_entered_at: UtcDatetimeOut | None = None


class LabPanelDetailResponse(BaseModel):
    """Panel with its full series list."""

    lab_panel_id: int
    name: str
    description: str | None = None
    default_sample_collection_kind_id: int | None = None
    default_sample_equipment_id: int | None = None
    default_sample_kind_id: int | None = None
    default_sample_material_kind_id: int | None = None
    last_entered_at: UtcDatetimeOut | None = None
    series: list[AnalysisSeriesLookupItem]


class LabSessionResultItem(BaseModel):
    """One analytical result recorded within a lab session sample."""

    lab_analysis_id: int
    analysis_series_id: int
    series_name: str
    parameter_id: int
    parameter_name: str
    unit_id: int
    unit_symbol: str
    value_kind_id: int
    replicate: int
    value: float | None = None
    value_summary: str | None = None
    image_count: int = 0
    quality_code_id: int | None = None
    quality_code_name: str | None = None
    laboratory_id: int | None = None
    laboratory_name: str | None = None
    procedure_id: int | None = None
    procedure_name: str | None = None
    analyst_person_id: int | None = None
    analyst_name: str | None = None
    equipment_id: int | None = None
    equipment_name: str | None = None
    analysis_datetime: UtcDatetimeOut
    notes: str | None = None


class LabSessionSampleItem(BaseModel):
    """One physical sample and its results within a lab session."""

    sample_id: int
    sampling_point_id: int | None = None
    sampling_point_name: str | None = None
    identifier: str | None = None
    description: str | None = None
    sample_datetime_start: UtcDatetimeOut
    sample_datetime_end: UtcDatetimeOut | None = None
    sample_kind_id: int | None = None
    sample_kind_name: str | None = None
    sample_material_kind_id: int | None = None
    sample_material_kind_name: str | None = None
    sample_collection_kind_id: int | None = None
    sample_collection_kind_name: str | None = None
    sample_equipment_id: int | None = None
    sample_equipment_name: str | None = None
    results: list[LabSessionResultItem] = []


class LabSessionHistoryItem(BaseModel):
    """One recorded session of a lab panel, with its campaign, samples, and values."""

    lab_experiment_id: int
    lab_panel_id: int
    name: str
    experiment_datetime: UtcDatetimeOut
    campaign_id: int | None = None
    campaign_name: str | None = None
    created_by_person_id: int | None = None
    created_by_name: str | None = None
    description: str | None = None
    samples: list[LabSessionSampleItem] = []


class LabPanelSessionsResponse(BaseModel):
    """Paginated history of sessions recorded for one lab panel."""

    lab_panel_id: int
    total: int
    limit: int
    offset: int
    sessions: list[LabSessionHistoryItem]


class SampleCreateResponse(BaseModel):
    """Response after creating a sample."""

    sample_id: int


class VectorObservation(BaseModel):
    timestamp: UtcDatetime
    bin_values: list[float | None]  # length must equal axis.number_of_bins
    quality_code: int | None = None


class VectorSensorIngestRequest(BaseModel):
    das_name: str
    tag: str
    signal_interface_name: str
    channel_kind: str = "value"
    parameter_name: str
    unit_name: str
    binning_axis_id: int
    data_provenance_kind_id: int = 1
    strict: bool = False
    observations: list[VectorObservation]

    @field_validator("observations")
    @classmethod
    def obs_not_empty(cls, v):
        if not v:
            raise ValueError("observations must not be empty")
        return v


class MatrixObservation(BaseModel):
    timestamp: UtcDatetime
    matrix: list[
        list[float | None]
    ]  # [row][col], ragged rows allowed (padded with None)
    quality_code: int | None = None


class TaglessVectorSensorIngestRequest(BaseModel):
    das_name: str
    equipment_name: str
    parameter_name: str
    unit_name: str
    signal_interface_name: str
    binning_axis_id: int
    data_provenance_kind_id: int = 1
    strict: bool = False
    observations: list[VectorObservation]

    @field_validator("observations")
    @classmethod
    def obs_not_empty(cls, v):
        if not v:
            raise ValueError("observations must not be empty")
        return v


class MatrixSensorIngestRequest(BaseModel):
    das_name: str
    tag: str
    signal_interface_name: str
    channel_kind: str = "value"
    parameter_name: str
    unit_name: str
    row_axis_id: int
    col_axis_id: int
    data_provenance_kind_id: int = 1
    strict: bool = False
    observations: list[MatrixObservation]

    @field_validator("observations")
    @classmethod
    def obs_not_empty(cls, v):
        if not v:
            raise ValueError("observations must not be empty")
        return v

    @field_validator("col_axis_id")
    @classmethod
    def axes_must_differ(cls, v: int, info) -> int:
        row_axis_id = info.data.get("row_axis_id")
        if row_axis_id is not None and v == row_axis_id:
            raise ValueError("row_axis_id and col_axis_id must be different")
        return v


class TaglessMatrixSensorIngestRequest(BaseModel):
    das_name: str
    equipment_name: str
    parameter_name: str
    unit_name: str
    signal_interface_name: str
    row_axis_id: int
    col_axis_id: int
    data_provenance_kind_id: int = 1
    strict: bool = False
    observations: list[MatrixObservation]

    @field_validator("observations")
    @classmethod
    def obs_not_empty(cls, v):
        if not v:
            raise ValueError("observations must not be empty")
        return v

    @field_validator("col_axis_id")
    @classmethod
    def axes_must_differ(cls, v: int, info) -> int:
        row_axis_id = info.data.get("row_axis_id")
        if row_axis_id is not None and v == row_axis_id:
            raise ValueError("row_axis_id and col_axis_id must be different")
        return v


class SensorChannelResolveRequest(BaseModel):
    """Resolve (or create) a tagged sensor channel. Returns channel_id with no data write."""

    das_name: str
    tag: str
    signal_interface_name: str
    channel_kind: str = "value"
    parent_tag: str | None = None
    parameter_name: str
    unit_name: str
    data_provenance_kind_id: int = 1
    value_kind_id: int = 1


class TaglessSensorChannelResolveRequest(BaseModel):
    """Resolve (or create) a tagless sensor channel. Returns channel_id with no data write."""

    das_name: str
    equipment_name: str
    parameter_name: str
    unit_name: str
    signal_interface_name: str
    data_provenance_kind_id: int = 1
    value_kind_id: int = 1
    # Backdate a newly-opened EquipmentWiringHistory row to this timestamp (e.g.
    # the importer's min_timestamp floor) so location/equipment views cover the
    # data that will be ingested, rather than starting at the resolve moment.
    wiring_valid_from: UtcDatetime | None = None


class ChannelResolveResponse(BaseModel):
    channel_id: int
    warnings: list[str] = []


class ChannelDeactivateResponse(BaseModel):
    channel_id: int
    deactivated: bool
