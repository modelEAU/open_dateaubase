"""Pure builder for the Data Explorer zip export.

Turns a list of already-fetched stream entries into a single zip: one CSV per
stream (UTC timestamps, value, annotation + equipment-event overlay columns),
a paired metadata YAML (pedigree + processing provenance), and a top-level
``manifest.yaml`` with query context, software/schema versions, and per-file
SHA-256 checksums. Image streams additionally embed their files under
``images/<basename>/``.

No Streamlit, no API calls — all I/O happens in explore.py, which assembles the
entries and calls build_export_zip. That keeps every non-trivial rule (overlay
matching, CSV shaping, filename safety, provenance formatting, manifest hashing)
unit-testable in isolation.

Entry contract (one dict per active stream)::

    {
        "filename":    "CH-5_TSS",           # base name; sanitized here
        "stream_id":   5,                    # Stream_ID (optional if in pedigree)
        "stream_kind": "sensor",             # "sensor" | "lab"
        "value_kind":  1,                    # VALUE_TYPE_* (explore_data)
        "data":        {"parameter": str, "unit": str, "data": [ {timestamp, ...} ]},
        "annotations": [ {kind, note, start, end} ],   # normalized, UTC strings
        "events":      [ {kind, note, start, end} ],   # normalized, UTC strings
        "pedigree":    { ... },              # /lineage/streams/{id}/pedigree
        "provenance":  { ... },              # /lineage/streams/{id}/provenance
        "images":      { observation_id: bytes },   # image streams only
    }

Use overlay_from_annotation / overlay_from_event to normalize raw API dicts into
the {kind, note, start, end} overlay shape.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import io
import json
import re
import zipfile
from datetime import datetime, timezone

import yaml

from app.components.explore_data import VALUE_TYPE_IMAGE
from open_dateaubase.schema_dictionary import load_schema_version


def _to_utc_naive(ts) -> datetime | None:
    """Parse an ISO timestamp to a naive-UTC datetime for safe comparison."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _covers(item: dict, ts_dt: datetime | None) -> bool:
    """True if a {start, end} overlay item covers the given timestamp.

    end=None means a point annotation: matches only the exact start timestamp
    (avoids an open-ended range silently tagging every later row)."""
    if ts_dt is None:
        return False
    start = _to_utc_naive(item.get("start"))
    if start is None:
        return False
    end = _to_utc_naive(item.get("end"))
    if end is None:
        return ts_dt == start
    return start <= ts_dt <= end


def _segment_covers(seg: dict, ts_dt: datetime | None) -> bool:
    """True if a deployment segment was active at the timestamp.

    A segment with both bounds null is a fixed/unbounded context (a lab series'
    inherent sampling point + campaign) and covers every row. valid_to null is an
    open-ended deployment (still active), covering everything from valid_from on."""
    start = _to_utc_naive(seg.get("valid_from"))
    end = _to_utc_naive(seg.get("valid_to"))
    if start is None and end is None:
        return True
    if ts_dt is None:
        return False
    if start is not None and ts_dt < start:
        return False
    if end is not None and ts_dt > end:
        return False
    return True


def _segment_columns(ts, deployments: list[dict]) -> dict:
    """Resolve the sampling location + campaign active at a row's timestamp from
    the deployment timeline (the time-bound pedigree)."""
    ts_dt = _to_utc_naive(ts)
    hits = [d for d in deployments if _segment_covers(d, ts_dt)]

    def _name(seg: dict, key: str) -> str | None:
        obj = seg.get(key)
        return obj.get("name") if isinstance(obj, dict) else None

    return {
        "sampling_location": "; ".join(
            dict.fromkeys(n for s in hits if (n := _name(s, "sampling_location")))
        ),
        "campaign": "; ".join(
            dict.fromkeys(n for s in hits if (n := _name(s, "campaign")))
        ),
    }


def _overlay_columns(ts, annotations: list[dict], events: list[dict]) -> dict:
    ts_dt = _to_utc_naive(ts)
    a_hits = [a for a in annotations if _covers(a, ts_dt)]
    e_hits = [e for e in events if _covers(e, ts_dt)]
    return {
        "annotation_kind": "; ".join(a["kind"] for a in a_hits if a.get("kind")),
        "annotation_note": "; ".join(a["note"] for a in a_hits if a.get("note")),
        "event_kind": "; ".join(e["kind"] for e in e_hits if e.get("kind")),
        "event_note": "; ".join(e["note"] for e in e_hits if e.get("note")),
    }


