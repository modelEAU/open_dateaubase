"""Plant — multi-site visual plant map, wiring, moves, events, quick add, and calibrations."""

from __future__ import annotations

import html
import sys
import time
from collections import Counter
from datetime import date, datetime, time as dt_time, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app import api_client
from app.api_client import APIError
from app.auth import get_current_user, org_role
from app.components import theme
from app.components.kind_select import kind_caption, kind_options
from app.components.labels import NONE_LABEL
from app.components.moments import elapsed, moment, span
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.timezone_select import local_now, local_timezone_name, timezone_selector
from app.components.wizard_helpers import edit_rows, render_page_link, resolve_id

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_NO_PORT_LABEL = "No port"
_NO_CAMPAIGN_LABEL = "No campaign"
_NEVER_CALIBRATED = "Never calibrated in this app"
_NOT_RECORDED = "Not recorded"
_SHARED_CONNECTION_NOTE = "A calibration on a shared connection could not be tied to one sensor"
_TOPO_CACHE_TTL_SECONDS = 15.0
_READING_EVENT_KINDS = frozenset({"calibration", "validation", "cleaning"})
_REFERENCE_REQUIRED_EVENT_KINDS = frozenset({"calibration", "validation"})

_ADD_GRID_COLUMNS = [
    "Process Unit",
    "P&ID Tag",
    "Unit Kind",
    "Parent Unit",
    "Sampling Point",
    "Description",
]

_EVENT_TARGET_KINDS: list[tuple[str, str]] = [
    ("Sensor / Equipment", "equipment_id"),
    ("Sampling Point", "sampling_point_id"),
    ("Process Unit", "process_unit_id"),
    ("Site", "site_id"),
    ("Signal Interface", "signal_interface_id"),
    ("Data Acquisition System", "data_acquisition_system_id"),
    ("Channel", "channel_id"),
    ("Campaign", "campaign_id"),
]

_PLANT_MAP_STYLE = """
<style>
.deau-plant-box {
  background: #FFFFFF;
  border: 1px solid #8A8A8A;
  border-radius: 2px;
  padding: 14px 16px;
  margin-bottom: 12px;
}
.deau-plant-box > .deau-plant-hdr {
  padding-bottom: 8px;
  margin-bottom: 10px;
  border-bottom: 1px solid #DEDEDE;
}
.deau-plant-unit {
  background: #FAFAF9;
  border: 1px solid #DEDEDE;
  border-radius: 2px;
  padding: 10px 12px;
  margin-top: 10px;
}
.deau-plant-unit .deau-plant-unit {
  background: #FFFFFF;
  margin-left: 4px;
}
.deau-plant-point {
  background: #FFFFFF;
  border: 1px solid #DEDEDE;
  border-radius: 2px;
  padding: 9px 11px;
  margin-top: 8px;
}
.deau-plant-unit .deau-plant-unit .deau-plant-point {
  background: #FAFAF9;
}
.deau-plant-sensor {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: baseline;
  gap: 2px 10px;
  padding: 6px 0;
  border-top: 1px solid #DEDEDE;
  font-size: 13px;
  color: #111111;
}
.deau-plant-sensor:first-of-type {
  border-top: 0;
  padding-top: 2px;
}
.deau-plant-sensor:last-of-type {
  padding-bottom: 0;
}
.deau-plant-sensor-id {
  min-width: 0;
  line-height: 1.4;
}
.deau-plant-code {
  font-family: "Deau Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px;
  font-weight: 500;
  color: #111111;
  white-space: nowrap;
}
.deau-plant-cal {
  font-family: "Deau Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: #555555;
  white-space: nowrap;
  text-align: right;
}
.deau-plant-hdr {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
  margin-bottom: 4px;
}
.deau-plant-title {
  font-size: 15px;
  font-weight: 600;
  color: #111111;
  line-height: 1.35;
}
.deau-plant-sub {
  font-size: 13px;
  font-weight: 600;
  color: #111111;
  line-height: 1.35;
}
.deau-plant-desc {
  font-size: 12px;
  color: #555555;
  margin: 0 0 6px;
  line-height: 1.4;
}
.deau-plant-muted {
  font-size: 12px;
  color: #555555;
  line-height: 1.4;
}
.deau-plant-mono {
  font-family: "Deau Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: #555555;
  line-height: 1.45;
}
.deau-plant-channels {
  font-family: "Deau Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: #555555;
  margin-top: 6px;
  padding-top: 5px;
  border-top: 1px solid #DEDEDE;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
</style>
"""


# ---------------------------------------------------------------------------
# Pure tree & formatting helpers
# ---------------------------------------------------------------------------


def _esc(value: object) -> str:
    if value is None:
        return ""
    cleaned = " ".join(str(value).splitlines())
    return html.escape(cleaned)


def _safe_tag(text: object) -> str:
    return theme.tag(" ".join(str(text).splitlines()))


def _unique_labels(items: list[dict], id_key: str, label_fn) -> dict[int, str]:
    """Map entity id -> readable label without exposing raw database IDs."""
    pairs: list[tuple[int, str]] = []
    for item in items:
        raw_id = item.get(id_key)
        if raw_id is None:
            continue
        pairs.append((int(raw_id), str(label_fn(item))))

    counts = Counter(label for _, label in pairs)
    seen: Counter[str] = Counter()
    result: dict[int, str] = {}
    for entity_id, base in pairs:
        if counts[base] == 1:
            result[entity_id] = base
        else:
            seen[base] += 1
            result[entity_id] = f"{base} ({seen[base]})"
    return result


def build_process_unit_tree(units: list[dict]) -> list[dict]:
    """Build a cycle-safe forest of process units respecting ``parent_id``."""
    by_id: dict[int, dict] = {}
    order: list[int] = []
    for unit in units:
        raw_id = unit.get("id") if unit.get("id") is not None else unit.get("process_unit_id")
        if raw_id is None:
            continue
        uid = int(raw_id)
        if uid in by_id:
            continue
        by_id[uid] = {**unit, "_uid": uid}
        order.append(uid)

    children_map: dict[int, list[int]] = {uid: [] for uid in order}
    roots: list[int] = []
    for uid in order:
        parent_raw = by_id[uid].get("parent_id")
        parent_id = int(parent_raw) if parent_raw is not None else None
        if parent_id is not None and parent_id in by_id and parent_id != uid:
            children_map[parent_id].append(uid)
        else:
            roots.append(uid)

    visited: set[int] = set()

    def _walk(uid: int) -> dict:
        visited.add(uid)
        node = dict(by_id[uid])
        node["children"] = [
            _walk(child_id) for child_id in children_map[uid] if child_id not in visited
        ]
        return node

    forest: list[dict] = []
    for root_id in roots:
        if root_id not in visited:
            forest.append(_walk(root_id))

    for uid in order:
        if uid not in visited:
            forest.append(_walk(uid))

    return forest


def _calibration_age_text(sensor: dict) -> str:
    if sensor.get("last_calibration_at") is None:
        return _NEVER_CALIBRATED
    age = elapsed(sensor.get("age_days"))
    return f"Last calibrated {age} ago" if age != "—" else f"Last calibrated {moment(sensor['last_calibration_at'])}"


def _calibration_table_text(sensor: dict) -> str:
    if sensor.get("last_calibration_at") is None:
        return _NEVER_CALIBRATED
    when = moment(sensor.get("last_calibration_at"))
    age = elapsed(sensor.get("age_days"))
    return f"{when} ({age})" if age != "—" else when


def _render_sensor_item_html(sensor: dict) -> str:
    ident = _esc(sensor.get("identifier") or "Unnamed sensor")
    model = sensor.get("model_name")
    model_html = f" <span class='deau-plant-muted'>· {_esc(model)}</span>" if model else ""
    cal_html = f"<span class='deau-plant-cal'>{_esc(_calibration_age_text(sensor))}</span>"
    return (
        "<div class='deau-plant-sensor'>"
        f"<span class='deau-plant-sensor-id'><strong class='deau-plant-code'>{ident}</strong>{model_html}</span>"
        f"{cal_html}</div>"
    )


def _render_sampling_point_html(sp: dict, sensors_by_sp: dict[int, list[dict]]) -> str:
    sp_id = int(sp["id"])
    name = _esc(sp.get("name") or "Unnamed point")
    desc = sp.get("description")
    desc_html = f"<div class='deau-plant-desc'>{_esc(desc)}</div>" if desc else ""
    sensors = sensors_by_sp.get(sp_id, [])
    if sensors:
        body = "".join(_render_sensor_item_html(s) for s in sensors)
    else:
        body = "<div class='deau-plant-muted'>No installed sensors</div>"
    return (
        "<div class='deau-plant-point'>"
        f"<div class='deau-plant-hdr'><span class='deau-plant-sub'>{name}</span></div>"
        f"{desc_html}{body}</div>"
    )


def _render_unit_node_html(
    node: dict,
    sps_by_unit: dict[int, list[dict]],
    sensors_by_sp: dict[int, list[dict]],
) -> str:
    uid = int(node["_uid"])
    raw_name = str(node.get("name") or "Unnamed unit")
    name = _esc(raw_name)
    tags_html = ""
    raw_tag = str(node.get("tag") or "").strip()
    if raw_tag and raw_tag.lower() != raw_name.strip().lower():
        tags_html += _safe_tag(raw_tag)
    if node.get("process_unit_kind_name"):
        tags_html += _safe_tag(str(node["process_unit_kind_name"]))

    parts = [
        "<div class='deau-plant-unit'>",
        f"<div class='deau-plant-hdr'><span class='deau-plant-title'>{name}</span>{tags_html}</div>",
    ]
    for sp in sps_by_unit.get(uid, []):
        parts.append(_render_sampling_point_html(sp, sensors_by_sp))
    for child in node.get("children", []):
        parts.append(_render_unit_node_html(child, sps_by_unit, sensors_by_sp))
    if not sps_by_unit.get(uid) and not node.get("children"):
        parts.append("<div class='deau-plant-muted'>No sampling points in this unit</div>")
    parts.append("</div>")
    return "".join(parts)


