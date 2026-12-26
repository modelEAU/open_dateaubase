"""Deterministic 4-domain payload builders and unresolved-entity collector.

Builds API-validated submission payloads for ALL 4 target domains from a
DAG-transformed ``pd.DataFrame``:
- ``lab``: :class:`open_dateaubase.ingestion_schemas.LabIngestRequest`
  (atomic inline ``samples`` + ``measurements`` with ``sample_index``)
- ``sensor``: :class:`SensorIngestRequest` (tagged) or
  :class:`TaglessSensorIngestRequest` (tagless)
- ``event``: :class:`EventIn` (exclusive-arc target across all 8 target levels)
- ``calibration``: :class:`EventRecordIn` bundle (``event`` + ``readings`` +
  optional ``reference`` + worksheet QA drift/limit flags)

Also exposes :func:`collect_unresolved_entities`, which surfaces every missing
vocabulary or organization entity with fuzzy suggestions (reusing
:mod:`app.components.resolver`) and pre-filled inline-creation payloads (``#65``).

Pure: zero Streamlit imports, zero database imports.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from difflib import get_close_matches
from typing import TYPE_CHECKING, Any

import pandas as pd
from pydantic import BaseModel, Field, ValidationError

from app.components.field_catalogue import (
    CalibrationReadingIn,
    EventIn,
    ReferenceIn,
    catalogue_for,
)
from app.components.resolver import EntityResolver
from open_dateaubase.ingestion_schemas import (
    LabIngestRequest,
    SensorIngestRequest,
    TaglessSensorIngestRequest,
)

if TYPE_CHECKING:
    from api.v1.schemas.calibration import EventRecordIn
else:
    try:
        from api.v1.schemas.calibration import EventRecordIn
    except ImportError:  # pragma: no cover - slim app image without api/

        class EventRecordIn(BaseModel):
            event: EventIn
            readings: list[CalibrationReadingIn] = []
            curves: list[dict[str, Any]] = []


TAGGED_ENDPOINT = "/ingest/sensor"
TAGLESS_ENDPOINT = "/ingest/sensor-tagless"

#: Tables that sensor ingest auto-creates when strict=False.
_SENSOR_SERVER_CREATES = frozenset({"DataAcquisitionSystem", "Equipment", "SignalInterface"})

#: The 8 exclusive-arc Event target fields.
EVENT_ARC_FIELDS: tuple[str, ...] = (
    "channel_id",
    "equipment_id",
    "signal_interface_id",
    "data_acquisition_system_id",
    "sampling_point_id",
    "process_unit_id",
    "site_id",
    "campaign_id",
)

#: Canonical + fallback display-name keys per lookup table.
_TABLE_LABEL_KEYS: dict[str, tuple[str, ...]] = {
    "SamplingPoint": ("label", "name"),
    "Parameter": ("parameter_name", "name", "short_name"),
    "Unit": ("unit", "symbol", "name"),
    "Laboratory": ("name", "label"),
    "SampleKind": ("name", "label"),
    "SampleMaterialKind": ("name", "label"),
    "SampleCollectionKind": ("name", "label"),
    "Equipment": ("identifier", "name", "label"),
    "Channel": ("tag", "name", "label"),
    "Campaign": ("name", "label"),
    "Person": ("label", "name"),
    "Procedure": ("procedure_name", "name"),
    "QualityCode": ("name", "code", "label"),
    "EventKind": ("name", "label"),
    "ProcessUnit": ("name", "label"),
    "Site": ("name", "label"),
    "DataAcquisitionSystem": ("name", "label"),
    "SignalInterface": ("name", "label"),
}

#: Canonical + fallback primary-key field names per lookup table.
_TABLE_ID_KEYS: dict[str, tuple[str, ...]] = {
    "SamplingPoint": ("sampling_point_id", "id"),
    "Parameter": ("parameter_id", "id"),
    "Unit": ("unit_id", "id"),
    "Laboratory": ("laboratory_id", "id"),
    "SampleKind": ("sample_kind_id", "id"),
    "SampleMaterialKind": ("sample_material_kind_id", "id"),
    "SampleCollectionKind": ("sample_collection_kind_id", "id"),
    "Equipment": ("equipment_id", "id"),
    "Channel": ("channel_id", "stream_id", "id"),
    "Campaign": ("campaign_id", "id"),
    "Person": ("person_id", "id"),
    "Procedure": ("procedure_id", "id"),
    "QualityCode": ("quality_code_id", "id"),
    "EventKind": ("event_kind_id", "id"),
    "ProcessUnit": ("process_unit_id", "id"),
    "Site": ("site_id", "id"),
    "DataAcquisitionSystem": ("das_id", "data_acquisition_system_id", "id"),
    "SignalInterface": ("signal_interface_id", "id"),
}

LookupSource = Mapping[str, list[dict[str, Any]]] | Callable[[str], list[dict[str, Any]]] | None


class UnresolvedEntity(BaseModel):
    """One unresolved entity text value with fuzzy suggestions and inline-create template (#65)."""

    field_key: str
    fk_table: str
    raw_value: str
    row_count: int
    suggestions: list[dict[str, Any]] = Field(default_factory=list)
    inline_create_payload: dict[str, Any] = Field(default_factory=dict)
    server_auto_creates: bool = False


class PayloadBuildResult(BaseModel):
    """Unified deterministic output of any of the 4 domain payload builders."""

    target_kind: str
    payloads: list[dict[str, Any]] = Field(default_factory=list)
    row_payloads: list[dict[str, Any]] = Field(default_factory=list)
    unresolved: list[UnresolvedEntity] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    row_positions: list[int] = Field(default_factory=list)  # table row each row payload was built from
    row_sources: list[tuple[str, int]] = Field(default_factory=list)  # (sheet, row in it) of each row payload
    row_errors: dict[int, str] = Field(default_factory=dict)  # table row -> its entry in ``errors``
    ignored_rows: int = 0  # rows holding nothing to record

    @property
    def ok(self) -> bool:
        blocking_unresolved = [u for u in self.unresolved if not u.server_auto_creates]
        return not self.errors and not blocking_unresolved


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _get_pool(lookups: LookupSource, table: str, cache: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    if table in cache:
        return cache[table]
    if lookups is None:
        pool: list[dict[str, Any]] = []
    elif callable(lookups):
        pool = list(lookups(table) or [])
    else:
        pool = list(lookups.get(table, []))
    cache[table] = pool
    return pool


def _row_labels(row: dict[str, Any], table: str) -> list[str]:
    keys = _TABLE_LABEL_KEYS.get(table, ("name", "label"))
    out: list[str] = []
    for k in keys:
        val = row.get(k)
        if val is not None and str(val).strip():
            out.append(str(val).strip())
    return out


def _primary_label(row: dict[str, Any], table: str) -> str:
    labels = _row_labels(row, table)
    return labels[0] if labels else ""


def _row_id(row: dict[str, Any], table: str) -> int | None:
    keys = _TABLE_ID_KEYS.get(table, ("id",))
    for k in keys:
        val = row.get(k)
        if val is not None:
            return int(val)
    return None


def _is_present(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, (float, int)) and not isinstance(val, bool):
        return not math.isnan(float(val))
    try:
        if pd.isna(val):
            return False
    except (TypeError, ValueError):
        pass
    if isinstance(val, str):
        return bool(val.replace("\u00a0", "").strip())
    return True


def _as_float(val: Any) -> float | None:
    if not _is_present(val):
        return None
    try:
        f = float(val)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _as_int(val: Any) -> int | None:
    if not _is_present(val):
        return None
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    try:
        f = float(val)
        if math.isnan(f):
            return None
        return int(f)
    except (TypeError, ValueError):
        return None


def _as_bool(val: Any, default: bool = False) -> bool:
    if not _is_present(val):
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "oui", "y", "t"):
        return True
    if s in ("false", "0", "no", "non", "n", "f"):
        return False
    return default


def _as_text(val: Any) -> str | None:
    if not _is_present(val):
        return None
    return str(val).strip()


def _as_iso_utc(val: Any) -> str | None:
    if not _is_present(val):
        return None
    if isinstance(val, pd.Timestamp):
        ts = val
    elif isinstance(val, dt.datetime):
        ts = pd.Timestamp(val)
    elif isinstance(val, dt.date):
        ts = pd.Timestamp(dt.datetime(val.year, val.month, val.day, tzinfo=dt.timezone.utc))
    else:
        ts = pd.to_datetime(val, errors="coerce", utc=True)
    if pd.isna(ts):
        return None
    if ts.tzinfo is None:
        ts = ts.tz_localize(dt.timezone.utc)
    else:
        ts = ts.tz_convert(dt.timezone.utc)
    return ts.to_pydatetime().isoformat()


def _inline_create_template(fk_table: str, raw_value: str) -> dict[str, Any]:
    """Build a pre-filled inline-creation payload template (#65) for a missing entity."""
    if fk_table == "Unit":
        return {"name": raw_value, "symbol": raw_value}
    if fk_table == "Parameter":
        return {"name": raw_value, "short_name": raw_value}
    if fk_table == "Equipment":
        return {"identifier": raw_value, "name": raw_value}
    if fk_table == "Channel":
        return {"tag": raw_value}
    if fk_table == "Person":
        parts = raw_value.split(None, 1)
        return {
            "first_name": parts[0] if parts else raw_value,
            "last_name": parts[1] if len(parts) > 1 else "",
            "label": raw_value,
        }
    if fk_table == "QualityCode":
        return {"name": raw_value}
    return {"name": raw_value}


def _suggest_entities(
    raw_value: str,
    fk_table: str,
    pool: list[dict[str, Any]],
    resolver: EntityResolver | None = None,
) -> list[dict[str, Any]]:
    """Return top fuzzy suggestions for an unresolved text value."""
    if len(_ids_named(raw_value, fk_table, pool)) > 1:
        return []  # several entities share this name: only the user can say which
    suggestions: list[dict[str, Any]] = []
    seen_ids: set[int | None] = set()

    # Reuse EntityResolver specialized helpers when applicable
    if resolver is not None:
        hit: dict[str, Any] | None = None
        if fk_table == "Unit":
            hit = resolver.resolve_unit(raw_value)
        elif fk_table == "Parameter":
            hit = resolver.resolve_parameter(raw_value)
        elif fk_table == "SamplingPoint":
            hit = resolver.resolve_sampling_point(raw_value)
        elif fk_table == "Person":
            hit = resolver.resolve_person(raw_value)
        if hit is not None:
            rid = _row_id(hit, fk_table)
            seen_ids.add(rid)
            suggestions.append({"id": rid, "label": _primary_label(hit, fk_table)})

    # General fuzzy matching across all display label keys in pool
    label_to_row: dict[str, dict[str, Any]] = {}
    for row in pool:
        for lbl in _row_labels(row, fk_table):
            label_to_row.setdefault(lbl, row)

    matches = get_close_matches(raw_value, list(label_to_row.keys()), n=3, cutoff=0.55)
    for m in matches:
        row = label_to_row[m]
        rid = _row_id(row, fk_table)
        if rid not in seen_ids:
            seen_ids.add(rid)
            suggestions.append({"id": rid, "label": _primary_label(row, fk_table)})
    return suggestions[:3]


_NUMBERED_LABEL_RE = re.compile(r"^(.*) \(#(\d+)\)$")


def numbered_label(label: str, entity_id: int) -> str:
    """Tell apart two entities sharing ``label``."""
    return f"{label} (#{entity_id})"


def strip_label_number(label: str) -> str:
    match = _NUMBERED_LABEL_RE.match(label)
    return match.group(1) if match else label


def _ids_named(text: str, fk_table: str, pool: list[dict[str, Any]]) -> list[int]:
    """Every entity called ``text``: by exact name, else ignoring case, else by numbered label."""
    exact: list[int] = []
    folded: list[int] = []
    numbered: list[int] = []
    match = _NUMBERED_LABEL_RE.match(text)
    cf = text.casefold()
    for row in pool:
        rid = _row_id(row, fk_table)
        labels = _row_labels(row, fk_table)
        if rid is None:
            continue
        if text in labels:
            exact.append(rid)
        if any(lbl.casefold() == cf for lbl in labels):
            folded.append(rid)
        if match and rid == int(match.group(2)) and match.group(1) in labels:
            numbered.append(rid)
    return list(dict.fromkeys(exact or folded or numbered))


def _resolve_id_value(
    raw_val: Any,
    field_key: str,
    fk_table: str,
    pool: list[dict[str, Any]],
    bindings: Mapping[str, Mapping[str, Any]],
) -> tuple[int | None, str | None]:
    """Resolve ``raw_val`` to an integer FK ID, or return ``(None, raw_text)`` if unresolved."""
    if not _is_present(raw_val):
        return None, None
    # Direct integer ID (or numeric string matching an ID? Only raw int/np.integer, never string names)
    if not isinstance(raw_val, bool):
        if isinstance(raw_val, int):
            return int(raw_val), None
        item_fn = getattr(raw_val, "item", None)
        if callable(item_fn):
            item_val = item_fn()
            if isinstance(item_val, int) and not isinstance(item_val, bool):
                return int(item_val), None

    text = str(raw_val).strip()
    if not text:
        return None, None

    field_bindings = {**dict(bindings.get(fk_table, {})), **dict(bindings.get(field_key, {}))}
    if text in field_bindings:
        bound = field_bindings[text]
        if isinstance(bound, int):
            return bound, None
        # Allow case-insensitive name binding
        text = str(bound).strip()

    ids = _ids_named(text, fk_table, pool)
    return (ids[0], None) if len(ids) == 1 else (None, text)


def _resolve_name_value(
    raw_val: Any,
    field_key: str,
    fk_table: str,
    pool: list[dict[str, Any]],
    bindings: Mapping[str, Mapping[str, Any]],
) -> tuple[str | None, bool]:
    """Resolve a name-emitted FK (sensor domain). Returns ``(canonical_name, found_in_pool)``."""
    if not _is_present(raw_val):
        return None, True
    text = str(raw_val).strip()
    if not text:
        return None, True

    field_bindings = {**dict(bindings.get(fk_table, {})), **dict(bindings.get(field_key, {}))}
    if text in field_bindings:
        bound = field_bindings[text]
        if isinstance(bound, int):
            # Look up canonical name by ID
            for row in pool:
                if _row_id(row, fk_table) == bound:
                    return _primary_label(row, fk_table), True
        else:
            text = str(bound).strip()

    for row in pool:
        if text in _row_labels(row, fk_table):
            return _primary_label(row, fk_table), True
    cf = text.casefold()
    for row in pool:
        if any(lbl.casefold() == cf for lbl in _row_labels(row, fk_table)):
            return _primary_label(row, fk_table), True

    return text, False


def _field_values_for_row(
    df: pd.DataFrame,
    row_pos: int,
    key: str,
    mapping: Mapping[str, str],
    defaults: Mapping[str, Any],
) -> Any:
    col = mapping.get(key)
    if col is not None and col in df.columns:
        val = df[col].iloc[row_pos]
        if _is_present(val):
            return val
    return defaults.get(key)


def _make_entity_resolver(cache: dict[str, list[dict[str, Any]]], lookups: LookupSource) -> EntityResolver:
    return EntityResolver(
        units=_get_pool(lookups, "Unit", cache),
        parameters=_get_pool(lookups, "Parameter", cache),
        sampling_points=_get_pool(lookups, "SamplingPoint", cache),
        equipment=_get_pool(lookups, "Equipment", cache),
        sites=_get_pool(lookups, "Site", cache),
        process_units=_get_pool(lookups, "ProcessUnit", cache),
        campaigns=_get_pool(lookups, "Campaign", cache),
        persons=_get_pool(lookups, "Person", cache),
    )


# ---------------------------------------------------------------------------
# Unresolved entity collector (#65)
# ---------------------------------------------------------------------------


def collect_unresolved_entities(
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    lookups: LookupSource,
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    target_kind: str = "lab",
    defaults: Mapping[str, Any] | None = None,
) -> list[UnresolvedEntity]:
    """Identify every missing vocabulary or org entity across mapped/default FK fields."""
    cat = catalogue_for(target_kind)
    defs = defaults or {}
    binds = bindings or {}
    cache: dict[str, list[dict[str, Any]]] = {}
    resolver = _make_entity_resolver(cache, lookups)

    results: list[UnresolvedEntity] = []
    for field_meta in cat.fields:
        if not field_meta.fk_table:
            continue
        col = mapping.get(field_meta.key)
        has_default = field_meta.key in defs and _is_present(defs[field_meta.key])
        if col is None and not has_default:
            continue

        pool = _get_pool(lookups, field_meta.fk_table, cache)
        missing_counts: Counter[str] = Counter()

        if col is not None and col in df.columns:
            raw_vals = df[col].tolist()
            if has_default:
                raw_vals = [v if _is_present(v) else defs[field_meta.key] for v in raw_vals]
        else:
            raw_vals = [defs[field_meta.key]] * max(len(df), 1)

        for raw in raw_vals:
            if not _is_present(raw):
                continue
            if field_meta.emits == "name":
                canonical, found = _resolve_name_value(raw, field_meta.key, field_meta.fk_table, pool, binds)
                if not found and canonical is not None:
                    missing_counts[canonical] += 1
            else:
                rid, missing_text = _resolve_id_value(raw, field_meta.key, field_meta.fk_table, pool, binds)
                if rid is None and missing_text is not None:
                    missing_counts[missing_text] += 1

        auto_creates = target_kind == "sensor" and field_meta.fk_table in _SENSOR_SERVER_CREATES
        for raw_text, count in sorted(missing_counts.items()):
            results.append(
                UnresolvedEntity(
                    field_key=field_meta.key,
                    fk_table=field_meta.fk_table,
                    raw_value=raw_text,
                    row_count=count,
                    suggestions=_suggest_entities(raw_text, field_meta.fk_table, pool, resolver),
                    inline_create_payload=_inline_create_template(field_meta.fk_table, raw_text),
                    server_auto_creates=auto_creates,
                )
            )
    return results


# ---------------------------------------------------------------------------
# 1. Lab Payload Builder
# ---------------------------------------------------------------------------


def build_lab_payloads(
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
) -> PayloadBuildResult:
    """Build canonical ``LabIngestRequest`` payload(s) with inline samples & measurements."""
    defs = dict(defaults or {})
    binds = dict(bindings or {})
    cache: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    warnings: list[str] = []

    unresolved = collect_unresolved_entities(
        df, mapping, lookups, binds, target_kind="lab", defaults=defs
    )
    if unresolved:
        for u in unresolved:
            errors.append(
                f"Unresolved {u.fk_table} '{u.raw_value}' in '{u.field_key}' ({u.row_count} row(s))."
            )
        return PayloadBuildResult(
            target_kind="lab",
            unresolved=unresolved,
            errors=errors,
            warnings=warnings,
            counts={"experiments": 0, "samples": 0, "measurements": 0},
        )

    def _res_fk(row_pos: int, key: str, table: str) -> int | None:
        raw = _field_values_for_row(df, row_pos, key, mapping, defs)
        rid, _ = _resolve_id_value(raw, key, table, _get_pool(lookups, table, cache), binds)
        return rid

    def _raw_label(row_pos: int, key: str) -> str | None:
        return _as_text(_field_values_for_row(df, row_pos, key, mapping, defs))

    # Batch-level fields
    exp_id = _as_int(defs.get("batch.experiment_id"))
    exp_name = _as_text(defs.get("batch.name"))
    exp_dt = _as_iso_utc(defs.get("batch.experiment_datetime"))
    if exp_id is None:
        if not exp_name:
            exp_name = _as_text(_field_values_for_row(df, 0, "batch.name", mapping, defs)) if len(df) else None
        if not exp_dt:
            exp_dt = _as_iso_utc(_field_values_for_row(df, 0, "batch.experiment_datetime", mapping, defs)) if len(df) else None
        if not exp_name:
            errors.append("Missing required 'batch.name' for new LabExperiment.")
        if not exp_dt:
            errors.append("Missing required 'batch.experiment_datetime' for new LabExperiment.")

    samples: list[dict[str, Any]] = []
    sample_index_by_key: dict[tuple[Any, ...], int] = {}
    measurements: list[dict[str, Any]] = []
    row_payloads: list[dict[str, Any]] = []
    row_positions: list[int] = []
    seen_collisions: dict[tuple[Any, ...], list[int]] = {}

    for pos in range(len(df)):
        val = _as_float(_field_values_for_row(df, pos, "measurement.value", mapping, defs))
        if val is None:
            continue

        start_iso = _as_iso_utc(_field_values_for_row(df, pos, "sample.sample_datetime_start", mapping, defs))
        if not start_iso:
            errors.append(f"Row {pos}: missing required 'sample.sample_datetime_start'.")
            continue

        param_id = _res_fk(pos, "measurement.parameter_id", "Parameter")
        unit_id = _res_fk(pos, "measurement.unit_id", "Unit")
        if param_id is None or unit_id is None:
            errors.append(f"Row {pos}: missing required parameter_id or unit_id.")
            continue

        sample_sp_id = _res_fk(pos, "sample.sampling_point_id", "SamplingPoint")
        meas_sp_id = _res_fk(pos, "measurement.sampling_point_id", "SamplingPoint")
        if meas_sp_id is None:
            meas_sp_id = sample_sp_id

        sample_kind_id = _res_fk(pos, "sample.sample_kind_id", "SampleKind")
        sample_rep = _as_int(_field_values_for_row(df, pos, "sample.replicate", mapping, defs)) or 1

        sample_dict: dict[str, Any] = {
            "sampling_point_id": sample_sp_id,
            "identifier": _as_text(_field_values_for_row(df, pos, "sample.identifier", mapping, defs)),
            "sampled_by_person_id": _res_fk(pos, "sample.sampled_by_person_id", "Person"),
            "campaign_id": _res_fk(pos, "sample.campaign_id", "Campaign"),
            "sample_datetime_start": start_iso,
            "sample_datetime_end": _as_iso_utc(
                _field_values_for_row(df, pos, "sample.sample_datetime_end", mapping, defs)
            ),
            "sample_collection_kind_id": _res_fk(pos, "sample.sample_collection_kind_id", "SampleCollectionKind"),
            "sample_kind_id": sample_kind_id,
            "sample_material_kind_id": _res_fk(pos, "sample.sample_material_kind_id", "SampleMaterialKind"),
            "sample_equipment_id": _res_fk(pos, "sample.sample_equipment_id", "Equipment"),
            "replicate": sample_rep,
            "description": _as_text(_field_values_for_row(df, pos, "sample.description", mapping, defs)),
        }
        s_key = (sample_sp_id, start_iso, sample_kind_id, sample_rep, sample_dict["identifier"])
        if s_key not in sample_index_by_key:
            sample_index_by_key[s_key] = len(samples)
            samples.append(sample_dict)
        s_idx = sample_index_by_key[s_key]

        lab_id = _res_fk(pos, "measurement.laboratory_id", "Laboratory")
        meas_rep = _as_int(_field_values_for_row(df, pos, "measurement.replicate", mapping, defs)) or 1
        param_lbl = _raw_label(pos, "measurement.parameter_id") or f"Param {param_id}"
        sp_lbl = _raw_label(pos, "measurement.sampling_point_id") or _raw_label(pos, "sample.sampling_point_id")
        lab_lbl = _raw_label(pos, "measurement.laboratory_id")
        series_name = f"{param_lbl} @ {sp_lbl}" if sp_lbl else param_lbl
        if lab_lbl:
            series_name = f"{series_name} ({lab_lbl})"

        meas_dict: dict[str, Any] = {
            "parameter_id": param_id,
            "sampling_point_id": meas_sp_id,
            "unit_id": unit_id,
            "value_kind_id": 1,
            "series_name": series_name,
            "laboratory_id": lab_id,
            "sample_index": s_idx,
            "value": val,
            "analyst_person_id": _res_fk(pos, "measurement.analyst_person_id", "Person"),
            "procedure_id": _res_fk(pos, "measurement.procedure_id", "Procedure"),
            "equipment_id": _res_fk(pos, "measurement.equipment_id", "Equipment"),
            "analysis_datetime": _as_iso_utc(
                _field_values_for_row(df, pos, "measurement.analysis_datetime", mapping, defs)
            ),
            "replicate": meas_rep,
            "quality_code_id": _res_fk(pos, "measurement.quality_code_id", "QualityCode"),
            "notes": _as_text(_field_values_for_row(df, pos, "measurement.notes", mapping, defs)),
        }

        coll_key = (s_key, param_id, meas_sp_id, lab_id, meas_rep)
        seen_collisions.setdefault(coll_key, []).append(pos)
        measurements.append(meas_dict)
        row_positions.append(pos)

        row_payloads.append(
            {
                "sample": sample_dict,
                "measurement": {k: v for k, v in meas_dict.items() if k != "sample_index"},
            }
        )

    for coll_rows in seen_collisions.values():
        if len(coll_rows) > 1:
            errors.append(
                f"Duplicate measurement collision across rows {coll_rows}: "
                "differentiate by replicate, sample, or laboratory."
            )

    if errors or not measurements:
        if not measurements and not errors:
            errors.append("No valid lab measurements could be built from input rows.")
        return PayloadBuildResult(
            target_kind="lab",
            errors=errors,
            warnings=warnings,
            counts={"experiments": 0, "samples": 0, "measurements": 0},
        )

    batch_payload: dict[str, Any] = {
        "experiment_id": exp_id,
        "name": exp_name,
        "experiment_datetime": exp_dt,
        "campaign_id": _res_fk(0, "batch.campaign_id", "Campaign") if len(df) else None,
        "description": _as_text(defs.get("batch.description")),
        "created_by_person_id": _res_fk(0, "batch.created_by_person_id", "Person") if len(df) else None,
        "samples": samples,
        "measurements": measurements,
    }

    try:
        validated = LabIngestRequest.model_validate(batch_payload)
        canonical = validated.model_dump(mode="json", exclude_none=True)
    except ValidationError as exc:
        errors.append(f"LabIngestRequest validation failed: {exc}")
        return PayloadBuildResult(
            target_kind="lab",
            errors=errors,
            warnings=warnings,
            counts={"experiments": 0, "samples": 0, "measurements": 0},
        )

    return PayloadBuildResult(
        target_kind="lab",
        payloads=[canonical],
        row_payloads=row_payloads,
        row_positions=row_positions,
        unresolved=[],
        errors=[],
        warnings=warnings,
        counts={
            "experiments": 1,
            "samples": len(samples),
            "measurements": len(measurements),
        },
    )


# ---------------------------------------------------------------------------
# 2. Sensor Payload Builder
# ---------------------------------------------------------------------------


def build_sensor_payloads(
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
) -> PayloadBuildResult:
    """Build canonical ``SensorIngestRequest`` or ``TaglessSensorIngestRequest`` payloads."""
    defs = dict(defaults or {})
    binds = dict(bindings or {})
    cache: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    warnings: list[str] = []

    unresolved = collect_unresolved_entities(
        df, mapping, lookups, binds, target_kind="sensor", defaults=defs
    )
    blocking = [u for u in unresolved if not u.server_auto_creates]
    for u in unresolved:
        if u.server_auto_creates:
            warnings.append(
                f"{u.fk_table} '{u.raw_value}' does not exist yet — server will auto-create it."
            )
        else:
            errors.append(
                f"Unresolved {u.fk_table} '{u.raw_value}' in '{u.field_key}' ({u.row_count} row(s))."
            )
    if blocking:
        return PayloadBuildResult(
            target_kind="sensor",
            unresolved=unresolved,
            errors=errors,
            warnings=warnings,
            counts={"channels": 0, "points": 0},
        )

    def _res_name(row_pos: int, key: str, table: str) -> str | None:
        raw = _field_values_for_row(df, row_pos, key, mapping, defs)
        name, _ = _resolve_name_value(raw, key, table, _get_pool(lookups, table, cache), binds)
        return name

    # Group rows by channel identity
    channel_buckets: dict[tuple[Any, ...], dict[str, Any]] = {}
    row_payloads: list[dict[str, Any]] = []
    row_positions: list[int] = []

    for pos in range(len(df)):
        ts_iso = _as_iso_utc(_field_values_for_row(df, pos, "point.timestamp", mapping, defs))
        val = _as_float(_field_values_for_row(df, pos, "point.value", mapping, defs))
        if ts_iso is None or val is None:
            continue

        das_name = _res_name(pos, "channel.das_name", "DataAcquisitionSystem")
        param_name = _res_name(pos, "channel.parameter_name", "Parameter")
        unit_name = _res_name(pos, "channel.unit_name", "Unit")
        iface_name = _res_name(pos, "channel.signal_interface_name", "SignalInterface")
        tag = _as_text(_field_values_for_row(df, pos, "channel.tag", mapping, defs))
        equip_name = _res_name(pos, "channel.equipment_name", "Equipment")
        ch_kind = _as_text(_field_values_for_row(df, pos, "channel.channel_kind", mapping, defs)) or "value"
        parent_tag = _as_text(_field_values_for_row(df, pos, "channel.parent_tag", mapping, defs))
        qcode = _as_int(_field_values_for_row(df, pos, "point.quality_code", mapping, defs))

        if not (das_name and param_name and unit_name and iface_name):
            errors.append(
                f"Row {pos}: missing required channel identity "
                "(das_name, parameter_name, unit_name, signal_interface_name)."
            )
            continue
        if bool(tag) == bool(equip_name):
            errors.append(
                f"Row {pos}: specify exactly one of channel.tag (tagged) or channel.equipment_name (tagless)."
            )
            continue

        endpoint = TAGGED_ENDPOINT if tag else TAGLESS_ENDPOINT
        bucket_key = (endpoint, das_name, iface_name, tag or equip_name, param_name, unit_name, ch_kind, parent_tag)
        if bucket_key not in channel_buckets:
            channel_buckets[bucket_key] = {
                "endpoint": endpoint,
                "das_name": das_name,
                "signal_interface_name": iface_name,
                "parameter_name": param_name,
                "unit_name": unit_name,
                "tag": tag,
                "equipment_name": equip_name,
                "channel_kind": ch_kind,
                "parent_tag": parent_tag,
                "values": [],
            }
        point = {"timestamp": ts_iso, "value": val, "quality_code": qcode}
        channel_buckets[bucket_key]["values"].append(point)
        row_positions.append(pos)
        row_payloads.append(
            {
                "endpoint": endpoint,
                "das_name": das_name,
                "signal_interface_name": iface_name,
                "tag": tag,
                "equipment_name": equip_name,
                "parameter_name": param_name,
                "unit_name": unit_name,
                **point,
            }
        )

    if errors or not channel_buckets:
        if not channel_buckets and not errors:
            errors.append("No valid sensor points could be built from input rows.")
        return PayloadBuildResult(
            target_kind="sensor",
            unresolved=unresolved,
            errors=errors,
            warnings=warnings,
            counts={"channels": 0, "points": 0},
        )

    payloads: list[dict[str, Any]] = []
    for bucket in channel_buckets.values():
        endpoint = bucket["endpoint"]
        if endpoint == TAGGED_ENDPOINT:
            raw_req = {
                "das_name": bucket["das_name"],
                "tag": bucket["tag"],
                "signal_interface_name": bucket["signal_interface_name"],
                "channel_kind": bucket["channel_kind"],
                "parent_tag": bucket["parent_tag"],
                "parameter_name": bucket["parameter_name"],
                "unit_name": bucket["unit_name"],
                "strict": False,
                "values": bucket["values"],
            }
            try:
                model = SensorIngestRequest.model_validate(raw_req)
            except ValidationError as exc:
                errors.append(f"SensorIngestRequest validation failed: {exc}")
                continue
        else:
            raw_req = {
                "das_name": bucket["das_name"],
                "equipment_name": bucket["equipment_name"],
                "parameter_name": bucket["parameter_name"],
                "unit_name": bucket["unit_name"],
                "signal_interface_name": bucket["signal_interface_name"],
                "strict": False,
                "values": bucket["values"],
            }
            try:
                model = TaglessSensorIngestRequest.model_validate(raw_req)
            except ValidationError as exc:
                errors.append(f"TaglessSensorIngestRequest validation failed: {exc}")
                continue

        payloads.append(
            {
                "endpoint": endpoint,
                "payload": model.model_dump(mode="json", exclude_none=True),
            }
        )

    return PayloadBuildResult(
        target_kind="sensor",
        payloads=payloads,
        row_payloads=row_payloads,
        row_positions=row_positions,
        unresolved=unresolved,
        errors=errors,
        warnings=warnings,
        counts={
            "channels": len(payloads),
            "points": len(row_payloads),
        },
    )


# ---------------------------------------------------------------------------
# 3. Event / Logbook Payload Builder
# ---------------------------------------------------------------------------

_ARC_KEY_TO_TABLE: dict[str, str] = {
    "channel_id": "Channel",
    "equipment_id": "Equipment",
    "signal_interface_id": "SignalInterface",
    "data_acquisition_system_id": "DataAcquisitionSystem",
    "sampling_point_id": "SamplingPoint",
    "process_unit_id": "ProcessUnit",
    "site_id": "Site",
    "campaign_id": "Campaign",
}


class _RowErrors:
    """Errors of single rows, named by the row number the user sees in the file."""

    def __init__(self, row_numbers: Sequence[int] | None) -> None:
        self._numbers = row_numbers
        self.messages: dict[int, str] = {}

    def number(self, pos: int) -> int:
        return self._numbers[pos] if self._numbers is not None else pos + 1

    def add(self, pos: int, message: str) -> None:
        self.messages[pos] = f"Row {self.number(pos)}: {message}"

    def add_invalid(self, pos: int, exc: ValidationError) -> None:
        self.add(pos, "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors()))


def _ignored_warning(count: int, what: str) -> list[str]:
    return [f"{count} row(s) without {what} are ignored."] if count else []


def build_event_payloads(
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
    row_numbers: Sequence[int] | None = None,
) -> PayloadBuildResult:
    """Build canonical ``EventIn`` payloads resolving the 8-way exclusive-arc target.

    A target named on the row wins over a default one. An entry without an end is a
    moment unless the row says otherwise. A row with a person, end or note but no
    date is an error; one with none of them is ignored.
    """
    defs = dict(defaults or {})
    binds = dict(bindings or {})
    cache: dict[str, list[dict[str, Any]]] = {}
    resolver = _make_entity_resolver(cache, lookups)
    errors: list[str] = []
    warnings: list[str] = []

    unresolved = collect_unresolved_entities(
        df, mapping, lookups, binds, target_kind="event", defaults=defs
    )
    if unresolved:
        for u in unresolved:
            errors.append(
                f"Unresolved {u.fk_table} '{u.raw_value}' in '{u.field_key}' ({u.row_count} row(s))."
            )
        return PayloadBuildResult(
            target_kind="event",
            unresolved=unresolved,
            errors=errors,
            warnings=warnings,
            counts={"events": 0},
        )

    def _res_fk(row_pos: int, key: str, table: str) -> int | None:
        raw = _field_values_for_row(df, row_pos, key, mapping, defs)
        rid, _ = _resolve_id_value(raw, key, table, _get_pool(lookups, table, cache), binds)
        return rid

    payloads: list[dict[str, Any]] = []
    row_positions: list[int] = []
    row_errors = _RowErrors(row_numbers)
    first_with: dict[tuple[Any, ...], tuple[int, dict[str, Any]]] = {}
    ignored = 0

    for pos in range(len(df)):

        def value(key: str, row_pos: int = pos) -> Any:
            return _field_values_for_row(df, row_pos, f"event.{key}", mapping, defs)

        def on_row(key: str, row_pos: int = pos) -> bool:
            return _is_present(_field_values_for_row(df, row_pos, f"event.{key}", mapping, {}))

        start_iso = _as_iso_utc(value("start_datetime"))
        if not start_iso:
            if any(on_row(key) for key in ("start_datetime", "end_datetime", "performed_by_person_id", "notes")):
                row_errors.add(pos, "no readable date.")
            else:
                ignored += 1
            continue
        event_kind_id = _res_fk(pos, "event.event_kind_id", "EventKind")
        if event_kind_id is None:
            row_errors.add(pos, "no kind of event.")
            continue

        end_iso = _as_iso_utc(value("end_datetime"))
        if end_iso is None and on_row("end_datetime"):
            row_errors.add(pos, "the end date could not be read.")
            continue

        named_on_row = [arc for arc in _ARC_KEY_TO_TABLE if on_row(arc)]
        arc_values: dict[str, int] = {}
        for arc_field in named_on_row or _ARC_KEY_TO_TABLE:
            rid = _res_fk(pos, f"event.{arc_field}", _ARC_KEY_TO_TABLE[arc_field])
            if rid is not None:
                arc_values[arc_field] = rid

        # Optional free-text target resolution via EntityResolver.resolve_target
        if not arc_values and "event.target_text" in mapping:
            target_text = _as_text(value("target_text"))
            if target_text:
                hit = resolver.resolve_target(target_text)
                if hit and hit.get("entity_id") is not None:
                    arc_values[hit["arc_field"]] = int(hit["entity_id"])

        if len(arc_values) != 1:
            row_errors.add(
                pos,
                "names more than one target." if arc_values else "no target (equipment, sampling point, site...).",
            )
            continue

        raw_event: dict[str, Any] = {
            "event_kind_id": event_kind_id,
            "is_instantaneous": _as_bool(value("is_instantaneous"), default=end_iso is None),
            "start_datetime": start_iso,
            "end_datetime": end_iso,
            "performed_by_person_id": _res_fk(pos, "event.performed_by_person_id", "Person"),
            "notes": _as_text(value("notes")),
            **arc_values,
        }

        try:
            canonical = EventIn.model_validate(raw_event).model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            row_errors.add_invalid(pos, exc)
            continue

        identity = (event_kind_id, *arc_values.items(), start_iso)
        first = first_with.setdefault(identity, (pos, canonical))
        if first[0] != pos:
            number = row_errors.number(first[0])
            if first[1] == canonical:
                warnings.append(f"Row {row_errors.number(pos)} repeats row {number}; it is recorded once.")
            else:
                row_errors.add(
                    pos, f"same kind, target and start as row {number}; give it another time or combine the two."
                )
            continue

        payloads.append(canonical)
        row_positions.append(pos)

    return PayloadBuildResult(
        target_kind="event",
        payloads=payloads,
        row_payloads=list(payloads),
        unresolved=[],
        errors=[*errors, *row_errors.messages.values()],
        warnings=[*warnings, *_ignored_warning(ignored, "a date, person or note")],
        counts={"events": len(payloads)},
        row_positions=row_positions,
        row_errors=row_errors.messages,
        ignored_rows=ignored,
    )


# ---------------------------------------------------------------------------
# 4. Sensor Calibration Worksheet Payload Builder
# ---------------------------------------------------------------------------


def build_calibration_payloads(
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
    row_numbers: Sequence[int] | None = None,
) -> PayloadBuildResult:
    """Build canonical calibration ``EventRecordIn`` bundles + QA drift/limit flags."""
    defs = dict(defaults or {})
    binds = dict(bindings or {})
    cache: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    warnings: list[str] = []

    unresolved = collect_unresolved_entities(
        df, mapping, lookups, binds, target_kind="calibration", defaults=defs
    )
    if unresolved:
        for u in unresolved:
            errors.append(
                f"Unresolved {u.fk_table} '{u.raw_value}' in '{u.field_key}' ({u.row_count} row(s))."
            )
        return PayloadBuildResult(
            target_kind="calibration",
            unresolved=unresolved,
            errors=errors,
            warnings=warnings,
            counts={"events": 0, "readings": 0, "out_of_limits": 0},
        )

    def _res_fk(row_pos: int, key: str, table: str) -> int | None:
        raw = _field_values_for_row(df, row_pos, key, mapping, defs)
        rid, _ = _resolve_id_value(raw, key, table, _get_pool(lookups, table, cache), binds)
        return rid

    # Group readings belonging to the same calibration event
    event_buckets: dict[tuple[Any, ...], dict[str, Any]] = {}
    row_payloads: list[dict[str, Any]] = []
    row_positions: list[int] = []
    row_errors = _RowErrors(row_numbers)
    ignored = 0
    out_of_limits_count = 0

    for pos in range(len(df)):
        start_iso = _as_iso_utc(_field_values_for_row(df, pos, "event.start_datetime", mapping, defs))
        as_found = _as_float(_field_values_for_row(df, pos, "reading.as_found_value", mapping, defs))
        if start_iso is None or as_found is None:

            def on_row(key: str, row_pos: int = pos) -> bool:
                return _is_present(_field_values_for_row(df, row_pos, key, mapping, {}))

            if as_found is None and on_row("reading.as_found_value"):
                row_errors.add(pos, "the value read before calibration is not a number.")
            elif as_found is not None or on_row("reading.as_left_value"):
                row_errors.add(
                    pos, "no readable date." if start_iso is None else "no value read before calibration."
                )
            else:
                ignored += 1
            continue

        event_kind_id = _res_fk(pos, "event.event_kind_id", "EventKind")
        channel_id = _res_fk(pos, "reading.channel_id", "Channel")
        equipment_id = _res_fk(pos, "event.equipment_id", "Equipment")
        event_channel_id = _res_fk(pos, "event.channel_id", "Channel")

        if event_kind_id is None:
            row_errors.add(pos, "no kind of event.")
            continue
        if channel_id is None:
            row_errors.add(pos, "no channel.")
            continue

        # Event exclusive-arc target: prefer equipment_id if set, else channel_id
        event_arc: dict[str, int] = {}
        if equipment_id is not None:
            event_arc["equipment_id"] = equipment_id
            arc_key = ("equipment_id", equipment_id)
        else:
            target_ch = event_channel_id if event_channel_id is not None else channel_id
            event_arc["channel_id"] = target_ch
            arc_key = ("channel_id", target_ch)

        end_iso = _as_iso_utc(_field_values_for_row(df, pos, "event.end_datetime", mapping, defs))
        performed_by = _res_fk(pos, "event.performed_by_person_id", "Person")
        notes = _as_text(_field_values_for_row(df, pos, "event.notes", mapping, defs))

        as_left = _as_float(_field_values_for_row(df, pos, "reading.as_left_value", mapping, defs))
        raw_sig = _as_float(_field_values_for_row(df, pos, "reading.raw_signal", mapping, defs))
        raw_sig_unit = _res_fk(pos, "reading.raw_signal_unit_id", "Unit")
        ref_obs_id = _as_int(_field_values_for_row(df, pos, "reading.reference_observation_id", mapping, defs))

        # Optional inline ReferenceIn
        ref_val = _as_float(_field_values_for_row(df, pos, "reference.value", mapping, defs))
        ref_dict: dict[str, Any] | None = None
        if ref_val is not None:
            ref_raw = {
                "parameter_id": _res_fk(pos, "reference.parameter_id", "Parameter"),
                "unit_id": _res_fk(pos, "reference.unit_id", "Unit"),
                "value": ref_val,
                "lot": _as_text(_field_values_for_row(df, pos, "reference.lot", mapping, defs)),
                "certificate_date": _as_iso_utc(
                    _field_values_for_row(df, pos, "reference.certificate_date", mapping, defs)
                ),
                "sampling_point_id": _res_fk(pos, "reference.sampling_point_id", "SamplingPoint"),
                "equipment_id": _res_fk(pos, "reference.equipment_id", "Equipment"),
                "laboratory_id": _res_fk(pos, "reference.laboratory_id", "Laboratory"),
            }
            try:
                ref_model = ReferenceIn.model_validate(ref_raw)
                ref_dict = ref_model.model_dump(mode="json", exclude_none=True)
            except ValidationError as exc:
                row_errors.add_invalid(pos, exc)
                continue

        reading_raw: dict[str, Any] = {
            "channel_id": channel_id,
            "reference_observation_id": ref_obs_id,
            "reference": ref_dict,
            "as_found_value": as_found,
            "as_left_value": as_left,
            "raw_signal": raw_sig,
            "raw_signal_unit_id": raw_sig_unit,
        }
        try:
            reading_model = CalibrationReadingIn.model_validate(reading_raw)
            reading_canonical = reading_model.model_dump(mode="json", exclude_none=True)
        except ValidationError as exc:
            row_errors.add_invalid(pos, exc)
            continue

        # Compute worksheet QA drift % and limit flags
        drift_pct = _as_float(_field_values_for_row(df, pos, "qa.drift_pct", mapping, defs))
        if drift_pct is None and as_left is not None and as_found != 0.0:
            drift_pct = (as_left - as_found) / as_found * 100.0
        upper_lim = _as_float(_field_values_for_row(df, pos, "qa.upper_limit", mapping, defs))
        lower_lim = _as_float(_field_values_for_row(df, pos, "qa.lower_limit", mapping, defs))
        out_of_limits = False
        if drift_pct is not None:
            if upper_lim is not None and drift_pct > upper_lim:
                out_of_limits = True
            if lower_lim is not None and drift_pct < lower_lim:
                out_of_limits = True
        if out_of_limits:
            out_of_limits_count += 1
            warnings.append(
                f"Row {row_errors.number(pos)}: drift {drift_pct:.2f}% exceeds limits [{lower_lim}, {upper_lim}]."
            )

        qa_entry = {
            "channel_id": channel_id,
            "drift_pct": round(drift_pct, 6) if drift_pct is not None else None,
            "upper_limit": upper_lim,
            "lower_limit": lower_lim,
            "out_of_limits": out_of_limits,
        }

        ev_key = (event_kind_id, arc_key, start_iso)
        if ev_key not in event_buckets:
            ev_raw = {
                "event_kind_id": event_kind_id,
                "is_instantaneous": False,
                "start_datetime": start_iso,
                "end_datetime": end_iso,
                "performed_by_person_id": performed_by,
                "notes": notes,
                **event_arc,
            }
            try:
                ev_model = EventIn.model_validate(ev_raw)
            except ValidationError as exc:
                row_errors.add_invalid(pos, exc)
                continue
            event_buckets[ev_key] = {
                "event": ev_model.model_dump(mode="json", exclude_none=True),
                "readings": [],
                "qa": [],
            }

        event_buckets[ev_key]["readings"].append(reading_canonical)
        event_buckets[ev_key]["qa"].append(qa_entry)
        row_positions.append(pos)

        row_payloads.append(
            {
                "event": event_buckets[ev_key]["event"],
                "reading": reading_canonical,
                "qa": qa_entry,
            }
        )

    payloads: list[dict[str, Any]] = []
    for bucket in event_buckets.values():
        try:
            rec = EventRecordIn.model_validate(
                {"event": bucket["event"], "readings": bucket["readings"], "curves": []}
            )
            bundle = rec.model_dump(mode="json", exclude_none=True)
            bundle["qa"] = bucket["qa"]
            payloads.append(bundle)
        except ValidationError as exc:
            errors.append(f"EventRecordIn validation failed: {exc}")

    return PayloadBuildResult(
        target_kind="calibration",
        payloads=payloads,
        row_payloads=row_payloads,
        unresolved=[],
        errors=[*errors, *row_errors.messages.values()],
        warnings=[*warnings, *_ignored_warning(ignored, "a reading")],
        row_positions=row_positions,
        row_errors=row_errors.messages,
        ignored_rows=ignored,
        counts={
            "events": len(payloads),
            "readings": len(row_payloads),
            "out_of_limits": out_of_limits_count,
        },
    )


def build_payloads_for(
    target_kind: str,
    df: pd.DataFrame,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
    row_numbers: Sequence[int] | None = None,
) -> PayloadBuildResult:
    """Dispatch to the domain payload builder for ``lab``, ``sensor``, ``event``, or ``calibration``."""
    if target_kind == "lab":
        return build_lab_payloads(df, mapping, bindings=bindings, defaults=defaults, lookups=lookups)
    if target_kind == "sensor":
        return build_sensor_payloads(df, mapping, bindings=bindings, defaults=defaults, lookups=lookups)
    if target_kind == "event":
        return build_event_payloads(
            df, mapping, bindings=bindings, defaults=defaults, lookups=lookups, row_numbers=row_numbers
        )
    if target_kind == "calibration":
        return build_calibration_payloads(
            df, mapping, bindings=bindings, defaults=defaults, lookups=lookups, row_numbers=row_numbers
        )
    raise ValueError(
        f"Unknown target_kind {target_kind!r}; expected one of 'lab', 'sensor', 'event', 'calibration'."
    )
