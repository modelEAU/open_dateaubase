from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from table_import.config import FileStructure, TaggedFileVariable
from table_import.data_file import RodtoxFile
from table_import.tables import ValueTable

RODTOX_PATH = str(
    Path(__file__).parent.parent / "test_data" / "rodtox" / "DO" / "DO_log0.csv"
)

RODTOX_STRUCTURE = FileStructure(
    extension=".csv",
    separator=";",
    encoding="UTF-8",
    dt_format="%d.%m.%Y %H:%M:%S",
    time_column="TimeString",
    timezone="US/Eastern",
    value_column="VarValue",
    variable_column="VarName",
    status_map=None,  # test data has Validity=1 on all rows; no filtering needed here
    first_valid_row_idx=1,
    last_valid_row_idx=-2,
    header_row_idx=0,
)

RODTOX_VARIABLE = TaggedFileVariable(
    name="do",
    directory_path=str(Path(__file__).parent.parent / "test_data" / "rodtox" / "DO"),
    source_variable_name="HMI_DO",
    tag="HMI_DO",
    parameter_name="Dissolved oxygen",
    source_unit_name="mg/L",
    destination_unit_name="mg/L",
)


def _make_file() -> RodtoxFile:
    return RodtoxFile(
        filepath=RODTOX_PATH, file_structure=RODTOX_STRUCTURE, variable=RODTOX_VARIABLE
    )


def test_rodtox_values_schema():
    """RodtoxFile.values must return a ValueTable with the exact row count, columns, values, and UTC timestamps."""
    f = _make_file()
    vt = f.values
    assert isinstance(vt, ValueTable)
    assert sorted(vt.columns.tolist()) == sorted(ValueTable.acceptable_columns)
    assert len(vt) == 17280

    # Row 0 in DO_log0.csv: "HMI_DO";"07.06.2023 04:30:07";9,970125;1;...
    # June 7 is in EDT (UTC-4), so 04:30:07 US/Eastern == 08:30:07 UTC.
    expected_first_utc = datetime(2023, 6, 7, 8, 30, 7, tzinfo=timezone.utc).timestamp()
    expected_second_utc = datetime(2023, 6, 7, 8, 30, 12, tzinfo=timezone.utc).timestamp()
    # Last data row: "HMI_DO";"08.06.2023 04:44:20";10,03964;1;...
    # June 8 is in EDT (UTC-4), so 04:44:20 US/Eastern == 08:44:20 UTC.
    expected_last_utc = datetime(2023, 6, 8, 8, 44, 20, tzinfo=timezone.utc).timestamp()

    assert vt["Timestamp"].iloc[0] == pytest.approx(expected_first_utc, abs=1e-6)
    assert vt["Timestamp"].iloc[1] == pytest.approx(expected_second_utc, abs=1e-6)
    assert vt["Timestamp"].iloc[-1] == pytest.approx(expected_last_utc, abs=1e-6)

    # Comma-separated decimals in VarValue must parse accurately to float.
    assert vt["Value"].iloc[0] == pytest.approx(9.970125, abs=1e-6)
    assert vt["Value"].iloc[1] == pytest.approx(9.972367, abs=1e-6)
    assert vt["Value"].iloc[-1] == pytest.approx(10.03964, abs=1e-5)
    assert vt["QualityCode"].isna().all()


def test_rodtox_get_first_and_last_date():
    """get_first_date() and get_last_date() must return exact wall-clock Timestamps."""
    f = _make_file()
    first = f.get_first_date()
    last = f.get_last_date()
    assert isinstance(first, pd.Timestamp)
    assert isinstance(last, pd.Timestamp)
    assert first == pd.Timestamp("2023-06-07 04:30:07")
    assert last == pd.Timestamp("2023-06-08 04:44:20")
