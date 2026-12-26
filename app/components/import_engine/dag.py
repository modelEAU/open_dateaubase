"""Pure-Python deterministic Transform DAG engine for the 3-Lane Flow Import.

Every transformation step takes a ``pd.DataFrame`` and produces a new
``pd.DataFrame`` plus exact :class:`StepAccounting` metrics, row-level errors,
and column lineage.

Hard Row Accounting Conservation Invariant
------------------------------------------
At every single step ``s``:
- For non-expanding operations (``expansion_factor == 1``):
  ``s.input_rows == s.emitted_rows + s.filtered_rows + s.errored_rows``
- For row-expanding operations (``unpivot_groups``, ``expansion_factor >= 1``):
  ``s.expanded_rows == s.input_rows * s.expansion_factor`` AND
  ``s.expanded_rows == s.emitted_rows + s.filtered_rows + s.errored_rows``

Every step asserts this invariant before returning so no row can ever silently
vanish or be double-counted.

Pure: zero Streamlit imports, zero database imports.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import math
import re
import time
import unicodedata
import zoneinfo
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray
import pandas as pd
from pydantic import BaseModel, Field

from app.components.import_engine.formula import evaluate_formula
from app.components.sheet_block import decode_text, extract_block, one_line, read_grids

#: Default Excel/spreadsheet error tokens recognized by ``filter_rows``.
DEFAULT_ERROR_TOKENS: tuple[str, ...] = (
    "#N/A",
    "#DIV/0!",
    "#VALUE!",
    "#REF!",
    "#NAME?",
    "#NUM!",
    "#NULL!",
)

#: Default summary-row regex patterns recognized by ``filter_rows``.
DEFAULT_SUMMARY_PATTERNS: tuple[str, ...] = (
    r"^\s*total\b",
    r"^\s*moyenne\b",
    r"^\s*mean\b",
    r"^\s*average\b",
    r"^\s*somme\b",
    r"^\s*sum\b",
    r"^\s*sous[- ]?total\b",
    r"^\s*subtotal\b",
)

#: French month tokens (with and without accents/dots) normalized to English
#: month names for deterministic locale-independent datetime parsing.
_FRENCH_MONTHS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bjanv\.?(?:ier)?\b", re.IGNORECASE), "January"),
    (re.compile(r"\bf[eé]vr\.?(?:ier)?\b", re.IGNORECASE), "February"),
    (re.compile(r"\bmars\b", re.IGNORECASE), "March"),
    (re.compile(r"\bavr\.?(?:il)?\b", re.IGNORECASE), "April"),
    (re.compile(r"\bmai\b", re.IGNORECASE), "May"),
    (re.compile(r"\bjuin\b", re.IGNORECASE), "June"),
    (re.compile(r"\bjuil\.?(?:let)?\b", re.IGNORECASE), "July"),
    (re.compile(r"\bao[uû]t\b", re.IGNORECASE), "August"),
    (re.compile(r"\bsept\.?(?:embre)?\b", re.IGNORECASE), "September"),
    (re.compile(r"\boct\.?(?:obre)?\b", re.IGNORECASE), "October"),
    (re.compile(r"\bnov\.?(?:embre)?\b", re.IGNORECASE), "November"),
    (re.compile(r"\bd[eé]c\.?(?:embre)?\b", re.IGNORECASE), "December"),
)

_UNIT_DIVISORS: dict[str, float] = {
    "seconds": 1.0,
    "minutes": 60.0,
    "hours": 3600.0,
    "days": 86400.0,
}

# Sentinel classification regexes
_LT_SENTINEL_RE = re.compile(r"^\s*<=?\s*([+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)\s*$")
_GT_SENTINEL_RE = re.compile(r"^\s*>=?\s*([+-]?\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)\s*$")
_BDL_TOKENS = frozenset({"<lod", "<dl", "<loq", "lod", "bdl", "nd", "n.d.", "non détecté", "non detecte", "<ld"})
_ADL_TOKENS = frozenset({">ulod", ">uloq", ">dl", ">lod", "adl", "above detection limit"})
_MISSING_TOKENS = frozenset(
    {"#n/a", "#div/0!", "#value!", "#ref!", "#name?", "#num!", "#null!", "n/a", "na", "nan", "null", "none", "-", "--", ""}
)

# Numeric with optional trailing unit (e.g. "12,4 mg/L", "1 234,56 µS/cm", "-3.2e-1 NTU")
_NUM_WITH_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d{1,3}(?:[\s\u00a0]\d{3})+|\d+)(?:[.,]\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*$"
)


# ---------------------------------------------------------------------------
# Public data structures
# ---------------------------------------------------------------------------


class StepSpec(BaseModel):
    """Serializable specification for a single DAG transformation step."""

    id: str
    op: str
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class RowError(BaseModel):
    """One row-level error recorded during DAG execution."""

    step_id: str
    row_index: int | str
    column: str | None = None
    message: str
    raw_value: Any = None
    source_row: int | None = None  # 1-based row of the input table
    kept: bool = False  # the row stays in the output with an empty cell


class StepAccounting(BaseModel):
    """Exact per-step row accounting and performance metrics."""

    step_id: str
    op: str
    input_rows: int
    emitted_rows: int
    filtered_rows: int
    errored_rows: int
    expanded_rows: int = 0
    expansion_factor: int = 1
    duration_ms: float
    warnings: list[str] = Field(default_factory=list)
    row_errors: list[RowError] = Field(default_factory=list)

    def assert_invariant(self) -> None:
        """Assert the hard row accounting conservation invariant."""
        if self.expansion_factor > 1 or self.expanded_rows > 0:
            expected_expanded = self.input_rows * self.expansion_factor
            if self.expanded_rows != expected_expanded:
                raise AssertionError(
                    f"Row accounting violation in {self.step_id} ({self.op}): "
                    f"expanded_rows={self.expanded_rows} != input_rows*factor={expected_expanded}"
                )
            total = self.emitted_rows + self.filtered_rows + self.errored_rows
            if self.expanded_rows != total:
                raise AssertionError(
                    f"Row accounting violation in {self.step_id} ({self.op}): "
                    f"expanded_rows={self.expanded_rows} != emitted({self.emitted_rows}) "
                    f"+ filtered({self.filtered_rows}) + errored({self.errored_rows})"
                )
        else:
            total = self.emitted_rows + self.filtered_rows + self.errored_rows
            if self.input_rows != total:
                raise AssertionError(
                    f"Row accounting violation in {self.step_id} ({self.op}): "
                    f"input_rows={self.input_rows} != emitted({self.emitted_rows}) "
                    f"+ filtered({self.filtered_rows}) + errored({self.errored_rows})"
                )


@dataclass
class DagResult:
    """Output of executing a Transform DAG."""

    df: pd.DataFrame
    accounting: list[StepAccounting]
    errors: list[RowError]
    column_lineage: dict[str, list[str]]
    banners: dict[str, tuple[str, ...]] = field(default_factory=dict)
    preview_truncated: bool = False
    total_input_rows: int = 0
    #: ``(row, part)`` each output row comes from: its 1-based row in the input
    #: table, and which of the rows unpivoted out of that row it is.
    origins: list[tuple[int, int]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Raw file loading helper (wrapping sheet_block with CSV delimiter sniff)
# ---------------------------------------------------------------------------


def load_raw_grids(
    source: Path | str | bytes | io.BytesIO,
    filename: str | None = None,
    *,
    delimiter: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Read an Excel or CSV file into ``{sheet_name: raw_grid}`` preserving CP1252 / UTF-8-SIG."""
    if isinstance(source, (Path, str)):
        path = Path(source)
        name = filename or path.name
        raw_bytes = path.read_bytes()
    elif isinstance(source, bytes):
        name = filename or "upload.csv"
        raw_bytes = source
    else:
        name = filename or getattr(source, "name", "upload.csv")
        raw_bytes = source.read()

    if name.lower().endswith(".csv"):
        text = decode_text(raw_bytes)
        sep = delimiter
        if sep is None:
            sample_lines = "\n".join(text.splitlines()[:10])
            try:
                dialect = csv.Sniffer().sniff(sample_lines, delimiters=",;\t|")
                sep = dialect.delimiter
            except csv.Error:
                sep = ";" if sample_lines.count(";") > sample_lines.count(",") else ","
        try:
            grid = pd.read_csv(
                io.StringIO(text),
                sep=sep,
                header=None,
                dtype=object,
                keep_default_na=False,
            )
        except pd.errors.ParserError:
            # Ragged industrial CSVs (e.g. Siemens WinCC "$RT_COUNT$";17281;;;; footer)
            rows_parsed = list(csv.reader(io.StringIO(text), delimiter=sep))
            width = max((len(r) for r in rows_parsed), default=0)
            padded = [r + [""] * (width - len(r)) for r in rows_parsed]
            grid = pd.DataFrame(padded, dtype=object)
        return {"CSV": grid}

    return read_grids(io.BytesIO(raw_bytes), name)


# ---------------------------------------------------------------------------
# Cell-level edits (F47)
# ---------------------------------------------------------------------------


