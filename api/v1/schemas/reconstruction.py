"""Request and response models for a channel's reconstructed series."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from open_dateaubase.ingestion_schemas import ValueItem


class ReconstructedSeriesIn(BaseModel):
    """The adjustments undone, and the signal that results."""

    method_parameters: dict
    values: list[ValueItem] = Field(min_length=1)
    executed_by_person_id: int | None = None


class ReconstructedSeriesOut(BaseModel):
    channel_id: int
    processing_step_id: int
    rows_written: int
    status: Literal["created", "unchanged"]


class ReconstructedRunOut(BaseModel):
    channel_id: int
    processing_step_id: int
    executed_datetime: datetime | None = None
    method_parameters: dict