def render_where_sensors_sit_html(
    site_name: str,
    process_units: list[dict],
    sampling_points: list[dict],
    site_sensors: list[dict],
) -> str:
    """Build semantic boxes-in-boxes HTML for Site -> Process Units -> Sampling Points -> Sensors."""
    forest = build_process_unit_tree(process_units)
    unit_ids = {
        int(u["id"] if u.get("id") is not None else u["process_unit_id"])
        for u in process_units
        if u.get("id") is not None or u.get("process_unit_id") is not None
    }

    sps_by_unit: dict[int, list[dict]] = {}
    unassigned_sps: list[dict] = []
    for sp in sampling_points:
        pu_id = sp.get("process_unit_id")
        if pu_id is not None and int(pu_id) in unit_ids:
            sps_by_unit.setdefault(int(pu_id), []).append(sp)
        else:
            unassigned_sps.append(sp)

    sensors_by_sp: dict[int, list[dict]] = {}
    for sensor in site_sensors:
        sp_id = sensor.get("sampling_point_id")
        if sp_id is not None:
            sensors_by_sp.setdefault(int(sp_id), []).append(sensor)

    blocks = [
        _PLANT_MAP_STYLE,
        "<div class='deau-plant-box'>",
        f"<div class='deau-plant-hdr'><span class='deau-plant-title'>{_esc(site_name)}</span>"
        f"{_safe_tag('Site')}</div>",
    ]

    if not forest and not unassigned_sps:
        blocks.append("<div class='deau-plant-muted'>No process units or sampling points at this site yet.</div>")
    else:
        for node in forest:
            blocks.append(_render_unit_node_html(node, sps_by_unit, sensors_by_sp))
        if unassigned_sps:
            blocks.append(
                "<div class='deau-plant-unit'>"
                "<div class='deau-plant-hdr'><span class='deau-plant-title'>Unassigned sampling points</span></div>"
                + "".join(_render_sampling_point_html(sp, sensors_by_sp) for sp in unassigned_sps)
                + "</div>"
            )

    blocks.append("</div>")
    return "".join(blocks)


def render_cables_html(
    das_groups: list[dict],
    ports_by_si: dict[int, list[dict]],
    sensors_by_si_port: dict[tuple[int, int | None], list[str]],
    channels_by_si_port: dict[tuple[int, int | None], list[str]],
) -> str:
    """Build semantic boxes-in-boxes HTML for Loggers -> Signal Interfaces -> Ports."""
    if not das_groups:
        return (
            _PLANT_MAP_STYLE
            + "<div class='deau-plant-box'>"
            "<div class='deau-plant-muted'>No loggers or signal interfaces linked to this site yet.</div>"
            "</div>"
        )

    parts = [_PLANT_MAP_STYLE]
    for group in das_groups:
        das_name = _esc(group["das_name"])
        parts.append("<div class='deau-plant-box'>")
        parts.append(
            f"<div class='deau-plant-hdr'><span class='deau-plant-title'>{das_name}</span>"
            f"{_safe_tag('Logger')}</div>"
        )
        for iface in group["interfaces"]:
            si_id = int(iface["signal_interface_id"])
            si_name = _esc(iface.get("name") or "Unnamed interface")
            model_bits = [b for b in (iface.get("manufacturer"), iface.get("model")) if b]
            model_tag = _safe_tag(" ".join(model_bits)) if model_bits else ""
            parts.append("<div class='deau-plant-unit'>")
            parts.append(
                f"<div class='deau-plant-hdr'><span class='deau-plant-title'>{si_name}</span>"
                f"{_safe_tag('Interface')}{model_tag}</div>"
            )

            ports = ports_by_si.get(si_id, [])
            port_ids_rendered: set[int | None] = set()
            for port in ports:
                pid = int(port["signal_interface_port_id"])
                port_ids_rendered.add(pid)
                port_label = _esc(port.get("port_identifier") or "Unnamed port")
                wired_sensors = sensors_by_si_port.get((si_id, pid), [])
                port_channels = channels_by_si_port.get((si_id, pid), [])
                parts.append(_render_port_slot_html(port_label, wired_sensors, port_channels))

            # Include interface-level (no-port) wiring or channels when present or when no ports exist.
            unported_sensors = sensors_by_si_port.get((si_id, None), [])
            unported_channels = channels_by_si_port.get((si_id, None), [])
            if unported_sensors or unported_channels or not port_ids_rendered:
                parts.append(
                    _render_port_slot_html(
                        "Interface-level (no port)",
                        unported_sensors,
                        unported_channels,
                    )
                )

            parts.append("</div>")
        parts.append("</div>")
    return "".join(parts)


def _render_port_slot_html(
    port_label_escaped: str,
    wired_sensors: list[str],
    channel_tags: list[str],
) -> str:
    mux_tag = (
        _safe_tag(f"{len(wired_sensors)} sensors shared")
        if len(wired_sensors) > 1
        else ""
    )
    if wired_sensors:
        sensors_html = "".join(
            f"<div class='deau-plant-sensor'><strong class='deau-plant-code'>{_esc(s)}</strong></div>"
            for s in wired_sensors
        )
    else:
        sensors_html = "<div class='deau-plant-muted'>No sensor wired</div>"

    n_ch = len(channel_tags)
    if n_ch:
        shown_tags = ", ".join(channel_tags[:6])
        if n_ch > 6:
            shown_tags += f" (+{n_ch - 6} more)"
        ch_label = f"{n_ch} channel{'s' if n_ch != 1 else ''}: {shown_tags}"
    else:
        ch_label = "0 channels"

    return (
        "<div class='deau-plant-point'>"
        f"<div class='deau-plant-hdr'><span class='deau-plant-sub'>{port_label_escaped}</span>{mux_tag}</div>"
        f"{sensors_html}"
        f"<div class='deau-plant-channels'>{_esc(ch_label)}</div>"
        "</div>"
    )


def _readings_count_text(count: int) -> str:
    return f"{count:,} stored reading{'s' if count != 1 else ''}"


def _format_channel_counts(rows: list[dict]) -> str:
    return ", ".join(
        f"{row.get('name') or 'unnamed channel'} ({row['observations']:,})"
        for row in rows
    )


def _render_impact_preview(previews: list[dict]) -> None:
    if not previews:
        return
    with st.container(border=True):
        st.markdown("**Effect on stored readings**")
        for preview in previews:
            since = moment(preview.get("effective_from"))
            if preview.get("kind") == "move":
                moved = preview.get("changing_place") or []
                total = sum(int(r.get("observations", 0)) for r in moved)
                if total:
                    st.markdown(
                        f"- {_readings_count_text(total)} from {since} on will change place: "
                        f"{_format_channel_counts(moved)}."
                    )
                else:
                    st.markdown(
                        f"- No stored readings are dated {since} or later, so none change place."
                    )
            else:
                leaving = preview.get("leaving") or []
                joining = preview.get("joining") or []
                n_out = sum(int(r.get("observations", 0)) for r in leaving)
                n_in = sum(int(r.get("observations", 0)) for r in joining)
                if n_out:
                    st.markdown(
                        f"- {_readings_count_text(n_out)} from {since} on will stop belonging to this sensor: "
                        f"{_format_channel_counts(leaving)}."
                    )
                if n_in:
                    st.markdown(
                        f"- {_readings_count_text(n_in)} from {since} on will start belonging to this sensor: "
                        f"{_format_channel_counts(joining)}."
                    )
                if not n_out and not n_in:
                    st.markdown(
                        f"- No stored readings are dated {since} or later, so none change sensor."
                    )
            undetermined = preview.get("undetermined") or []
            if undetermined:
                n_und = sum(int(r.get("observations", 0)) for r in undetermined)
                st.markdown(
                    f"- {_readings_count_text(n_und)} ({_format_channel_counts(undetermined)}) "
                    "sit on a shared interface without a port and are not counted above."
                )


def _topological_unit_order(units_to_create: dict[str, dict]) -> list[str]:
    """Order new process unit names so parents precede children, breaking any cycles safely."""
    ordered: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def _visit(name: str) -> None:
        if name in visited or name in visiting:
            return
        visiting.add(name)
        parent = units_to_create[name].get("parent_name")
        if parent and parent in units_to_create and parent != name:
            _visit(parent)
        visiting.discard(name)
        visited.add(name)
        ordered.append(name)

    for unit_name in units_to_create:
        _visit(unit_name)
    return ordered


def _derive_unique_tag(base_name: str, preferred_tag: str | None, used_tags: set[str]) -> str:
    """Return a non-empty P&ID tag unique at the site, deriving from the name when blank."""
    candidate = (preferred_tag or "").strip() or base_name.strip()
    candidate = candidate[:100]
    if candidate not in used_tags:
        used_tags.add(candidate)
        return candidate
    suffix = 2
    while True:
        tail = f"-{suffix}"
        trimmed = f"{candidate[: 100 - len(tail)]}{tail}"
        if trimmed not in used_tags:
            used_tags.add(trimmed)
            return trimmed
        suffix += 1


# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------


