"""Pydantic schemas for datasets and their sharing."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from .common import UtcDatetime, UtcDatetimeOut


class _Range(BaseModel):
    @model_validator(mode="after")
    def _ordered(self):
        start, end = getattr(self, "start_datetime", None), getattr(self, "end_datetime", None)
        if start is not None and end is not None and start > end:
            raise ValueError("start_datetime must not be after end_datetime")
        return self


class DatasetIn(_Range):
    name: str = Field(max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    purpose: str | None = Field(default=None, max_length=500)
    start_datetime: UtcDatetime | None = None
    end_datetime: UtcDatetime | None = None
    channel_ids: list[int] = []


class DatasetPatch(_Range):
    """Only the fields sent are changed. Channels and dates are frozen while shared."""

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    purpose: str | None = Field(default=None, max_length=500)
    start_datetime: UtcDatetime | None = None
    end_datetime: UtcDatetime | None = None
    channel_ids: list[int] | None = None


class DatasetOut(BaseModel):
    dataset_id: int
    name: str
    description: str | None
    purpose: str | None
    start_datetime: UtcDatetimeOut | None
    end_datetime: UtcDatetimeOut | None
    owner_user_id: int | None
    channel_ids: list[int]
    shared_by: str | None = Field(description="Owning organization's name when the dataset is shared with yours")
    shared_with: list[int] = Field(description="Organizations the dataset is shared with")
