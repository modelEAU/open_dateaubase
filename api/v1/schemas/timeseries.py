"""Pydantic schemas for time series data responses."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from .common import UtcDatetime, UtcDatetimeOut


class QualityCodePatch(BaseModel):
    start_time: UtcDatetime = Field(description="Start of range (inclusive, ISO 8601)")
    end_time: UtcDatetime = Field(description="End of range (inclusive, ISO 8601)")
    quality_code_id: int = Field(description="QualityCode_ID to apply to all matching rows")


class BulkQualityCodeResult(BaseModel):
    updated_count: int


class ScalarValueOut(BaseModel):
    timestamp: UtcDatetimeOut
    value: float | None
    quality_code: int | None
    observation_id: int | None = None


class VectorValueOut(BaseModel):
    """One row of a vector measurement (e.g. a single spectral bin)."""

    timestamp: UtcDatetimeOut
    bin_index: int
    lower_bound: float | None
    upper_bound: float | None
    nominal_value: float | None
    value: float | None
    quality_code: int | None


class MatrixValueOut(BaseModel):
    """One cell of a 2-D matrix measurement."""

    timestamp: UtcDatetimeOut
    row_bin_index: int
    row_lower_bound: float | None
    row_upper_bound: float | None
    row_nominal_value: float | None
    col_bin_index: int
    col_lower_bound: float | None
    col_upper_bound: float | None
    col_nominal_value: float | None
    value: float | None
    quality_code: int | None


class ImageValueOut(BaseModel):
    observation_id: int  # image identity — replicates share a timestamp
    timestamp: UtcDatetimeOut
    image_width: int
    image_height: int
    number_of_channels: int
    image_format: str
    file_size_bytes: int | None
    storage_backend: str
    storage_path: str
    quality_code: int | None


class TimeseriesOut(BaseModel):
    """Uniform time series response regardless of underlying value table."""

    channel_id: int
    location: str | None
    site: str | None
    parameter: str | None
    unit: str | None
    data_shape: str
    provenance: str | None
    # ADR 0005: accumulated ChannelTrait set (OperationKind names) replaces the
    # retired single processing-kind string. Empty list when a channel has no traits.
    traits: list[str]
    campaign: str | None
    from_timestamp: UtcDatetimeOut | None
    to_timestamp: UtcDatetimeOut | None
    row_count: int
    data: list[Any]


class AnalysisSeriesTimeseriesOut(BaseModel):
    """Time series response for a lab AnalysisSeries (Trace).

    Mirrors TimeseriesOut but keyed on analysis_series_id and carrying the
    series' sampling point. Timestamps are sample collection times (ADR 0002).
    """

    analysis_series_id: int
    name: str | None
    parameter: str | None
    unit: str | None
    sampling_point: str | None
    data_shape: str
    from_timestamp: UtcDatetimeOut | None
    to_timestamp: UtcDatetimeOut | None
    row_count: int
    data: list[Any]
