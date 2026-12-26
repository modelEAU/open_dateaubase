from __future__ import annotations

import io
import itertools
import logging
import math
import os
from datetime import datetime as dt
from datetime import timezone

import pandas as pd

from table_import.clock import (
    EPOCH,
    Window,
    earliest_utc,
    read_bound,
    wall_clock_to_utc,
    wall_time_to_utc,
)
from table_import.config import (
    BinConfig,
    ImageFolderStructure,
    TimestampSource,
    VectorFileStructure,
)
from table_import.file_base import (
    DataFile as DataFile,
    MissingFileTypeError as MissingFileTypeError,
    ResolvedStatusMap,
    _apply_status_map,
)
from table_import.tables import ValueTable
from table_import.tsdb_file import TsdbFile


def _empty_values() -> ValueTable:
    return ValueTable(pd.DataFrame(columns=ValueTable.acceptable_columns))


# ---------------------------------------------------------------------------
# Scalar DataFile hierarchy
# ---------------------------------------------------------------------------


_HEAD_ROWS = 64


class TextDBFile(DataFile):
    def _read(self, **options) -> pd.DataFrame:
        structure = self.file_structure
        try:
            return pd.read_csv(
                self.filepath,
                sep=structure.separator,
                encoding=structure.encoding,
                on_bad_lines="skip",
                header=structure.header_row_idx,
                **options,
            )
        except pd.errors.EmptyDataError:
            return pd.DataFrame()

    @property
    def raw_data(self) -> pd.DataFrame:
        return self._read()

    def _times(self, frame: pd.DataFrame) -> pd.Series:
        """The readable wall-clock times of the rows of ``frame``, in file order."""
        structure = self.file_structure
        if frame.empty:
            return pd.Series([], dtype="datetime64[ns]")
        if structure.time_column not in frame.columns:
            raise ValueError(f"{self.filepath}: no column {structure.time_column!r}")
        times = pd.to_datetime(frame[structure.time_column], format=structure.dt_format, errors="coerce")
        return times.dropna()

    def get_first_date(self) -> dt | None:
        """The earliest instant the first row with a readable time can mean.

        A file that holds several variables is read in full, for the earliest
        time of the selected variable; any other file is taken to start with its
        earliest row, and only its first rows are read.
        """
        structure = self.file_structure
        if structure.variable_column and self.variable.source_variable_name:
            frame = self._read(usecols=[structure.time_column, structure.variable_column])
            frame = frame.loc[frame[structure.variable_column] == self.variable.source_variable_name]
            walls = self._times(frame)
            return earliest_utc(walls.min().to_pydatetime(), structure.timezone) if len(walls) else None
        rows = _HEAD_ROWS
        while True:
            frame = self._read(nrows=rows)
            walls = self._times(frame)
            if len(walls):
                return earliest_utc(walls.iloc[0].to_pydatetime(), structure.timezone)
            if len(frame) < rows:
                return None
            rows *= 8


class RodtoxFile(TextDBFile):
    @property
    def values(self) -> ValueTable:
        df = self.raw_data.copy()
        structure = self.file_structure
        variable = self.variable

        if df.empty:
            return _empty_values()

        # Row selector: keep only rows for this variable (multi-variable files)
        if structure.variable_column and variable.source_variable_name:
            df = df.loc[df[structure.variable_column] == variable.source_variable_name]

        # Resolve the value column — s::can .par files embed the measurement range
        # in the column name (e.g. "NH4-N [ppm]19.80-0.10_2") which changes on
        # recalibration. Fall back to prefix matching up to the first "]" so that
        # "NH4-N [ppm]71.94-0.10_1" in older files still matches "NH4-N [ppm]".
        value_col = structure.value_column
        if value_col not in df.columns and "]" in value_col:
            prefix = value_col.split("]")[0] + "]"
            matches = [c for c in df.columns if c.startswith(prefix)]
            if matches:
                value_col = matches[0]

        # Replace commas by dots so that values are treated as floats
        df[value_col] = df[value_col].replace({",": "."}, regex=True)
        df[value_col] = pd.to_numeric(df[value_col])

        # Timestamps, in the order of the file
        df[structure.time_column] = pd.to_datetime(
            df[structure.time_column], format=structure.dt_format, utc=False
        )
        df = df.dropna(subset=[structure.time_column]).copy()
        df[structure.time_column] = wall_clock_to_utc(
            df[structure.time_column], structure.timezone, read_bound(self.filepath), self.resume
        )

        # Quality codes via resolved status_map
        status_map = self.status_map
        if status_map is None and structure.status_map is not None:
            raise RuntimeError(
                "FileStructure.status_map must be resolved against the API before reading rows"
            )
        quality_codes: list[int | None] = []
        keep_mask: list[bool] = []
        if status_map is not None:
            for _, row in df.iterrows():
                status_val = str(row[status_map.column])
                keep, code = _apply_status_map(status_val, status_map, self.filepath)
                keep_mask.append(keep)
                quality_codes.append(code)
            df = df[keep_mask].copy()
            df["QualityCode"] = [c for c, k in zip(quality_codes, keep_mask) if k]
        else:
            df["QualityCode"] = None

        df = df.rename(
            columns={
                structure.time_column: "Timestamp",
                value_col: "Value",
            }
        )
        cols = ["Timestamp", "Value", "QualityCode"]
        return ValueTable(df[cols])


