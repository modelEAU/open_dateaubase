"""Base data-file abstractions shared by scalar/binary readers without cycles."""

from __future__ import annotations

from abc import ABC, abstractmethod, abstractproperty
from dataclasses import dataclass
from datetime import datetime as dt
from typing import Any, List

import pandas as pd

from table_import.config import BaseVariable, StatusMap
from table_import.tables import ValueTable


class MissingFileTypeError(Exception):
    pass


def _apply_status_map(
    status_value: str,
    status_map: StatusMap,
    label: str = "",
) -> tuple[bool, int | None]:
    """Map a status string to (keep, quality_code).

    Returns (True, code) if the row should be ingested, (False, None) to skip.
    """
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

    @abstractproperty
    def raw_data(self) -> pd.DataFrame:
        """Returns the data found in the file as a DataFrame"""

    @abstractmethod
    def get_first_date(self) -> pd.Timestamp:
        """Returns the date of the first value in the file."""

    @abstractmethod
    def get_last_date(self) -> pd.Timestamp:
        """Returns the date of the last value in the file."""

    @abstractproperty
    def values(self) -> ValueTable:
        """Returns the values present in the file as a ValueTable"""


class DataCombiner:
    def __init__(self, last_date: dt | None) -> None:
        self.last_db_date = last_date
        self.files: List[DataFile] = []

    @property
    def values(self) -> ValueTable:
        if not self.files:
            df = pd.DataFrame(columns=["Timestamp", "Value", "QualityCode"])
        else:
            dfs = [file.values for file in self.files]
            df = pd.concat(dfs, axis=0)
            df = df.reset_index(drop=True)
            df.sort_values("Timestamp", inplace=True)
            if self.last_db_date:
                df = df.loc[df["Timestamp"] > self.last_db_date.timestamp()]
            df = df.drop_duplicates(subset=["Timestamp"])
        return ValueTable(df[["Timestamp", "Value", "QualityCode"]])

    def add_file(self, file: DataFile) -> None:
        if not self.last_db_date:
            pass
        elif file.get_last_date() < self.last_db_date:
            return
        self.files.append(file)

    @property
    def first_date(self) -> pd.Timestamp:
        return min(file.get_first_date() for file in self.files)

    @property
    def last_date(self) -> pd.Timestamp:
        return max(file.get_last_date() for file in self.files)
