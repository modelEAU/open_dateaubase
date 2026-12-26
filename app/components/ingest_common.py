"""Shared pure helpers and reusable UI building blocks for sensor and lab ingest.

Contains:
- Streamlit-free CSV parsers (scalar / vector / matrix) and API payload builders
- Pure lab-ingest grid / sample / payload helpers
- Shared Streamlit UI selectors (DAS / equipment / signal-interface / channel identity,
  processing degree, binning axis, CSV input block, submit-and-clear handler)
"""

from __future__ import annotations

import csv
import zoneinfo
from collections.abc import Callable
from datetime import datetime, timezone
from io import StringIO
from typing import Any

import pandas as pd
import streamlit as st

from app.components.kind_select import select_or_none
from app.components.moments import moment
from app.components.schema_registry import describe, max_length
from app.components.sheet_block import decode_text

# Mode labels shared across ingest blocks
MODE_TAGLESS = "Tagless (equipment + interface)"
MODE_TAGGED = "Tagged (SCADA tag)"

# Tooltips shared across ingest blocks
HELP_INGEST_MODE = (
    "Tagless channels are named by their Equipment and the signal interface it's "
    "wired to; tagged channels are named by a SCADA tag."
)
HELP_INPUT_METHOD = (
    "Paste rows into a text box, or upload a .csv file — both are parsed the "
    "same way and previewed below."
)
HELP_CSV_UPLOAD = (
    "The .csv is parsed in the browser session only; nothing is stored until "
    "you click Submit to Database."
)
HELP_DAS = describe("DataAcquisitionSystem", "name")
HELP_TAG = describe("Channel", "tag_name")
HELP_CHANNEL_ROLE = describe("Channel", "channel_kind_id")
HELP_AXIS = describe("ChannelAxis", "value_binning_axis_id")
HELP_SIGNAL_INTERFACE = describe("SignalInterface", "name")

SCALAR_PREVIEW_MAX_ROWS = 20
VECTOR_PREVIEW_MAX_OBS = 5
VECTOR_PREVIEW_MAX_BINS = 10
MATRIX_PREVIEW_MAX_OBS = 5
MATRIX_PREVIEW_MAX_ROW_BINS = 4
MATRIX_PREVIEW_MAX_COL_BINS = 4

VALUE_KIND_LABELS: dict[int, str] = {1: "Scalar", 2: "Vector", 3: "Matrix", 4: "Image"}

SAMPLE_META_DTYPES: dict[str, str] = {
    "sample_label": "object",
    "sample_kind": "object",
    "sample_material": "object",
    "start": "datetime64[ns]",
    "end": "datetime64[ns]",
    "collection_kind": "object",
    "equipment": "object",
}


# ---------------------------------------------------------------------------
# Pure (Streamlit-free) sensor CSV parsing & payload helpers
# ---------------------------------------------------------------------------


def missing_hint(required: dict[str, Any]) -> str:
    """'Missing: X, Y.' naming only the empty fields, or '' if none are."""
    missing = [label for label, value in required.items() if not value]
    return f"Missing: {', '.join(missing)}." if missing else ""


def _read_csv_rows(csv_text: str) -> list[list[str]]:
    cleaned = csv_text.lstrip("\ufeff")
    return list(csv.reader(StringIO(cleaned)))


def parse_scalar_csv(csv_text: str) -> tuple[list[dict], list[dict]]:
    """Parse scalar CSV text (timestamp, value[, quality_code]) into rows and error dicts."""
    valid_rows: list[dict] = []
    errors: list[dict] = []
    if not csv_text.strip():
        return valid_rows, errors
    try:
        rows = _read_csv_rows(csv_text)
        if not rows:
            return valid_rows, errors
        start_idx = 0
        first_cell = rows[0][0].strip().lower() if rows[0] else ""
        if first_cell in {"timestamp", "datetime", "time", "date"}:
            start_idx = 1
        for idx, row in enumerate(rows[start_idx:], start=start_idx + 1):
            if not row or all(cell.strip() == "" for cell in row):
                continue
            try:
                if len(row) < 2:
                    errors.append(
                        {"row": idx, "error": "Insufficient columns (need at least timestamp, value)"}
                    )
                    continue
                timestamp_str = row[0].strip()
                value_str = row[1].strip()
                quality_code_str = row[2].strip() if len(row) > 2 else ""
                try:
                    timestamp = datetime.fromisoformat(timestamp_str)
                except ValueError:
                    errors.append({"row": idx, "error": f"Invalid timestamp format: {timestamp_str}"})
                    continue
                if value_str == "":
                    value: float | None = None
                else:
                    try:
                        value = float(value_str)
                    except ValueError:
                        errors.append({"row": idx, "error": f"Invalid numeric value: {value_str}"})
                        continue
                if quality_code_str == "":
                    quality_code: int | None = None
                else:
                    try:
                        quality_code = int(quality_code_str)
                    except ValueError:
                        errors.append({"row": idx, "error": f"Invalid quality code: {quality_code_str}"})
                        continue
                valid_rows.append({"timestamp": timestamp, "value": value, "quality_code": quality_code})
            except (ValueError, TypeError, IndexError) as e:
                errors.append({"row": idx, "error": str(e)})
    except (csv.Error, ValueError, TypeError) as e:
        errors.append({"row": 0, "error": f"CSV parsing error: {str(e)}"})
    return valid_rows, errors


def _parse_numeric_row_cells(row: list[str], idx: int, errors: list[str]) -> list[float | None]:
    values: list[float | None] = []
    for val_str in row[1:]:
        val_str = val_str.strip()
        if val_str == "":
            values.append(None)
        else:
            try:
                values.append(float(val_str))
            except ValueError:
                errors.append(f"Row {idx}: Invalid numeric value: {val_str}")
                values.append(None)
    return values


