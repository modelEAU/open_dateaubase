"""Canonical UTC datetime types and conversion helpers.

All timestamps crossing the HTTP API boundary must carry an explicit timezone
offset (or ``Z``) on input and are normalized to UTC (``tzinfo=timezone.utc``).
All timestamps written to or queried against MSSQL ``DATETIME2`` columns via
``pyodbc`` must be converted to timezone-naive UTC via :func:`to_utc_naive`
because ``DATETIME2`` has no timezone concept and ``pyodbc`` fails or sends
offsets on tz-aware Python ``datetime`` values.
All timestamps read back from MSSQL ``DATETIME2`` columns and emitted on API
responses are tagged with ``timezone.utc`` via :data:`UtcDatetimeOut` or
:func:`attach_utc` so JSON serialization always emits explicit UTC (``Z``).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, overload

from pydantic import AfterValidator, TypeAdapter


def ensure_utc(dt: datetime) -> datetime:
    """Validate that *dt* is timezone-aware and normalize it to UTC.

    Raises:
        ValueError: If *dt* is timezone-naive (``tzinfo is None`` or
            ``utcoffset() is None``).
    """
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(
            "Timezone-naive datetime is not allowed; include a timezone offset or 'Z' (UTC)."
        )
    return dt.astimezone(timezone.utc)


def attach_utc(dt: datetime) -> datetime:
    """Attach ``timezone.utc`` to a naive UTC datetime, or convert an aware one to UTC."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
UtcDatetimeOut = Annotated[datetime, AfterValidator(attach_utc)]

_UTC_DATETIME_ADAPTER = TypeAdapter(UtcDatetime)


def parse_utc_datetime(value: str | datetime) -> datetime:
    """Parse an ISO-8601 string or datetime and require an explicit timezone, returning UTC."""
    return _UTC_DATETIME_ADAPTER.validate_python(value)


@overload
def to_utc_naive(dt: datetime, *, strict: bool = False) -> datetime: ...


@overload
def to_utc_naive(dt: None, *, strict: bool = False) -> None: ...


def to_utc_naive(dt: datetime | None, *, strict: bool = False) -> datetime | None:
    """Convert a datetime to a timezone-naive UTC datetime for pyodbc DATETIME2 binding.

    DB writes and range queries always pass UTC-normalized naive datetimes.
    When *strict* is True, passing a timezone-naive datetime raises ``ValueError``.
    When *strict* is False (the default for internal/repository helpers), a
    naive datetime is assumed to already be UTC and returned unchanged.
    """
    if dt is None:
        return None
    if dt.tzinfo is None or dt.utcoffset() is None:
        if strict:
            raise ValueError(
                "Timezone-naive datetime is not allowed when strict=True; "
                "include a timezone offset or 'Z' (UTC)."
            )
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


@overload
def utc_isoformat(dt: datetime) -> str: ...


@overload
def utc_isoformat(dt: None) -> None: ...


def utc_isoformat(dt: datetime | None) -> str | None:
    """Format a datetime as an explicit UTC ISO-8601 string ending in ``Z``."""
    if dt is None:
        return None
    return attach_utc(dt).isoformat().replace("+00:00", "Z")


__all__ = [
    "UtcDatetime",
    "UtcDatetimeOut",
    "attach_utc",
    "ensure_utc",
    "parse_utc_datetime",
    "to_utc_naive",
    "utc_isoformat",
]