class AnaproFile(TextDBFile):
    @property
    def values(self) -> ValueTable:
        df = self.raw_data.copy()
        structure = self.file_structure
        variable = self.variable

        clean_names = {col: col.split("]")[0] for col in df.columns}
        for old, new in clean_names.items():
            if "[" in new:
                clean_names[old] = new + "]"
            if "Temp. " in new:
                clean_names[old] = "Temp."
        df.rename(columns=clean_names, inplace=True)
        if df.empty:
            return _empty_values()

        df[structure.time_column] = pd.to_datetime(
            df[structure.time_column], format=structure.dt_format, utc=False
        )
        df = df.dropna(subset=[structure.time_column]).copy()
        df[structure.time_column] = wall_clock_to_utc(
            df[structure.time_column], structure.timezone, read_bound(self.filepath), self.resume
        )

        # Quality codes via resolved status_map
        status_map = self.status_map
        if status_map is None and structure.status_map is not None:
            raise RuntimeError(
                "FileStructure.status_map must be resolved against the API before reading rows"
            )
        quality_codes: list[int | None] = []
        keep_mask: list[bool] = []
        if status_map is not None:
            for _, row in df.iterrows():
                status_val = str(row[status_map.column])
                keep, code = _apply_status_map(status_val, status_map, self.filepath)
                keep_mask.append(keep)
                quality_codes.append(code)
            df = df[keep_mask].copy()
            df["QualityCode"] = [c for c, k in zip(quality_codes, keep_mask) if k]
        else:
            df["QualityCode"] = None

        df = df.rename(
            columns={
                structure.time_column: "Timestamp",
                variable.source_variable_name: "Value",
            }
        )
        cols = ["Timestamp", "Value", "QualityCode"]
        return ValueTable(df[cols])


def get_file_reader(file_type: str) -> type[DataFile]:
    if file_type in {"rodtox"}:
        return RodtoxFile
    if file_type in {"anapro"}:
        return AnaproFile
    if file_type in {"tsdb"}:
        return TsdbFile
    raise MissingFileTypeError(f"{file_type} has no defined DataFile class.")


# ---------------------------------------------------------------------------
# Vector file reader (spectrophotometry .fp / .par files)
# ---------------------------------------------------------------------------