def _load_site_topology(
    site_id: int,
    equipment_lookup: list[dict],
) -> dict[str, Any]:
    """Load process units, sampling points, installed sensors, wiring, loggers, and channels."""
    now_iso = datetime.now(timezone.utc).isoformat()
    errors: list[str] = []

    try:
        process_units = api_client.list_process_units(site_id=site_id)
    except APIError as exc:
        errors.append(explain(exc, action="loaded"))
        process_units = []

    try:
        sampling_points = api_client.list_site_sampling_locations(site_id)
    except APIError as exc:
        errors.append(explain(exc, action="loaded"))
        sampling_points = []

    try:
        cal_listing = api_client.list_sensors_by_last_calibration(site_id=site_id)
        cal_sensors = list(cal_listing.get("sensors") or [])
    except APIError:
        cal_listing = {"sensors": [], "unclassified_count": 0}
        cal_sensors = []

    try:
        raw_eq = api_client.list_equipment(page_size=500)
        eq_items = raw_eq.get("items", []) if isinstance(raw_eq, dict) else list(raw_eq)
    except APIError:
        eq_items = []
    eq_details = {int(e["equipment_id"]): e for e in eq_items if e.get("equipment_id") is not None}

    try:
        das_lookup = api_client.list_das_lookup()
    except APIError:
        das_lookup = []

    try:
        raw_ifaces = api_client.list_signal_interfaces(page_size=500)
        interfaces = raw_ifaces.get("items", []) if isinstance(raw_ifaces, dict) else list(raw_ifaces)
    except APIError:
        try:
            interfaces = api_client.list_signal_interfaces_lookup()
        except APIError:
            interfaces = []

    try:
        raw_channels = api_client.list_channels(page_size=1000)
        channels = raw_channels.get("items", []) if isinstance(raw_channels, dict) else list(raw_channels)
    except APIError:
        channels = []

    sp_by_id = {int(sp["id"]): sp for sp in sampling_points if sp.get("id") is not None}
    unit_by_id = {
        int(u["id"] if u.get("id") is not None else u["process_unit_id"]): u
        for u in process_units
        if u.get("id") is not None or u.get("process_unit_id") is not None
    }

    # Combine calibrated active sensors with any other equipment currently placed at this site.
    site_sensors_by_id: dict[int, dict] = {}
    for sensor in cal_sensors:
        eq_id = int(sensor["equipment_id"])
        site_sensors_by_id[eq_id] = dict(sensor)

    for eq in equipment_lookup:
        eq_id = int(eq["equipment_id"])
        if eq_id in site_sensors_by_id:
            continue
        try:
            loc = api_client.get_location_at_time(eq_id, now_iso)
        except APIError:
            loc = {}
        sp_id = loc.get("sampling_point_id")
        if sp_id is not None and int(sp_id) in sp_by_id:
            detail = eq_details.get(eq_id, {})
            site_sensors_by_id[eq_id] = {
                "equipment_id": eq_id,
                "identifier": eq.get("identifier") or detail.get("identifier") or "Unnamed sensor",
                "model_name": detail.get("model_name"),
                "sampling_point_id": int(sp_id),
                "sampling_point_name": sp_by_id[int(sp_id)].get("name"),
                "last_calibration_at": None,
                "age_days": None,
            }

    # Resolve current wiring for each installed sensor at this site.
    channel_wiring_by_eq: dict[int, dict] = {}
    for ch in channels:
        ch_eq = ch.get("equipment_id")
        if ch_eq is not None and int(ch_eq) not in channel_wiring_by_eq and ch.get("signal_interface_id") is not None:
            channel_wiring_by_eq[int(ch_eq)] = {
                "signal_interface_id": int(ch["signal_interface_id"]),
                "signal_interface_name": ch.get("signal_interface_name"),
                "signal_interface_port_id": ch.get("signal_interface_port_id"),
                "signal_interface_port_identifier": ch.get("signal_interface_port_identifier"),
            }

    site_sensors = sorted(
        site_sensors_by_id.values(),
        key=lambda s: str(s.get("identifier") or "").lower(),
    )

    iface_by_id = {
        int(iface["signal_interface_id"]): iface
        for iface in interfaces
        if iface.get("signal_interface_id") is not None
    }
    das_name_by_id = {
        int(d["das_id"]): d["name"]
        for d in das_lookup
        if d.get("das_id") is not None
    }

    sensors_by_si_port: dict[tuple[int, int | None], list[str]] = {}
    wired_si_ids: set[int] = set()

    for sensor in site_sensors:
        eq_id = int(sensor["equipment_id"])
        wiring: dict = {}
        try:
            wiring = api_client.get_wiring_at_time(eq_id, now_iso) or {}
        except APIError:
            wiring = {}
        if wiring.get("signal_interface_id") is None and eq_id in channel_wiring_by_eq:
            wiring = channel_wiring_by_eq[eq_id]

        si_id = wiring.get("signal_interface_id")
        port_id = wiring.get("signal_interface_port_id")
        port_ident = wiring.get("signal_interface_port_identifier")
        si_name = wiring.get("signal_interface_name")
        das_name = None
        if si_id is not None:
            si_id = int(si_id)
            wired_si_ids.add(si_id)
            iface = iface_by_id.get(si_id)
            if iface:
                si_name = si_name or iface.get("name")
                das_name = iface.get("das_name") or das_name_by_id.get(
                    iface.get("data_acquisition_system_id", -1)
                )
            key = (si_id, int(port_id) if port_id is not None else None)
            sensors_by_si_port.setdefault(key, [])
            ident = str(sensor.get("identifier") or "Unnamed sensor")
            if ident not in sensors_by_si_port[key]:
                sensors_by_si_port[key].append(ident)

        sensor["signal_interface_id"] = si_id
        sensor["signal_interface_name"] = si_name
        sensor["das_name"] = das_name
        sensor["signal_interface_port_id"] = int(port_id) if port_id is not None else None
        sensor["signal_interface_port_identifier"] = port_ident

    # Include any additional sensors wired to the same interfaces via channels (truthful multiplexing).
    visible_das_ids = {
        int(iface_by_id[si_id]["data_acquisition_system_id"])
        for si_id in wired_si_ids
        if si_id in iface_by_id and iface_by_id[si_id].get("data_acquisition_system_id") is not None
    }
    if wired_si_ids:
        visible_interfaces = [
            iface
            for iface in interfaces
            if int(iface["signal_interface_id"]) in wired_si_ids
            or (
                iface.get("data_acquisition_system_id") is not None
                and int(iface["data_acquisition_system_id"]) in visible_das_ids
            )
        ]
    else:
        visible_interfaces = []

    visible_si_ids = {int(i["signal_interface_id"]) for i in visible_interfaces}
    channels_by_si_port: dict[tuple[int, int | None], list[str]] = {}
    for ch in channels:
        ch_si = ch.get("signal_interface_id")
        if ch_si is None or int(ch_si) not in visible_si_ids:
            continue
        ch_si_id = int(ch_si)
        ch_port_raw = ch.get("signal_interface_port_id")
        ch_port_id = int(ch_port_raw) if ch_port_raw is not None else None
        ch_label = str(ch.get("tag_name") or ch.get("display_name") or "Channel")
        channels_by_si_port.setdefault((ch_si_id, ch_port_id), []).append(ch_label)
        ch_eq_ident = ch.get("equipment_identifier")
        if ch_eq_ident:
            bucket = sensors_by_si_port.setdefault((ch_si_id, ch_port_id), [])
            if str(ch_eq_ident) not in bucket:
                bucket.append(str(ch_eq_ident))

    ports_by_si: dict[int, list[dict]] = {}
    for iface in visible_interfaces:
        si_id = int(iface["signal_interface_id"])
        try:
            ports_by_si[si_id] = api_client.list_signal_interface_ports(si_id)
        except APIError:
            ports_by_si[si_id] = []

    # Group visible interfaces by Logger (DAS).
    grouped_das: dict[str, list[dict]] = {}
    for iface in visible_interfaces:
        das_label = (
            iface.get("das_name")
            or das_name_by_id.get(iface.get("data_acquisition_system_id", -1))
            or "Unassigned logger"
        )
        grouped_das.setdefault(str(das_label), []).append(iface)

    das_groups = [
        {"das_name": das_name, "interfaces": ifaces}
        for das_name, ifaces in sorted(grouped_das.items(), key=lambda kv: kv[0].lower())
    ]

    return {
        "errors": errors,
        "process_units": process_units,
        "sampling_points": sampling_points,
        "sp_by_id": sp_by_id,
        "unit_by_id": unit_by_id,
        "site_sensors": site_sensors,
        "cal_listing": cal_listing,
        "das_groups": das_groups,
        "visible_interfaces": visible_interfaces,
        "ports_by_si": ports_by_si,
        "sensors_by_si_port": sensors_by_si_port,
        "channels_by_si_port": channels_by_si_port,
        "channels": channels,
    }


def _bump_topology_cache() -> None:
    st.session_state["_plant_cache_bust"] = int(st.session_state.get("_plant_cache_bust", 0)) + 1
    st.session_state.pop("_plant_topo_cache", None)
    try:
        api_client.clear_lookup_caches()
    except Exception:
        pass


def _token_fingerprint() -> str:
    token = st.session_state.get("access_token") or ""
    user = st.session_state.get("user") or {}
    return f"{hash(token)}:{user.get('org_id')}:{user.get('user_id')}"


def _get_site_topology(site_id: int, equipment_lookup: list[dict]) -> dict[str, Any]:
    """Return site topology cached briefly in session state per site, bust counter, and auth."""
    bust = int(st.session_state.get("_plant_cache_bust", 0))
    cache_key = (int(site_id), bust, _token_fingerprint())
    cache: dict[tuple[int, int, str], tuple[float, dict[str, Any]]] = st.session_state.setdefault(
        "_plant_topo_cache", {}
    )
    now = time.monotonic()
    entry = cache.get(cache_key)
    if entry is not None:
        ts, cached_topo = entry
        if (now - ts) < _TOPO_CACHE_TTL_SECONDS:
            return cached_topo
    topo = _load_site_topology(int(site_id), equipment_lookup)
    cache.clear()
    cache[cache_key] = (now, topo)
    return topo


# ---------------------------------------------------------------------------
# Tab 1: Map & Cables (plus inline Move/Rewire and Site Event panels)
# ---------------------------------------------------------------------------


