"""Plain-language measurement search, Lab-vs-Sensor latest matrix, and quick CSV export.

Pure helpers keep search matching, matrix grouping, and timezone-aware CSV shaping
independently testable; ``render_discovery_bar`` mounts the discovery panel inside
the Data screen.
"""

from __future__ import annotations

import csv
import io
import math
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import streamlit as st

# Plain-language synonyms for common water-quality parameter symbols so queries like
# "effluent ammonium" match "NH4-N at Final effluent" and vice versa.
_PARAMETER_ALIAS_GROUPS: tuple[tuple[str, ...], ...] = (
    ("nh4", "nh4-n", "nh4+", "ammonium", "ammonia"),
    ("no3", "no3-n", "nitrate"),
    ("no2", "no2-n", "nitrite"),
    ("nox", "nox-n", "nitrate+nitrite"),
    ("po4", "po4-p", "orthophosphate", "phosphate"),
    ("tp", "total phosphorus", "phosphorus"),
    ("tn", "tkn", "total nitrogen", "nitrogen"),
    ("do", "o2", "dissolved oxygen", "oxygen"),
    ("cod", "chemical oxygen demand"),
    ("bod", "bod5", "biochemical oxygen demand"),
    ("tss", "mlss", "total suspended solids", "suspended solids"),
    ("vss", "mlvss", "volatile suspended solids"),
    ("turb", "turbidity", "ntu"),
    ("temp", "temperature"),
    ("cond", "conductivity", "ec"),
    ("orp", "redox"),
    ("flow", "flowrate", "discharge"),
)

_ALIAS_MAP: dict[str, tuple[str, ...]] = {}
for _group in _PARAMETER_ALIAS_GROUPS:
    for _term in _group:
        _ALIAS_MAP[_term] = _group

_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9+]+")


def _canonical_kind(stream: dict[str, Any]) -> str:
    """Return ``'series'`` for lab streams and ``'channel'`` for sensor streams."""
    raw_kind = str(stream.get("kind") or stream.get("source_kind") or stream.get("source") or "").strip().lower()
    if raw_kind in ("series", "s", "lab", "laboratory"):
        return "series"
    if raw_kind in ("channel", "ch", "sensor"):
        return "channel"
    if stream.get("analysis_series_id") is not None and stream.get("channel_id") is None:
        return "series"
    return "channel"


def _stream_id(stream: dict[str, Any]) -> int | None:
    """Extract the integer stream identifier from either a normalized or raw lookup row."""
    for field in ("stream_id", "channel_id", "analysis_series_id"):
        val = stream.get(field)
        if val is not None:
            return int(val)
    return None


def stream_key(stream: dict[str, Any]) -> tuple[str, int] | None:
    """Canonical ``('channel' | 'series', stream_id)`` key for a stream dict."""
    sid = _stream_id(stream)
    if sid is None:
        return None
    return (_canonical_kind(stream), sid)


def _place_name(stream: dict[str, Any]) -> str:
    if stream.get("is_deployed") is False:
        return "Not deployed"
    for field in ("sampling_point_label", "sampling_point_name", "place"):
        val = stream.get(field)
        if val:
            cleaned = str(val).strip()
            if not cleaned:
                continue
            if cleaned.lower() == "point" and stream.get("sampling_point_id") is None:
                continue
            return cleaned
    return "No location"


def _parameter_name(stream: dict[str, Any]) -> str:
    for field in ("parameter_name", "parameter", "name", "tag_name"):
        val = stream.get(field)
        if val:
            return str(val).strip()
    return "Unknown parameter"


def _unit_name(stream: dict[str, Any]) -> str:
    for field in ("unit_name", "unit"):
        val = stream.get(field)
        if val and str(val).strip() != "-":
            return str(val).strip()
    return ""


def _source_detail(stream: dict[str, Any], kind: str) -> str:
    if kind == "series":
        return str(
            stream.get("laboratory_name")
            or stream.get("sensor_or_lab")
            or stream.get("name")
            or "Lab"
        ).strip()
    return str(
        stream.get("equipment_identifier")
        or stream.get("equipment_name")
        or stream.get("sensor_name")
        or stream.get("sensor_or_lab")
        or stream.get("tag_name")
        or "Online sensor"
    ).strip()