def _iter_iso_csv_rows(csv_text: str) -> tuple[list[tuple[int, datetime, list[str]]], list[str]]:
    """Parse CSV rows whose first column is an ISO timestamp, auto-skipping a header row."""
    parsed: list[tuple[int, datetime, list[str]]] = []
    errors: list[str] = []
    if not csv_text.strip():
        return parsed, errors
    try:
        rows = _read_csv_rows(csv_text)
        if not rows:
            return parsed, errors
        start_idx = 0
        first_cell = rows[0][0].strip() if rows[0] else ""
        try:
            datetime.fromisoformat(first_cell)
        except ValueError:
            start_idx = 1
        for idx, row in enumerate(rows[start_idx:], start=start_idx + 1):
            if not row or all(cell.strip() == "" for cell in row):
                continue
            timestamp_str = row[0].strip()
            try:
                timestamp = datetime.fromisoformat(timestamp_str)
            except ValueError:
                errors.append(f"Row {idx}: Invalid timestamp format: {timestamp_str}")
                continue
            parsed.append((idx, timestamp, row))
    except (csv.Error, ValueError, TypeError) as e:
        errors.append(f"CSV parsing error: {str(e)}")
    return parsed, errors


def parse_vector_csv(csv_text: str, expected_bins: int) -> tuple[list[dict], list[str]]:
    """Parse vector/spectral CSV text into observations and error strings."""
    observations: list[dict] = []
    rows, errors = _iter_iso_csv_rows(csv_text)
    for idx, timestamp, row in rows:
        try:
            values = _parse_numeric_row_cells(row, idx, errors)
            while len(values) < expected_bins:
                values.append(None)
            if len(values) > expected_bins:
                values = values[:expected_bins]
                errors.append(f"Row {idx}: Extra values truncated to {expected_bins} bins")
            observations.append({"timestamp": timestamp, "bin_values": values, "quality_code": None})
        except (ValueError, TypeError, IndexError) as e:
            errors.append(f"Row {idx}: {str(e)}")
    return observations, errors


def parse_matrix_csv(csv_text: str, n_rows: int, n_cols: int) -> tuple[list[dict], list[str]]:
    """Parse flattened row-major matrix CSV text into observations and error strings."""
    observations: list[dict] = []
    expected_values = n_rows * n_cols
    rows, errors = _iter_iso_csv_rows(csv_text)
    for idx, timestamp, row in rows:
        try:
            values = _parse_numeric_row_cells(row, idx, errors)
            if len(values) < expected_values:
                while len(values) < expected_values:
                    values.append(None)
                errors.append(f"Row {idx}: Padded with None to reach {expected_values} values")
            elif len(values) > expected_values:
                values = values[:expected_values]
                errors.append(f"Row {idx}: Truncated to {expected_values} values")
            matrix = [values[i * n_cols : (i + 1) * n_cols] for i in range(n_rows)]
            observations.append({"timestamp": timestamp, "matrix": matrix, "quality_code": None})
        except (ValueError, TypeError, IndexError) as e:
            errors.append(f"Row {idx}: {str(e)}")
    return observations, errors


def _as_utc_datetime(ts: datetime, source_tz: Any) -> datetime:
    """Interpret a naive datetime in ``source_tz`` (or preserve explicit tzinfo) and convert to UTC."""
    aware = ts if ts.tzinfo is not None else ts.replace(tzinfo=source_tz)
    return aware.astimezone(timezone.utc)


def to_utc_iso(ts: datetime, source_tz: Any) -> str:
    """Attach ``source_tz`` to a naive datetime and format as UTC ISO 8601."""
    return _as_utc_datetime(ts, source_tz).isoformat()


def format_utc_preview(ts: datetime, source_tz: Any) -> str:
    """Format a timestamp converted via ``source_tz`` for readable UTC preview."""
    return _as_utc_datetime(ts, source_tz).strftime("%Y-%m-%d %H:%M:%S UTC")


def build_scalar_preview_df(
    rows: list[dict],
    source_tz: Any,
    *,
    max_rows: int = SCALAR_PREVIEW_MAX_ROWS,
) -> pd.DataFrame:
    """Build a capped scalar preview DataFrame including a ``UTC timestamp`` column."""
    preview_rows = [
        {
            "timestamp": r["timestamp"],
            "UTC timestamp": format_utc_preview(r["timestamp"], source_tz),
            "value": r["value"],
            "quality_code": r["quality_code"],
        }
        for r in rows[:max_rows]
    ]
    return pd.DataFrame(preview_rows)


def build_vector_preview_df(
    observations: list[dict],
    n_bins: int,
    source_tz: Any,
    *,
    max_obs: int = VECTOR_PREVIEW_MAX_OBS,
    max_bins: int = VECTOR_PREVIEW_MAX_BINS,
) -> tuple[pd.DataFrame, int]:
    """Build a capped vector preview DataFrame with ``UTC timestamp``.

    Returns ``(preview_df, displayed_bins)``.
    """
    display_bins = min(n_bins, max_bins)
    preview_data: list[dict[str, Any]] = []
    for obs in observations[:max_obs]:
        row: dict[str, Any] = {
            "timestamp": obs["timestamp"],
            "UTC timestamp": format_utc_preview(obs["timestamp"], source_tz),
        }
        for i in range(display_bins):
            row[f"bin_{i}"] = obs["bin_values"][i] if i < len(obs["bin_values"]) else None
        preview_data.append(row)
    return pd.DataFrame(preview_data), display_bins


def build_matrix_preview_df(
    observations: list[dict],
    n_rows: int,
    n_cols: int,
    source_tz: Any,
    *,
    max_obs: int = MATRIX_PREVIEW_MAX_OBS,
    max_row_bins: int = MATRIX_PREVIEW_MAX_ROW_BINS,
    max_col_bins: int = MATRIX_PREVIEW_MAX_COL_BINS,
) -> tuple[pd.DataFrame, int, int]:
    """Build a capped matrix preview DataFrame with ``UTC timestamp``.

    Caps both the number of observations and the number of displayed row/column
    bins so large 2D matrices never freeze Streamlit.
    Returns ``(preview_df, displayed_row_bins, displayed_col_bins)``.
    """
    shown_rows = min(n_rows, max_row_bins)
    shown_cols = min(n_cols, max_col_bins)
    preview_data: list[dict[str, Any]] = []
    for obs in observations[:max_obs]:
        row: dict[str, Any] = {
            "timestamp": obs["timestamp"],
            "UTC timestamp": format_utc_preview(obs["timestamp"], source_tz),
        }
        matrix = obs.get("matrix") or []
        for r in range(shown_rows):
            for c in range(shown_cols):
                row[f"r{r}c{c}"] = (
                    matrix[r][c] if r < len(matrix) and c < len(matrix[r]) else None
                )
        preview_data.append(row)
    return pd.DataFrame(preview_data), shown_rows, shown_cols