class SpectroFile:
    """Reader for tab-separated spectrophotometry files (.fp, .par).

    File format:
    - ``metadata_rows`` rows before the header (skipped)
    - 1 header row: dt_column, [status_column], then bin column labels
    - Data rows: timestamp, [status], float per bin (NaN allowed)
    """

    def __init__(self, filepath: str, structure: VectorFileStructure) -> None:
        self.filepath = filepath
        self.structure = structure

    def _frame(self, max_lines: int | None = None) -> tuple[pd.DataFrame, bool]:
        """The file, or its first ``max_lines`` lines, as a table; and whether that is all of it."""
        with open(self.filepath, "rb") as f:
            if max_lines is None:
                lines = f.readlines()
            else:
                lines = list(itertools.islice(f, max_lines + 1))
        complete = max_lines is None or len(lines) <= max_lines
        decoded = b"".join(lines[:max_lines]).replace(b"\x00", b"").decode(
            self.structure.encoding, errors="ignore"
        )
        try:
            frame = pd.read_csv(
                io.StringIO(decoded),
                sep=self.structure.separator,
                header=self.structure.header_row_idx,
                skiprows=list(range(self.structure.metadata_rows))
                if self.structure.metadata_rows > 0
                else None,
            )
        except pd.errors.EmptyDataError:
            frame = pd.DataFrame()
        return frame, complete

    def _walls(self, df: pd.DataFrame) -> tuple[list[int], pd.Series]:
        """Row positions and wall-clock times of the rows whose time can be read."""
        positions: list[int] = []
        walls: list[dt] = []
        if df.empty:
            return positions, pd.Series(walls, dtype="datetime64[us]")
        for position, raw in enumerate(df[self.structure.dt_column]):
            try:
                walls.append(dt.strptime(str(raw).strip(), self.structure.dt_format))
            except ValueError:
                continue
            positions.append(position)
        return positions, pd.Series(walls, dtype="datetime64[us]")

    def get_first_date(self) -> dt | None:
        """The earliest instant the first readable row can mean, in UTC.

        Only the first rows are read; the file is taken to start with its earliest row.
        """
        prefix = self.structure.metadata_rows + self.structure.header_row_idx + 1
        rows = _HEAD_ROWS
        while True:
            df, complete = self._frame(prefix + rows)
            _, walls = self._walls(df)
            if not walls.empty:
                return earliest_utc(walls.iloc[0].to_pydatetime(), self.structure.timezone)
            if complete:
                return None
            rows *= 8

    def observations(
        self,
        window: Window,
        bins: list[BinConfig],
        status_map: ResolvedStatusMap | None = None,
    ) -> list[dict]:
        """Return the vector observations that lie in the window.

        Each observation: {timestamp: ISO 8601 UTC str, bin_values: list[float|None],
                           quality_code: int|None}
        """
        if status_map is None and self.structure.status_map is not None:
            raise RuntimeError(
                "VectorFileStructure.status_map must be resolved against the API before reading observations"
            )
        if status_map is not None and not isinstance(status_map, ResolvedStatusMap):
            raise TypeError(
                "status_map must be a ResolvedStatusMap (resolve quality codes against the API first)"
            )
        df, _ = self._frame()
        positions, walls = self._walls(df)
        instants = wall_clock_to_utc(
            walls, self.structure.timezone, read_bound(self.filepath), window.after
        )
        results = []

        for position, instant in zip(positions, instants):
            row = df.iloc[position]
            ts_utc = instant.to_pydatetime()
            if not window.contains(ts_utc):
                continue

            # Quality code from status map
            quality_code: int | None = None
            if status_map is not None:
                status_col = status_map.column
                status_val = str(row.get(status_col, ""))
                keep, quality_code = _apply_status_map(status_val, status_map, self.filepath)
                if not keep:
                    continue

            # Extract bin values
            bin_values: list[float | None] = []
            for b in bins:
                raw_val = row.get(b.source_column)
                if raw_val is None or (isinstance(raw_val, float) and math.isnan(raw_val)):
                    bin_values.append(None)
                else:
                    try:
                        bin_values.append(float(raw_val))
                    except (ValueError, TypeError):
                        bin_values.append(None)

            results.append(
                {
                    "timestamp": ts_utc.isoformat(),
                    "bin_values": bin_values,
                    "quality_code": quality_code,
                }
            )

        return results


# ---------------------------------------------------------------------------
# Image timestamp extraction
# ---------------------------------------------------------------------------


def extract_image_timestamp(
    filepath: str,
    structure: ImageFolderStructure,
    resume: dt = EPOCH,
) -> dt | None:
    """Extract a UTC-aware datetime from an image file.

    ``resume`` is the last instant already loaded (see ``wall_clock_to_utc``).

    Strategy:
    1. EXIF ``DateTimeOriginal`` (or ``DateTime``) via Pillow.
    2. Filename stem parsed with ``structure.filename_format`` (strptime).
    3. Returns None — caller should log a warning and skip the file.
    """
    bound = read_bound(filepath)

    # --- Strategy 1: EXIF ---
    try:
        from PIL import Image
        from PIL.ExifTags import TAGS

        with Image.open(filepath) as img:
            exif_data = img._getexif()  # type: ignore[attr-defined]
            if exif_data:
                tag_map = {v: k for k, v in TAGS.items()}
                for field in ("DateTimeOriginal", "DateTime"):
                    tag_id = tag_map.get(field)
                    if tag_id and tag_id in exif_data:
                        raw = exif_data[tag_id]
                        ts_naive = dt.strptime(raw, "%Y:%m:%d %H:%M:%S")
                        return wall_time_to_utc(ts_naive, structure.timezone, bound, resume)
    except (ImportError, OSError, ValueError, TypeError, AttributeError) as exc:
        logging.getLogger(__name__).debug("EXIF timestamp unavailable for %s: %s", filepath, exc)

    # --- Strategy 2: filename stem ---
    if structure.filename_format:
        stem = os.path.splitext(os.path.basename(filepath))[0]
        try:
            ts_naive = dt.strptime(stem, structure.filename_format)
            return wall_time_to_utc(ts_naive, structure.timezone, bound, resume)
        except ValueError:
            pass

    # --- Strategy 3: file mtime (opt-in via timestamp_source=mtime) ---
    if structure.timestamp_source == TimestampSource.mtime:
        try:
            mtime = os.path.getmtime(filepath)
            return dt.fromtimestamp(mtime, timezone.utc)
        except (OSError, OverflowError, ValueError) as exc:
            logging.getLogger(__name__).debug("mtime timestamp unavailable for %s: %s", filepath, exc)

    return None