def _campaign_names(stream: dict[str, Any]) -> list[str]:
    names: list[str] = []
    if stream.get("campaign_name"):
        names.append(str(stream["campaign_name"]))
    for name in stream.get("campaign_names") or ():
        if name and str(name) not in names:
            names.append(str(name))
    for item in stream.get("campaigns") or ():
        if isinstance(item, dict) and item.get("name"):
            c_name = str(item["name"])
            if c_name not in names:
                names.append(c_name)
    return names


def normalize_stream_catalog(
    traces: Iterable[dict[str, Any]],
    series: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Combine sensor deployment traces and lab analysis series into one searchable list.

    A sensor channel that moved across deployments appears once with its latest
    deployment location while keeping all associated campaign names searchable.
    """
    grouped_traces: dict[int, list[dict[str, Any]]] = {}
    for row in traces:
        cid = row.get("channel_id")
        if cid is None:
            continue
        grouped_traces.setdefault(int(cid), []).append(row)

    out: list[dict[str, Any]] = []
    for cid, rows in grouped_traces.items():
        latest = max(rows, key=lambda r: str(r.get("valid_from") or ""))
        campaigns: list[str] = []
        campaign_ids: set[int] = set()
        for r in rows:
            if r.get("campaign_id") is not None:
                campaign_ids.add(int(r["campaign_id"]))
            if r.get("campaign_name") and str(r["campaign_name"]) not in campaigns:
                campaigns.append(str(r["campaign_name"]))
        out.append(
            {
                "kind": "channel",
                "stream_id": cid,
                "channel_id": cid,
                "source": "Sensor",
                "sampling_point_label": _place_name(latest),
                "site_name": str(latest.get("site_name") or "").strip(),
                "parameter_name": _parameter_name(latest),
                "equipment_identifier": str(latest.get("equipment_identifier") or "").strip(),
                "tag_name": str(latest.get("tag_name") or "").strip(),
                "laboratory_name": "",
                "label": str(latest.get("tag_name") or latest.get("equipment_identifier") or "").strip(),
                "unit_name": _unit_name(latest),
                "is_deployed": latest.get("is_deployed", True),
                "campaign_ids": campaign_ids,
                "campaign_names": campaigns,
                "raw": {**latest, "deployments": rows},
            }
        )

    for row in series:
        sid = row.get("analysis_series_id")
        if sid is None:
            continue
        sid_int = int(sid)
        c_ids = {
            int(c["campaign_id"])
            for c in (row.get("campaigns") or ())
            if isinstance(c, dict) and c.get("campaign_id") is not None
        }
        if row.get("campaign_id") is not None:
            c_ids.add(int(row["campaign_id"]))
        out.append(
            {
                "kind": "series",
                "stream_id": sid_int,
                "analysis_series_id": sid_int,
                "source": "Lab",
                "sampling_point_label": _place_name(row),
                "site_name": str(row.get("site_name") or "").strip(),
                "parameter_name": _parameter_name(row),
                "equipment_identifier": "",
                "tag_name": "",
                "laboratory_name": str(row.get("laboratory_name") or "").strip(),
                "label": str(row.get("name") or "").strip(),
                "unit_name": _unit_name(row),
                "is_deployed": True,
                "campaign_ids": c_ids,
                "campaign_names": _campaign_names(row),
                "raw": row,
            }
        )

    return out


def _expand_aliases(text: str) -> str:
    """Append parameter synonyms matched on whole-token boundaries."""
    lowered = text.lower()
    raw_words = [w for w in re.split(r"[\s/,;:()]+", lowered) if w]
    split_words = [w for w in _TOKEN_SPLIT_RE.split(lowered) if w]
    tokens = set(raw_words) | set(split_words)
    extras: list[str] = []
    for token in tokens:
        if token in _ALIAS_MAP:
            extras.extend(_ALIAS_MAP[token])
    for phrase, group in _ALIAS_MAP.items():
        if " " in phrase and phrase in lowered:
            extras.extend(group)
    return " ".join(dict.fromkeys(extras))


def _searchable_haystack(stream: dict[str, Any]) -> str:
    kind = _canonical_kind(stream)
    fields = [
        _place_name(stream),
        str(stream.get("site_name") or ""),
        _parameter_name(stream),
        str(stream.get("equipment_identifier") or ""),
        str(stream.get("equipment_name") or ""),
        str(stream.get("sensor_name") or ""),
        str(stream.get("sensor_or_lab") or ""),
        str(stream.get("laboratory_name") or ""),
        str(stream.get("name") or ""),
        str(stream.get("label") or ""),
        str(stream.get("series_label") or ""),
        str(stream.get("tag_name") or ""),
        _unit_name(stream),
        *_campaign_names(stream),
        "lab laboratory analysis" if kind == "series" else "sensor channel online",
    ]
    base = " ".join(part for part in fields if part)
    spaced = base.replace("_", " ")
    alias_text = _expand_aliases(
        " ".join(
            str(stream.get(k) or "")
            for k in ("parameter_name", "parameter", "name", "label", "series_label", "tag_name")
        )
    )
    return f"{base} {spaced} {alias_text}".lower()


def search_streams(
    streams: list[dict[str, Any]],
    query: str,
    *,
    site_name: str | None = None,
    campaign_stream_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Filter streams using case-insensitive multi-token plain-language search.

    Searches full untruncated sampling point, site, parameter, sensor/equipment,
    laboratory, and series/channel labels, with optional site and campaign-stream filters.
    """
    tokens = [tok for tok in (query or "").strip().lower().split() if tok]
    wanted_site = site_name.strip().lower() if site_name and site_name.strip() else None

    matches: list[dict[str, Any]] = []
    for stream in streams:
        if wanted_site is not None:
            stream_site = str(stream.get("site_name") or "").strip().lower()
            if stream_site != wanted_site:
                continue
        if campaign_stream_ids is not None:
            sid = _stream_id(stream)
            if sid is None or sid not in campaign_stream_ids:
                continue
        if tokens:
            haystack = _searchable_haystack(stream)
            if not all(tok in haystack for tok in tokens):
                continue
        matches.append(stream)
    return matches


def _lookup_stats(
    stats_by_key: dict[tuple[str, int], dict[str, Any]],
    kind: str,
    sid: int,
) -> dict[str, Any] | None:
    """Find stats for a stream under canonical or short kind aliases; None if unfetched."""
    aliases = ("series", "s", "lab") if kind == "series" else ("channel", "ch", "sensor")
    for alias in aliases:
        if (alias, sid) in stats_by_key:
            return stats_by_key[(alias, sid)]
    return None


def _parse_iso_utc(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        dt = raw
    else:
        text = str(raw).strip()
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _format_timestamp_short(raw: Any, *, tz: ZoneInfo | tzinfo | None = None) -> str:
    dt = _parse_iso_utc(raw)
    if dt is None:
        return str(raw)[:16] if raw else ""
    target_tz = tz if tz is not None else timezone.utc
    dt_local = dt.astimezone(target_tz)
    tz_label = dt_local.tzname() or ""
    suffix = f" {tz_label}" if tz_label else ""
    if dt_local.hour == 0 and dt_local.minute == 0 and dt_local.second == 0:
        return f"{dt_local:%Y-%m-%d}{suffix}"
    return f"{dt_local:%b %d %H:%M}{suffix}"


def _extract_latest_value(stats: dict[str, Any]) -> Any:
    for field in ("latest_value", "last_value", "value"):
        val = stats.get(field)
        if val is not None:
            if isinstance(val, float) and math.isnan(val):
                continue
            return val
    return None


def _extract_latest_ts(stats: dict[str, Any]) -> Any:
    for field in ("max_timestamp", "latest_timestamp", "last_timestamp", "timestamp"):
        val = stats.get(field)
        if val:
            return val
    return None


def _format_latest_cell(
    stats: dict[str, Any] | None,
    *,
    tz: ZoneInfo | tzinfo | None = None,
) -> str:
    if stats is None:
        return "—"
    if not stats:
        return "No data"
    val = _extract_latest_value(stats)
    ts_raw = _extract_latest_ts(stats)
    ts_str = _format_timestamp_short(ts_raw, tz=tz) if ts_raw else ""
    row_count = stats.get("row_count")

    if val is not None:
        val_str = f"{val:.4g}" if isinstance(val, (int, float)) and not isinstance(val, bool) else str(val)
        return f"{val_str} · {ts_str}" if ts_str else val_str
    if ts_str:
        if isinstance(row_count, int) and row_count > 0:
            return f"{ts_str} ({row_count:,} pts)"
        return ts_str
    return "No data"


def _stats_sort_key(stats: dict[str, Any] | None) -> tuple[int, int, float]:
    if stats is None:
        return (-1, -1, float("-inf"))
    dt = _parse_iso_utc(_extract_latest_ts(stats))
    has_val = 1 if _extract_latest_value(stats) is not None else 0
    has_ts = 1 if dt is not None else 0
    return (has_val, has_ts, dt.timestamp() if dt is not None else float("-inf"))


def build_latest_values_matrix(
    streams: list[dict[str, Any]],
    stats_by_key: dict[tuple[str, int], dict[str, Any]],
    *,
    tz: ZoneInfo | tzinfo | None = None,
) -> list[dict[str, Any]]:
    """Group streams by ``(Place, Parameter)`` with separate Lab and Sensor columns.

    Lab and sensor streams at the same place and parameter are always kept in distinct
    columns and never merged or overwritten by each other. Place and parameter names are
    preserved in full without truncation.
    """
    grouped: dict[
        tuple[str, str],
        dict[str, list[tuple[tuple[str, int], dict[str, Any], dict[str, Any] | None]]],
    ] = {}

    for stream in streams:
        key = stream_key(stream)
        if key is None:
            continue
        kind, sid = key
        place = _place_name(stream)
        param = _parameter_name(stream)
        bucket = grouped.setdefault((place, param), {"series": [], "channel": []})
        stats = _lookup_stats(stats_by_key, kind, sid)
        bucket[kind].append((key, stream, stats))

    rows: list[dict[str, Any]] = []
    for (place, param), bucket in sorted(grouped.items(), key=lambda item: (item[0][0].lower(), item[0][1].lower())):
        lab_entries = bucket["series"]
        sensor_entries = bucket["channel"]

        best_lab = max(lab_entries, key=lambda e: _stats_sort_key(e[2])) if lab_entries else None
        best_sensor = max(sensor_entries, key=lambda e: _stats_sort_key(e[2])) if sensor_entries else None

        units: list[str] = []
        for chosen in (best_lab, best_sensor):
            if chosen is not None:
                unit = _unit_name(chosen[1]) or str((chosen[2] or {}).get("unit") or "").strip()
                if unit and unit != "-" and unit not in units:
                    units.append(unit)

        rows.append(
            {
                "Place": place,
                "Parameter": param,
                "Latest Lab": _format_latest_cell(best_lab[2], tz=tz) if best_lab is not None else "—",
                "Latest Sensor": _format_latest_cell(best_sensor[2], tz=tz) if best_sensor is not None else "—",
                "Unit": " / ".join(units),
                "Lab key": best_lab[0] if best_lab is not None else None,
                "Sensor key": best_sensor[0] if best_sensor is not None else None,
            }
        )

    return rows


def _normalize_source_label(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if text in ("lab", "series", "s", "laboratory"):
        return "Lab"
    return "Sensor"


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")


def _neutralize_csv_cell(value: Any) -> Any:
    """Prevent spreadsheet formula execution on string cells while keeping numbers numeric."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if not isinstance(value, str) or not value:
        return value
    if value[0] in ("\t", "\r") or value.lstrip(" \t\r\n").startswith(_CSV_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def build_quick_csv(
    series_frames: list[dict[str, Any]],
    *,
    start_utc: datetime | None,
    end_utc: datetime | None,
    tz_name: str,
) -> bytes:
    """Build a UTF-8 CSV filtered strictly to ``[start_utc, end_utc]`` with offset ISO 8601 timestamps."""
    start_bound = _parse_iso_utc(start_utc)
    end_bound = _parse_iso_utc(end_utc)
    try:
        target_tz: ZoneInfo | timezone = ZoneInfo(tz_name) if tz_name else timezone.utc
    except ZoneInfoNotFoundError:
        target_tz = timezone.utc

    output_rows: list[tuple[datetime, str, dict[str, Any]]] = []
    for frame in series_frames:
        label = str(
            frame.get("label")
            or frame.get("stream_label")
            or frame.get("name")
            or "Stream"
        )
        source = _normalize_source_label(
            frame.get("source") or frame.get("source_kind") or frame.get("kind")
        )
        raw_unit = frame.get("unit") or frame.get("unit_name") or ""
        unit = "" if str(raw_unit).strip() == "-" else str(raw_unit).strip()
        quality_labels: dict[Any, str] = frame.get("quality_labels") or {}

        raw_rows = frame.get("rows")
        if raw_rows is None:
            data_obj = frame.get("data")
            raw_rows = data_obj.get("data", []) if isinstance(data_obj, dict) else (data_obj or [])

        for row in raw_rows:
            ts_utc = _parse_iso_utc(row.get("timestamp"))
            if ts_utc is None:
                continue
            if start_bound is not None and ts_utc < start_bound:
                continue
            if end_bound is not None and ts_utc > end_bound:
                continue

            value = row.get("value")
            if value is None or (isinstance(value, float) and math.isnan(value)):
                value_out: Any = ""
            else:
                value_out = value

            quality = row.get("quality") or row.get("quality_label")
            if quality is None:
                qc = row.get("quality_code")
                if qc is not None:
                    quality = quality_labels.get(qc, str(qc))
                else:
                    quality = ""

            output_rows.append(
                (
                    ts_utc,
                    label,
                    {
                        "timestamp": ts_utc.astimezone(target_tz).isoformat(),
                        "stream": _neutralize_csv_cell(label),
                        "source": _neutralize_csv_cell(source),
                        "value": _neutralize_csv_cell(value_out),
                        "unit": _neutralize_csv_cell(unit),
                        "quality": _neutralize_csv_cell(str(quality)),
                    },
                )
            )

    output_rows.sort(key=lambda item: (item[0], item[1]))

    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["timestamp", "stream", "source", "value", "unit", "quality"],
    )
    writer.writeheader()
    for _, _, record in output_rows:
        writer.writerow(record)
    return buf.getvalue().encode("utf-8")


def _display_parameter(name: str) -> str:
    """Humanize pure lowercase snake_case parameter names (e.g. 'floc_morphology' -> 'Floc morphology')."""
    if "_" in name and name == name.lower():
        return name.replace("_", " ").capitalize()
    return name


def _option_label(stream: dict[str, Any]) -> str:
    kind = _canonical_kind(stream)
    source = "Lab" if kind == "series" else "Sensor"
    place = _place_name(stream)
    param = _display_parameter(_parameter_name(stream))
    detail = _source_detail(stream, kind)
    unit = _unit_name(stream)
    unit_part = f" [{unit}]" if unit else ""
    return f"{place} — {param}{unit_part} ({source}: {detail})"


def _selected_rows_from_event(event: Any) -> list[int]:
    if not event:
        return []
    selection = event.get("selection") if isinstance(event, dict) else getattr(event, "selection", None)
    if not selection:
        return []
    rows = selection.get("rows") if isinstance(selection, dict) else getattr(selection, "rows", None)
    return [int(i) for i in rows or ()]


def render_discovery_bar(
    streams: list[dict[str, Any]],
    *,
    stats_fetcher: Callable[[tuple[str, int]], dict[str, Any] | None] | None = None,
    active_keys: set[tuple[str, int]] | None = None,
    site_name: str | None = None,
    campaign_stream_ids: set[int] | None = None,
    max_stats_fetch: int = 25,
    key_prefix: str = "discovery",
    tz: ZoneInfo | tzinfo | None = None,
) -> list[tuple[str, int]]:
    """Render plain-language search + Lab-vs-Sensor latest values matrix and return chosen stream keys."""
    active = active_keys or set()
    chosen_to_plot: list[tuple[str, int]] = []

    site_names = sorted(
        {str(s.get("site_name") or "").strip() for s in streams if str(s.get("site_name") or "").strip()}
    )
    selected_site = site_name
    if site_names and site_name is None:
        left, right = st.columns([3.2, 1], gap="small")
        query = left.text_input(
            "Find a measurement",
            placeholder="Find a measurement (e.g. effluent ammonium, COD, DO)...",
            key=f"{key_prefix}_query",
            label_visibility="collapsed",
            help="Search measurements by sampling point, parameter, sensor, or laboratory name.",
        )
        picked_site = right.selectbox(
            "Site",
            options=["All sites", *site_names],
            key=f"{key_prefix}_site",
            label_visibility="collapsed",
            help="Limit search results and latest values to one site.",
        )
        selected_site = None if picked_site == "All sites" else picked_site
    else:
        query = st.text_input(
            "Find a measurement",
            placeholder="Find a measurement (e.g. effluent ammonium, COD, DO)...",
            key=f"{key_prefix}_query",
            label_visibility="collapsed",
            help="Search measurements by sampling point, parameter, sensor, or laboratory name.",
        )

    matched = search_streams(
        streams,
        query,
        site_name=selected_site,
        campaign_stream_ids=campaign_stream_ids,
    )

    stats_by_key: dict[tuple[str, int], dict[str, Any]] = {}
    if stats_fetcher is not None:
        for stream in matched[:max_stats_fetch]:
            key = stream_key(stream)
            if key is not None and key not in stats_by_key:
                fetched = stats_fetcher(key)
                if fetched is not None:
                    stats_by_key[key] = fetched

    tab_search, tab_matrix = st.tabs(["Search measurements", "Latest values by place"])

    with tab_search:
        if not matched:
            st.caption("No measurements match your search.")
        else:
            search_rows: list[dict[str, Any]] = []
            row_keys: list[tuple[str, int]] = []
            option_map: dict[tuple[str, int], str] = {}
            for stream in matched:
                key = stream_key(stream)
                if key is None:
                    continue
                kind, sid = key
                stats = _lookup_stats(stats_by_key, kind, sid)
                latest_text = _format_latest_cell(stats, tz=tz)
                search_rows.append(
                    {
                        "Place": _place_name(stream),
                        "Parameter": _display_parameter(_parameter_name(stream)),
                        "Source": "Lab" if kind == "series" else "Sensor",
                        "Sensor / Lab": _source_detail(stream, kind),
                        "Unit": _unit_name(stream),
                        "Latest value": latest_text,
                    }
                )
                row_keys.append(key)
                option_map[key] = _option_label(stream)

            table_event = st.dataframe(
                pd.DataFrame(search_rows),
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="multi-row",
                key=f"{key_prefix}_search_table",
                column_config={
                    "Place": st.column_config.TextColumn(
                        "Place", width=195, help="Sampling point or site where this stream is recorded."
                    ),
                    "Parameter": st.column_config.TextColumn(
                        "Parameter", width=215, help="Measured parameter name."
                    ),
                    "Source": st.column_config.TextColumn(
                        "Source", width=76, help="Whether values come from a Lab analysis or online Sensor."
                    ),
                    "Sensor / Lab": st.column_config.TextColumn(
                        "Sensor / Lab", width=205, help="Equipment tag or laboratory producing this stream."
                    ),
                    "Unit": st.column_config.TextColumn(
                        "Unit", width=76, help="Unit of measurement for this stream."
                    ),
                    "Latest value": st.column_config.TextColumn(
                        "Latest value", width=205, help="Most recent scalar value and timestamp in your timezone."
                    ),
                },
            )
            if stats_fetcher is not None and len(matched) > max_stats_fetch:
                st.caption(
                    f"Showing latest values for the first {max_stats_fetch} of {len(matched)} matches. "
                    "Narrow your search to load others."
                )
            selected_indices = _selected_rows_from_event(table_event)
            table_selected_keys = [row_keys[i] for i in selected_indices if 0 <= i < len(row_keys)]

            pick_options = [k for k in row_keys if k not in active]
            with st.container(horizontal=True, vertical_alignment="bottom"):
                picked_keys = st.multiselect(
                    "Measurements to plot",
                    options=pick_options,
                    format_func=lambda k: option_map[k],
                    placeholder="Select measurements to plot (or click rows above)...",
                    key=f"{key_prefix}_search_pick",
                    label_visibility="collapsed",
                    help="Choose one or more matching lab series or sensor channels to plot.",
                )
                combined_search = list(dict.fromkeys([*table_selected_keys, *picked_keys]))
                if st.button(
                    "Plot selected",
                    type="primary",
                    key=f"{key_prefix}_plot_search",
                    disabled=not combined_search,
                    width="content",
                ):
                    chosen_to_plot.extend(combined_search)

    with tab_matrix:
        matrix_rows = build_latest_values_matrix(matched, stats_by_key, tz=tz)
        if not matrix_rows:
            st.caption("No measurements match your search.")
        else:
            display_cols = ["Place", "Parameter", "Latest Lab", "Latest Sensor", "Unit"]
            matrix_display_df = pd.DataFrame(
                [
                    {
                        **{col: row[col] for col in display_cols},
                        "Parameter": _display_parameter(str(row["Parameter"])),
                    }
                    for row in matrix_rows
                ]
            )
            matrix_event = st.dataframe(
                matrix_display_df,
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="multi-row",
                key=f"{key_prefix}_matrix_table",
                column_config={
                    "Place": st.column_config.TextColumn(
                        "Place", width=200, help="Sampling location where readings were taken."
                    ),
                    "Parameter": st.column_config.TextColumn(
                        "Parameter", width=215, help="Measured parameter name."
                    ),
                    "Latest Lab": st.column_config.TextColumn(
                        "Latest Lab", width=210, help="Most recent laboratory value and sample timestamp."
                    ),
                    "Latest Sensor": st.column_config.TextColumn(
                        "Latest Sensor", width=210, help="Most recent sensor value and timestamp."
                    ),
                    "Unit": st.column_config.TextColumn(
                        "Unit", width=78, help="Unit of measurement."
                    ),
                },
            )
            if stats_fetcher is not None and len(matched) > max_stats_fetch:
                st.caption(
                    f"Showing latest values for the first {max_stats_fetch} of {len(matched)} matches. "
                    "Narrow your search to load others."
                )
            selected_matrix_indices = _selected_rows_from_event(matrix_event)
            matrix_table_keys: list[tuple[str, int]] = []
            for idx in selected_matrix_indices:
                if 0 <= idx < len(matrix_rows):
                    for col in ("Lab key", "Sensor key"):
                        k = matrix_rows[idx][col]
                        if k is not None:
                            matrix_table_keys.append(k)

            row_labels = [f"{r['Place']} — {r['Parameter']}" for r in matrix_rows]
            with st.container(horizontal=True, vertical_alignment="bottom"):
                picked_matrix_indices = st.multiselect(
                    "Places and parameters to plot",
                    options=list(range(len(matrix_rows))),
                    format_func=lambda i: row_labels[i],
                    placeholder="Select place & parameter rows to plot...",
                    key=f"{key_prefix}_matrix_pick",
                    label_visibility="collapsed",
                    help="Choose one or more place and parameter pairs to plot their lab and sensor streams.",
                )
                combined_matrix: list[tuple[str, int]] = list(matrix_table_keys)
                for idx in picked_matrix_indices:
                    for col in ("Lab key", "Sensor key"):
                        k = matrix_rows[idx][col]
                        if k is not None:
                            combined_matrix.append(k)
                combined_matrix = list(dict.fromkeys(combined_matrix))
                if st.button(
                    "Plot selected",
                    type="primary",
                    key=f"{key_prefix}_plot_matrix",
                    disabled=not combined_matrix,
                    width="content",
                ):
                    chosen_to_plot.extend(combined_matrix)

    return list(dict.fromkeys(chosen_to_plot))
