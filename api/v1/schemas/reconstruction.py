"""Request and response models for a channel's reconstructed series."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from open_dateaubase.calibration.registry import UNDO_ADJUSTMENTS

from .common import UtcDatetime, UtcDatetimeOut


class ReconstructedSeriesIn(BaseModel):
    """Server-side reconstruction request: method identity and optional UTC bounds."""

    model_config = ConfigDict(extra="forbid")

    method_name: str = UNDO_ADJUSTMENTS.name
    method_version: str = UNDO_ADJUSTMENTS.version
    start: UtcDatetime | None = None
    end: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_bounds(self) -> ReconstructedSeriesIn:
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("start must not be after end.")
        return self


class ReconstructedSeriesOut(BaseModel):
    channel_id: int
    processing_step_id: int
    rows_written: int
    left_out: int = 0
    status: Literal["created", "unchanged"]


class ReconstructedRunOut(BaseModel):
    channel_id: int
    processing_step_id: int
    executed_datetime: UtcDatetimeOut | None = None
    method_name: str | None = None
    method_version: str | None = None
    method_parameters: dict
