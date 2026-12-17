"""Shared pagination, datetime, and response envelope schemas."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from open_dateaubase.datetime_utils import (
    UtcDatetime,
    UtcDatetimeOut,
    attach_utc,
    ensure_utc,
    parse_utc_datetime,
    to_utc_naive,
    utc_isoformat,
)

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Generic paginated envelope for list endpoints."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    items: list[T]
    total: int
    page: int
    page_size: int
    has_next: bool


__all__ = [
    "PaginatedResponse",
    "UtcDatetime",
    "UtcDatetimeOut",
    "attach_utc",
    "ensure_utc",
    "parse_utc_datetime",
    "to_utc_naive",
    "utc_isoformat",
]