def apply_cell_edits(
    df: pd.DataFrame,
    cell_edits: Mapping[tuple[Any, str], Any] | None,
) -> pd.DataFrame:
    """Apply deterministic UI cell edits ``{(row_key, col_name): value}`` to ``df``.

    ``row_key`` matches ``df.index`` labels first; if not found and it is an
    ``int`` within ``0 <= row_key < len(df)``, it addresses the positional row.
    Applied in deterministic sorted order so edits flow verbatim into API
    payloads without mutating the caller's DataFrame.
    """
    if not cell_edits:
        return df.copy()

    out = df.copy()
    index_set = set(out.index)
    # Sort edits deterministically by (str(row_key), col_name)
    for (row_key, col_name), new_val in sorted(
        cell_edits.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]))
    ):
        if col_name not in out.columns:
            out[col_name] = np.nan
        # Promote dtype cleanly if setting a string/incompatible scalar into numeric/datetime
        col_dtype = out[col_name].dtype
        if (
            new_val is not None
            and isinstance(new_val, str)
            and (pd.api.types.is_numeric_dtype(col_dtype) or pd.api.types.is_datetime64_any_dtype(col_dtype))
        ):
            out[col_name] = out[col_name].astype(object)
        elif (
            isinstance(new_val, float)
            and pd.api.types.is_integer_dtype(col_dtype)
        ):
            out[col_name] = out[col_name].astype(np.float64)

        if row_key in index_set:
            out.loc[row_key, col_name] = new_val
        elif isinstance(row_key, int) and 0 <= row_key < len(out):
            col_pos = out.columns.get_loc(col_name)
            out.iloc[row_key, col_pos] = new_val  # type: ignore[index]
        else:
            raise KeyError(f"Cell edit references unknown row {row_key!r} (column {col_name!r}).")
    return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

#: Column carried through each step to tell which input row an output row came from.
_POS = "\x00pos"


def _is_blank_scalar(val: Any) -> bool:
    if isinstance(val, str):
        return not val.replace("\u00a0", "").strip()
    return val is None or bool(pd.isna(val))


def _no_time_warning(count: int, time: dt.time) -> str:
    return f"{count} row(s) have a date but no time; they are recorded at {time:%H:%M}."


def _col(df: pd.DataFrame, name: Any) -> pd.Series:
    """Extract a single column as a ``pd.Series``."""
    col = df[name]
    if isinstance(col, pd.DataFrame):
        return col.iloc[:, 0]
    return cast(pd.Series, col)


