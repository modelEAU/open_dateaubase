"""Ingest request schemas shared by the API and the Streamlit app.

Lives outside ``api/`` because the app image never copies that directory
(app talks to the API over HTTP only) but does install this package. Only
the scalar lab and sensor requests are here — the vector/matrix variants
stay in ``api/`` since no client builds them.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from open_dateaubase.datetime_utils import UtcDatetime


class SampleCreateRequest(BaseModel):
    """Request to create a new sample."""

    sampling_point_id: int | None = None
    identifier: str | None = Field(default=None, max_length=100)
    sampled_by_person_id: int | None = None
    campaign_id: int | None = None
    sample_datetime_start: UtcDatetime
    sample_datetime_end: UtcDatetime | None = None
    sample_collection_kind_id: int | None = None
    sample_kind_id: int | None = None
    sample_material_kind_id: int | None = None
    sample_equipment_id: int | None = None
    replicate: int = 1
    description: str | None = Field(default=None, max_length=500)


class LabMeasurementItem(BaseModel):
    """One measurement in a lab experiment.

    Carries both the AnalysisSeries identity (parameter / location / kinds /
    unit / name) used to find-or-create the series, and the per-measurement
    data (sample, value, lab metadata, replicate, quality). The payload value
    is routed to Value / ValueVector / ValueMatrix based on ``value_kind_id``.

    With ``analysis_series_id`` the measurement is stored in that series and
    the identity fields only have to agree with it: a parameter, sampling
    point, value kind, unit or laboratory the series contradicts is refused.
    A series that records no laboratory takes the measurement's ``laboratory_id``
    as the laboratory of the analysis, without becoming another series.

    The sample is either one already on record (``sample_id``) or one this
    request creates (``sample_index``, a position in the request's ``samples``)
    — exactly one of the two.
    """

    # Series identity — used to find or create AnalysisSeries
    parameter_id: int
    # NULL for a series of laboratory standards, which have no sampling point.
    sampling_point_id: int | None = None
    unit_id: int
    value_kind_id: int = 1
    series_name: str
    # Part of series identity as well as analysis provenance: two labs measuring
    # one parameter at one sampling point resolve to two series.
    laboratory_id: int | None = None
    # The series the result is stored in; omitted, the identity above picks or
    # creates it.
    analysis_series_id: int | None = None

    # Measurement
    sample_id: int | None = None
    sample_index: int | None = None
    value: float | list | None
    analyst_person_id: int | None = None
    procedure_id: int | None = None
    equipment_id: int | None = None
    analysis_datetime: UtcDatetime | None = None
    replicate: int = 1
    quality_code_id: int | None = None
    notes: str | None = None

    def model_post_init(self, __context) -> None:  # type: ignore[override]
        if (self.sample_id is None) == (self.sample_index is None):
            raise ValueError("give exactly one of sample_id or sample_index")


class LabPictureItem(BaseModel):
    """One picture of a sample, stored in an image series.

    The file itself travels beside the request: ``image_index`` is its position
    among the uploaded files. ``replicate`` numbers the pictures of one sample
    in one series; left out, pictures take the next free numbers in request
    order.

    The sample is either one already on record (``sample_id``) or one this
    request creates (``sample_index``) — exactly one of the two.
    """

    analysis_series_id: int
    image_index: int = Field(ge=0)
    sample_id: int | None = None
    sample_index: int | None = None
    replicate: int | None = Field(default=None, ge=1)
    laboratory_id: int | None = None
    analyst_person_id: int | None = None
    procedure_id: int | None = None
    equipment_id: int | None = None
    analysis_datetime: UtcDatetime | None = None
    quality_code_id: int | None = None
    notes: str | None = None

    def model_post_init(self, __context) -> None:  # type: ignore[override]
        if (self.sample_id is None) == (self.sample_index is None):
            raise ValueError("give exactly one of sample_id or sample_index")


class LabIngestRequest(BaseModel):
    """Ingest one LabExperiment session worth of lab measurements.

    Two modes:
    - New experiment (``experiment_id`` is None): ``name`` and
      ``experiment_datetime`` are required; a new ``LabExperiment`` row is
      created.
    - Existing experiment (``experiment_id`` is set): measurements are appended
      to the existing session; ``name`` / ``experiment_datetime`` /
      ``campaign_id`` / ``description`` / ``created_by_person_id`` are ignored.

    For each measurement: find-or-creates its ``AnalysisSeries``, inserts a
    ``LabAnalysis`` row, and inserts an ``Observation`` routed to the
    appropriate payload table.

    ``samples`` creates the request's samples in the same transaction as its
    measurements, so an import is written whole or not at all. Measurements
    point at them by position through ``sample_index``.

    ``pictures`` are stored in the same session as the measurements. Their
    files are uploaded with the request, so a request with pictures goes to the
    multipart endpoint; each ``image_index`` is used once.
    """

    experiment_id: int | None = None
    name: str | None = None
    experiment_datetime: UtcDatetime | None = None
    campaign_id: int | None = None
    description: str | None = None
    created_by_person_id: int | None = None
    lab_panel_id: int | None = None
    samples: list[SampleCreateRequest] = []
    measurements: list[LabMeasurementItem] = []
    pictures: list[LabPictureItem] = []

    def model_post_init(self, __context) -> None:  # type: ignore[override]
        if not self.measurements and not self.pictures:
            raise ValueError("give at least one measurement or picture")
        if self.experiment_id is None:
            if not self.name:
                raise ValueError("name is required when experiment_id is not provided")
            if self.experiment_datetime is None:
                raise ValueError(
                    "experiment_datetime is required when experiment_id is not provided"
                )
        for item in (*self.measurements, *self.pictures):
            if item.sample_index is not None and not 0 <= item.sample_index < len(self.samples):
                raise ValueError(
                    f"sample_index {item.sample_index} is outside this request's "
                    f"{len(self.samples)} sample(s)"
                )
        indexes = [p.image_index for p in self.pictures]
        if len(set(indexes)) != len(indexes):
            raise ValueError("each image_index must be used by one picture only")


class ValueItem(BaseModel):
    timestamp: UtcDatetime
    value: float | None
    quality_code: int | None = None


class SensorIngestRequest(BaseModel):
    """Ingest raw sensor data. Channel is resolved (or created) from the stream identity."""

    das_name: str
    tag: str
    signal_interface_name: str
    channel_kind: str = "value"
    parent_tag: str | None = None
    parameter_name: str
    unit_name: str
    data_provenance_kind_id: int = 1
    strict: bool = False
    values: list[ValueItem]

    @field_validator("values")
    @classmethod
    def values_not_empty(cls, v: list) -> list:
        if not v:
            raise ValueError("values list must not be empty")
        return v


class TaglessSensorIngestRequest(BaseModel):
    """Ingest raw sensor data from a direct-connect station (no SCADA tag name).

    ``signal_interface_name`` is the config-declared identity of the physical/logical
    connection point (e.g. matching a label on the DAS). It is authoritative — the
    Channel's tag is still auto-generated as ``"{equipment_name}/{parameter_name}"``
    (lowercased, trimmed) to disambiguate multiple parameters under one interface.
    """

    das_name: str
    equipment_name: str
    parameter_name: str
    unit_name: str
    signal_interface_name: str
    data_provenance_kind_id: int = 1
    strict: bool = False
    values: list[ValueItem]

    @field_validator("values")
    @classmethod
    def values_not_empty(cls, v: list) -> list:
        if not v:
            raise ValueError("values list must not be empty")
        return v
