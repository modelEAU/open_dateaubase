import os
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from table_import.config import TsdbFileStructure, TaglessTsdbVariable
from table_import.tables import ValueTable
from table_import.tsdb_file import TsdbFile, _RECORD_SIZE

TSDB_PATH = str(
    Path(__file__).parent.parent
    / "test_data"
    / "basestation"
    / "100924-135506_TurbR300_2025.tsdb"
)


def _make_file(scaling_factor: float = 1.0) -> TsdbFile:
    struct = TsdbFileStructure(timezone="America/Montreal")
    var = TaglessTsdbVariable(
        name="turb",
        directory_path=".",
        equipment_name="test_equipment",
        parameter_name="Turbidity",
        source_unit_name="NTU",
        destination_unit_name="NTU",
        conversion_factor=scaling_factor,
    )
    return TsdbFile(filepath=TSDB_PATH, file_structure=struct, variable=var)


def _write_tsdb(path: Path, *walls: datetime) -> Path:
    """A file holding one reading at each of the station's wall-clock times."""
    path.write_bytes(
        b"".join(
            struct.pack("<qqBBBBd", (wall - datetime(1, 1, 1)) // timedelta(microseconds=1) * 10, 0, 136, 0, 0, 0, 1.0)
            for wall in walls
        )
    )
    return path


@pytest.mark.parametrize(
    ("zone", "month", "utc_hour"),
    [("Etc/GMT+5", 7, 17), ("Etc/GMT+5", 1, 17), ("America/Montreal", 7, 16), ("UTC", 7, 12)],
)
def test_reading_times_are_in_the_configured_timezone(tmp_path, zone, month, utc_hour):
    path = _write_tsdb(tmp_path / "a.tsdb", datetime(2025, month, 15, 12, 0))
    f = TsdbFile(filepath=str(path), file_structure=TsdbFileStructure(timezone=zone), variable=_make_file().variable)
    expected = datetime(2025, month, 15, utc_hour, 0, tzinfo=timezone.utc)
    assert f.values["Timestamp"].iloc[0].to_pydatetime() == expected
    assert f.get_first_date() == expected


def test_record_size():
    """File size must be an exact multiple of 28 bytes."""
    size = os.path.getsize(TSDB_PATH)
    assert size % _RECORD_SIZE == 0, (
        f"File size {size} is not divisible by {_RECORD_SIZE}"
    )


def test_get_first_date_is_the_first_reading_not_the_header_record():
    """The file opens with a record dated in year 1; the first reading is later."""
    first = _make_file().get_first_date()
    assert first.tzinfo is not None
    assert datetime(2020, 1, 1, tzinfo=timezone.utc) <= first <= datetime(2030, 12, 31, tzinfo=timezone.utc)
    assert first == _make_file().values["Timestamp"].min().to_pydatetime()


def test_values_returns_valid_value_table():
    """values property must return a ValueTable with all 6 acceptable columns and no NaN timestamps."""
    f = _make_file()
    vt = f.values
    assert isinstance(vt, ValueTable)
    assert sorted(vt.columns.tolist()) == sorted(ValueTable.acceptable_columns)
    assert vt["Timestamp"].notna().all(), "Some Timestamp values are NaN"
    assert len(vt) > 0


def test_values_are_the_raw_readings_whatever_the_conversion_factor():
    """The reader leaves the conversion factor to the payload, where it is applied once."""
    v1 = _make_file(scaling_factor=1.0).values["Value"].reset_index(drop=True)
    v2 = _make_file(scaling_factor=2.0).values["Value"].reset_index(drop=True)
    mask = v1.notna()
    assert mask.any(), "No non-NaN values found to compare"
    assert (v2[mask] == v1[mask]).all()
