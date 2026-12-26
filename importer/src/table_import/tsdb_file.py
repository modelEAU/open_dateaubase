import struct
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from table_import.clock import earliest_utc, read_bound, wall_clock_to_utc
from table_import.file_base import DataFile
from table_import.tables import ValueTable

_STRUCT_FORMAT = "<qqBBBBd"
_RECORD_SIZE = 28
_NET_EPOCH = datetime(1, 1, 1)
_TICKS_PER_MICROSECOND = 10
_UNIX_EPOCH_TICKS = 621_355_968_000_000_000


def _ticks_to_datetime(ticks: int) -> datetime:
    """Convert .NET ticks (100-ns intervals since 0001-01-01) to the station's wall-clock time."""
    return _NET_EPOCH + timedelta(microseconds=ticks // _TICKS_PER_MICROSECOND)


@dataclass
class TsdbFile(DataFile):
    """
    DataFile subclass for TSDB binary files (28-byte records, .NET ticks).

    Binary record layout (struct '<qqBBBBd'):
      - dateLong1 (int64): .NET ticks (100-ns since 0001-01-01)
      - dateLong2 (int64): always 0
      - metadata_byte (uint8): embedded metadata byte
      - 3 × reserved (uint8)
      - value (float64)
    """

    @property
    def raw_data(self) -> pd.DataFrame:
        records = []
        with open(self.filepath, "rb") as f:
            data = f.read()
        n_records = len(data) // _RECORD_SIZE
        for i in range(n_records):
            chunk = data[i * _RECORD_SIZE : (i + 1) * _RECORD_SIZE]
            ticks, _, metadata_byte, _, _, _, value = struct.unpack(_STRUCT_FORMAT, chunk)
            records.append((ticks, metadata_byte, value))
        return pd.DataFrame(records, columns=["ticks", "metadata_byte", "value"])

    def get_first_date(self) -> datetime | None:
        """The time of the first reading; records before 1970 are not readings."""
        with open(self.filepath, "rb") as f:
            while len(chunk := f.read(_RECORD_SIZE)) == _RECORD_SIZE:
                ticks, *_ = struct.unpack(_STRUCT_FORMAT, chunk)
                if ticks >= _UNIX_EPOCH_TICKS:
                    return earliest_utc(_ticks_to_datetime(ticks), self.file_structure.timezone)
        return None

    @property
    def values(self) -> ValueTable:
        df = self.raw_data
        df = df[df["ticks"] >= _UNIX_EPOCH_TICKS].copy()
        walls = pd.to_datetime((df["ticks"] - _UNIX_EPOCH_TICKS) // _TICKS_PER_MICROSECOND, unit="us")
        df["Timestamp"] = wall_clock_to_utc(
            walls, self.file_structure.timezone, read_bound(self.filepath), self.resume
        )
        df["Value"] = df["value"]
        df["QualityCode"] = None
        return ValueTable(df[["Timestamp", "Value", "QualityCode"]])