def _render_sensor_table_mirror(topology: dict[str, Any]) -> None:
    st.subheader("Sensors at this site")
    sensors = topology["site_sensors"]
    if not sensors:
        st.info("No sensors are currently installed at this site.")
        return

    sp_by_id = topology["sp_by_id"]
    unit_by_id = topology["unit_by_id"]
    rows = []
    for sensor in sensors:
        sp_id = sensor.get("sampling_point_id")
        sp = sp_by_id.get(int(sp_id)) if sp_id is not None else None
        sp_name = (sp or {}).get("name") or sensor.get("sampling_point_name") or "Unassigned"
        pu_id = (sp or {}).get("process_unit_id")
        pu = unit_by_id.get(int(pu_id)) if pu_id is not None else None
        place = f"{sp_name} ({pu['name']})" if pu and pu.get("name") else sp_name

        if sensor.get("signal_interface_name"):
            if sensor.get("das_name"):
                iface_text = f"{sensor['das_name']} · {sensor['signal_interface_name']}"
            else:
                iface_text = str(sensor["signal_interface_name"])
            port_text = (
                str(sensor["signal_interface_port_identifier"])
                if sensor.get("signal_interface_port_identifier")
                else _NO_PORT_LABEL
            )
        else:
            iface_text = "Unwired"
            port_text = "—"

        rows.append(
            {
                "Sensor": sensor.get("identifier") or "Unnamed sensor",
                "Model": sensor.get("model_name") or "—",
                "Place": place,
                "Logger / Signal Interface": iface_text,
                "Current Port": port_text,
                "Last Calibration": _calibration_table_text(sensor),
            }
        )

    st.dataframe(
        pd.DataFrame(rows),
        width="stretch",
        hide_index=True,
        column_config={
            "Sensor": st.column_config.TextColumn("Sensor", width=122, help="Installed sensor identifier."),
            "Model": st.column_config.TextColumn("Model", width=148, help="Equipment model name."),
            "Place": st.column_config.TextColumn("Place", width=210, help="Sampling point and parent process unit."),
            "Logger / Signal Interface": st.column_config.TextColumn(
                "Logger / Signal Interface",
                width=215,
                help="Data acquisition logger and signal interface the sensor is wired to.",
            ),
            "Current Port": st.column_config.TextColumn(
                "Current Port", width=88, help="Active port on the signal interface, or No port."
            ),
            "Last Calibration": st.column_config.TextColumn(
                "Last Calibration", width=245, help="Latest recorded calibration timestamp and elapsed age."
            ),
        },
    )


def _render_move_rewire_panel(
    *,
    sites: list[dict],
    current_site_id: int,
    equipment_lookup: list[dict],
    event_kinds: list[dict],
) -> None:
    if not equipment_lookup:
        st.info("No equipment is registered yet.")
        return

    eq_labels = _unique_labels(
        equipment_lookup, "equipment_id", lambda e: e.get("identifier") or "Unnamed sensor"
    )
    eq_ids = list(eq_labels)
    selected_eq_id = st.selectbox(
        "Sensor *",
        options=eq_ids,
        format_func=lambda eid: eq_labels[eid],
        key="plant_mr_equipment",
        help="Choose the sensor or instrument whose place or wiring changed.",
    )
    if selected_eq_id is None:
        return

    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        cur_loc = api_client.get_location_at_time(selected_eq_id, now_iso) or {}
    except APIError:
        cur_loc = {}
    try:
        cur_wiring = api_client.get_wiring_at_time(selected_eq_id, now_iso) or {}
    except APIError:
        cur_wiring = {}

    cur_place = cur_loc.get("sampling_point_name") or "Unassigned"
    cur_si = cur_wiring.get("signal_interface_name") or "Unwired"
    cur_port = cur_wiring.get("signal_interface_port_identifier")
    cur_wiring_text = f"{cur_si} ({cur_port})" if cur_port else cur_si
    st.caption(f"Current place: **{cur_place}** · Current wiring: **{cur_wiring_text}**")

    action = st.radio(
        "Change type",
        ["Move to another place", "Rewire to another interface / port", "Both"],
        horizontal=True,
        key="plant_mr_action",
        help="Move updates where the sensor sits; Rewire updates what logger interface and port it plugs into.",
    )
    do_move = action in ("Move to another place", "Both")
    do_rewire = action in ("Rewire to another interface / port", "Both")

    dest_sp_id: int | None = None
    campaign_id: int | None = None
    if do_move:
        site_labels = _unique_labels(sites, "site_id", lambda s: s.get("name") or "Unnamed site")
        site_ids = list(site_labels)
        default_site_idx = site_ids.index(current_site_id) if current_site_id in site_ids else 0
        dest_site_id = st.selectbox(
            "Destination site *",
            options=site_ids,
            index=default_site_idx,
            format_func=lambda sid: site_labels[sid],
            key="plant_mr_dest_site",
            help="Site where the sensor will be installed (cross-site moves are supported).",
        )
        site_sps: list[dict] = []
        if dest_site_id is not None:
            try:
                site_sps = api_client.list_site_sampling_locations(dest_site_id)
            except APIError as exc:
                st.error(explain(exc, action="loaded"))
        if site_sps:
            sp_labels = _unique_labels(site_sps, "id", lambda sp: sp.get("name") or "Unnamed point")
            dest_sp_id = st.selectbox(
                "Destination sampling point *",
                options=list(sp_labels),
                format_func=lambda sid: sp_labels[sid],
                key=f"plant_mr_dest_sp_{dest_site_id}",
                help="Sampling point where this sensor will sit from the effective time on.",
            )
        else:
            st.warning("No sampling points found at the destination site.")

        try:
            campaigns = api_client.list_campaigns_lookup()
        except APIError:
            campaigns = []
        camp_labels = _unique_labels(campaigns, "campaign_id", lambda c: c.get("name") or "Campaign")
        camp_choices: list[int | None] = [None, *camp_labels]
        campaign_id = st.selectbox(
            "Campaign (optional)",
            options=camp_choices,
            format_func=lambda cid: _NO_CAMPAIGN_LABEL if cid is None else camp_labels[cid],
            key="plant_mr_campaign",
            help="Associate this placement with a campaign, or leave blank.",
        )

    dest_si_id: int | None = None
    dest_port_id: int | None = None
    has_ports = False
    port_chosen = True
    ports_failed = False
    if do_rewire:
        try:
            si_opts = api_client.list_signal_interfaces_lookup()
        except APIError as exc:
            st.error(explain(exc, action="loaded"))
            si_opts = []

        if si_opts:
            si_labels = _unique_labels(
                si_opts,
                "signal_interface_id",
                lambda s: f"{s['das_name']} · {s['name']}" if s.get("das_name") else s.get("name", "Interface"),
            )
            dest_si_id = st.selectbox(
                "Destination signal interface *",
                options=list(si_labels),
                format_func=lambda sid: si_labels[sid],
                key="plant_mr_dest_si",
                help="Signal interface this sensor will be plugged into.",
            )
        else:
            st.warning("No signal interfaces available.")

        port_opts: list[dict] = []
        if dest_si_id is not None:
            try:
                port_opts = api_client.list_signal_interface_ports(dest_si_id)
            except APIError as exc:
                ports_failed = True
                st.error(explain(exc, action="loaded"))

        if port_opts:
            has_ports = True
            port_labels = _unique_labels(
                port_opts, "signal_interface_port_id", lambda p: p.get("port_identifier") or "Port"
            )
            port_choices: list[int | str | None] = [None, *port_labels, _NO_PORT_LABEL]
            selected_port = st.selectbox(
                "Destination port *",
                options=port_choices,
                index=0,
                format_func=lambda p: (
                    NONE_LABEL
                    if p is None
                    else (_NO_PORT_LABEL if p == _NO_PORT_LABEL else port_labels[int(p)])
                ),
                key=f"plant_mr_dest_port_{selected_eq_id}_{dest_si_id}",
                help="Explicitly choose the destination port, or 'No port' to wire at the interface level.",
            )
            port_chosen = selected_port is not None
            dest_port_id = (
                None
                if selected_port is None or selected_port == _NO_PORT_LABEL
                else int(selected_port)
            )
        elif dest_si_id is not None and not ports_failed:
            st.caption("This interface has no ports defined; the sensor will wire at the interface level.")

    when_mode = st.radio(
        "When did this happen?",
        ["Just now", "Another time"],
        horizontal=True,
        key="plant_mr_when_mode",
        help="Choose whether the change took effect right now or at another date and time.",
    )
    if when_mode == "Another time":
        now_local = local_now()
        c_date, c_time, c_tz = st.columns([2, 2, 3])
        with c_date:
            eff_date = st.date_input(
                "Date *",
                value=now_local.date(),
                key="plant_mr_date",
                help="Local calendar date when the change took effect.",
            )
        with c_time:
            eff_time = st.time_input(
                "Time *",
                value=now_local.time().replace(second=0, microsecond=0),
                step=60,
                key="plant_mr_time",
                help="Local wall-clock time when the change took effect.",
            )
        with c_tz:
            tz = timezone_selector(
                key="plant_mr_tz",
                label="Timezone *",
                help="Timezone of the date and time above; converted to UTC on submit.",
            )
        eff_utc = datetime.combine(eff_date, eff_time, tzinfo=tz).astimezone(timezone.utc)
        st.caption(f"Will be recorded as **{moment(eff_utc)}**")
    else:
        eff_utc = datetime.now(timezone.utc)

    note = st.text_area(
        "Note (optional)",
        key="plant_mr_note",
        help="Optional explanation for the move or wiring change.",
    )

    add_event = st.checkbox(
        "Also record an equipment event",
        value=False,
        key="plant_mr_add_event",
        help="Attach a lifecycle event (such as maintenance or calibration) in the same request.",
    )
    event_kind_id: int | None = None
    event_note: str = ""
    if add_event:
        if event_kinds:
            ek_labels = _unique_labels(event_kinds, "event_kind_id", lambda k: k.get("name") or "Event")
            event_kind_id = st.selectbox(
                "Event kind *",
                options=list(ek_labels),
                format_func=lambda kid: ek_labels[kid],
                key="plant_mr_event_kind",
                help=describe("Event", "event_kind_id"),
            )
            event_note = st.text_input(
                "Event note (optional)",
                key="plant_mr_event_note",
                help=describe("Event", "notes"),
            )
        else:
            st.warning("No event kinds available.")

    def _validate() -> list[str]:
        errs: list[str] = []
        if do_move and dest_sp_id is None:
            errs.append("Choose a destination sampling point.")
        if do_rewire:
            if dest_si_id is None:
                errs.append("Choose a destination signal interface.")
            if ports_failed:
                errs.append("Ports could not be loaded for this interface. Reload and try again.")
            elif has_ports and not port_chosen:
                errs.append(f"Choose a destination port, or '{_NO_PORT_LABEL}'.")
        if add_event and event_kind_id is None:
            errs.append("Choose an event kind or uncheck the event option.")
        return errs

    preview_sig = (
        selected_eq_id,
        action,
        dest_sp_id if do_move else None,
        dest_si_id if do_rewire else None,
        dest_port_id if do_rewire else None,
        when_mode,
        eff_utc.isoformat() if when_mode == "Another time" else None,
    )
    if st.session_state.get("_plant_mr_preview_sig") != preview_sig:
        st.session_state.pop("_plant_mr_preview", None)
        st.session_state["_plant_mr_preview_sig"] = preview_sig

    btn_row = st.container(horizontal=True)
    with btn_row:
        preview_clicked = st.button("Preview impact", key="plant_mr_preview_btn")
        save_clicked = st.button("Save change", type="primary", key="plant_mr_save_btn")

    if preview_clicked:
        problems = _validate()
        if problems:
            for problem in problems:
                st.error(problem)
        else:
            previews: list[dict] = []
            try:
                if do_move and dest_sp_id is not None:
                    previews.append(
                        api_client.preview_relocate(selected_eq_id, dest_sp_id, eff_utc.isoformat())
                    )
                if do_rewire and dest_si_id is not None:
                    previews.append(
                        api_client.preview_rewire(
                            selected_eq_id, dest_si_id, eff_utc.isoformat(), dest_port_id
                        )
                    )
                st.session_state["_plant_mr_preview"] = previews
            except APIError as exc:
                st.error(explain(exc, action="previewed"))

    if st.session_state.get("_plant_mr_preview"):
        _render_impact_preview(st.session_state["_plant_mr_preview"])

    if save_clicked:
        problems = _validate()
        if problems:
            for problem in problems:
                st.error(problem)
            return

        event_payload: dict | None = None
        if add_event and event_kind_id is not None:
            event_payload = {
                "event_kind_id": event_kind_id,
                "is_instantaneous": True,
                "notes": (event_note or note or None),
                "readings": [],
                "curves": [],
            }

        relocated = False
        try:
            if do_move and dest_sp_id is not None:
                relocate_body: dict[str, Any] = {
                    "sampling_point_id": dest_sp_id,
                    "valid_from": eff_utc.isoformat(),
                }
                if campaign_id is not None:
                    relocate_body["campaign_id"] = campaign_id
                if note.strip():
                    relocate_body["notes"] = note.strip()
                if event_payload is not None:
                    relocate_body["event"] = event_payload
                    event_payload = None
                api_client.relocate_equipment(selected_eq_id, relocate_body)
                relocated = True

            if do_rewire and dest_si_id is not None:
                rewire_body: dict[str, Any] = {
                    "signal_interface_id": dest_si_id,
                    "valid_from": eff_utc.isoformat(),
                }
                if dest_port_id is not None:
                    rewire_body["signal_interface_port_id"] = dest_port_id
                if note.strip():
                    rewire_body["note"] = note.strip()
                if event_payload is not None:
                    rewire_body["event"] = event_payload
                api_client.rewire_equipment(selected_eq_id, rewire_body)
        except APIError as exc:
            if relocated:
                _bump_topology_cache()
                st.warning(
                    f"Relocation for {eq_labels[selected_eq_id]} already succeeded, "
                    "but the rewire failed. Switch the change type to 'Rewire to another "
                    "interface / port' to retry only the rewire."
                )
            st.error(explain(exc, action="saved"))
            return

        st.session_state.pop("_plant_mr_preview", None)
        _bump_topology_cache()
        st.session_state["_plant_flash"] = f"Saved change for {eq_labels[selected_eq_id]}."
        st.rerun()


