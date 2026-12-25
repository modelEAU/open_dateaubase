"""Base data-file abstractions shared by scalar/binary readers without cycles."""

from __future__ import annotations

from abc import ABC, abstractmethod, abstractproperty
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from table_import.clock import EPOCH
from table_import.config import BaseVariable
from table_import.tables import ValueTable


class MissingFileTypeError(Exception):
    pass


@dataclass(frozen=True)
class ResolvedStatusMap:
    """A StatusMap whose quality code names have been resolved to integer database IDs."""

    column: str
    map: dict[str, int | None]
    default_quality_code: int | None = None


def _apply_status_map(
    status_value: str,
    status_map: ResolvedStatusMap,
    label: str = "",
) -> tuple[bool, int | None]:
    """Map a status string to (keep, quality_code).

    Returns (True, code) if the row should be ingested, (False, None) to skip.
    """
    if not isinstance(status_map, ResolvedStatusMap):
        raise TypeError(
            "status_map must be a ResolvedStatusMap (resolve quality codes against the API first)"
        )
    if status_value in status_map.map:
        return True, status_map.map[status_value]
    if status_map.default_quality_code is not None:
        return True, status_map.default_quality_code
    # Unmapped and no default -> skip
    if label:
        print(f"[WARNING] {label}: unmapped status {status_value!r} — row skipped")
    return False, None


@dataclass
class DataFile(ABC):
    filepath: str
    file_structure: Any  # FileStructure or TsdbFileStructure
    variable: BaseVariable
    resume: datetime = EPOCH  # the last instant already loaded; settles times that fit two instants
    status_map: ResolvedStatusMap | None = None

    @abstractproperty
    def raw_data(self) -> pd.DataFrame:
        """Returns the data found in the file as a DataFrame"""

    @abstractmethod
    def get_first_date(self) -> datetime | None:
        """The earliest instant the first row can mean, in UTC; None when the file holds no rows."""

    @abstractproperty
    def values(self) -> ValueTable:
        """Returns the values present in the file as a ValueTable, with UTC timestamps"""