def _subframe(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Return a copy of the selected column subset as a ``pd.DataFrame``."""
    return cast(pd.DataFrame, df[cols].copy())


def _to_numeric_series(ser: pd.Series) -> pd.Series:
    """Coerce a Series to numeric, returning a typed ``pd.Series``."""
    return cast(pd.Series, pd.to_numeric(ser, errors="coerce"))


def _to_float64_array(ser: pd.Series, *, copy: bool = False) -> NDArray[np.float64]:
    """Convert a Series to a 1-D ``float64`` numpy array."""
    num = _to_numeric_series(ser)
    return np.asarray(num.to_numpy(dtype=np.dtype(np.float64), copy=copy), dtype=np.float64)


def _is_blank_series(ser: pd.Series) -> np.ndarray:
    """Vectorized check for NaN, None, empty string, whitespace, or NBSP."""
    na_mask = ser.isna().to_numpy(dtype=bool)
    if pd.api.types.is_numeric_dtype(ser) or pd.api.types.is_datetime64_any_dtype(ser):
        return na_mask
    str_vals = ser.astype("string").fillna("")
    empty_str = str_vals.str.replace("\u00a0", "", regex=False).str.strip().eq("").to_numpy(dtype=bool)
    return na_mask | empty_str


def _strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalize_french_months(series: pd.Series) -> pd.Series:
    s = series.astype("string")
    for pat, eng in _FRENCH_MONTHS:
        s = s.str.replace(pat, eng, regex=True)
    return s


_ISO_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")
_NUMERIC_DATE_RE = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}(?!\d)")


def _day_or_month_warning(values: Sequence[Any], dayfirst: bool) -> list[str]:
    """Say how dates such as 03/04/2025, readable both ways, are read."""
    ambiguous = []
    for val in values:
        match = _NUMERIC_DATE_RE.match(val) if isinstance(val, str) else None
        if match and match[1] != match[2] and int(match[1]) <= 12 and int(match[2]) <= 12:
            ambiguous.append(val.strip())
    if not ambiguous:
        return []
    order = "day first" if dayfirst else "month first"
    return [f"{len(ambiguous)} date(s) such as '{ambiguous[0]}' can be read two ways; they are read {order}."]


def _parse_single_date(val: Any, date_format: str | None, dayfirst: bool) -> dt.date | None:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    if isinstance(val, pd.Timestamp):
        return None if pd.isna(val) else val.date()
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    if isinstance(val, (int, float, np.integer, np.floating)):
        num = float(val)
        if math.isnan(num):
            return None
        # Excel serial date (origin 1899-12-30)
        return (dt.datetime(1899, 12, 30) + dt.timedelta(days=int(math.floor(num)))).date()
    text = str(val).replace("\u00a0", " ").strip()
    if not text:
        return None
    if date_format:
        try:
            return dt.datetime.strptime(text, date_format).date()
        except ValueError:
            return None
    if iso := _ISO_DATE_RE.match(text):
        # Year first is never day-first: 2025-03-04 is 4 March
        try:
            return dt.date(*(int(part) for part in iso.groups()))
        except ValueError:
            return None
    for pat, eng in _FRENCH_MONTHS:
        text = pat.sub(eng, text)
    parsed = pd.to_datetime(text, dayfirst=dayfirst, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date()


def _parse_single_time(val: Any, default_time: dt.time) -> dt.time | None:
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return default_time
    if isinstance(val, dt.time):
        return val
    if isinstance(val, pd.Timestamp):
        return default_time if pd.isna(val) else val.time()
    if isinstance(val, dt.datetime):
        return val.time()
    if isinstance(val, dt.timedelta):
        secs = int(val.total_seconds()) % 86400
        return (dt.datetime(2000, 1, 1) + dt.timedelta(seconds=secs)).time()
    if isinstance(val, (int, float, np.integer, np.floating)):
        num = float(val)
        if math.isnan(num):
            return default_time
        frac = num - math.floor(num)
        total_secs = int(round(frac * 86400)) % 86400
        h, rem = divmod(total_secs, 3600)
        m, s = divmod(rem, 60)
        return dt.time(h, m, s)
    text = str(val).replace("\u00a0", " ").strip()
    if not text:
        return default_time
    # Handle "9h30" or "09:30" or "09:30:15"
    text_norm = re.sub(r"^(\d{1,2})[hH](\d{2})$", r"\1:\2", text)
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p"):
        try:
            return dt.datetime.strptime(text_norm, fmt).time()
        except ValueError:
            continue
    return None


_ZONED_TIME_RE = re.compile(r".*\d:\d{2}(:\d{2}(\.\d+)?)?\s*(Z|UTC|[+-]\d{2}:?\d{2})\s*")


def _states_zone(value: Any) -> bool:
    if isinstance(value, str):
        return bool(_ZONED_TIME_RE.fullmatch(value))
    return isinstance(value, dt.datetime) and not pd.isna(value) and value.tzinfo is not None


_YEAR_FIRST_RE = re.compile(r"\s*\d{4}\D")


def _classify_dst_issue(ts: pd.Timestamp, zi: zoneinfo.ZoneInfo) -> str:
    """Return ``'nonexistent'`` (spring forward) or ``'ambiguous'`` (fall back)."""
    naive = ts.to_pydatetime().replace(tzinfo=None)
    dt0 = naive.replace(tzinfo=zi, fold=0)
    dt1 = naive.replace(tzinfo=zi, fold=1)
    # Round-trip fold=0 through UTC to detect nonexistent spring-forward wall time
    rt = dt0.astimezone(dt.timezone.utc).astimezone(zi).replace(tzinfo=None)
    if rt != naive:
        return "nonexistent"
    if dt0.utcoffset() != dt1.utcoffset():
        return "ambiguous"
    return "nonexistent"


def _localize_to_utc(
    wall_clock: pd.Series,
    tz_name: str,
    dst_policy: str,
    step_id: str,
    col_name: str,
    nonexistent_policy: str | None = None,
    ambiguous_policy: str | None = None,
) -> tuple[pd.Series, list[RowError], np.ndarray]:
    """Localize wall-clock timestamps in ``tz_name`` to UTC with explicit DST checks."""
    zi = zoneinfo.ZoneInfo(tz_name)
    valid_mask = wall_clock.notna().to_numpy(dtype=bool)
    error_mask = np.zeros(len(wall_clock), dtype=bool)
    row_errors: list[RowError] = []

    if wall_clock.dt.tz is not None:
        return wall_clock.dt.tz_convert(dt.timezone.utc), row_errors, error_mask

    # Fast vectorized probe — catches BOTH nonexistent and ambiguous wall times as NaT
    probe = wall_clock.dt.tz_localize(zi, nonexistent="NaT", ambiguous="NaT")
    dst_problem_mask = valid_mask & probe.isna().to_numpy(dtype=bool)

    if not dst_problem_mask.any():
        return probe.dt.tz_convert(dt.timezone.utc), row_errors, error_mask

    # Resolve effective policies for nonexistent (spring-forward) and ambiguous (fall-back)
    ne_pol = nonexistent_policy or ("shift_forward" if dst_policy == "shift_forward" else "raise")
    amb_pol = ambiguous_policy or (
        dst_policy if dst_policy in ("fold_0", "fold_1") else ("fold_0" if dst_policy == "shift_forward" else "raise")
    )

    # Convert good rows first, then handle only the small DST problem slice
    utc_values = probe.dt.tz_convert(dt.timezone.utc)
    problem_positions = np.flatnonzero(dst_problem_mask)

    for pos in problem_positions:
        pos_i = int(pos)
        idx_label = wall_clock.index[pos_i]
        ts = wall_clock.iloc[pos_i]
        kind = _classify_dst_issue(ts, zi)
        if kind == "nonexistent":
            if ne_pol == "shift_forward":
                shifted = pd.Series([ts]).dt.tz_localize(zi, nonexistent="shift_forward").dt.tz_convert(dt.timezone.utc).iloc[0]
                utc_values.iloc[pos_i] = shifted
            else:
                error_mask[pos_i] = True
                row_errors.append(
                    RowError(
                        step_id=step_id,
                        row_index=idx_label,
                        column=col_name,
                        message=(
                            f"Nonexistent DST spring-forward local time '{ts}' in {tz_name}."
                        ),
                        raw_value=str(ts),
                    )
                )
        else:  # ambiguous fall-back fold
            if amb_pol in ("fold_0", "fold_1"):
                fold_flag = amb_pol == "fold_0"
                resolved = pd.Series([ts]).dt.tz_localize(zi, ambiguous=fold_flag).dt.tz_convert(dt.timezone.utc).iloc[0]
                utc_values.iloc[pos_i] = resolved
            else:
                error_mask[pos_i] = True
                row_errors.append(
                    RowError(
                        step_id=step_id,
                        row_index=idx_label,
                        column=col_name,
                        message=(
                            f"Ambiguous DST fall-back local time '{ts}' in {tz_name} (occurs twice)."
                        ),
                        raw_value=str(ts),
                    )
                )

    return utc_values, row_errors, error_mask


def _record_lineage(
    lineage: dict[str, list[str]],
    target: str,
    sources: Sequence[str],
    step_id: str,
    op: str,
) -> None:
    src_str = ",".join(sources) if sources else "(virtual)"
    entry = f"{step_id}:{op}({src_str})"
    lineage.setdefault(target, []).append(entry)


# ---------------------------------------------------------------------------
# Individual DAG operations
# ---------------------------------------------------------------------------


def _op_select_block(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
    banners_out: dict[str, tuple[str, ...]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    """1-indexed header_row & data_start_row selection wrapping sheet_block."""
    header_row_1 = int(params.get("header_row", 1))
    data_start_row_1 = int(params.get("data_start_row", header_row_1 + 1))
    header_end_row_1 = params.get("header_end_row")
    columns = params.get("columns")
    dedupe_headers = bool(params.get("dedupe_headers", True))

    if header_row_1 < 1 or data_start_row_1 <= header_row_1:
        raise ValueError(
            f"select_block requires 1 <= header_row ({header_row_1}) < data_start_row ({data_start_row_1})."
        )

    header_idx = header_row_1 - 1
    data_idx = data_start_row_1 - 1

    # Handle multi-row merged headers (e.g. Logbook rows 7-8) by coalescing header_row..header_end_row
    work_grid = df
    if header_end_row_1 is not None:
        h_end_idx = int(header_end_row_1) - 1
        if h_end_idx < header_idx or h_end_idx >= data_idx:
            raise ValueError(
                f"header_end_row ({header_end_row_1}) must satisfy header_row <= header_end_row < data_start_row."
            )
        work_grid = df.copy()
        header_slice = df.iloc[header_idx : h_end_idx + 1]
        coalesced = []
        for col in df.columns:
            vals = [one_line(v) for v in header_slice[col] if pd.notna(v) and str(v).strip()]
            # Prefer the deepest specific header when vertically merged, or keep unique top-to-bottom
            if not vals:
                coalesced.append(None)
            elif len(vals) == 1:
                coalesced.append(vals[0])
            else:
                # If upper row is a banner group (like 'MES' over 'Before') keep deepest child header
                coalesced.append(vals[-1])
        work_grid.iloc[header_idx] = coalesced

    block = extract_block(work_grid, header_idx, data_idx, columns=columns)
    labels = block.labels() if dedupe_headers else list(block.headers)

    out = block.data.copy()
    out.columns = labels
    out = out.reset_index(drop=True)

    for col_name, src_col, banner in zip(labels, block.columns, block.banners):
        banners_out[col_name] = banner
        _record_lineage(lineage, col_name, [f"col_{src_col}"], step_id, "select_block")

    filtered = len(df) - len(out)
    return out, filtered, [], [], 0, 1


def _op_filter_rows(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    if df.empty:
        return df.copy(), 0, [], [], 0, 1

    keep = np.ones(len(df), dtype=bool)
    subset = params.get("subset")
    cols_to_check = list(subset) if subset else [c for c in df.columns if c != _POS]

    # 1. Drop blank rows
    if params.get("drop_blank", True) and cols_to_check:
        all_blank = np.ones(len(df), dtype=bool)
        for col in cols_to_check:
            if col in df.columns:
                all_blank &= _is_blank_series(_col(df, col))
        keep &= ~all_blank

    # 2. Require non-null columns
    require_non_null = params.get("require_non_null") or []
    for col in require_non_null:
        if col not in df.columns:
            raise KeyError(f"filter_rows: column {col!r} not found.")
        keep &= ~_is_blank_series(_col(df, col))

    # 3. Drop error tokens
    if params.get("drop_error_tokens", False):
        tokens = params.get("error_tokens")
        token_set = {t.strip().lower() for t in (tokens if tokens is not None else DEFAULT_ERROR_TOKENS)}
        err_cols = params.get("error_columns") or cols_to_check
        any_err = np.zeros(len(df), dtype=bool)
        for col in err_cols:
            if col not in df.columns:
                continue
            if pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_datetime64_any_dtype(df[col]):
                continue
            low = df[col].astype("string").fillna("").str.strip().str.lower()
            any_err |= low.isin(token_set).to_numpy(dtype=bool)
        keep &= ~any_err

    # 4. Drop summary rows
    if params.get("drop_summary_rows", False):
        patterns = params.get("summary_patterns") or DEFAULT_SUMMARY_PATTERNS
        combined_pat = "|".join(f"(?:{p})" for p in patterns)
        sum_cols = params.get("summary_columns") or cols_to_check
        is_summary = np.zeros(len(df), dtype=bool)
        for col in sum_cols:
            if col not in df.columns:
                continue
            if pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_datetime64_any_dtype(df[col]):
                continue
            s = df[col].astype("string").fillna("")
            is_summary |= s.str.contains(combined_pat, case=False, regex=True, na=False).to_numpy(dtype=bool)
        keep &= ~is_summary

    # 5. Exclude regex per column
    exclude_regex: dict[str, str] = params.get("exclude_regex") or {}
    for col, pat in exclude_regex.items():
        if col not in df.columns:
            raise KeyError(f"filter_rows: column {col!r} not found.")
        s = df[col].astype("string").fillna("")
        keep &= ~s.str.contains(pat, regex=True, na=False).to_numpy(dtype=bool)

    # 6. Numeric / datetime watermark filter
    wm_col = params.get("watermark_column")
    if wm_col is not None:
        if wm_col not in df.columns:
            raise KeyError(f"filter_rows: watermark_column {wm_col!r} not found.")
        wm_val = params.get("watermark_value")
        wm_op = params.get("watermark_op", ">")
        col_ser = _col(df, wm_col)
        lhs: Any
        rhs: Any
        if isinstance(wm_val, (dt.datetime, dt.date, pd.Timestamp)) or pd.api.types.is_datetime64_any_dtype(col_ser):
            lhs_dt = cast(pd.Series, pd.to_datetime(col_ser, errors="coerce"))
            rhs_dt = pd.Timestamp(wm_val)
            if lhs_dt.dt.tz is not None and rhs_dt.tzinfo is None:
                rhs_dt = rhs_dt.tz_localize(dt.timezone.utc)
            elif lhs_dt.dt.tz is None and rhs_dt.tzinfo is not None:
                rhs_dt = rhs_dt.tz_convert(dt.timezone.utc).tz_localize(None)
            lhs, rhs = lhs_dt, rhs_dt
        else:
            if wm_val is None:
                raise ValueError("filter_rows: watermark_value must not be None.")
            lhs = _to_numeric_series(col_ser)
            rhs = float(wm_val)

        if wm_op == ">":
            cond = cast(pd.Series, lhs > rhs).fillna(False).to_numpy(dtype=bool)
        elif wm_op == ">=":
            cond = cast(pd.Series, lhs >= rhs).fillna(False).to_numpy(dtype=bool)
        elif wm_op == "<":
            cond = cast(pd.Series, lhs < rhs).fillna(False).to_numpy(dtype=bool)
        elif wm_op == "<=":
            cond = cast(pd.Series, lhs <= rhs).fillna(False).to_numpy(dtype=bool)
        else:
            raise ValueError(f"Unsupported watermark_op {wm_op!r}; use '>', '>=', '<', or '<='.")
        keep &= cond

    out = df.loc[keep].reset_index(drop=True)
    filtered = int((~keep).sum())
    return out, filtered, [], [], 0, 1


def _op_fill_down(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    columns = params.get("columns") or []
    treat_blank = bool(params.get("treat_blank_as_null", True))
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            raise KeyError(f"fill_down: column {col!r} not found.")
        ser = _col(out, col)
        if treat_blank and not (pd.api.types.is_numeric_dtype(ser) or pd.api.types.is_datetime64_any_dtype(ser)):
            blank_mask = _is_blank_series(ser)
            if blank_mask.any():
                ser = ser.mask(blank_mask, np.nan)
        out[col] = ser.ffill()
        _record_lineage(lineage, col, [col], step_id, "fill_down")
    return out, 0, [], [], 0, 1


def _op_unpivot_groups(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    """Melt wide analyte columns or side-by-side multi-site blocks into tidy long rows."""
    id_vars: list[str] = list(params.get("id_vars") or [])
    if _POS in df.columns:
        id_vars.append(_POS)
    drop_null = bool(params.get("drop_null_values", False))
    groups = params.get("groups")

    for col in id_vars:
        if col not in df.columns:
            raise KeyError(f"unpivot_groups: id_var {col!r} not found.")

    frames: list[pd.DataFrame] = []
    value_cols_to_check: list[str] = []

    if groups:
        # Multi-column or single-column group blocks with explicit metadata tags
        expansion_factor = len(groups)
        for grp in groups:
            meta: dict[str, Any] = dict(grp.get("meta") or {})
            col_map: dict[str, str] = {}
            if "columns" in grp and grp["columns"]:
                col_map = dict(grp["columns"])
            elif "value_col" in grp:
                target_val_name = grp.get("value_name", params.get("value_name", "value"))
                col_map = {grp["value_col"]: target_val_name}
            else:
                raise ValueError("Each group in unpivot_groups requires 'columns' or 'value_col'.")

            selected = list(id_vars) + list(col_map.keys())
            for c in col_map:
                if c not in df.columns:
                    raise KeyError(f"unpivot_groups: source column {c!r} not found.")
            sub = _subframe(df, selected)
            sub = sub.rename(columns=col_map)
            for mk, mv in meta.items():
                sub[mk] = mv
            frames.append(sub)
            for src_c, dst_c in col_map.items():
                _record_lineage(lineage, dst_c, [src_c], step_id, "unpivot_groups")
                if dst_c not in value_cols_to_check:
                    value_cols_to_check.append(dst_c)
            for mk in meta:
                _record_lineage(lineage, mk, [], step_id, "unpivot_groups")
    else:
        value_vars: list[str] = list(params.get("value_vars") or [])
        if not value_vars:
            raise ValueError("unpivot_groups requires either 'groups' or non-empty 'value_vars'.")
        var_name = str(params.get("var_name", "variable"))
        value_name = str(params.get("value_name", "value"))
        var_metadata: dict[str, dict[str, Any]] = params.get("var_metadata") or {}
        expansion_factor = len(value_vars)
        value_cols_to_check = [value_name]

        for vcol in value_vars:
            if vcol not in df.columns:
                raise KeyError(f"unpivot_groups: value_var {vcol!r} not found.")
            sub = _subframe(df, id_vars)
            sub[var_name] = vcol
            sub[value_name] = df[vcol].to_numpy()
            for mk, mv in (var_metadata.get(vcol) or {}).items():
                sub[mk] = mv
                _record_lineage(lineage, mk, [vcol], step_id, "unpivot_groups")
            frames.append(sub)
        _record_lineage(lineage, var_name, value_vars, step_id, "unpivot_groups")
        _record_lineage(lineage, value_name, value_vars, step_id, "unpivot_groups")

    if _POS in df.columns:
        for part, frame in enumerate(frames):
            frame[_POS] += part * len(df)
    combined = pd.concat(frames, ignore_index=True)
    expanded_rows = len(df) * expansion_factor

    filtered = 0
    if drop_null and value_cols_to_check and not combined.empty:
        all_blank = np.ones(len(combined), dtype=bool)
        for vc in value_cols_to_check:
            all_blank &= _is_blank_series(_col(combined, vc))
        filtered = int(all_blank.sum())
        combined = combined.loc[~all_blank].reset_index(drop=True)

    return combined, filtered, [], [], expanded_rows, expansion_factor


def _op_add_virtual(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
    context: Mapping[str, Any],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    column = str(params["column"])
    source = str(params.get("source", "constant"))
    if source == "sheet_name":
        val = context.get("sheet_name", params.get("value"))
    elif source == "file_name":
        val = context.get("file_name", params.get("value"))
    elif source == "constant":
        val = params.get("value")
    else:
        raise ValueError(f"add_virtual: unsupported source {source!r}.")
    out = df.copy()
    out[column] = val
    _record_lineage(lineage, column, [f"virtual:{source}"], step_id, "add_virtual")
    return out, 0, [], [], 0, 1


def _op_split(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    into: list[str] = list(params["into"])
    delimiter = params.get("delimiter")
    positions: list[int] | None = params.get("positions")
    strip_out = bool(params.get("strip", True))
    keep_source = bool(params.get("keep_source", True))

    if col not in df.columns:
        raise KeyError(f"split: column {col!r} not found.")
    if not into:
        raise ValueError("split: 'into' must be a non-empty list of column names.")

    out = df.copy()
    s = out[col].astype("string")

    if positions is not None:
        # Fixed-width boundaries: e.g. positions=[0, 2, 5] or [2, 5]
        bounds = list(positions)
        if bounds[0] != 0:
            bounds = [0, *bounds]
        for idx, target in enumerate(into):
            start = bounds[idx] if idx < len(bounds) else None
            end = bounds[idx + 1] if idx + 1 < len(bounds) else None
            part = s.str.slice(start, end)
            if strip_out:
                part = part.str.strip()
            out[target] = part
            _record_lineage(lineage, target, [col], step_id, "split")
    else:
        if delimiter is None:
            raise ValueError("split: specify either 'delimiter' or 'positions'.")
        maxsplit = int(params.get("maxsplit", len(into) - 1))
        parts = s.str.split(delimiter, n=maxsplit, expand=True)
        for idx, target in enumerate(into):
            if idx in parts.columns:
                part = parts[idx]
                if strip_out:
                    part = part.str.strip()
                out[target] = part
            else:
                out[target] = pd.NA
            _record_lineage(lineage, target, [col], step_id, "split")

    if not keep_source and col not in into:
        out = out.drop(columns=[col])
    return out, 0, [], [], 0, 1


def _op_regex_extract(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    pattern = str(params["pattern"])
    flags = int(params.get("flags", 0))
    on_no_match = str(params.get("on_no_match", "null"))

    if col not in df.columns:
        raise KeyError(f"regex_extract: column {col!r} not found.")
    compiled = re.compile(pattern, flags)
    if not compiled.groupindex:
        raise ValueError("regex_extract: pattern must contain at least one named group (?P<name>...).")

    out = df.copy()
    s = out[col].astype("string")
    extracted = s.str.extract(compiled)
    group_names = list(extracted.columns)

    for gname in group_names:
        out[gname] = extracted[gname]
        _record_lineage(lineage, gname, [col], step_id, "regex_extract")

    non_blank = ~_is_blank_series(_col(out, col))
    no_match = non_blank & extracted.isna().all(axis=1).to_numpy(dtype=bool)

    row_errors: list[RowError] = []
    filtered = 0
    if on_no_match == "error" and no_match.any():
        for pos in np.flatnonzero(no_match):
            row_errors.append(
                RowError(
                    step_id=step_id,
                    row_index=out.index[pos],
                    column=col,
                    message=f"Value {out[col].iloc[pos]!r} did not match regex {pattern!r}.",
                    raw_value=out[col].iloc[pos],
                )
            )
        out = out.loc[~no_match].reset_index(drop=True)
    elif on_no_match == "drop" and no_match.any():
        filtered = int(no_match.sum())
        out = out.loc[~no_match].reset_index(drop=True)

    return out, filtered, row_errors, [], 0, 1


def _op_clean_text(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    columns = list(params.get("columns") or [])
    trim = bool(params.get("trim", True))
    collapse = bool(params.get("collapse_whitespace", True))
    case = str(params.get("case", "none"))
    strip_diac = bool(params.get("strip_diacritics", False))
    replace_nbsp = bool(params.get("replace_nbsp", True))

    out = df.copy()
    for col in columns:
        if col not in out.columns:
            raise KeyError(f"clean_text: column {col!r} not found.")
        s = out[col].astype("string")
        if replace_nbsp:
            s = s.str.replace("\u00a0", " ", regex=False)
        if collapse:
            s = s.str.replace(r"\s+", " ", regex=True)
        if trim:
            s = s.str.strip()
        if strip_diac:
            s = s.map(lambda v: _strip_diacritics(v) if pd.notna(v) else v)
        if case == "lower":
            s = s.str.lower()
        elif case == "upper":
            s = s.str.upper()
        elif case == "title":
            s = s.str.title()
        elif case != "none":
            raise ValueError(f"clean_text: unsupported case {case!r}.")
        out[col] = s
        _record_lineage(lineage, col, [col], step_id, "clean_text")
    return out, 0, [], [], 0, 1


def _op_find_replace(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    columns = list(params.get("columns") or [])
    find = str(params["find"])
    repl = str(params.get("replace", ""))
    use_regex = bool(params.get("regex", False))
    case_sensitive = bool(params.get("case_sensitive", True))

    out = df.copy()
    for col in columns:
        if col not in out.columns:
            raise KeyError(f"find_replace: column {col!r} not found.")
        s = out[col].astype("string")
        out[col] = s.str.replace(find, repl, regex=use_regex, case=case_sensitive)
        _record_lineage(lineage, col, [col], step_id, "find_replace")
    return out, 0, [], [], 0, 1


def _op_conditional_map(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    target = str(params.get("target") or col)
    mapping: dict[str, Any] = dict(params.get("mapping") or {})
    case_insensitive = bool(params.get("case_insensitive", True))
    has_default = "default" in params
    default_val = params.get("default")
    unmapped_as_error = bool(params.get("unmapped_as_error", False))
    keep_unmapped = bool(params.get("keep_unmapped", False))

    if col not in df.columns:
        raise KeyError(f"conditional_map: column {col!r} not found.")

    out = df.copy()
    norm_map = (
        {str(k).strip().casefold(): v for k, v in mapping.items()}
        if case_insensitive
        else {str(k).strip(): v for k, v in mapping.items()}
    )

    s = out[col].astype("string").str.strip()
    keys = s.str.lower() if case_insensitive else s
    mapped = keys.map(norm_map)

    non_blank = ~_is_blank_series(_col(out, col))
    unmapped_mask = non_blank & mapped.isna().to_numpy(dtype=bool)

    row_errors: list[RowError] = []
    if unmapped_as_error and unmapped_mask.any():
        for pos in np.flatnonzero(unmapped_mask):
            row_errors.append(
                RowError(
                    step_id=step_id,
                    row_index=out.index[pos],
                    column=col,
                    message=f"Unmapped value {out[col].iloc[pos]!r} in conditional_map.",
                    raw_value=out[col].iloc[pos],
                )
            )
        out[target] = mapped
        out = out.loc[~unmapped_mask].reset_index(drop=True)
    else:
        if keep_unmapped:
            mapped = mapped.where(~unmapped_mask, out[col])
        elif has_default:
            mapped = mapped.where(~unmapped_mask, default_val)
        out[target] = mapped

    _record_lineage(lineage, target, [col], step_id, "conditional_map")
    return out, 0, row_errors, [], 0, 1


def _op_parse_sentinel(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    """Fan out sentinel tokens (<LOD, <0.5, ND, BDL, >ULOD, #N/A) into value + quality_code + raw_flag."""
    col = str(params["column"])
    value_col = str(params.get("value_col") or col)
    quality_code_col = str(params.get("quality_code_col") or f"{col}_quality_code")
    raw_flag_col = str(params.get("raw_flag_col") or f"{col}_raw_flag")
    substitution = str(params.get("substitution", "half_lod"))
    decimal_comma = bool(params.get("decimal_comma", True))
    custom_sentinels: dict[str, tuple[str, str]] = params.get("custom_sentinels") or {}

    if col not in df.columns:
        raise KeyError(f"parse_sentinel: column {col!r} not found.")
    if substitution not in ("half_lod", "lod", "zero", "null"):
        raise ValueError(
            f"parse_sentinel: substitution must be one of 'half_lod', 'lod', 'zero', 'null'; got {substitution!r}."
        )

    out = df.copy()
    ser = _col(out, col)
    n = len(out)

    # Fast path when the column is already purely numeric
    if pd.api.types.is_numeric_dtype(ser):
        vals = _to_float64_array(ser, copy=True)
        out[value_col] = vals
        out[quality_code_col] = pd.Series([None] * n, index=out.index, dtype=object).mask(
            np.isnan(vals), "Missing"
        )
        out[raw_flag_col] = pd.Series([None] * n, index=out.index, dtype=object)
        for t in (value_col, quality_code_col, raw_flag_col):
            _record_lineage(lineage, t, [col], step_id, "parse_sentinel")
        return out, 0, [], [], 0, 1

    # Vectorized numeric attempt first; only parse string/non-numeric cells individually
    str_ser = ser.astype("string")
    cleaned_num = str_ser.str.replace("\u00a0", "", regex=False).str.replace(" ", "", regex=False)
    if decimal_comma:
        cleaned_num = cleaned_num.str.replace(",", ".", regex=False)
    vals_arr = _to_float64_array(cleaned_num, copy=True)
    qcodes_list: list[str | None] = [None] * n
    raw_flags_list: list[str | None] = [None] * n

    non_numeric_positions = np.flatnonzero(np.isnan(vals_arr))
    raw_values = ser.to_numpy()

    for pos in non_numeric_positions:
        raw = raw_values[pos]
        if raw is None or (isinstance(raw, float) and math.isnan(raw)):
            qcodes_list[pos] = "Missing"
            continue
        text = str(raw).replace("\u00a0", " ").strip()
        low = text.lower()

        if low in custom_sentinels:
            qcode, sub_val = custom_sentinels[low]
            qcodes_list[pos] = qcode
            raw_flags_list[pos] = text
            vals_arr[pos] = float(sub_val) if sub_val is not None else np.nan
            continue

        m_lt = _LT_SENTINEL_RE.match(text)
        if m_lt:
            limit_str = m_lt.group(1).replace(",", ".") if decimal_comma else m_lt.group(1)
            limit = float(limit_str)
            qcodes_list[pos] = "Below Detection Limit"
            raw_flags_list[pos] = text
            if substitution == "half_lod":
                vals_arr[pos] = limit / 2.0
            elif substitution == "lod":
                vals_arr[pos] = limit
            elif substitution == "zero":
                vals_arr[pos] = 0.0
            else:
                vals_arr[pos] = np.nan
            continue

        if low in _BDL_TOKENS or low.startswith("<"):
            qcodes_list[pos] = "Below Detection Limit"
            raw_flags_list[pos] = text
            vals_arr[pos] = 0.0 if substitution == "zero" else np.nan
            continue

        m_gt = _GT_SENTINEL_RE.match(text)
        if m_gt:
            limit_str = m_gt.group(1).replace(",", ".") if decimal_comma else m_gt.group(1)
            limit = float(limit_str)
            qcodes_list[pos] = "Above Detection Limit"
            raw_flags_list[pos] = text
            vals_arr[pos] = limit if substitution in ("lod", "half_lod") else np.nan
            continue

        if low in _ADL_TOKENS or low.startswith(">"):
            qcodes_list[pos] = "Above Detection Limit"
            raw_flags_list[pos] = text
            vals_arr[pos] = np.nan
            continue

        if low in _MISSING_TOKENS:
            qcodes_list[pos] = "Missing"
            raw_flags_list[pos] = text if text else None
            vals_arr[pos] = np.nan
            continue

        # Unrecognized non-numeric token -> flag as Missing with raw token preserved
        qcodes_list[pos] = "Missing"
        raw_flags_list[pos] = text
        vals_arr[pos] = np.nan

    out[value_col] = vals_arr
    out[quality_code_col] = pd.Series(qcodes_list, index=out.index, dtype=object)
    out[raw_flag_col] = pd.Series(raw_flags_list, index=out.index, dtype=object)

    for t in (value_col, quality_code_col, raw_flag_col):
        _record_lineage(lineage, t, [col], step_id, "parse_sentinel")
    return out, 0, [], [], 0, 1


def _op_concat(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    columns = list(params["columns"])
    target = str(params["target"])
    sep = str(params.get("separator", ""))
    skip_nulls = bool(params.get("skip_nulls", True))

    for col in columns:
        if col not in df.columns:
            raise KeyError(f"concat: column {col!r} not found.")

    out = df.copy()
    if not columns:
        out[target] = ""
    elif not skip_nulls:
        acc = out[columns[0]].astype("string").fillna("")
        for col in columns[1:]:
            acc = acc + sep + out[col].astype("string").fillna("")
        out[target] = acc
    else:
        # Vectorized join skipping blanks/nulls
        str_cols = [out[c].astype("string").fillna("") for c in columns]
        acc = str_cols[0]
        for sc in str_cols[1:]:
            both = (acc != "") & (sc != "")
            acc = acc.where(~both, acc + sep + sc)
            acc = acc.where((acc != "") | (sc == ""), sc)
        out[target] = acc

    _record_lineage(lineage, target, columns, step_id, "concat")
    return out, 0, [], [], 0, 1


def _op_combine_datetime(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    date_col = str(params["date_col"])
    time_col = str(params["time_col"])
    target = str(params["target"])
    date_format = params.get("date_format")
    dayfirst = bool(params.get("dayfirst", True))
    default_time_str = str(params.get("default_time", "00:00:00"))
    on_error = str(params.get("on_error", "null"))

    for col in (date_col, time_col):
        if col not in df.columns:
            raise KeyError(f"combine_datetime: column {col!r} not found.")

    default_t = _parse_single_time(default_time_str, dt.time(0, 0, 0)) or dt.time(0, 0, 0)
    out = df.copy()

    dates = out[date_col].to_numpy()
    times = out[time_col].to_numpy()
    combined: list[pd.Timestamp | Any] = []
    row_errors: list[RowError] = []
    error_mask = np.zeros(len(out), dtype=bool)
    without_time = 0

    for pos in range(len(out)):
        d_raw = dates[pos]
        t_raw = times[pos]
        if _is_blank_scalar(d_raw):
            combined.append(pd.NaT)
            continue
        d_val = _parse_single_date(d_raw, date_format, dayfirst)
        t_val = _parse_single_time(t_raw, default_t)
        if d_val is None or t_val is None:
            combined.append(pd.NaT)
            if on_error in ("error", "keep"):
                error_mask[pos] = on_error == "error"
                row_errors.append(
                    RowError(
                        step_id=step_id,
                        row_index=out.index[pos],
                        column=date_col if d_val is None else time_col,
                        message=(
                            f"Could not read the date {str(d_raw)!r}."
                            if d_val is None
                            else f"Could not read the time {str(t_raw)!r}."
                        ),
                        raw_value=f"{d_raw!r} / {t_raw!r}",
                        kept=on_error == "keep",
                    )
                )
        else:
            combined.append(pd.Timestamp(dt.datetime.combine(d_val, t_val)))
            without_time += _is_blank_scalar(t_raw)

    out[target] = pd.Series(combined, index=out.index)
    if error_mask.any():
        out = out.loc[~error_mask].reset_index(drop=True)

    _record_lineage(lineage, target, [date_col, time_col], step_id, "combine_datetime")
    warns = [_no_time_warning(without_time, default_t)] if without_time else []
    if not date_format:
        warns += _day_or_month_warning(list(dates), dayfirst)
    return out, 0, row_errors, warns, 0, 1


def _op_parse_datetime(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    target = str(params.get("target") or col)
    tz_name = str(params.get("tz", "UTC"))
    fmt = params.get("fmt") or params.get("format")
    dayfirst = params.get("dayfirst")
    dst_policy = str(params.get("dst_policy", "raise"))
    nonexistent_policy = params.get("nonexistent_policy")
    ambiguous_policy = params.get("ambiguous_policy")
    locale = str(params.get("locale", "auto"))
    on_parse_error = str(params.get("on_parse_error", "error"))

    if col not in df.columns:
        raise KeyError(f"parse_datetime: column {col!r} not found.")
    if dst_policy not in ("raise", "shift_forward", "fold_0", "fold_1"):
        raise ValueError(
            f"parse_datetime: unsupported dst_policy {dst_policy!r}; expected raise|shift_forward|fold_0|fold_1."
        )

    out = df.copy()
    ser = _col(out, col)
    non_blank = ~_is_blank_series(ser)

    # Values that state their own zone need no localizing
    zoned = np.zeros(len(ser), dtype=bool)
    zoned_utc: pd.Series | None = None
    if not fmt and ser.dtype == object:
        zoned = ser.map(_states_zone).to_numpy(dtype=bool)
        if zoned.any():
            zoned_utc = cast(pd.Series, pd.to_datetime(ser.where(zoned), errors="coerce", format="mixed", utc=True))
            ser = ser.mask(zoned)
            non_blank &= ~zoned

    if pd.api.types.is_datetime64_any_dtype(ser):
        wall_clock = ser
    else:
        work = ser
        if locale in ("auto", "fr") and not pd.api.types.is_numeric_dtype(ser):
            # Only run French month normalization when non-native strings exist
            work = _normalize_french_months(ser)
        if fmt:
            wall_clock = cast(pd.Series, pd.to_datetime(work, format=fmt, errors="coerce"))
        else:
            kwargs: dict[str, Any] = {"errors": "coerce", "format": "mixed"}
            if dayfirst is not None:
                kwargs["dayfirst"] = bool(dayfirst)
            year_first = work.map(lambda v: isinstance(v, str) and bool(_YEAR_FIRST_RE.match(v))).to_numpy(dtype=bool)
            if kwargs.get("dayfirst") and year_first.any() and not year_first.all():
                wall_clock = cast(pd.Series, pd.to_datetime(work.mask(year_first), **kwargs))
                iso = cast(pd.Series, pd.to_datetime(work.where(year_first), errors="coerce", format="mixed"))
                wall_clock = wall_clock.where(~year_first, iso)
            else:
                if year_first.any():
                    kwargs["dayfirst"] = False
                wall_clock = cast(pd.Series, pd.to_datetime(work, **kwargs))

    # Check parse failures on non-blank cells
    parse_fail_mask = non_blank & wall_clock.isna().to_numpy(dtype=bool)
    row_errors: list[RowError] = []
    error_mask = np.zeros(len(out), dtype=bool)

    keep_rows = on_parse_error == "keep"
    if parse_fail_mask.any() and on_parse_error in ("error", "keep"):
        for pos in np.flatnonzero(parse_fail_mask):
            error_mask[pos] = True
            row_errors.append(
                RowError(
                    step_id=step_id,
                    row_index=out.index[pos],
                    column=col,
                    message=f"Could not parse datetime {ser.iloc[pos]!r}.",
                    raw_value=ser.iloc[pos],
                )
            )

    # Localize to UTC with explicit DST gap/fold handling
    utc_ser, dst_errors, dst_err_mask = _localize_to_utc(
        wall_clock,
        tz_name,
        dst_policy,
        step_id,
        col,
        nonexistent_policy=nonexistent_policy,
        ambiguous_policy=ambiguous_policy,
    )
    row_errors.extend(dst_errors)
    error_mask |= dst_err_mask
    if keep_rows:
        error_mask[:] = False
        for err in row_errors:
            err.kept = True

    warns: list[str] = []
    if not pd.api.types.is_datetime64_any_dtype(ser) and pd.api.types.is_datetime64_any_dtype(wall_clock):
        at_midnight = (wall_clock.dt.normalize() == wall_clock).to_numpy(dtype=bool)
        time_given = np.array([isinstance(v, str) and bool(re.search(r"\d\s*[:hH]", v)) for v in ser], dtype=bool)
        without_time = int((at_midnight & ~time_given).sum())
        if without_time:
            warns.append(_no_time_warning(without_time, dt.time(0, 0)))
        if not fmt:
            warns += _day_or_month_warning(list(ser), bool(dayfirst))

    out[target] = utc_ser if zoned_utc is None else utc_ser.where(~zoned, zoned_utc)
    if error_mask.any():
        out = out.loc[~error_mask].reset_index(drop=True)

    _record_lineage(lineage, target, [col], step_id, "parse_datetime")
    return out, 0, row_errors, warns, 0, 1


def _op_date_diff(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    start_col = str(params["start_col"])
    end_col = str(params["end_col"])
    target = str(params["target"])
    unit = str(params.get("unit", "hours"))

    if unit not in _UNIT_DIVISORS:
        raise ValueError(f"date_diff: unit must be one of {list(_UNIT_DIVISORS)}; got {unit!r}.")
    for col in (start_col, end_col):
        if col not in df.columns:
            raise KeyError(f"date_diff: column {col!r} not found.")

    out = df.copy()
    start_ts = pd.to_datetime(out[start_col], errors="coerce")
    end_ts = pd.to_datetime(out[end_col], errors="coerce")
    delta_secs = (end_ts - start_ts).dt.total_seconds()
    out[target] = delta_secs / _UNIT_DIVISORS[unit]

    _record_lineage(lineage, target, [start_col, end_col], step_id, "date_diff")
    return out, 0, [], [], 0, 1


def _op_composite_midpoint(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    start_col = str(params["start_col"])
    end_col = str(params["end_col"])
    target = str(params["target"])

    for col in (start_col, end_col):
        if col not in df.columns:
            raise KeyError(f"composite_midpoint: column {col!r} not found.")

    out = df.copy()
    start_ts = pd.to_datetime(out[start_col], errors="coerce", utc=True)
    end_ts = pd.to_datetime(out[end_col], errors="coerce", utc=True)
    out[target] = start_ts + (end_ts - start_ts) / 2

    _record_lineage(lineage, target, [start_col, end_col], step_id, "composite_midpoint")
    return out, 0, [], [], 0, 1


def _op_row_delta_t(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    dt_col = str(params["datetime_col"])
    target = str(params["target"])
    mode = str(params.get("mode", "prev"))
    unit = str(params.get("unit", "seconds"))
    group_by: list[str] | None = params.get("group_by")

    if dt_col not in df.columns:
        raise KeyError(f"row_delta_t: column {dt_col!r} not found.")
    if mode not in ("prev", "first"):
        raise ValueError(f"row_delta_t: mode must be 'prev' or 'first'; got {mode!r}.")
    if unit not in _UNIT_DIVISORS:
        raise ValueError(f"row_delta_t: unsupported unit {unit!r}.")

    out = df.copy()
    ts = pd.to_datetime(out[dt_col], errors="coerce")
    div = _UNIT_DIVISORS[unit]

    if group_by:
        for gcol in group_by:
            if gcol not in out.columns:
                raise KeyError(f"row_delta_t: group_by column {gcol!r} not found.")
        if mode == "prev":
            deltas = ts.groupby([out[g] for g in group_by], sort=False).diff().dt.total_seconds() / div
        else:
            firsts = ts.groupby([out[g] for g in group_by], sort=False).transform("first")
            deltas = (ts - firsts).dt.total_seconds() / div
    else:
        if mode == "prev":
            deltas = ts.diff().dt.total_seconds() / div
        else:
            first_val = ts.dropna().iloc[0] if ts.notna().any() else pd.NaT
            deltas = (ts - first_val).dt.total_seconds() / div

    out[target] = deltas
    _record_lineage(lineage, target, [dt_col, *(group_by or [])], step_id, "row_delta_t")
    return out, 0, [], [], 0, 1


def _op_parse_number(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    target = str(params.get("target") or col)
    unit_col = params.get("unit_col")
    decimal_comma = bool(params.get("decimal_comma", True))
    on_error = str(params.get("on_error", "null"))

    if col not in df.columns:
        raise KeyError(f"parse_number: column {col!r} not found.")

    out = df.copy()
    ser = _col(out, col)

    # Vectorized fast path when already numeric and no embedded unit extraction is needed
    if pd.api.types.is_numeric_dtype(ser) and not unit_col:
        out[target] = ser.astype(np.float64)
        _record_lineage(lineage, target, [col], step_id, "parse_number")
        return out, 0, [], [], 0, 1

    s = ser.astype("string")
    non_blank = ~_is_blank_series(ser)
    extracted = s.str.extract(_NUM_WITH_UNIT_RE)
    num_part = extracted[0].str.replace("\u00a0", "", regex=False).str.replace(" ", "", regex=False)
    if decimal_comma:
        num_part = num_part.str.replace(",", ".", regex=False)
    nums = _to_numeric_series(num_part)

    row_errors: list[RowError] = []
    error_mask = np.zeros(len(out), dtype=bool)
    fail_mask = non_blank & nums.isna().to_numpy(dtype=bool)
    if fail_mask.any() and on_error == "error":
        for pos in np.flatnonzero(fail_mask):
            error_mask[pos] = True
            row_errors.append(
                RowError(
                    step_id=step_id,
                    row_index=out.index[pos],
                    column=col,
                    message=f"Could not parse number from {ser.iloc[pos]!r}.",
                    raw_value=ser.iloc[pos],
                )
            )

    out[target] = nums
    _record_lineage(lineage, target, [col], step_id, "parse_number")

    if unit_col:
        units = extracted[1].replace("", pd.NA)
        out[str(unit_col)] = units
        _record_lineage(lineage, str(unit_col), [col], step_id, "parse_number")

    if error_mask.any():
        out = out.loc[~error_mask].reset_index(drop=True)
    return out, 0, row_errors, [], 0, 1


def _op_aggregate_columns(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    columns = list(params["columns"])
    prefix = str(params.get("prefix", ""))
    stats = list(params.get("stats") or ["mean", "std", "cv_pct"])
    cv_threshold = params.get("cv_threshold")
    quality_flag_col = params.get("quality_flag_col")
    quality_flag_value = str(params.get("quality_flag_value", "High Replicate CV"))
    ok_flag_value = params.get("ok_flag_value")

    if not columns:
        raise ValueError("aggregate_columns requires a non-empty list of columns.")
    for col in columns:
        if col not in df.columns:
            raise KeyError(f"aggregate_columns: column {col!r} not found.")

    out = df.copy()
    mat: NDArray[np.float64] = np.column_stack(
        [_to_float64_array(_col(out, c)) for c in columns]
    )
    counts = np.sum(~np.isnan(mat), axis=1)

    mean_arr = np.full(len(out), np.nan, dtype=np.float64)
    std_arr = np.full(len(out), np.nan, dtype=np.float64)
    cv_arr = np.full(len(out), np.nan, dtype=np.float64)
    has_1 = counts >= 1
    has_2 = counts >= 2
    if has_1.any():
        mean_arr[has_1] = np.nanmean(mat[has_1], axis=1)
    if has_2.any():
        std_arr[has_2] = np.nanstd(mat[has_2], axis=1, ddof=1)
        valid_cv = has_2 & (mean_arr != 0.0)
        cv_arr[valid_cv] = (std_arr[valid_cv] / np.abs(mean_arr[valid_cv])) * 100.0

    stat_map: dict[str, np.ndarray] = {
        "mean": mean_arr,
        "std": std_arr,
        "cv_pct": cv_arr,
        "count": counts.astype(np.int64),
    }
    if "median" in stats:
        med = np.full(len(out), np.nan, dtype=np.float64)
        if has_1.any():
            med[has_1] = np.nanmedian(mat[has_1], axis=1)
        stat_map["median"] = med
    if "min" in stats:
        mn = np.full(len(out), np.nan, dtype=np.float64)
        if has_1.any():
            mn[has_1] = np.nanmin(mat[has_1], axis=1)
        stat_map["min"] = mn
    if "max" in stats:
        mx = np.full(len(out), np.nan, dtype=np.float64)
        if has_1.any():
            mx[has_1] = np.nanmax(mat[has_1], axis=1)
        stat_map["max"] = mx

    for st in stats:
        if st not in stat_map:
            raise ValueError(
                f"aggregate_columns: unsupported stat {st!r}; choose from mean, median, std, cv_pct, min, max, count."
            )
        col_out = f"{prefix}{st}"
        out[col_out] = stat_map[st]
        _record_lineage(lineage, col_out, columns, step_id, "aggregate_columns")

    if cv_threshold is not None:
        thresh = float(cv_threshold)
        q_col = str(quality_flag_col or f"{prefix}quality_flag")
        exceeded = (~np.isnan(cv_arr)) & (cv_arr > thresh)
        out[q_col] = pd.Series(
            [ok_flag_value] * len(out),
            index=out.index,
            dtype=object,
        ).mask(exceeded, quality_flag_value)
        _record_lineage(lineage, q_col, columns, step_id, "aggregate_columns")

    return out, 0, [], [], 0, 1


def _op_window_row(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    col = str(params["column"])
    target = str(params["target"])
    func = str(params["func"])
    periods = int(params.get("periods", 1))
    window = int(params.get("window", 3))
    min_periods = int(params.get("min_periods", 1))
    group_by: list[str] | None = params.get("group_by")

    if col not in df.columns:
        raise KeyError(f"window_row: column {col!r} not found.")

    out = df.copy()
    num = _to_numeric_series(_col(out, col))

    if group_by:
        for gcol in group_by:
            if gcol not in out.columns:
                raise KeyError(f"window_row: group_by column {gcol!r} not found.")
        grp = num.groupby([out[g] for g in group_by], sort=False)
        if func == "lag":
            res = grp.shift(periods)
        elif func == "diff":
            res = grp.diff(periods)
        elif func == "cumsum":
            res = grp.cumsum()
        elif func == "rolling_mean":
            res = grp.transform(lambda s: s.rolling(window=window, min_periods=min_periods).mean())
        else:
            raise ValueError(f"window_row: unsupported func {func!r}.")
    else:
        if func == "lag":
            res = num.shift(periods)
        elif func == "diff":
            res = num.diff(periods)
        elif func == "cumsum":
            res = num.cumsum()
        elif func == "rolling_mean":
            res = num.rolling(window=window, min_periods=min_periods).mean()
        else:
            raise ValueError(f"window_row: unsupported func {func!r}.")

    out[target] = res
    _record_lineage(lineage, target, [col, *(group_by or [])], step_id, "window_row")
    return out, 0, [], [], 0, 1


def _op_formula(
    df: pd.DataFrame,
    params: dict[str, Any],
    step_id: str,
    lineage: dict[str, list[str]],
) -> tuple[pd.DataFrame, int, list[RowError], list[str], int, int]:
    target = str(params["target"])
    expr = str(params["expression"])
    out = df.copy()
    out[target] = evaluate_formula(expr, out)
    _record_lineage(lineage, target, [expr], step_id, "formula")
    return out, 0, [], [], 0, 1


# ---------------------------------------------------------------------------
# DAG runner
# ---------------------------------------------------------------------------

SUPPORTED_OPS: frozenset[str] = frozenset(
    {
        "select_block",
        "filter_rows",
        "fill_down",
        "unpivot_groups",
        "add_virtual",
        "split",
        "regex_extract",
        "clean_text",
        "find_replace",
        "conditional_map",
        "parse_sentinel",
        "concat",
        "combine_datetime",
        "parse_datetime",
        "date_diff",
        "composite_midpoint",
        "row_delta_t",
        "parse_number",
        "aggregate_columns",
        "window_row",
        "formula",
        "cell_edits",
    }
)


def run_dag(
    df: pd.DataFrame,
    steps: Sequence[StepSpec | Mapping[str, Any]],
    *,
    context: Mapping[str, Any] | None = None,
    cell_edits: Mapping[tuple[Any, str], Any] | None = None,
    source_edits: Mapping[tuple[int, int, str], Any] | None = None,
    preview_limit: int | None = None,
) -> DagResult:
    """Execute a sequence of deterministic DAG steps on ``df``.

    Parameters
    ----------
    df:
        Input table (raw grid if starting with ``select_block``, else tidy DataFrame).
    steps:
        Ordered list of :class:`StepSpec` (or compatible dicts).
    context:
        Optional metadata dict (``{"sheet_name": ..., "file_name": ...}``) read by ``add_virtual``.
    cell_edits:
        Optional deterministic UI cell edits ``{(row_key, col_name): value}`` applied
        after all DAG steps so UI preview / Live Sheet edits flow verbatim to payloads.
    source_edits:
        Optional edits ``{(row, part, col_name): value}`` addressed by origin (see
        :attr:`DagResult.origins`). An edit to an input column is made before the steps
        run, so everything computed from it follows; one to a computed column is made
        as soon as a step has computed it, for the steps after. Edits to rows or columns no longer present have no effect.
    preview_limit:
        Optional row cap (e.g. 2,000) for low-latency viewport previews. When step 0 is
        ``select_block``, slicing happens immediately after ``select_block`` so header
        rows do not consume the viewport budget.
    """
    ctx: dict[str, Any] = dict(context or {})
    parsed_steps = [
        s if isinstance(s, StepSpec) else StepSpec.model_validate(s) for s in steps
    ]

    current = df.copy()
    total_input_rows = len(current)
    preview_truncated = False

    # If preview_limit is set and there is no leading select_block, slice immediately
    has_leading_select_block = bool(
        parsed_steps and parsed_steps[0].enabled and parsed_steps[0].op == "select_block"
    )
    if preview_limit is not None and not has_leading_select_block and len(current) > preview_limit:
        current = current.iloc[:preview_limit].copy()
        preview_truncated = True

    accounting: list[StepAccounting] = []
    all_errors: list[RowError] = []
    lineage: dict[str, list[str]] = {str(c): [f"source:{c}"] for c in current.columns}
    banners: dict[str, tuple[str, ...]] = {}
    origin_row = np.arange(1, len(current) + 1)
    origin_part = np.zeros(len(current), dtype=int)
    input_columns: set[str] = set()

    def edit_input() -> pd.DataFrame:
        input_columns.update(str(c) for c in current.columns)
        rows = {int(row): pos for pos, row in enumerate(origin_row)}
        edits = {
            (rows[row], col): val
            for (row, _, col), val in (source_edits or {}).items()
            if col in input_columns and row in rows
        }
        return apply_cell_edits(current, edits) if edits else current

    def edit_computed(frame: pd.DataFrame) -> pd.DataFrame:
        wanted = {
            (row, part, col): val
            for (row, part, col), val in (source_edits or {}).items()
            if col in frame.columns and col not in input_columns
        }
        if not wanted:
            return frame
        at = {(int(row), int(part)): pos for pos, (row, part) in enumerate(zip(origin_row, origin_part))}
        edits = {(at[row, part], col): val for (row, part, col), val in wanted.items() if (row, part) in at}
        return apply_cell_edits(frame, edits) if edits else frame

    if not has_leading_select_block:
        current = edit_input()

    for idx, step in enumerate(parsed_steps):
        if not step.enabled:
            continue
        if step.op not in SUPPORTED_OPS:
            raise ValueError(f"Unsupported DAG operation {step.op!r} in step {step.id!r}.")

        input_rows = len(current)
        t0 = time.perf_counter()
        labels = {label: pos for pos, label in enumerate(current.index)}
        if step.op not in ("select_block", "cell_edits"):
            current[_POS] = np.arange(input_rows)

        if step.op == "select_block":
            nxt, filtered, r_errs, warns, expanded, factor = _op_select_block(
                current, step.params, step.id, lineage, banners
            )
            origin_row = origin_row[len(current) - len(nxt) :]
            origin_part = origin_part[len(current) - len(nxt) :]
            # Re-seed total_input_rows from extracted data rows if preview_limit applies
            if preview_limit is not None and idx == 0 and len(nxt) > preview_limit:
                total_input_rows = len(nxt)
                # Record exact accounting for select_block BEFORE viewport truncation
                dur_ms = (time.perf_counter() - t0) * 1000.0
                acc = StepAccounting(
                    step_id=step.id,
                    op=step.op,
                    input_rows=input_rows,
                    emitted_rows=len(nxt),
                    filtered_rows=filtered,
                    errored_rows=len(r_errs),
                    expanded_rows=expanded,
                    expansion_factor=factor,
                    duration_ms=dur_ms,
                    warnings=warns,
                    row_errors=r_errs,
                )
                acc.assert_invariant()
                accounting.append(acc)
                all_errors.extend(r_errs)
                current = nxt.iloc[:preview_limit].copy()
                origin_row, origin_part = origin_row[:preview_limit], origin_part[:preview_limit]
                current = edit_input()
                preview_truncated = True
                continue
            if idx == 0:
                current = nxt
                nxt = edit_input()
        elif step.op == "filter_rows":
            nxt, filtered, r_errs, warns, expanded, factor = _op_filter_rows(current, step.params, step.id, lineage)
        elif step.op == "fill_down":
            nxt, filtered, r_errs, warns, expanded, factor = _op_fill_down(current, step.params, step.id, lineage)
        elif step.op == "unpivot_groups":
            nxt, filtered, r_errs, warns, expanded, factor = _op_unpivot_groups(current, step.params, step.id, lineage)
        elif step.op == "add_virtual":
            nxt, filtered, r_errs, warns, expanded, factor = _op_add_virtual(current, step.params, step.id, lineage, ctx)
        elif step.op == "split":
            nxt, filtered, r_errs, warns, expanded, factor = _op_split(current, step.params, step.id, lineage)
        elif step.op == "regex_extract":
            nxt, filtered, r_errs, warns, expanded, factor = _op_regex_extract(current, step.params, step.id, lineage)
        elif step.op == "clean_text":
            nxt, filtered, r_errs, warns, expanded, factor = _op_clean_text(current, step.params, step.id, lineage)
        elif step.op == "find_replace":
            nxt, filtered, r_errs, warns, expanded, factor = _op_find_replace(current, step.params, step.id, lineage)
        elif step.op == "conditional_map":
            nxt, filtered, r_errs, warns, expanded, factor = _op_conditional_map(current, step.params, step.id, lineage)
        elif step.op == "parse_sentinel":
            nxt, filtered, r_errs, warns, expanded, factor = _op_parse_sentinel(current, step.params, step.id, lineage)
        elif step.op == "concat":
            nxt, filtered, r_errs, warns, expanded, factor = _op_concat(current, step.params, step.id, lineage)
        elif step.op == "combine_datetime":
            nxt, filtered, r_errs, warns, expanded, factor = _op_combine_datetime(current, step.params, step.id, lineage)
        elif step.op == "parse_datetime":
            nxt, filtered, r_errs, warns, expanded, factor = _op_parse_datetime(current, step.params, step.id, lineage)
        elif step.op == "date_diff":
            nxt, filtered, r_errs, warns, expanded, factor = _op_date_diff(current, step.params, step.id, lineage)
        elif step.op == "composite_midpoint":
            nxt, filtered, r_errs, warns, expanded, factor = _op_composite_midpoint(current, step.params, step.id, lineage)
        elif step.op == "row_delta_t":
            nxt, filtered, r_errs, warns, expanded, factor = _op_row_delta_t(current, step.params, step.id, lineage)
        elif step.op == "parse_number":
            nxt, filtered, r_errs, warns, expanded, factor = _op_parse_number(current, step.params, step.id, lineage)
        elif step.op == "aggregate_columns":
            nxt, filtered, r_errs, warns, expanded, factor = _op_aggregate_columns(current, step.params, step.id, lineage)
        elif step.op == "window_row":
            nxt, filtered, r_errs, warns, expanded, factor = _op_window_row(current, step.params, step.id, lineage)
        elif step.op == "formula":
            nxt, filtered, r_errs, warns, expanded, factor = _op_formula(current, step.params, step.id, lineage)
        elif step.op == "cell_edits":
            edits_param = step.params.get("edits") or {}
            nxt = apply_cell_edits(current, edits_param)
            filtered, r_errs, warns, expanded, factor = 0, [], [], 0, 1
        else:  # pragma: no cover - guarded above
            raise ValueError(f"Unsupported op: {step.op}")

        dur_ms = (time.perf_counter() - t0) * 1000.0
        errored_rows = sum(not e.kept for e in r_errs)
        for err in r_errs:
            err.source_row = int(origin_row[labels[err.row_index]])
        if _POS in nxt.columns:
            part, pos = np.divmod(nxt.pop(_POS).to_numpy(dtype=int), max(input_rows, 1))
            origin_row, origin_part = origin_row[pos], origin_part[pos] * factor + part
        emitted_rows = len(nxt)

        acc = StepAccounting(
            step_id=step.id,
            op=step.op,
            input_rows=input_rows,
            emitted_rows=emitted_rows,
            filtered_rows=filtered,
            errored_rows=errored_rows,
            expanded_rows=expanded,
            expansion_factor=factor,
            duration_ms=dur_ms,
            warnings=warns,
            row_errors=r_errs,
        )
        acc.assert_invariant()
        accounting.append(acc)
        all_errors.extend(r_errs)
        current = edit_computed(nxt)

    if cell_edits:
        t0 = time.perf_counter()
        input_rows = len(current)
        current = apply_cell_edits(current, cell_edits)
        dur_ms = (time.perf_counter() - t0) * 1000.0
        acc = StepAccounting(
            step_id="__cell_edits__",
            op="cell_edits",
            input_rows=input_rows,
            emitted_rows=len(current),
            filtered_rows=0,
            errored_rows=0,
            duration_ms=dur_ms,
        )
        acc.assert_invariant()
        accounting.append(acc)

    return DagResult(
        df=current,
        accounting=accounting,
        errors=all_errors,
        column_lineage=lineage,
        banners=banners,
        preview_truncated=preview_truncated,
        total_input_rows=total_input_rows,
        origins=[(int(row), int(part)) for row, part in zip(origin_row, origin_part)],
    )