def _load_event_targets(
    arc_field: str,
    *,
    current_site_id: int,
    sites: list[dict],
    topology: dict[str, Any],
    equipment_lookup: list[dict],
) -> tuple[dict[int, str], int | None]:
    """Return ``(id -> label, default_id)`` for one of the 8 event target kinds."""
    if arc_field == "equipment_id":
        labels = _unique_labels(
            equipment_lookup, "equipment_id", lambda e: e.get("identifier") or "Unnamed sensor"
        )
        return labels, next(iter(labels), None)

    if arc_field == "site_id":
        labels = _unique_labels(sites, "site_id", lambda s: s.get("name") or "Unnamed site")
        default = current_site_id if current_site_id in labels else next(iter(labels), None)
        return labels, default

    if arc_field == "sampling_point_id":
        try:
            all_sps = api_client.list_all_sampling_locations()
        except APIError:
            all_sps = list(topology["sampling_points"])
        labels = _unique_labels(
            all_sps,
            "id",
            lambda sp: (
                f"{sp['site_name']} · {sp['name']}"
                if sp.get("site_name")
                else sp.get("name", "Sampling point")
            ),
        )
        site_sp = next(
            (int(sp["id"]) for sp in topology["sampling_points"] if int(sp["id"]) in labels),
            next(iter(labels), None),
        )
        return labels, site_sp

    if arc_field == "process_unit_id":
        try:
            units = api_client.list_process_units_lookup()
        except APIError:
            units = list(topology["process_units"])
        labels = _unique_labels(
            units,
            "id",
            lambda u: (
                f"{u['name']} ({u['tag']})"
                if u.get("tag")
                and str(u["tag"]).strip().lower() != str(u.get("name") or "").strip().lower()
                else u.get("name", "Process unit")
            ),
        )
        site_unit = next(
            (int(u["id"]) for u in topology["process_units"] if u.get("id") in labels),
            next(iter(labels), None),
        )
        return labels, site_unit

    if arc_field == "signal_interface_id":
        try:
            ifaces = api_client.list_signal_interfaces_lookup()
        except APIError:
            ifaces = list(topology["visible_interfaces"])
        labels = _unique_labels(
            ifaces,
            "signal_interface_id",
            lambda s: f"{s['das_name']} · {s['name']}" if s.get("das_name") else s.get("name", "Interface"),
        )
        return labels, next(iter(labels), None)

    if arc_field == "data_acquisition_system_id":
        try:
            das_list = api_client.list_das_lookup()
        except APIError:
            das_list = []
        labels = _unique_labels(das_list, "das_id", lambda d: d.get("name") or "Logger")
        return labels, next(iter(labels), None)

    if arc_field == "channel_id":
        try:
            ch_list = api_client.list_channel_lookup()
        except APIError:
            ch_list = [
                {
                    "channel_id": c["channel_id"],
                    "name": c.get("display_name") or c.get("tag_name") or "Channel",
                }
                for c in topology["channels"]
                if c.get("channel_id") is not None
            ]
        labels = _unique_labels(ch_list, "channel_id", lambda c: c.get("name") or "Channel")
        return labels, next(iter(labels), None)

    # campaign_id
    try:
        camps = api_client.list_campaigns_lookup()
    except APIError:
        camps = []
    labels = _unique_labels(camps, "campaign_id", lambda c: c.get("name") or "Campaign")
    return labels, next(iter(labels), None)