def overlay_from_annotation(ann: dict) -> dict:
    """Normalize a raw annotation (AnnotationResponse) to the overlay shape.

    The kind lives under the nested ``type.name`` on the API response; plain
    ``kind`` is also accepted so callers can pass pre-flattened dicts."""
    type_obj = ann.get("type")
    type_name = type_obj.get("name") if isinstance(type_obj, dict) else None
    note = " — ".join(p for p in (ann.get("title"), ann.get("comment")) if p)
    return {
        "kind": ann.get("kind") or type_name or ann.get("annotation_kind") or ann.get("name"),
        "note": note or None,
        "start": ann.get("start_time") or ann.get("start"),
        "end": ann.get("end_time") or ann.get("end"),
    }


def overlay_from_event(ev: dict) -> dict:
    """Normalize a raw equipment-event dict (lifecycle endpoint) to the overlay shape."""
    note = " — ".join(
        p for p in (ev.get("notes"), ev.get("title"), ev.get("comment")) if p
    )
    return {
        "kind": ev.get("event_type_name") or ev.get("kind") or ev.get("event_kind") or ev.get("name"),
        "note": note or None,
        "start": ev.get("start_datetime") or ev.get("start"),
        "end": ev.get("end_datetime") or ev.get("end"),
    }


def _safe(name: str) -> str:
    """Filesystem-safe basename for zip members."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name)).strip("_")
    return cleaned or "stream"


def _csv_bytes(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    fieldnames: list[str] = []
    seen: set[str] = set()
    for r in rows:
        for k in r:
            if k not in seen:
                seen.add(k)
                fieldnames.append(k)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode()


def _stream_rows(
    entry: dict,
    base: str,
    zf: zipfile.ZipFile,
    quality_labels: dict,
    image_hashes: dict[str, str] | None = None,
) -> list[dict]:
    """Build the CSV rows for one stream (and embed image files as a side effect).

    Uniform across scalar/vector/matrix: timestamp_utc first, then the original
    row fields (value, quality_code, bin_index/row/col, …), then parameter/unit,
    then overlay columns. quality_code is rendered as its label, not the id.
    Image streams add an image_file column pointing at the embedded file."""
    data = entry.get("data") or {}
    parameter = data.get("parameter", "")
    unit = data.get("unit", "")
    annotations = entry.get("annotations") or []
    events = entry.get("events") or []
    deployments = (entry.get("pedigree") or {}).get("deployments") or []
    images = entry.get("images") or {}
    is_image = entry.get("value_kind") == VALUE_TYPE_IMAGE

    rows: list[dict] = []
    for orig in data.get("data", []):
        ts = orig.get("timestamp")
        row: dict = {"timestamp_utc": ts}
        for k, v in orig.items():
            if k == "timestamp":
                continue
            row[k] = quality_labels.get(v, v) if k == "quality_code" else v
        row["parameter"] = parameter
        row["unit"] = unit
        row.update(_segment_columns(ts, deployments))
        if is_image:
            # Keyed by observation id: replicates of one lab sample share a timestamp,
            # so a ts-keyed bundle would overwrite them onto a single file.
            obs_id = orig.get("observation_id")
            img = images.get(obs_id)
            if img is not None:
                path = f"images/{base}/{_safe(str(ts))}_obs{obs_id}.jpg"
                zf.writestr(path, img)
                if image_hashes is not None:
                    image_hashes[path] = hashlib.sha256(img).hexdigest()
                row["image_file"] = path
            else:
                row["image_file"] = ""
        row.update(_overlay_columns(ts, annotations, events))
        rows.append(row)
    return rows


def _default_software_version() -> str:
    try:
        return importlib.metadata.version("open-dateaubase")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _default_schema_version() -> str:
    try:
        return load_schema_version()
    except Exception:
        return "unknown"


def _parse_method_parameters(raw):
    if raw is None or isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            return json.loads(stripped)
        except ValueError:
            return raw
    return raw


def _format_provenance(prov: dict | None, stream_id: int | None = None) -> dict:
    """Normalize a /lineage/streams/{id}/provenance graph into a YAML block."""
    if not prov:
        return {}
    root_id = prov.get("root_id") if prov.get("root_id") is not None else stream_id
    nodes = prov.get("nodes") or []
    root_node = next((n for n in nodes if n.get("stream_id") == root_id), None)

    raw_steps = prov.get("ancestors") or prov.get("steps") or []
    steps: list[dict] = []
    ancestor_ids: set[int] = set(prov.get("ancestor_stream_ids") or [])
    for step in raw_steps:
        in_ids = list(step.get("input_stream_ids") or [])
        out_ids = list(step.get("output_stream_ids") or [])
        ancestor_ids.update(in_ids)
        ancestor_ids.update(out_ids)
        steps.append(
            {
                "processing_step_id": step.get("processing_step_id"),
                "name": step.get("name"),
                "operation_kind_id": step.get("operation_kind_id"),
                "operation_kind_name": step.get("operation_kind_name"),
                "method_name": step.get("method_name"),
                "method_version": step.get("method_version"),
                "method_parameters": _parse_method_parameters(
                    step.get("method_parameters")
                ),
                "executed_at": (
                    step.get("executed_at") or step.get("executed_datetime")
                ),
                "executed_by_name": step.get("executed_by_name"),
                "input_stream_ids": in_ids,
                "output_stream_ids": out_ids,
            }
        )
    if root_id is not None:
        ancestor_ids.discard(root_id)

    ancestor_streams = [
        {
            "stream_id": n.get("stream_id"),
            "kind": n.get("kind"),
            "label": n.get("label"),
            "parameter_name": n.get("parameter_name"),
            "unit_name": n.get("unit_name"),
            "provenance_kind_name": n.get("provenance_kind_name"),
            "is_derived": n.get("is_derived"),
        }
        for n in nodes
        if n.get("stream_id") != root_id
    ]

    traits = [
        {
            "operation_kind_id": t.get("operation_kind_id"),
            "name": t.get("name"),
        }
        for t in ((root_node or {}).get("traits") or prov.get("traits") or [])
    ]

    return {
        "root_id": root_id,
        "is_derived": (
            root_node.get("is_derived")
            if root_node is not None and "is_derived" in root_node
            else bool(steps)
        ),
        "provenance_kind": (root_node or {}).get("provenance_kind_name"),
        "traits": traits,
        "ancestor_stream_ids": sorted(ancestor_ids),
        "ancestor_streams": ancestor_streams,
        "steps": steps,
    }


def build_export_zip(
    entries: list[dict],
    quality_labels: dict | None = None,
    export_context: dict | None = None,
) -> bytes:
    """Build the export zip: paired <basename>.csv + <basename>.yaml per stream,
    embedded image files for image streams, and a top-level manifest.yaml.

    ``quality_labels`` maps QualityCode ids to their names so the CSV shows
    labels, not ids. ``export_context`` carries UTC query bounds, campaign
    filter, export timestamp, software version, and schema version for
    ``manifest.yaml``. Returns the zip bytes."""
    quality_labels = quality_labels or {}
    ctx = export_context or {}
    buf = io.BytesIO()
    manifest_streams: list[dict] = []

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        used: set[str] = set()
        for entry in entries:
            base = _safe(entry.get("filename", "stream"))
            # Guard against duplicate basenames colliding in the archive.
            unique = base
            n = 2
            while unique in used:
                unique = f"{base}_{n}"
                n += 1
            used.add(unique)

            image_hashes: dict[str, str] = {}
            rows = _stream_rows(
                entry, unique, zf, quality_labels, image_hashes=image_hashes
            )
            csv_name = f"{unique}.csv"
            yaml_name = f"{unique}.yaml"
            csv_bytes = _csv_bytes(rows)

            pedigree = dict(entry.get("pedigree") or {})
            stream_id = (
                entry.get("stream_id")
                if entry.get("stream_id") is not None
                else pedigree.get("stream_id")
            )
            provenance = _format_provenance(
                entry.get("provenance"),
                stream_id=stream_id,
            )
            yaml_doc = {**pedigree, "provenance": provenance}
            yaml_bytes = yaml.safe_dump(
                yaml_doc, sort_keys=False, allow_unicode=True
            ).encode("utf-8")

            zf.writestr(csv_name, csv_bytes)
            zf.writestr(yaml_name, yaml_bytes)

            stream_summary: dict = {
                "filename": unique,
                "stream_id": (
                    stream_id
                    if stream_id is not None
                    else provenance.get("root_id")
                ),
                "stream_kind": entry.get("stream_kind") or pedigree.get("kind"),
                "row_count": len(rows),
                "csv_file": csv_name,
                "csv_sha256": hashlib.sha256(csv_bytes).hexdigest(),
                "yaml_file": yaml_name,
                "yaml_sha256": hashlib.sha256(yaml_bytes).hexdigest(),
            }
            if image_hashes:
                stream_summary["image_files"] = image_hashes
            manifest_streams.append(stream_summary)

        raw_query = dict(ctx.get("query") or {})
        query_block: dict = {
            "start_utc": raw_query.get("start_utc"),
            "end_utc": raw_query.get("end_utc"),
            "campaign_id": raw_query.get("campaign_id"),
        }
        if raw_query.get("campaign_name") is not None:
            query_block["campaign_name"] = raw_query["campaign_name"]

        manifest: dict = {
            "exported_at": ctx.get("exported_at")
            or datetime.now(timezone.utc).isoformat(),
            "query": query_block,
            "software_version": ctx.get("software_version")
            or _default_software_version(),
            "schema_version": ctx.get("schema_version")
            or _default_schema_version(),
            "streams": manifest_streams,
        }
        if ctx.get("api_version") is not None:
            manifest["api_version"] = ctx["api_version"]

        zf.writestr(
            "manifest.yaml",
            yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True).encode(
                "utf-8"
            ),
        )
    return buf.getvalue()
