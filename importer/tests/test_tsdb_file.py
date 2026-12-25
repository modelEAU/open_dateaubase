import os
from datetime import datetime, timezone
from pathlib import Path


from table_import.config import TsdbFileStructure, TaglessTsdbVariable
from table_import.tables import ValueTable
from table_import.tsdb_file import (
    TsdbFile,
    _NET_EPOCH,
    _RECORD_SIZE,
    _ticks_to_datetime,
)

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


def test_record_size():
    """File size must be an exact multiple of 28 bytes."""
    size = os.path.getsize(TSDB_PATH)
    assert size % _RECORD_SIZE == 0, (
        f"File size {size} is not divisible by {_RECORD_SIZE}"
    )


def test_get_first_date_is_the_first_reading_not_the_header_record():
    """The file opens with a record dated in year 1; the first reading is later, in UTC."""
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


def test_tick_conversion_roundtrip():
    """datetime → ticks → datetime must round-trip within 1 second."""
    test_dt = datetime(2025, 6, 15, 10, 30, 0, tzinfo=timezone.utc)
    delta = test_dt - _NET_EPOCH
    ticks = int(delta.total_seconds() * 10_000_000)
    recovered = _ticks_to_datetime(ticks)
    assert abs((recovered - test_dt).total_seconds()) < 1, (
        f"Round-trip failed: original={test_dt}, recovered={recovered}"
    )