def _render_site_event_panel(
    *,
    current_site_id: int,
    sites: list[dict],
    topology: dict[str, Any],
    equipment_lookup: list[dict],
    event_kinds: list[dict],
) -> None:
    kind_labels_list = [label for label, _ in _EVENT_TARGET_KINDS]
    arc_by_label = dict(_EVENT_TARGET_KINDS)

    chosen_target_kind = st.selectbox(
        "Target kind *",
        options=kind_labels_list,
        key="plant_ev_target_kind",
        help="What kind of plant entity this event applies to.",
    )
    arc_field = arc_by_label[chosen_target_kind]

    target_labels, default_target = _load_event_targets(
        arc_field,
        current_site_id=current_site_id,
        sites=sites,
        topology=topology,
        equipment_lookup=equipment_lookup,
    )
    target_id: int | None = None
    if target_labels:
        target_ids = list(target_labels)
        default_idx = target_ids.index(default_target) if default_target in target_ids else 0
        target_id = st.selectbox(
            f"{chosen_target_kind} *",
            options=target_ids,
            index=default_idx,
            format_func=lambda tid: target_labels[tid],
            key=f"plant_ev_target_{arc_field}",
            help=f"Choose the specific {chosen_target_kind.lower()} affected by this event.",
        )
    else:
        st.info(f"No {chosen_target_kind.lower()} records available yet.")

    event_kind_id: int | None = None
    event_kind_name = ""
    if event_kinds:
        ek_opts = kind_options(event_kinds, "event_kind_id")
        ek_labels = [o["label"] for o in ek_opts]
        chosen_ek = st.selectbox(
            "Event kind *",
            options=ek_labels,
            key="plant_ev_kind",
            help=describe("Event", "event_kind_id"),
        )
        kind_caption(ek_opts, chosen_ek)
        event_kind_id = resolve_id(chosen_ek, ek_opts)
        if event_kind_id is not None:
            matched_ek = next(
                (
                    k
                    for k in event_kinds
                    if (
                        k.get("event_kind_id")
                        if k.get("event_kind_id") is not None
                        else k.get("id")
                    )
                    == event_kind_id
                ),
                None,
            )
            event_kind_name = str((matched_ek or {}).get("name") or "")
    else:
        st.warning("No event kinds available.")

    ek_name_lower = event_kind_name.strip().lower()
    supports_readings = ek_name_lower in _READING_EVENT_KINDS
    requires_reference = ek_name_lower in _REFERENCE_REQUIRED_EVENT_KINDS

    when_mode = st.radio(
        "When did it happen?",
        ["Just now", "Another time"],
        horizontal=True,
        key="plant_ev_when_mode",
        help="Record an event happening right now, or specify another date and time.",
    )
    now_local = local_now()
    tz: ZoneInfo = ZoneInfo("UTC")
    if when_mode == "Another time":
        c_date, c_time, c_tz = st.columns([2, 2, 3])
        with c_date:
            start_d = st.date_input(
                "Start date *",
                value=now_local.date(),
                key="plant_ev_start_date",
                help="Local calendar date when the event started.",
            )
        with c_time:
            start_t = st.time_input(
                "Start time *",
                value=now_local.time().replace(second=0, microsecond=0),
                step=60,
                key="plant_ev_start_time",
                help="Local time when the event started.",
            )
        with c_tz:
            tz = timezone_selector(
                key="plant_ev_tz",
                label="Timezone *",
                help="Timezone for the event timestamps; converted to UTC on save.",
            )
        start_utc = datetime.combine(start_d, start_t, tzinfo=tz).astimezone(timezone.utc)
    else:
        start_utc = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        tz = now_local.tzinfo if isinstance(now_local.tzinfo, ZoneInfo) else ZoneInfo("UTC")

    has_end = st.checkbox(
        "Include end time",
        value=False,
        key="plant_ev_has_end",
        help="Leave unchecked for a point-in-time event; check to record a duration.",
    )
    end_utc: datetime | None = None
    if has_end:
        ec1, ec2 = st.columns(2)
        with ec1:
            end_d = st.date_input(
                "End date",
                value=start_utc.astimezone(tz).date(),
                key="plant_ev_end_date",
                help="Local calendar date when the event ended.",
            )
        with ec2:
            end_t = st.time_input(
                "End time",
                value=start_utc.astimezone(tz).time().replace(second=0, microsecond=0),
                step=60,
                key="plant_ev_end_time",
                help="Local time when the event ended.",
            )
        end_utc = datetime.combine(end_d, end_t, tzinfo=tz).astimezone(timezone.utc)
        st.caption(f"Event interval: **{span(start_utc, end_utc)}**")
    else:
        st.caption(f"Event timestamp: **{moment(start_utc)}**")

    notes = st.text_area(
        "Notes (optional)",
        max_chars=max_length("Event", "notes"),
        key="plant_ev_notes",
        help=describe("Event", "notes"),
    )

    # Optional collapsible calibration readings when targeting a sensor or channel
    # on Calibration, Validation, or Cleaning events.
    cal_channel_id: int | None = None
    cal_channel_meta: dict[str, Any] | None = None
    as_found_val: float | None = None
    as_left_val: float | None = None
    ref_source: str = "Standard bottle"
    ref_lot: str = ""
    ref_cert_date: date | None = None
    ref_val: float | None = None
    ref_sp_id: int | None = None

    if arc_field in ("equipment_id", "channel_id") and target_id is not None and supports_readings:
        channels_by_id = {
            int(c["channel_id"]): c
            for c in topology["channels"]
            if c.get("channel_id") is not None
        }
        with st.expander("Calibration readings (optional)", expanded=False):
            if arc_field == "channel_id":
                cal_channel_id = target_id
                cal_channel_meta = channels_by_id.get(int(target_id))
            else:
                eq_channels = [
                    c
                    for c in topology["channels"]
                    if c.get("equipment_id") == target_id and c.get("channel_id") is not None
                ]
                if not eq_channels:
                    try:
                        eq_channels = api_client.list_channels(
                            equipment_id=target_id, page_size=200
                        ).get("items", [])
                    except APIError:
                        eq_channels = []
                if eq_channels:
                    ch_labels = _unique_labels(
                        eq_channels,
                        "channel_id",
                        lambda c: c.get("display_name") or c.get("tag_name") or "Channel",
                    )
                    cal_channel_id = st.selectbox(
                        "Channel for calibration reading",
                        options=list(ch_labels),
                        format_func=lambda cid: ch_labels[cid],
                        key=f"plant_ev_cal_ch_{target_id}",
                        help="Select the sensor channel whose as-found / as-left values were read.",
                    )
                    if cal_channel_id is not None:
                        cal_channel_meta = next(
                            (c for c in eq_channels if int(c["channel_id"]) == int(cal_channel_id)),
                            channels_by_id.get(int(cal_channel_id)),
                        )
                else:
                    st.caption("No channels are linked to this sensor yet.")

            if cal_channel_id is not None:
                rc1, rc2 = st.columns(2)
                with rc1:
                    as_found_val = st.number_input(
                        "As-found reading",
                        value=None,
                        format="%.4f",
                        key="plant_ev_as_found",
                        help="Sensor reading before cleaning or adjustment (leave blank to omit).",
                    )
                with rc2:
                    as_left_val = st.number_input(
                        "As-left reading",
                        value=None,
                        format="%.4f",
                        key="plant_ev_as_left",
                        help="Sensor reading after cleaning or adjustment (optional).",
                    )

                if requires_reference:
                    ref_source = st.radio(
                        "Reference source",
                        ["Standard bottle", "Field meter / lab check"],
                        horizontal=True,
                        key="plant_ev_ref_source",
                        help="Calibration and validation readings require a reference standard or field/lab check.",
                    )
                    if ref_source == "Standard bottle":
                        rb1, rb2, rb3 = st.columns(3)
                        with rb1:
                            ref_lot = st.text_input(
                                "Bottle lot",
                                key="plant_ev_ref_lot",
                                help="Lot number of the calibration standard bottle.",
                            )
                        with rb2:
                            ref_val = st.number_input(
                                "Certified value",
                                value=None,
                                format="%.4f",
                                key="plant_ev_ref_certified_val",
                                help="Certified concentration or value of the standard bottle in the channel's unit.",
                            )
                        with rb3:
                            ref_cert_date = st.date_input(
                                "Certificate date",
                                value=local_now().date(),
                                key="plant_ev_ref_cert_date",
                                help="Date printed on the standard bottle certificate (required for new lots).",
                            )
                    else:
                        try:
                            ref_sps = api_client.list_all_sampling_locations()
                        except APIError:
                            ref_sps = list(topology["sampling_points"])
                        ref_sp_labels = _unique_labels(
                            ref_sps,
                            "id",
                            lambda sp: (
                                f"{sp['site_name']} · {sp['name']}"
                                if sp.get("site_name")
                                else sp.get("name", "Sampling point")
                            ),
                        )
                        default_ref_sp: int | None = None
                        if arc_field == "equipment_id":
                            sensor_row = next(
                                (
                                    s
                                    for s in topology["site_sensors"]
                                    if int(s["equipment_id"]) == int(target_id)
                                ),
                                None,
                            )
                            if sensor_row and sensor_row.get("sampling_point_id") in ref_sp_labels:
                                default_ref_sp = int(sensor_row["sampling_point_id"])
                        if default_ref_sp is None:
                            default_ref_sp = next(
                                (
                                    int(sp["id"])
                                    for sp in topology["sampling_points"]
                                    if int(sp["id"]) in ref_sp_labels
                                ),
                                next(iter(ref_sp_labels), None),
                            )
                        rm1, rm2 = st.columns(2)
                        with rm1:
                            if ref_sp_labels:
                                ref_sp_ids = list(ref_sp_labels)
                                ref_sp_idx = (
                                    ref_sp_ids.index(default_ref_sp)
                                    if default_ref_sp in ref_sp_ids
                                    else 0
                                )
                                ref_sp_id = st.selectbox(
                                    "Sampling point",
                                    options=ref_sp_ids,
                                    index=ref_sp_idx,
                                    format_func=lambda sid: ref_sp_labels[sid],
                                    key="plant_ev_ref_sp",
                                    help="Sampling point where the reference meter or lab check was taken.",
                                )
                            else:
                                st.caption("No sampling points available for reference checks.")
                        with rm2:
                            ref_val = st.number_input(
                                "Reference value",
                                value=None,
                                format="%.4f",
                                key="plant_ev_ref_meter_val",
                                help="Value reported by the field meter or laboratory check in the channel's unit.",
                            )

            st.caption("Need a multi-point calibration curve or lab sample lookup?")
            render_page_link("pages/events.py", label="Open full Events & Calibration Curves")

    if st.button("Record event", type="primary", key="plant_ev_submit"):
        if event_kind_id is None or target_id is None:
            st.error("Event kind and target are required.")
            return
        if end_utc is not None and end_utc < start_utc:
            st.error("End time must be at or after start time.")
            return
        if supports_readings and as_left_val is not None and as_found_val is None:
            st.error("Enter an as-found reading before recording an as-left reading.")
            return

        event_body: dict[str, Any] = {
            "event_kind_id": int(event_kind_id),
            "is_instantaneous": not has_end,
            "start_datetime": start_utc.isoformat(),
            arc_field: int(target_id),
        }
        if end_utc is not None:
            event_body["end_datetime"] = end_utc.isoformat()
        if notes.strip():
            event_body["notes"] = notes.strip()

        readings: list[dict[str, Any]] = []
        if supports_readings and cal_channel_id is not None and as_found_val is not None:
            reading: dict[str, Any] = {
                "channel_id": int(cal_channel_id),
                "as_found_value": float(as_found_val),
            }
            if as_left_val is not None:
                reading["as_left_value"] = float(as_left_val)

            if requires_reference:
                ch_info = cal_channel_meta
                if (
                    ch_info is None
                    or ch_info.get("parameter_id") is None
                    or ch_info.get("unit_id") is None
                ):
                    try:
                        fetched = api_client.get_channel(int(cal_channel_id))
                        if isinstance(fetched, dict):
                            ch_info = fetched
                    except APIError:
                        pass
                param_id = (ch_info or {}).get("parameter_id")
                unit_id = (ch_info or {}).get("unit_id")
                if param_id is None or unit_id is None:
                    st.error(
                        "This channel is missing a configured parameter or unit, so a "
                        "calibration reference cannot be recorded here."
                    )
                    return
                if ref_source == "Standard bottle":
                    trimmed_lot = ref_lot.strip()
                    if not trimmed_lot:
                        st.error("Enter the standard bottle lot before saving this calibration reading.")
                        return
                    if ref_val is None:
                        st.error("Enter the certified value for the standard bottle.")
                        return
                    ref_payload: dict[str, Any] = {
                        "parameter_id": int(param_id),
                        "unit_id": int(unit_id),
                        "value": float(ref_val),
                        "lot": trimmed_lot,
                    }
                    if ref_cert_date is not None:
                        ref_payload["certificate_date"] = datetime.combine(
                            ref_cert_date, dt_time.min, tzinfo=timezone.utc
                        ).isoformat()
                    reading["reference"] = ref_payload
                else:
                    if ref_sp_id is None:
                        st.error("Choose a sampling point for the field meter / lab check.")
                        return
                    if ref_val is None:
                        st.error("Enter the reference value for the field meter / lab check.")
                        return
                    reading["reference"] = {
                        "parameter_id": int(param_id),
                        "unit_id": int(unit_id),
                        "value": float(ref_val),
                        "sampling_point_id": int(ref_sp_id),
                    }

            readings.append(reading)

        try:
            api_client.record_event({"event": event_body, "readings": readings, "curves": []})
        except APIError as exc:
            st.error(explain(exc, action="recorded"))
            return

        for key in (
            "plant_ev_notes",
            "plant_ev_as_found",
            "plant_ev_as_left",
            "plant_ev_ref_lot",
            "plant_ev_ref_cert_date",
            "plant_ev_ref_certified_val",
            "plant_ev_ref_meter_val",
        ):
            st.session_state.pop(key, None)
        _bump_topology_cache()
        st.session_state["_plant_flash"] = "Event recorded."
        st.rerun()