def build_scalar_values_payload(rows: list[dict], source_tz: Any) -> list[dict]:
    """Convert parsed scalar rows into API ``values`` dicts."""
    return [
        {
            "timestamp": to_utc_iso(r["timestamp"], source_tz),
            "value": r["value"],
            "quality_code": r["quality_code"],
        }
        for r in rows
    ]


def build_vector_observations_payload(observations: list[dict], source_tz: Any) -> list[dict]:
    """Convert parsed vector observations into API ``observations`` dicts."""
    return [
        {
            "timestamp": to_utc_iso(obs["timestamp"], source_tz),
            "bin_values": obs["bin_values"],
            "quality_code": obs["quality_code"],
        }
        for obs in observations
    ]


def build_matrix_observations_payload(observations: list[dict], source_tz: Any) -> list[dict]:
    """Convert parsed matrix observations into API ``observations`` dicts."""
    return [
        {
            "timestamp": to_utc_iso(obs["timestamp"], source_tz),
            "matrix": obs["matrix"],
            "quality_code": obs["quality_code"],
        }
        for obs in observations
    ]


def build_sensor_ingest_payload(
    *,
    mode_key: str,
    identity: dict[str, Any],
    parameter_name: str | None,
    unit_name: str | None,
    data_provenance_kind_id: int,
    strict: bool,
    items_key: str,
    items: list[dict],
    extra_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a tagged or tagless sensor ingest API payload."""
    payload: dict[str, Any] = {
        "das_name": identity["das_name"],
        "signal_interface_name": identity["signal_interface_name"],
        "parameter_name": parameter_name,
        "unit_name": unit_name,
        "data_provenance_kind_id": data_provenance_kind_id,
        "strict": strict,
    }
    if mode_key == "tagless":
        payload["equipment_name"] = identity["equipment_name"]
    else:
        payload["tag"] = identity["tag"]
        payload["channel_kind"] = identity["channel_role"]
    if extra_fields:
        payload.update(extra_fields)
    payload[items_key] = items
    return payload


# ---------------------------------------------------------------------------
# Pure (Streamlit-free) lab ingest helpers
# ---------------------------------------------------------------------------


def auto_series_name(param: str | None, sp_label: str | None) -> str:
    """Default ``AnalysisSeries.name`` from parameter and sampling point labels."""
    if param and sp_label:
        return f"{param}@{sp_label}"
    return ""


def lookup_series_parts(
    series_item: dict,
    parameters: list[dict],
    sampling_points: list[dict],
    units: list[dict],
) -> tuple[str, str, str, str]:
    """Resolve ``(parameter_name, sp_label, unit_name, value_kind_label)`` for a series."""
    pk = next(
        (p["parameter_name"] for p in parameters if p["parameter_id"] == series_item.get("parameter_id")),
        "?",
    )
    sp_label = next(
        (sp["label"] for sp in sampling_points if sp["sampling_point_id"] == series_item.get("sampling_point_id")),
        "?",
    )
    unit = next(
        (u["unit"] for u in units if u["unit_id"] == series_item.get("unit_id")),
        "?",
    )
    vk = VALUE_KIND_LABELS.get(series_item.get("value_kind_id", 1), "?")
    return pk, sp_label, unit, vk


def series_short_label(
    s: dict,
    parameters: list[dict],
    sampling_points: list[dict],
    units: list[dict],
) -> str:
    """Short label for a series tab."""
    pk, sp_label, unit, vk = lookup_series_parts(s, parameters, sampling_points, units)
    return f"{pk}@{sp_label} ({unit}, {vk})"


def has_value(v: Any) -> bool:
    """Return True when a grid cell holds a non-empty, non-NaN value."""
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip())
    try:
        if pd.isna(v):
            return False
    except (TypeError, ValueError):
        pass
    return True


def localize_to_utc(dt_val: Any, tz_name: str | None) -> str | None:
    """Convert a grid DatetimeColumn cell to a UTC ISO string."""
    if not has_value(dt_val):
        return None
    if hasattr(dt_val, "to_pydatetime"):
        dt_val = dt_val.to_pydatetime()
    if dt_val.tzinfo is None:
        dt_val = dt_val.replace(tzinfo=zoneinfo.ZoneInfo(tz_name or "UTC"))
    return dt_val.astimezone(timezone.utc).isoformat()


def image_series(sess: dict) -> list[dict]:
    """Return image-kind series assigned to the lab session."""
    return [s for s in sess.get("series", []) if s.get("value_kind_id") == 4]


def grid_groups(sess: dict) -> dict[int, list[dict]]:
    """All assigned series grouped by sampling point, in first-seen order.

    Every sampling point of the session gets one bottle list, whatever kind of
    result its series record.
    """
    groups: dict[int, list[dict]] = {}
    for s in sess.get("series", []):
        sp_id = s.get("sampling_point_id")
        if sp_id is not None:
            groups.setdefault(sp_id, []).append(s)
    return groups


def grid_value_columns(series_list: list[dict]) -> dict[str, dict]:
    """Map data_editor column key -> series dict, for a group's typed-in value columns.

    Image series have no column: their pictures are uploaded and assigned to a bottle.
    """
    return {
        f"val_{s['analysis_series_id']}": s
        for s in series_list
        if s.get("value_kind_id") != 4
    }


def coerce_grid_df(df: pd.DataFrame, dtypes: dict[str, str]) -> pd.DataFrame:
    """Coerce ``df`` to the given per-column dtypes so empty grids render cleanly."""
    out = df.reindex(columns=list(dtypes.keys()))
    for col, dt in dtypes.items():
        if dt == "datetime64[ns]":
            out[col] = pd.to_datetime(out[col], errors="coerce")
        elif dt == "float64":
            out[col] = pd.to_numeric(out[col], errors="coerce")
        else:
            out[col] = out[col].astype(object).where(out[col].notna(), None)
    return out


def grid_dtypes(value_cols: dict[str, dict]) -> dict[str, str]:
    """Build per-column dtype mapping for a sampling-point grid.

    A grid with no value column only describes bottles, so it has no quality
    code or notes column.
    """
    d: dict[str, str] = dict(SAMPLE_META_DTYPES)
    for col_key, s in value_cols.items():
        d[col_key] = "float64" if s.get("value_kind_id", 1) == 1 else "object"
    if value_cols:
        d["quality_code"] = "object"
        d["notes"] = "object"
    return d


def sample_key(row: dict, uid: int) -> Any:
    """Group rows into physical samples by non-blank label (else the row's own id)."""
    label = row.get("sample_label")
    if has_value(label) and str(label).strip():
        return str(label).strip()
    return ("__row__", uid)


def unique_sps_from_series(
    series_list: list[dict],
    sampling_points: list[dict],
) -> list[tuple[int, str]]:
    """Return ordered list of ``(sampling_point_id, label)`` deduplicated from series."""
    seen: dict[int, str] = {}
    for s in series_list:
        sp_id = s.get("sampling_point_id")
        if sp_id and sp_id not in seen:
            label = next(
                (sp["label"] for sp in sampling_points if sp["sampling_point_id"] == sp_id),
                f"SP {sp_id}",
            )
            seen[sp_id] = label
    return list(seen.items())


def resolve_quick_series_name(
    current_name: str, last_auto: str, new_auto: str
) -> tuple[str, str]:
    """Keep user-typed custom series names intact across reruns.

    Updates the displayed name to ``new_auto`` only when the field is currently
    empty or still holds the previous auto-generated default.
    """
    if current_name in ("", last_auto):
        return new_auto, new_auto
    return current_name, new_auto


def has_lab_form_content(sess: dict, grid_state: dict[int, pd.DataFrame]) -> bool:
    """Return True when the lab ingest form holds any user-entered content."""
    if (sess.get("name") or "").strip():
        return True
    if (sess.get("description") or "").strip():
        return True
    if sess.get("campaign_id") is not None:
        return True
    if sess.get("template_id") is not None or sess.get("experiment_id") is not None:
        return True
    if sess.get("series"):
        return True
    if any(df is not None and not df.empty for df in grid_state.values()):
        return True
    return False


def build_lab_ingest_payload(
    sess: dict,
    measurements: list[dict],
    *,
    samples: list[dict] | None = None,
    pictures: list[dict] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the LabIngestRequest payload for existing vs new/panel mode."""
    if sess["mode"] == "existing":
        payload: dict[str, Any] = {
            "experiment_id": sess["experiment_id"],
            "measurements": measurements,
        }
    else:
        ts = now or datetime.now(timezone.utc)
        exp_name = sess.get("name", "")
        payload = {
            "name": exp_name or f"Lab-{ts.strftime('%Y%m%d-%H%M%S')}",
            "experiment_datetime": sess.get("datetime", ts).isoformat(),
            "campaign_id": sess.get("campaign_id"),
            "description": sess.get("description") or None,
            "created_by_person_id": sess.get("created_by_person_id"),
            "lab_panel_id": sess.get("template_id") if sess["mode"] in ("new", "panel") else None,
            "measurements": measurements,
        }
    if samples:
        payload["samples"] = list(samples)
    if pictures:
        payload["pictures"] = list(pictures)
    return payload


def row_ids(
    seed_index: pd.Index,
    edited_index: pd.Index,
    deleted_positions: list[int],
    added_ids: list[int],
    next_id: int,
) -> tuple[list[int], list[int], int]:
    """The stable id of each row a grid shows, as ``(ids, added_ids, next_id)``.

    A row of the seed keeps the id it was seeded with (the seed's index),
    whatever is typed in it and whichever rows around it are deleted. A row
    added on screen takes a new id, never one a row has had: ``next_id`` only
    grows. The ids of added rows carry over from one render to the next
    (``added_ids``) while their number holds; when it drops, a row was
    deleted, and every added row takes a new id so that nothing which pointed
    at one of them now points at another.
    """
    removed = {seed_index[i] for i in deleted_positions if i < len(seed_index)}
    is_added = [label not in seed_index or label in removed for label in edited_index]
    wanted = sum(is_added)
    if wanted != len(added_ids):
        kept = added_ids if wanted > len(added_ids) else []
        added_ids = kept + list(range(next_id, next_id + wanted - len(kept)))
        next_id += wanted - len(kept)
    fresh = iter(added_ids)
    ids = [next(fresh) if added else int(label) for label, added in zip(edited_index, is_added)]
    return ids, added_ids, next_id


def _bottles(df: pd.DataFrame) -> dict[object, dict[str, Any]]:
    """The bottles a sampling-point grid describes, by sample key, in row order.

    A row with a label or a start time is a bottle; rows sharing a label are
    one bottle. Rows with neither are still blank. The grid's index holds each
    row's stable id.
    """
    bottles: dict[object, dict[str, Any]] = {}
    for position, (uid, row) in enumerate(zip(df.index, df.to_dict("records"))):
        label, start = row.get("sample_label"), row.get("start")
        if not (has_value(label) or has_value(start)):
            continue
        key = sample_key(row, uid)
        if key in bottles:
            bottles[key]["uids"].append(uid)
            continue
        name = str(label).strip() if has_value(label) else f"row {position + 1}"
        bottles[key] = {
            "uid": uid,
            "uids": [uid],
            "label": f"{name} ({start:%Y-%m-%d %H:%M})" if has_value(start) else name,
        }
    return bottles


def grid_bottles(df: pd.DataFrame) -> list[tuple[int, str]]:
    """The bottles of a sampling-point grid, as ``(row id of its first row, label)``."""
    return [(b["uid"], b["label"]) for b in _bottles(df).values()]


def bottle_of_row(df: pd.DataFrame, uid: object) -> int | None:
    """The bottle the row with this id belongs to, as its first row's id.

    None when the row is gone or no longer describes a bottle.
    """
    return next((b["uid"] for b in _bottles(df).values() if uid in b["uids"]), None)


def unique_labels(labels: dict[Any, str], tell_apart: Callable[[Any], str]) -> dict[Any, str]:
    """``labels`` with every text different: a repeated one gets ``tell_apart(id)`` appended."""
    counts: dict[str, int] = {}
    for text in labels.values():
        counts[text] = counts.get(text, 0) + 1
    return {
        key: text if counts[text] == 1 else f"{text} {tell_apart(key)}"
        for key, text in labels.items()
    }


def laboratory_label(series: dict) -> str:
    """The laboratory a series is recorded under, in words."""
    return series.get("laboratory_name") or "no laboratory"


def grid_column_labels(
    value_cols: dict[str, dict],
    parameters: list[dict],
    sampling_points: list[dict],
    units: list[dict],
) -> dict[str, str]:
    """Heading of each value column: parameter and unit, with the laboratory when two would read alike."""
    base: dict[str, str] = {}
    for col, series in value_cols.items():
        name, _, unit, _ = lookup_series_parts(series, parameters, sampling_points, units)
        base[col] = f"{name} ({unit})"
    shared = {text for text in base.values() if list(base.values()).count(text) > 1}
    return unique_labels(
        {
            col: f"{text} · {laboratory_label(value_cols[col])}" if text in shared else text
            for col, text in base.items()
        },
        lambda col: f"· {value_cols[col].get('name', col)}",
    )


def build_grid_samples_and_measurements(
    sess: dict,
    grid_state: dict[int, pd.DataFrame],
    *,
    tz_name: str | None,
    ck_label_to_id: dict[Any, Any],
    sk_name_to_id: dict[Any, Any],
    mk_name_to_id: dict[Any, Any],
    eq_label_to_id: dict[Any, Any],
    qc_label_to_id: dict[Any, Any],
    pictures: list[dict] | None = None,
) -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """Build the ``samples``, ``measurements`` and ``pictures`` of a lab session.

    One sample per bottle: a grid row that holds a value, or that a picture is
    assigned to, makes its sample; rows sharing a label are replicates of one
    bottle. Each picture in ``pictures`` is a dict with its series
    (``analysis_series_id``, ``sampling_point_id``), its ``file_name`` and either
    the bottle it shows (``row_uid``, the id of a row of that grid) or a sample
    already on record (``sample_id``); its ``image_index`` is its position in
    that list. A picture with neither, or whose row is gone, is an error.

    Results are stored in the series the page shows (``analysis_series_id``),
    with the series' laboratory, or the session's for a series that names none,
    and the session's analysis time.
    """
    samples: list[dict] = []
    measurements: list[dict] = []
    picture_items: list[dict] = []
    errors: list[str] = []
    pictures = pictures or []
    analysis_dt = sess.get("analysis_datetime")
    analysis_iso = analysis_dt.isoformat() if analysis_dt else None
    session_lab = sess.get("laboratory_id")
    session_proc = sess.get("procedure_id")
    session_analyst = sess.get("analyst_person_id")
    session_eq = sess.get("equipment_id")
    sample_index_of: dict[tuple[int, object], int] = {}
    bottle_key_of_row: dict[int, dict[object, object]] = {}

    for sp_id, series_list in grid_groups(sess).items():
        value_cols = grid_value_columns(series_list)
        df = grid_state.get(sp_id)
        if df is None:
            continue

        rows = list(zip(df.index, df.to_dict("records")))
        bottle_key_of_row[sp_id] = {uid: sample_key(row, uid) for uid, row in rows}
        pictured = {
            bottle_key_of_row[sp_id][p["row_uid"]]
            for p in pictures
            if p.get("sampling_point_id") == sp_id
            and p.get("row_uid") in bottle_key_of_row[sp_id]
        }
        replicates: dict[object, int] = {}
        blocked: set[object] = set()
        identities: dict[tuple, str] = {}

        for position, (uid, row) in enumerate(rows):
            populated = {k: row.get(k) for k in value_cols if has_value(row.get(k))}
            key = bottle_key_of_row[sp_id][uid]
            if not populated and key not in pictured:
                continue
            if key in blocked:
                continue
            label = row.get("sample_label")
            name = str(label).strip() if has_value(label) else f"row {position + 1}"
            if (sp_id, key) not in sample_index_of:
                start_iso = localize_to_utc(row.get("start"), tz_name)
                if not start_iso:
                    errors.append(
                        f"Sample '{name}' has no start time (sampling point {sp_id})."
                    )
                    blocked.add(key)
                    continue
                kind_label = row.get("sample_kind")
                material_label = row.get("sample_material")
                kind_id = sk_name_to_id.get(kind_label) if has_value(kind_label) else None
                identifier = str(label).strip() if has_value(label) else None
                identity = (start_iso, kind_id, identifier)
                if identity in identities:
                    errors.append(
                        f"'{identities[identity]}' and '{name}' have the same start time "
                        f"and no label (sampling point {sp_id}). Give each bottle its own label."
                    )
                    blocked.add(key)
                    continue
                identities[identity] = name
                sample_index_of[(sp_id, key)] = len(samples)
                samples.append(
                    {
                        "sampling_point_id": sp_id,
                        "campaign_id": sess.get("campaign_id"),
                        "identifier": identifier,
                        "sample_datetime_start": start_iso,
                        "sample_datetime_end": localize_to_utc(row.get("end"), tz_name),
                        "sample_collection_kind_id": ck_label_to_id.get(
                            row.get("collection_kind")
                        ),
                        "sample_kind_id": kind_id,
                        "sample_material_kind_id": mk_name_to_id.get(material_label)
                        if has_value(material_label)
                        else None,
                        "sample_equipment_id": eq_label_to_id.get(row.get("equipment")),
                        "description": identifier,
                        "sampled_by_person_id": sess.get("created_by_person_id"),
                    }
                )
            sample_idx = sample_index_of[(sp_id, key)]

            if not populated:
                continue
            replicate = replicates[key] = replicates.get(key, 0) + 1
            qc_label = row.get("quality_code")
            quality_code_id = (
                qc_label_to_id.get(str(qc_label))
                if has_value(qc_label) and qc_label is not None
                else None
            )
            notes = row.get("notes") if has_value(row.get("notes")) else None
            for col_key, value in populated.items():
                s = value_cols[col_key]
                measurements.append(
                    {
                        "analysis_series_id": s["analysis_series_id"],
                        "parameter_id": s["parameter_id"],
                        "sampling_point_id": sp_id,
                        "unit_id": s["unit_id"],
                        "value_kind_id": s.get("value_kind_id", 1),
                        "series_name": s.get("name", ""),
                        "laboratory_id": s.get("laboratory_id") or session_lab,
                        "procedure_id": session_proc,
                        "analyst_person_id": session_analyst,
                        "equipment_id": session_eq,
                        "analysis_datetime": analysis_iso,
                        "sample_index": sample_idx,
                        "value": value,
                        "replicate": replicate,
                        "quality_code_id": quality_code_id,
                        "notes": notes,
                    }
                )

    series_by_id = {s["analysis_series_id"]: s for s in sess.get("series", [])}
    for image_index, pic in enumerate(pictures):
        series = series_by_id.get(pic["analysis_series_id"], {})
        item: dict[str, Any] = {
            "analysis_series_id": pic["analysis_series_id"],
            "image_index": image_index,
            "laboratory_id": series.get("laboratory_id") or session_lab,
            "procedure_id": session_proc,
            "analyst_person_id": session_analyst,
            "equipment_id": session_eq,
            "analysis_datetime": analysis_iso,
        }
        if pic.get("sample_id") is not None:
            item["sample_id"] = pic["sample_id"]
        else:
            key = bottle_key_of_row.get(pic["sampling_point_id"], {}).get(pic.get("row_uid"))
            if pic.get("row_uid") is None:
                errors.append(f"Choose a bottle for picture '{pic['file_name']}'.")
                continue
            index = sample_index_of.get((pic["sampling_point_id"], key))
            if index is None:
                errors.append(
                    f"The bottle chosen for picture '{pic['file_name']}' is no longer in the "
                    "grid. Choose another bottle."
                )
                continue
            item["sample_index"] = index
        picture_items.append(item)
    return samples, measurements, picture_items, errors


def proposed_session_defaults(
    session: dict | None, series: list[dict] | None = None
) -> dict[str, int | None]:
    """Propose laboratory, procedure, analyst, and instrument IDs from a previous session.

    Picks the most common non-null ID for each field across the session's results,
    breaking ties by first appearance. When ``series`` contains at least one series
    without a pinned laboratory, ``laboratory_id`` is computed from those unpinned
    series only so a pinned series's laboratory does not bleed onto unpinned ones;
    when all assigned series are pinned (or ``series`` is omitted), all results are
    considered. Returns None for any field absent from the previous session.
    """
    fields = ("laboratory_id", "procedure_id", "analyst_person_id", "equipment_id")
    if not session:
        return {field: None for field in fields}

    unpinned_series_ids: set[int] | None = None
    if series:
        unpinned = {
            int(s["analysis_series_id"])
            for s in series
            if s.get("analysis_series_id") is not None and s.get("laboratory_id") is None
        }
        if unpinned:
            unpinned_series_ids = unpinned

    counts: dict[str, dict[int, int]] = {field: {} for field in fields}
    for sample in session.get("samples") or []:
        for result in sample.get("results") or []:
            res_series_id = result.get("analysis_series_id")
            for field in fields:
                if (
                    field == "laboratory_id"
                    and unpinned_series_ids is not None
                    and (
                        res_series_id is None
                        or int(res_series_id) not in unpinned_series_ids
                    )
                ):
                    continue
                val = result.get(field)
                if val is not None:
                    counts[field][int(val)] = counts[field].get(int(val), 0) + 1
    return {
        field: max(field_counts, key=field_counts.__getitem__) if field_counts else None
        for field, field_counts in counts.items()
    }


def _format_result_value(result: dict) -> str:
    """Format one session result's value or non-scalar summary for display."""
    val = result.get("value")
    if val is not None:
        return f"{val:g}"
    if result.get("value_summary"):
        return str(result["value_summary"])
    if result.get("image_count"):
        n = int(result["image_count"])
        return f"{n} image" if n == 1 else f"{n} images"
    return "—"


def format_session_metadata_summary(session: dict) -> str:
    """Build a concise one-line metadata summary for a recorded lab session."""
    parts: list[str] = []
    if session.get("campaign_name"):
        parts.append(f"Campaign: {session['campaign_name']}")
    labels: dict[str, list[str]] = {
        "Laboratory": [],
        "Procedure": [],
        "Analyst": [],
        "Instrument": [],
    }
    key_map = (
        ("laboratory_name", "Laboratory"),
        ("procedure_name", "Procedure"),
        ("analyst_name", "Analyst"),
        ("equipment_name", "Instrument"),
    )
    for sample in session.get("samples") or []:
        for result in sample.get("results") or []:
            for field, title in key_map:
                name = result.get(field)
                if name and name not in labels[title]:
                    labels[title].append(str(name))
    for title, names in labels.items():
        if names:
            parts.append(f"{title}: {', '.join(names)}")
    return " · ".join(parts)


def build_previous_values_frame(
    session: dict | None,
    sp_id: int | None,
    series_list: list[dict],
    parameters: list[dict],
    sampling_points: list[dict],
    units: list[dict],
) -> pd.DataFrame:
    """Build a read-only comparison table of the previous session's values for one sampling point."""
    if not session:
        return pd.DataFrame()
    matching_samples = [
        s for s in (session.get("samples") or []) if s.get("sampling_point_id") == sp_id
    ]
    if not matching_samples:
        return pd.DataFrame()

    value_cols = grid_value_columns(series_list)
    headings = grid_column_labels(value_cols, parameters, sampling_points, units)
    series_col_labels: dict[int, str] = {}
    for s in series_list:
        sid = s["analysis_series_id"]
        col_key = f"val_{sid}"
        if col_key in headings:
            series_col_labels[sid] = headings[col_key]
        else:
            pk, _, _, _ = lookup_series_parts(s, parameters, sampling_points, units)
            series_col_labels[sid] = f"{pk} (images)"

    # Include any extra series recorded at this sampling point during the last session
    for sample in matching_samples:
        for res in sample.get("results") or []:
            sid = res["analysis_series_id"]
            if sid not in series_col_labels:
                unit = res.get("unit_symbol") or ""
                base = (
                    f"{res.get('parameter_name') or res.get('series_name', sid)} ({unit})"
                    if unit
                    else str(res.get("parameter_name") or res.get("series_name", sid))
                )
                series_col_labels[sid] = base
    series_col_labels = unique_labels(series_col_labels, lambda sid: f"[#{sid}]")

    ordered_sids = list(series_col_labels.keys())
    rows: list[dict[str, Any]] = []
    any_rep_gt1 = False
    any_notes = False

    for sample in matching_samples:
        sample_label = (
            sample.get("identifier")
            or sample.get("description")
            or moment(sample.get("sample_datetime_start"))
        )
        sampled_str = moment(sample.get("sample_datetime_start"))
        by_rep: dict[int, list[dict]] = {}
        for res in sample.get("results") or []:
            rep = int(res.get("replicate") or 1)
            by_rep.setdefault(rep, []).append(res)
        if not by_rep:
            by_rep[1] = []
        for rep, res_list in sorted(by_rep.items()):
            if rep > 1:
                any_rep_gt1 = True
            row: dict[str, Any] = {
                "Sample": str(sample_label),
                "Sampled": sampled_str,
                "Rep": rep,
            }
            for sid in ordered_sids:
                row[series_col_labels[sid]] = "—"
            note_parts: list[str] = []
            for res in res_list:
                col_name = series_col_labels[res["analysis_series_id"]]
                row[col_name] = _format_result_value(res)
                if res.get("notes"):
                    note_parts.append(str(res["notes"]))
            if note_parts:
                any_notes = True
            row["Notes"] = "; ".join(dict.fromkeys(note_parts))
            rows.append(row)

    df = pd.DataFrame(rows)
    if not any_rep_gt1 and "Rep" in df.columns:
        df = df.drop(columns=["Rep"])
    if not any_notes and "Notes" in df.columns:
        df = df.drop(columns=["Notes"])
    return df


def build_session_history_frame(session: dict) -> pd.DataFrame:
    """Build a flat read-only table of all samples and results for one historical session."""
    rows: list[dict[str, Any]] = []
    for sample in session.get("samples") or []:
        sp_name = sample.get("sampling_point_name") or "Lab standard"
        sample_label = sample.get("identifier") or sample.get("description") or "—"
        sampled_at = moment(sample.get("sample_datetime_start"))
        for res in sample.get("results") or []:
            val_text = _format_result_value(res)
            unit = res.get("unit_symbol") or ""
            if res.get("value") is not None and unit:
                val_text = f"{val_text} {unit}"
            rows.append(
                {
                    "Sampling point": sp_name,
                    "Sample": str(sample_label),
                    "Sampled": sampled_at,
                    "Parameter": res.get("parameter_name") or res.get("series_name") or "",
                    "Value": val_text,
                    "Rep": res.get("replicate", 1),
                    "Quality": res.get("quality_code_name") or "",
                    "Laboratory": res.get("laboratory_name") or "",
                    "Procedure": res.get("procedure_name") or "",
                    "Analyst": res.get("analyst_name") or "",
                    "Instrument": res.get("equipment_name") or "",
                    "Notes": res.get("notes") or "",
                }
            )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for optional in ("Quality", "Laboratory", "Procedure", "Analyst", "Instrument", "Notes"):
        if optional in df.columns and not df[optional].astype(str).str.strip().any():
            df = df.drop(columns=[optional])
    return df


# ---------------------------------------------------------------------------
# Shared Streamlit UI helpers
# ---------------------------------------------------------------------------


def ensure_state(key_prefix: str, *suffixes: str) -> None:
    for s in suffixes:
        key = f"{key_prefix}_{s}"
        if key not in st.session_state:
            st.session_state[key] = [] if s.endswith(("_rows", "_errors", "parsed")) else ""


def sensor_provenance_name(lookups: dict) -> str:
    provenance_lookup = lookups.get("provenance", [])
    sensor_provenance = next(
        (p for p in provenance_lookup if p.get("data_provenance_kind_id") == 1),
        {"name": "Sensor"},
    )
    return sensor_provenance["name"]


def signal_interface_field(
    key_prefix: str, suffix: str, das_lookup: list[dict], si_lookup: list[dict], das_name: str
) -> str | None:
    """The signal interface a tagless/tagged channel is wired to, scoped to the chosen DAS."""
    if das_lookup:
        names = [s["name"] for s in si_lookup if s.get("das_name") == das_name]
        return select_or_none(
            "Signal interface",
            names,
            key=f"{key_prefix}_signal_interface_{suffix}",
            help=HELP_SIGNAL_INTERFACE,
        )
    return st.text_input(
        "Signal interface",
        value="",
        placeholder="e.g. pileaute_plc",
        key=f"{key_prefix}_signal_interface_{suffix}",
        max_chars=max_length("SignalInterface", "name"),
        help=HELP_SIGNAL_INTERFACE,
    )


def das_field(
    key: str,
    das_lookup: list[dict],
    *,
    default_value: str = "",
    placeholder: str = "",
) -> str:
    """Render DAS selectbox (when lookup exists) or fallback text_input."""
    if das_lookup:
        das_names = [d["name"] for d in das_lookup]
        selected = select_or_none("DAS", das_names, key=key, help=HELP_DAS)
        return selected or ""
    kwargs: dict[str, Any] = {
        "value": default_value,
        "key": key,
        "max_chars": max_length("DataAcquisitionSystem", "name"),
        "help": HELP_DAS,
    }
    if placeholder:
        kwargs["placeholder"] = placeholder
    return st.text_input("DAS name", **kwargs) or ""


def equipment_field(key: str, equipment_lookup: list[dict]) -> tuple[str | None, int | None]:
    """Render Equipment selectbox and return ``(equipment_identifier, model_id)``."""
    equipment_options = [
        {"id": e["equipment_id"], "label": e["identifier"], "model_id": e.get("model_id")}
        for e in equipment_lookup
    ]
    equipment_labels = [opt["label"] for opt in equipment_options]
    selected_label = select_or_none(
        "Equipment",
        equipment_labels,
        key=key,
        help="Physical instrument this channel is directly connected to",
    )
    model_id = next(
        (o["model_id"] for o in equipment_options if o["label"] == selected_label),
        None,
    )
    return selected_label, model_id


def render_channel_identity_header(
    *,
    key_prefix: str,
    lookups: dict,
    tag_placeholder: str = "e.g. PLC1.pH_sensor",
    image_layout: bool = False,
) -> dict[str, Any]:
    """Render the tagged/tagless mode radio and DAS / equipment / tag / signal-interface row.

    Preserves exact widget keys and layouts across scalar/vector/matrix and image blocks.
    """
    das_lookup = lookups.get("das", [])
    si_lookup = lookups.get("signal_interfaces", [])
    equipment_lookup = lookups["equipment"]

    if image_layout:
        mode = st.radio(
            "Ingest mode",
            [MODE_TAGLESS, MODE_TAGGED],
            horizontal=True,
            key=f"{key_prefix}_ingest_mode",
            help=HELP_INGEST_MODE,
        )
        mode_key = "tagged" if mode == MODE_TAGGED else "tagless"
        col_das, col_id, col_si = st.columns(3)
        with col_das:
            das_name = das_field(
                f"{key_prefix}_das",
                das_lookup,
                default_value="",
                placeholder="e.g. SCADA_OPC",
            )
        with col_id:
            if mode == MODE_TAGGED:
                tag = st.text_input(
                    "Tag",
                    value="",
                    placeholder=tag_placeholder,
                    key=f"{key_prefix}_tag",
                    max_chars=max_length("Channel", "tag_name"),
                    help=HELP_TAG,
                )
                equipment_name = None
                model_id = None
            else:
                equipment_name, model_id = equipment_field(
                    f"{key_prefix}_equipment", equipment_lookup
                )
                tag = None
        with col_si:
            signal_interface_name = signal_interface_field(
                key_prefix, "img", das_lookup, si_lookup, das_name
            )
        return {
            "mode": mode,
            "mode_key": mode_key,
            "das_name": das_name,
            "equipment_name": equipment_name,
            "model_id": model_id,
            "tag": tag,
            "channel_role": "value",
            "signal_interface_name": signal_interface_name,
        }

    mode = st.radio(
        "Ingest mode",
        [MODE_TAGLESS, MODE_TAGGED],
        horizontal=True,
        key=f"{key_prefix}_ingest_mode",
        help=HELP_INGEST_MODE,
    )
    mode_key = "tagless" if mode == MODE_TAGLESS else "tagged"
    if mode == MODE_TAGLESS:
        col_das, col_equip, col_si = st.columns(3)
        with col_das:
            das_name = das_field(
                f"{key_prefix}_das_name_tagless",
                das_lookup,
                default_value="DirectConnect",
            )
        with col_equip:
            equipment_name, model_id = equipment_field(
                f"{key_prefix}_equipment_tagless", equipment_lookup
            )
        with col_si:
            signal_interface_name = signal_interface_field(
                key_prefix, "tagless", das_lookup, si_lookup, das_name
            )
        tag = None
        channel_role = None
    else:
        col_das, col_tag, col_spt = st.columns(3)
        with col_das:
            das_name = das_field(
                f"{key_prefix}_das_name_tagged",
                das_lookup,
                default_value="",
                placeholder="e.g. SCADA_OPC",
            )
        with col_tag:
            tag = st.text_input(
                "Tag",
                value="",
                placeholder=tag_placeholder,
                key=f"{key_prefix}_tag",
                max_chars=max_length("Channel", "tag_name"),
                help=HELP_TAG,
            )
        with col_spt:
            channel_role = st.selectbox(
                "Channel role",
                options=["value", "status", "alarm", "uncertainty"],
                index=0,
                key=f"{key_prefix}_channel_role",
                help=HELP_CHANNEL_ROLE,
            )
        equipment_name = None
        signal_interface_name = signal_interface_field(
            key_prefix, "tagged", das_lookup, si_lookup, das_name
        )
        model_id = None

    return {
        "mode": mode,
        "mode_key": mode_key,
        "das_name": das_name,
        "equipment_name": equipment_name,
        "model_id": model_id,
        "tag": tag,
        "channel_role": channel_role,
        "signal_interface_name": signal_interface_name,
    }


def render_axis_select(
    label: str,
    key: str,
    axes_lookup: list[dict],
) -> tuple[int | None, int]:
    """Render a binning axis selectbox and return ``(axis_id, number_of_bins)``."""
    axis_options = [
        {
            "id": a["value_binning_axis_id"],
            "label": f"{a['name']} ({a['number_of_bins']} bins)",
        }
        for a in axes_lookup
    ]
    axis_labels = [opt["label"] for opt in axis_options]
    selected_label = select_or_none(label, axis_labels, key=key, help=HELP_AXIS)
    axis_id = next(
        (opt["id"] for opt in axis_options if opt["label"] == selected_label),
        None,
    )
    n_bins = next(
        (a["number_of_bins"] for a in axes_lookup if a["value_binning_axis_id"] == axis_id),
        0,
    )
    return axis_id, n_bins


def render_csv_input_block(
    *,
    key_prefix: str,
    placeholder: str,
    text_help: str,
    caption: str | None = None,
) -> str:
    """Render the Paste CSV / Upload CSV file container and return raw CSV text."""
    with st.container(border=True):
        st.subheader("Data")
        input_mode = st.radio(
            "Input method",
            ["Paste CSV", "Upload CSV file"],
            horizontal=True,
            key=f"{key_prefix}_input_mode",
            help=HELP_INPUT_METHOD,
        )
        raw_csv = ""
        if input_mode == "Paste CSV":
            raw_csv = st.text_area(
                "Paste CSV data",
                placeholder=placeholder,
                height=200,
                max_chars=1_000_000,
                key=f"{key_prefix}_text_area",
                help=text_help,
            )
            if caption:
                st.caption(caption)
        else:
            uploaded = st.file_uploader(
                "Choose CSV file",
                type=["csv"],
                key=f"{key_prefix}_file_uploader",
                help=HELP_CSV_UPLOAD,
            )
            if uploaded is not None:
                raw_csv = decode_text(uploaded.read())
    return raw_csv
