"""Deterministic row fingerprinting, Drop-to-Sync diff, Multi-Tab Sweep, and Live Sheet Append.

Guarantees:
- Canonical JSON SHA-256 identity & content hashing so re-dropping an unchanged
  file classifies 100% of rows as ``Unchanged`` (0 ``New``, 0 duplicates).
- Modifying 1 cell flips exactly that row to ``Changed`` while leaving all
  other rows ``Unchanged``.
- Live Sheet Append executes the exact same DAG + payload builder + sync diff
  pipeline as Drop-to-Sync, producing byte-identical canonical JSON payloads.

Pure: zero Streamlit imports, zero database imports.
"""

from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import io
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, Field

from app.components.import_engine.builders import (
    EVENT_ARC_FIELDS,
    LookupSource,
    PayloadBuildResult,
    build_payloads_for,
)
from app.components.import_engine.dag import (
    DagResult,
    StepAccounting,
    StepSpec,
    load_raw_grids,
    run_dag,
)


# ---------------------------------------------------------------------------
# Canonical JSON & SHA-256 Fingerprinting
# ---------------------------------------------------------------------------


def _normalize_for_json(obj: Any) -> Any:
    """Recursively normalize Python / pandas / numpy values for deterministic JSON."""
    if obj is None:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (int,)):
        return obj
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        # Normalize -0.0 -> 0.0 and avoid float repr drift
        return 0.0 if obj == 0.0 else round(obj, 12)
    if isinstance(obj, (pd.Timestamp, dt.datetime)):
        if isinstance(obj, pd.Timestamp) and pd.isna(obj):
            return None
        ts = pd.Timestamp(obj)
        if ts.tzinfo is None:
            ts = ts.tz_localize(dt.timezone.utc)
        else:
            ts = ts.tz_convert(dt.timezone.utc)
        return ts.to_pydatetime().isoformat()
    if isinstance(obj, dt.date):
        return obj.isoformat()
    if hasattr(obj, "item"):
        return _normalize_for_json(obj.item())
    if isinstance(obj, Mapping):
        return {str(k): _normalize_for_json(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_normalize_for_json(v) for v in obj]
    return obj


def canonical_json(obj: Any) -> str:
    """Serialize ``obj`` to deterministic, compact canonical JSON."""
    normalized = _normalize_for_json(obj)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _extract_event_arc(ev: Mapping[str, Any]) -> tuple[str | None, Any]:
    for arc in EVENT_ARC_FIELDS:
        if ev.get(arc) is not None:
            return arc, ev[arc]
    return None, None


def _identity_key_dict(target_kind: str, row_payload: Mapping[str, Any]) -> dict[str, Any]:
    """Extract the domain natural identity key matching the DB unique constraint."""
    if target_kind == "lab":
        sample = row_payload.get("sample", row_payload)
        meas = row_payload.get("measurement", row_payload)
        return {
            "kind": "lab",
            "sampling_point_id": sample.get("sampling_point_id"),
            "sample_datetime_start": sample.get("sample_datetime_start"),
            "sample_kind_id": sample.get("sample_kind_id"),
            "sample_replicate": sample.get("replicate", 1),
            "sample_identifier": sample.get("identifier"),
            "parameter_id": meas.get("parameter_id"),
            "measurement_sampling_point_id": meas.get("sampling_point_id"),
            "laboratory_id": meas.get("laboratory_id"),
            "measurement_replicate": meas.get("replicate", 1),
        }
    if target_kind == "sensor":
        return {
            "kind": "sensor",
            "endpoint": row_payload.get("endpoint"),
            "das_name": row_payload.get("das_name"),
            "signal_interface_name": row_payload.get("signal_interface_name"),
            "tag": row_payload.get("tag"),
            "equipment_name": row_payload.get("equipment_name"),
            "parameter_name": row_payload.get("parameter_name"),
            "unit_name": row_payload.get("unit_name"),
            "timestamp": row_payload.get("timestamp"),
        }
    if target_kind == "event":
        arc_field, arc_id = _extract_event_arc(row_payload)
        return {
            "kind": "event",
            "event_kind_id": row_payload.get("event_kind_id"),
            "arc_field": arc_field,
            "arc_id": arc_id,
            "start_datetime": row_payload.get("start_datetime"),
        }
    if target_kind == "calibration":
        ev = row_payload.get("event", row_payload)
        reading = row_payload.get("reading", row_payload)
        arc_field, arc_id = _extract_event_arc(ev)
        ref = reading.get("reference") if isinstance(reading, Mapping) else None
        ref_key = (
            reading.get("reference_observation_id")
            if isinstance(reading, Mapping) and reading.get("reference_observation_id") is not None
            else (
                {"lot": ref.get("lot"), "sampling_point_id": ref.get("sampling_point_id"), "value": ref.get("value")}
                if isinstance(ref, Mapping)
                else None
            )
        )
        return {
            "kind": "calibration",
            "event_kind_id": ev.get("event_kind_id"),
            "arc_field": arc_field,
            "arc_id": arc_id,
            "start_datetime": ev.get("start_datetime"),
            "channel_id": reading.get("channel_id") if isinstance(reading, Mapping) else None,
            "reference_key": ref_key,
        }
    raise ValueError(
        f"Unknown target_kind {target_kind!r}; expected 'lab', 'sensor', 'event', or 'calibration'."
    )


def fingerprint_payload_row(target_kind: str, row_payload: Mapping[str, Any]) -> tuple[str, str]:
    """Compute deterministic ``(identity_hash, content_hash)`` via canonical JSON SHA-256."""
    id_key = _identity_key_dict(target_kind, row_payload)
    identity_hash = _sha256_hex(canonical_json(id_key))
    content_hash = _sha256_hex(canonical_json(row_payload))
    return identity_hash, content_hash


# ---------------------------------------------------------------------------
# Drop-to-Sync Diff
# ---------------------------------------------------------------------------


class SyncRowDiff(BaseModel):
    """Sync classification for one logical payload row."""

    row_index: int
    status: Literal["New", "Unchanged", "Changed"]
    identity_hash: str
    content_hash: str
    previous_content_hash: str | None = None
    payload: dict[str, Any]


class SyncDiffResult(BaseModel):
    """Full Drop-to-Sync diff against a previously committed fingerprint ledger."""

    new_rows: list[SyncRowDiff] = Field(default_factory=list)
    unchanged_rows: list[SyncRowDiff] = Field(default_factory=list)
    changed_rows: list[SyncRowDiff] = Field(default_factory=list)
    ledger_updates: dict[str, str] = Field(default_factory=dict)
    counts: dict[str, int] = Field(default_factory=dict)


def diff_against_committed(
    rows: Sequence[Mapping[str, Any]],
    committed_ledger: Mapping[str, str],
    *,
    target_kind: str = "lab",
) -> SyncDiffResult:
    """Classify each payload row deterministically as ``New``, ``Unchanged``, or ``Changed``."""
    new_rows: list[SyncRowDiff] = []
    unchanged_rows: list[SyncRowDiff] = []
    changed_rows: list[SyncRowDiff] = []
    ledger_updates: dict[str, str] = dict(committed_ledger)

    for idx, row in enumerate(rows):
        id_hash, content_hash = fingerprint_payload_row(target_kind, row)
        prev = committed_ledger.get(id_hash)
        payload_copy = dict(row)
        if prev is None:
            item = SyncRowDiff(
                row_index=idx,
                status="New",
                identity_hash=id_hash,
                content_hash=content_hash,
                previous_content_hash=None,
                payload=payload_copy,
            )
            new_rows.append(item)
        elif prev == content_hash:
            item = SyncRowDiff(
                row_index=idx,
                status="Unchanged",
                identity_hash=id_hash,
                content_hash=content_hash,
                previous_content_hash=prev,
                payload=payload_copy,
            )
            unchanged_rows.append(item)
        else:
            item = SyncRowDiff(
                row_index=idx,
                status="Changed",
                identity_hash=id_hash,
                content_hash=content_hash,
                previous_content_hash=prev,
                payload=payload_copy,
            )
            changed_rows.append(item)
        ledger_updates[id_hash] = content_hash

    return SyncDiffResult(
        new_rows=new_rows,
        unchanged_rows=unchanged_rows,
        changed_rows=changed_rows,
        ledger_updates=ledger_updates,
        counts={
            "New": len(new_rows),
            "Unchanged": len(unchanged_rows),
            "Changed": len(changed_rows),
            "Total": len(rows),
        },
    )


# ---------------------------------------------------------------------------
# Multi-Tab Sweep
# ---------------------------------------------------------------------------


@dataclass
class TabSweepOutcome:
    """Per-sheet DAG and payload build results from a multi-tab sweep."""

    sheet_name: str
    dag_result: DagResult
    build_result: PayloadBuildResult


@dataclass
class MultiTabSweepResult:
    """Combined outcome of applying one recipe across all matching workbook tabs."""

    matched_sheets: list[str]
    per_tab: dict[str, TabSweepOutcome]
    combined_df: pd.DataFrame
    combined_accounting: list[StepAccounting]
    payloads: list[dict[str, Any]]
    row_payloads: list[dict[str, Any]]
    errors: list[str]
    warnings: list[str]
    sync_diff: SyncDiffResult | None = None
    counts: dict[str, int] = field(default_factory=dict)
    skipped_sheets: dict[str, str] = field(default_factory=dict)  # sheet -> why the recipe does not fit it


def missing_mapped_columns(mapping: Mapping[str, Any], df: pd.DataFrame) -> list[str]:
    """Mapped columns that ``df`` does not have."""
    return sorted({c for c in mapping.values() if isinstance(c, str) and c not in df.columns})


def _match_sheets(
    available: Sequence[str],
    sheet_names: Sequence[str] | None,
    sheet_pattern: str | None,
) -> list[str]:
    if sheet_names is not None:
        wanted = set(sheet_names)
        return [s for s in available if s in wanted]
    if sheet_pattern is None:
        return list(available)
    if sheet_pattern.startswith("re:"):
        rx = re.compile(sheet_pattern[3:])
        return [s for s in available if rx.search(s)]
    # Glob match first; if pattern contains regex metacharacters like '|' or '^' or '$' fall back to regex
    if any(ch in sheet_pattern for ch in ("|", "^", "$", "(", ")")):
        rx = re.compile(sheet_pattern)
        return [s for s in available if rx.search(s)]
    return [s for s in available if fnmatch.fnmatchcase(s, sheet_pattern)]


def run_multitab_sweep(
    workbook_or_grids: Path | str | bytes | io.BytesIO | Mapping[str, pd.DataFrame],
    *,
    steps: Sequence[StepSpec | Mapping[str, Any]],
    target_kind: str,
    mapping: Mapping[str, str],
    sheet_pattern: str | None = None,
    sheet_names: Sequence[str] | None = None,
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
    source_edits_by_sheet: Mapping[str, Mapping[tuple[int, int, str], Any]] | None = None,
    committed_ledger: Mapping[str, str] | None = None,
    file_name: str | None = None,
    context: Mapping[str, Any] | None = None,
    sheet_name_column: str | None = "sheet_name",
) -> MultiTabSweepResult:
    """Apply one saved recipe across all matching tabs of a workbook.

    Injects ``sheet_name`` into the DAG context (and adds ``sheet_name_column``
    automatically if not already created by an ``add_virtual`` step). A sheet
    without the columns the recipe uses is skipped and named in ``skipped_sheets``.
    """
    if isinstance(workbook_or_grids, Mapping):
        grids = dict(workbook_or_grids)
        resolved_file_name = file_name or ""
    else:
        resolved_file_name = file_name or (
            Path(workbook_or_grids).name if isinstance(workbook_or_grids, (Path, str)) else ""
        )
        grids = load_raw_grids(workbook_or_grids, filename=resolved_file_name or None)

    matched = _match_sheets(list(grids.keys()), sheet_names, sheet_pattern)
    per_tab: dict[str, TabSweepOutcome] = {}
    dfs: list[pd.DataFrame] = []
    combined_acc: list[StepAccounting] = []
    all_payloads: list[dict[str, Any]] = []
    all_row_payloads: list[dict[str, Any]] = []
    all_errors: list[str] = []
    all_warnings: list[str] = []

    edits_map = source_edits_by_sheet or {}
    skipped: dict[str, str] = {}
    base_ctx = dict(context or {})
    if resolved_file_name:
        base_ctx.setdefault("file_name", resolved_file_name)

    for sheet in matched:
        tab_ctx = {**base_ctx, "sheet_name": sheet}
        try:
            dag_res = run_dag(grids[sheet], steps, context=tab_ctx, source_edits=edits_map.get(sheet))
        except (KeyError, IndexError) as exc:
            skipped[sheet] = str(exc.args[0]) if exc.args else str(exc)
            continue
        df_tab = dag_res.df
        if sheet_name_column and sheet_name_column not in df_tab.columns:
            df_tab = df_tab.copy()
            df_tab[sheet_name_column] = sheet
            dag_res.df = df_tab
        if missing := missing_mapped_columns(mapping, df_tab):
            skipped[sheet] = f"no column {', '.join(map(repr, missing))}"
            continue

        build_res = build_payloads_for(
            target_kind,
            df_tab,
            mapping,
            bindings=bindings,
            defaults=defaults,
            lookups=lookups,
            row_numbers=[row for row, _ in dag_res.origins],
        )
        per_tab[sheet] = TabSweepOutcome(sheet_name=sheet, dag_result=dag_res, build_result=build_res)
        dfs.append(df_tab)
        combined_acc.extend(dag_res.accounting)
        all_payloads.extend(build_res.payloads)
        all_row_payloads.extend(build_res.row_payloads)
        all_errors.extend(f"[{sheet}] {err}" for err in build_res.errors)
        all_warnings.extend(f"[{sheet}] {w}" for w in build_res.warnings)

    combined_df = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
    sync_diff = (
        diff_against_committed(all_row_payloads, committed_ledger, target_kind=target_kind)
        if committed_ledger is not None
        else None
    )

    return MultiTabSweepResult(
        matched_sheets=list(per_tab),
        per_tab=per_tab,
        combined_df=combined_df,
        combined_accounting=combined_acc,
        payloads=all_payloads,
        row_payloads=all_row_payloads,
        errors=all_errors,
        warnings=all_warnings,
        sync_diff=sync_diff,
        counts={
            "tabs": len(per_tab),
            "rows": len(combined_df),
            "payloads": len(all_payloads),
            "row_payloads": len(all_row_payloads),
        },
        skipped_sheets=skipped,
    )


# ---------------------------------------------------------------------------
# Live Sheet Append
# ---------------------------------------------------------------------------


@dataclass
class LiveSheetAppendResult:
    """Result of running user-entered Live Sheet rows through the exact same DAG + builder + diff."""

    dag_result: DagResult
    build_result: PayloadBuildResult
    sync_diff: SyncDiffResult


def prepare_live_sheet_append(
    rows: pd.DataFrame | Sequence[Mapping[str, Any]],
    *,
    steps: Sequence[StepSpec | Mapping[str, Any]] = (),
    target_kind: str,
    mapping: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]] | None = None,
    defaults: Mapping[str, Any] | None = None,
    lookups: LookupSource = None,
    committed_ledger: Mapping[str, str] | None = None,
    context: Mapping[str, Any] | None = None,
) -> LiveSheetAppendResult:
    """Execute Live Sheet rows through the identical DAG + builder + diff pipeline as file drop."""
    df_in = rows.copy() if isinstance(rows, pd.DataFrame) else pd.DataFrame(list(rows))
    dag_res = run_dag(df_in, steps, context=context)
    build_res = build_payloads_for(
        target_kind,
        dag_res.df,
        mapping,
        bindings=bindings,
        defaults=defaults,
        lookups=lookups,
        row_numbers=[row for row, _ in dag_res.origins],
    )
    sync_diff = diff_against_committed(
        build_res.row_payloads,
        committed_ledger or {},
        target_kind=target_kind,
    )
    return LiveSheetAppendResult(
        dag_result=dag_res,
        build_result=build_res,
        sync_diff=sync_diff,
    )