def _render_map_and_cables_tab(
    *,
    site_name: str,
    site_id: int,
    sites: list[dict],
    topology: dict[str, Any],
    equipment_lookup: list[dict],
) -> None:
    for err in topology["errors"]:
        st.error(err)

    left_col, right_col = st.columns(2)
    with left_col:
        st.markdown("### Where sensors sit")
        st.markdown(
            render_where_sensors_sit_html(
                site_name,
                topology["process_units"],
                topology["sampling_points"],
                topology["site_sensors"],
            ),
            unsafe_allow_html=True,
        )
    with right_col:
        st.markdown("### What they are plugged into")
        st.markdown(
            render_cables_html(
                topology["das_groups"],
                topology["ports_by_si"],
                topology["sensors_by_si_port"],
                topology["channels_by_si_port"],
            ),
            unsafe_allow_html=True,
        )

    st.divider()
    _render_sensor_table_mirror(topology)

    st.divider()
    try:
        event_kinds = api_client.list_event_kinds_lookup()
    except APIError:
        event_kinds = []

    with st.expander("Move or rewire a sensor", expanded=False):
        _render_move_rewire_panel(
            sites=sites,
            current_site_id=site_id,
            equipment_lookup=equipment_lookup,
            event_kinds=event_kinds,
        )

    with st.expander("Log what happened on site", expanded=False):
        _render_site_event_panel(
            current_site_id=site_id,
            sites=sites,
            topology=topology,
            equipment_lookup=equipment_lookup,
            event_kinds=event_kinds,
        )


# ---------------------------------------------------------------------------
# Tab 2: Add to the plant
# ---------------------------------------------------------------------------


def _render_add_to_plant_tab(
    *,
    current_site: dict | None,
    existing_units: list[dict],
    existing_points: list[dict],
) -> None:
    try:
        site_kinds = api_client.list_site_kinds()
    except APIError:
        site_kinds = []

    try:
        pu_kinds = api_client.list_process_unit_types()
    except APIError:
        pu_kinds = []

    mode_options = (
        ["Add to current site", "Create a new site"]
        if current_site is not None
        else ["Create a new site"]
    )
    mode = st.radio(
        "Target",
        mode_options,
        horizontal=True,
        key="plant_add_mode",
        help="Add process units and sampling points to the selected site, or create a brand-new site.",
    )

    creating_site = mode == "Create a new site"
    ledger_scope = (
        mode,
        int(current_site["site_id"]) if (not creating_site and current_site is not None) else None,
    )
    if st.session_state.get("_plant_add_ledger_scope") != ledger_scope:
        st.session_state.pop("_plant_add_ledger", None)
        st.session_state["_plant_add_ledger_scope"] = ledger_scope

    for prev_err in st.session_state.pop("_plant_add_errors", []):
        st.error(prev_err)

    new_site_name = ""
    new_site_kind_id: int | None = None
    new_site_city = ""
    if creating_site:
        c_name, c_kind, c_city = st.columns([3, 2, 2])
        with c_name:
            new_site_name = st.text_input(
                "Site name *",
                max_chars=max_length("Site", "Name"),
                key="plant_add_site_name",
                help=describe("Site", "Name"),
            )
        with c_kind:
            sk_opts = kind_options(site_kinds, "id")
            sk_labels = [NONE_LABEL, *(o["label"] for o in sk_opts)]
            chosen_sk = st.selectbox(
                "Site kind (optional)",
                options=sk_labels,
                key="plant_add_site_kind",
                help=describe("Site", "SiteKind_ID"),
            )
            new_site_kind_id = (
                resolve_id(chosen_sk, sk_opts) if chosen_sk and chosen_sk != NONE_LABEL else None
            )
        with c_city:
            new_site_city = st.text_input(
                "City (optional)",
                max_chars=max_length("Site", "city"),
                key="plant_add_site_city",
                help="Municipality or city where this site is located.",
            )
    elif current_site is not None:
        st.caption(f"Adding process units and sampling points to **{current_site['name']}**.")
        if org_role() != "admin":
            st.caption(
                "Note: adding sampling points to a site owned by someone else requires site "
                "ownership or organization admin access."
            )

    pu_kind_opts = kind_options(pu_kinds, "process_unit_kind_id")
    pu_kind_labels = [o["label"] for o in pu_kind_opts]

    st.caption(
        "Paste directly from a spreadsheet or add rows below. A two-column table "
        "(Process Unit and Sampling Point) works immediately; P&ID tags are derived "
        "automatically if left blank."
    )

    grid_rows = edit_rows(
        "plant_add",
        "items",
        _ADD_GRID_COLUMNS,
        lambda _seed: {
            "Process Unit": st.column_config.TextColumn(
                "Process Unit",
                help=describe("ProcessUnit", "name"),
            ),
            "P&ID Tag": st.column_config.TextColumn(
                "P&ID Tag",
                help="Optional P&ID tag; derived automatically from the process unit name when blank.",
            ),
            "Unit Kind": st.column_config.SelectboxColumn(
                "Unit Kind",
                options=pu_kind_labels,
                help=describe("ProcessUnit", "process_unit_kind_id"),
            ),
            "Parent Unit": st.column_config.TextColumn(
                "Parent Unit",
                help="Optional parent process unit name at this site.",
            ),
            "Sampling Point": st.column_config.TextColumn(
                "Sampling Point",
                help=describe("SamplingPoint", "sampling_point"),
            ),
            "Description": st.column_config.TextColumn(
                "Description",
                help=describe("SamplingPoint", "description"),
            ),
        },
    )

    # Live merged preview: existing + newly entered units and sampling points.
    base_units = [] if creating_site else existing_units
    base_points = [] if creating_site else existing_points
    existing_unit_names = {u["name"] for u in base_units if u.get("name")}
    existing_point_names = {p["name"] for p in base_points if p.get("name")}

    new_unit_specs: dict[str, dict] = {}
    new_point_specs: list[dict] = []
    for row in grid_rows:
        pu_name = row.get("Process Unit")
        sp_name = row.get("Sampling Point")
        if pu_name and pu_name not in existing_unit_names and pu_name not in new_unit_specs:
            new_unit_specs[pu_name] = {
                "name": pu_name,
                "tag": row.get("P&ID Tag"),
                "kind": row.get("Unit Kind"),
                "parent_name": row.get("Parent Unit"),
            }
        if sp_name:
            new_point_specs.append(
                {
                    "uid": row["uid"],
                    "name": sp_name,
                    "unit_name": pu_name,
                    "description": row.get("Description"),
                }
            )

    if base_units or base_points or new_unit_specs or new_point_specs:
        with st.container(border=True):
            st.markdown("**Merged plant preview**")
            preview_rows: list[dict] = []
            unit_name_by_id = {
                int(u["id"]): u["name"] for u in base_units if u.get("id") is not None
            }
            for u in base_units:
                preview_rows.append(
                    {
                        "Status": "Existing",
                        "Process Unit": u.get("name") or "—",
                        "P&ID Tag": u.get("tag") or "—",
                        "Sampling Point": "—",
                    }
                )
            for p in base_points:
                pu_id = p.get("process_unit_id")
                preview_rows.append(
                    {
                        "Status": "Existing",
                        "Process Unit": unit_name_by_id.get(int(pu_id), "—") if pu_id is not None else "—",
                        "P&ID Tag": "—",
                        "Sampling Point": p.get("name") or "—",
                    }
                )
            for uname, spec in new_unit_specs.items():
                preview_rows.append(
                    {
                        "Status": "New",
                        "Process Unit": uname,
                        "P&ID Tag": spec["tag"] or uname,
                        "Sampling Point": "—",
                    }
                )
            for pspec in new_point_specs:
                status = "Existing" if pspec["name"] in existing_point_names else "New"
                preview_rows.append(
                    {
                        "Status": status,
                        "Process Unit": pspec["unit_name"] or "—",
                        "P&ID Tag": "—",
                        "Sampling Point": pspec["name"],
                    }
                )
            st.dataframe(pd.DataFrame(preview_rows), width="stretch", hide_index=True)

    if st.button("Save to plant", type="primary", key="plant_add_save"):
        if creating_site and not new_site_name.strip():
            st.error("Site name is required when creating a new site.")
            return
        if not creating_site and not grid_rows:
            st.error("Add at least one process unit or sampling point row before saving.")
            return

        ledger: dict[str, Any] = st.session_state.setdefault(
            "_plant_add_ledger", {"site_id": None, "site_name": None, "units": {}, "points": {}}
        )
        errors: list[str] = []
        created_summary: list[str] = []

        # 1. Resolve or create target site (retry-safe).
        target_site_id: int | None
        if creating_site:
            trimmed_name = new_site_name.strip()
            if ledger.get("site_id") is not None and ledger.get("site_name") == trimmed_name:
                target_site_id = int(ledger["site_id"])
            else:
                try:
                    created_site = api_client.create_site(
                        {
                            "name": trimmed_name,
                            "site_kind_id": new_site_kind_id,
                            "city": new_site_city.strip() or None,
                        }
                    )
                    raw_site_id = created_site.get("id")
                    target_site_id = int(
                        raw_site_id if raw_site_id is not None else created_site["site_id"]
                    )
                    ledger["site_id"] = target_site_id
                    ledger["site_name"] = trimmed_name
                    created_summary.append(f"Site: {trimmed_name}")
                except APIError as exc:
                    st.error(f"Site '{trimmed_name}': {explain(exc, action='created')}")
                    return
        else:
            assert current_site is not None
            target_site_id = int(current_site["site_id"])

        # 2. Deduplicate and create process units (parents first).
        unit_id_by_name: dict[str, int] = {
            u["name"]: int(u["id"]) for u in base_units if u.get("name") and u.get("id") is not None
        }
        for u_key, u_val in ledger.get("units", {}).items():
            if isinstance(u_key, tuple) and len(u_key) == 2 and u_key[0] == target_site_id:
                unit_id_by_name[str(u_key[1])] = int(u_val)
        used_tags = {str(u["tag"]) for u in base_units if u.get("tag")}

        for unit_name in _topological_unit_order(new_unit_specs):
            if unit_name in unit_id_by_name:
                continue
            spec = new_unit_specs[unit_name]
            parent_name = spec.get("parent_name")
            parent_id = unit_id_by_name.get(parent_name) if parent_name else None
            tag = _derive_unique_tag(unit_name, spec.get("tag"), used_tags)
            payload: dict[str, Any] = {
                "site_id": target_site_id,
                "name": unit_name,
                "tag": tag,
                "process_unit_kind_id": resolve_id(spec.get("kind"), pu_kind_opts),
                "parent_id": parent_id,
            }
            try:
                created_unit = api_client.create_process_unit(payload)
                raw_uid = created_unit.get("id")
                uid = int(
                    raw_uid if raw_uid is not None else created_unit["process_unit_id"]
                )
                unit_id_by_name[unit_name] = uid
                ledger["units"][(target_site_id, unit_name)] = uid
                created_summary.append(f"Process unit: {unit_name}")
            except APIError as exc:
                errors.append(f"Process unit '{unit_name}': {explain(exc, action='created')}")

        # 3. Create sampling points linked to their resolved process unit ID.
        for pspec in new_point_specs:
            sp_name = pspec["name"]
            if not creating_site and sp_name in existing_point_names:
                continue
            point_key = (target_site_id, sp_name)
            if point_key in ledger["points"]:
                continue
            unit_name = pspec["unit_name"]
            if unit_name and unit_name not in unit_id_by_name:
                errors.append(
                    f"Sampling point '{sp_name}': waiting for process unit '{unit_name}', which was not created."
                )
                continue
            sp_payload: dict[str, Any] = {
                "name": sp_name,
                "description": pspec["description"],
                "process_unit_id": unit_id_by_name.get(unit_name) if unit_name else None,
            }
            try:
                created_sp = api_client.create_sampling_location(target_site_id, sp_payload)
                raw_sp_id = created_sp.get("id")
                sp_id = int(
                    raw_sp_id if raw_sp_id is not None else created_sp["sampling_point_id"]
                )
                ledger["points"][point_key] = sp_id
                created_summary.append(f"Sampling point: {sp_name}")
            except APIError as exc:
                errors.append(f"Sampling point '{sp_name}': {explain(exc, action='created')}")

        if errors:
            if created_summary:
                _bump_topology_cache()
                st.session_state["_plant_add_errors"] = errors
                st.session_state["_plant_flash"] = (
                    "Saved so far: "
                    + ", ".join(created_summary)
                    + ". Fix the errors below and click Save to plant again."
                )
                st.rerun()
            for err in errors:
                st.error(err)
            return

        # Clear grid and retry ledger only once everything succeeded.
        for key in [k for k in st.session_state if k.startswith("plant_add_items_")]:
            del st.session_state[key]
        st.session_state.pop("_plant_add_ledger", None)
        _bump_topology_cache()
        if created_summary:
            st.session_state["_plant_flash"] = "Saved: " + ", ".join(created_summary) + "."
        else:
            st.session_state["_plant_flash"] = "Plant updated."
        st.rerun()


