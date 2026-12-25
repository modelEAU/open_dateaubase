"""How the importer reads wall-clock times around daylight-saving changes.

A timestamp identifies a stored value, so reading the same file must always give
the same instants. The hour that repeats keeps both of its passes; the hour that
is skipped is read as standard time.
"""

from datetime import datetime

import pytest

from table_import.clock import Window
from table_import.config import BinConfig, ImageFolderStructure, VectorFileStructure
from table_import.data_file import SpectroFile, extract_image_timestamp

CASES = [
    pytest.param("2024-07-01 12-00-00", "2024-07-01T16:00:00+00:00", id="summer"),
    pytest.param("2024-01-15 12-00-00", "2024-01-15T17:00:00+00:00", id="winter"),
    pytest.param("2024-11-03 01-30-00", "2024-11-03T06:30:00+00:00", id="hour-that-repeats"),
    pytest.param("2024-03-10 02-30-00", "2024-03-10T07:30:00+00:00", id="hour-that-is-skipped"),
]


@pytest.mark.parametrize(("wall_clock", "utc"), CASES)
def test_image_file_name(wall_clock, utc):
    structure = ImageFolderStructure(
        timezone="America/Toronto", filename_format="%Y-%m-%d %H-%M-%S"
    )
    assert extract_image_timestamp(f"/missing/{wall_clock}.png", structure).isoformat() == utc


@pytest.mark.parametrize(("wall_clock", "utc"), CASES)
def test_vector_file(tmp_path, wall_clock, utc):
    path = tmp_path / "scan.fp"
    path.write_text(f"when\tb1\n{wall_clock}\t1.5\n")
    structure = VectorFileStructure(
        extension=".fp",
        separator="\t",
        encoding="utf-8",
        dt_format="%Y-%m-%d %H-%M-%S",
        dt_column="when",
        timezone="America/Toronto",
        metadata_rows=0,
        header_row_idx=0,
    )
    file = SpectroFile(str(path), structure)

    rows = file.observations(Window(), [BinConfig(source_column="b1", nominal_value=1.0)])

    assert [r["timestamp"] for r in rows] == [utc]
    assert file.get_first_date() <= datetime.fromisoformat(utc)