# ---------------------------------------------------------------------------
# Tab 3: Last Calibrations
# ---------------------------------------------------------------------------


def _format_local_calibration(value: Any) -> str:
    if value is None:
        return _NEVER_CALIBRATED
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        tz = ZoneInfo(local_timezone_name())
        return dt.astimezone(tz).strftime("%Y-%m-%d %H:%M %Z")
    except Exception:
        return moment(value)


def _calibration_row(sensor: dict, *, include_site: bool = True) -> dict:
    calibrated = sensor.get("last_calibration_at") is not None
    sp_name = sensor.get("sampling_point_name") or "—"
    site_name = sensor.get("site_name")
    place = f"{site_name} · {sp_name}" if (include_site and site_name) else sp_name
    return {
        "Sensor": sensor["identifier"],
        "Model": sensor.get("model_name") or "—",
        "Place": place,
        "Last calibration": _format_local_calibration(sensor["last_calibration_at"]) if calibrated else _NEVER_CALIBRATED,
        "Time since": elapsed(sensor.get("age_days")),
        "Done by": (sensor.get("performed_by_name") or _NOT_RECORDED) if calibrated else "—",
        "Recorded on": (sensor.get("recorded_on_channel_tag") or "The sensor itself") if calibrated else "—",
        "Note": _SHARED_CONNECTION_NOTE if sensor.get("shared_connection_calibration") else "",
    }


def _render_last_calibrations_tab(selected_site_id: int | None) -> None:
    st.caption(
        "Active online sensors installed at a sampling point, longest without a calibration first. "
        "No calibration schedule is stored here; this table reports only elapsed time since the "
        "last recorded calibration."
    )

    all_sites = st.checkbox(
        "Show sensors across all sites",
        value=selected_site_id is None,
        key="plant_cal_all_sites",
        help="Include active installed sensors from every site instead of only the selected site.",
    )
    query_site_id = None if all_sites else selected_site_id

    try:
        listing = api_client.list_sensors_by_last_calibration(site_id=query_site_id)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return

    unclassified = int(listing.get("unclassified_count") or 0)
    if unclassified:
        st.caption(
            f"{unclassified} installed, active equipment left out here: "
            "its model is missing or has no recorded kind."
        )
        render_page_link("pages/data_health.py", label="Open Data Health")

    sensors = listing.get("sensors") or []
    if sensors:
        st.dataframe(
            pd.DataFrame([_calibration_row(s, include_site=all_sites) for s in sensors]),
            width="stretch",
            hide_index=True,
            column_config={
                "Sensor": st.column_config.TextColumn("Sensor", width=128, help="Installed sensor identifier."),
                "Model": st.column_config.TextColumn("Model", width=160, help="Equipment model name."),
                "Place": st.column_config.TextColumn("Place", width=190, help="Current sampling location."),
                "Last calibration": st.column_config.TextColumn(
                    "Last calibration", width=190, help="Timestamp of the latest recorded calibration event in your timezone."
                ),
                "Time since": st.column_config.TextColumn(
                    "Time since", width=90, help="Elapsed time since the last recorded calibration."
                ),
                "Done by": st.column_config.TextColumn(
                    "Done by", width=122, help="Person who recorded or performed the calibration."
                ),
                "Recorded on": st.column_config.TextColumn(
                    "Recorded on", width=128, help="Whether the calibration was recorded on the sensor or a channel."
                ),
                "Note": st.column_config.TextColumn(
                    "Note", width=145, help="Notes attached to the calibration or shared wiring."
                ),
            },
        )
    else:
        st.info("No active installed sensors match.")

    render_page_link("pages/calibration_fouling.py", label="Open Calibration & Fouling")


# ---------------------------------------------------------------------------
# Main page
# ---------------------------------------------------------------------------


def main() -> None:
    if get_current_user() is not None and org_role() not in ("admin", "member"):
        st.info("Plant management is available to organization members and admins.")
        st.stop()

    st.title("Plant")
    st.caption(
        "Inspect where sensors sit and what they plug into, move or rewire equipment, "
        "log site events, add plant structure, and review recent calibrations."
    )

    if flash := st.session_state.pop("_plant_flash", None):
        st.success(flash)
        st.toast(flash)

    try:
        sites = api_client.list_sites_lookup()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        st.stop()

    if not sites:
        st.info(
            "No sites are configured yet. Create your first site, process units, and sampling "
            "points below."
        )
        _render_add_to_plant_tab(current_site=None, existing_units=[], existing_points=[])
        return

    site_labels = _unique_labels(sites, "site_id", lambda s: s.get("name") or "Unnamed site")
    site_ids = list(site_labels)

    top_picker, m1, m2, m3, m4 = st.columns([3, 1.5, 1.5, 1.5, 1.8])
    with top_picker:
        selected_site_id = st.selectbox(
            "Site",
            options=site_ids,
            format_func=lambda sid: site_labels[sid],
            key="plant_site_selector",
            help="Select the plant or field site to inspect.",
        )
    if selected_site_id is None:
        st.stop()

    current_site = next(s for s in sites if int(s["site_id"]) == int(selected_site_id))

    try:
        equipment_lookup = api_client.list_equipment_lookup()
    except APIError:
        equipment_lookup = []

    topology = _get_site_topology(int(selected_site_id), equipment_lookup)

    with m1:
        st.metric("Process units", len(topology["process_units"]))
    with m2:
        st.metric("Sampling points", len(topology["sampling_points"]))
    with m3:
        st.metric("Installed sensors", len(topology["site_sensors"]))
    with m4:
        n_loggers = len(topology["das_groups"])
        with st.container(gap=None):
            st.metric("Signal interfaces", len(topology["visible_interfaces"]))
            st.caption(f"{n_loggers} logger{'s' if n_loggers != 1 else ''}")

    target_tab = st.session_state.pop("_plant_target_tab", None) or st.query_params.get("tab")
    default_tab = "Last Calibrations" if target_tab == "calibrations" else "Map & Cables"
    tab_map, tab_add, tab_cal = st.tabs(
        ["Map & Cables", "Add to the plant", "Last Calibrations"],
        default=default_tab,
    )

    with tab_map:
        _render_map_and_cables_tab(
            site_name=str(current_site.get("name") or "Site"),
            site_id=int(selected_site_id),
            sites=sites,
            topology=topology,
            equipment_lookup=equipment_lookup,
        )

    with tab_add:
        _render_add_to_plant_tab(
            current_site=current_site,
            existing_units=topology["process_units"],
            existing_points=topology["sampling_points"],
        )

    with tab_cal:
        _render_last_calibrations_tab(int(selected_site_id))


main()
