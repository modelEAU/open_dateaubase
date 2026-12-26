"""New Site Wizard — create a site with process units and sampling locations."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from typing import Any

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from app.api_client import (
    APIError,
    create_process_unit,
    create_sampling_location,
    create_site,
    create_watershed,
    list_process_unit_types,
    list_process_units,
    list_site_kinds,
    list_site_sampling_locations,
    list_sites,
    list_watersheds,
    update_process_unit,
    update_sampling_location,
    update_site,
    update_watershed,
)
from app.components.geo_utils import geojson_area_ha, geojson_bounds, normalize_geojson_for_folium, validate_geojson
from app.components.location_picker import render_location_picker
from app.components.kind_select import kind_caption, kind_options
from app.components.labels import NONE_LABEL
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.sheet_block import decode_text
from app.components.wizard_helpers import (
    clear_wizard,
    edit_rows,
    nav,
    render_wizard_header,
    render_wizard_result,
    resolve_id,
    restore_snapshot,
)
from app.navigation import page

def _validate_ws_geojson(raw: str) -> tuple[dict | None, str | None]:
    """Validate a watershed GeoJSON string. Returns (parsed, error)."""
    return validate_geojson(raw)


def _on_ws_geojson_upload() -> None:
    # ponytail: callback runs pre-rerun so session_state writes are safe here
    uploaded = st.session_state.get(f"{_WIZ}_ws_new_geojson_upload")
    geojson_key = f"{_WIZ}_ws_new_geojson"
    err_key = f"{_WIZ}_ws_new_geojson_error"
    sentinel_key = f"{_WIZ}_ws_new_geojson_area_sentinel"
    area_key = f"{_WIZ}_ws_new_surface_area"

    if uploaded is None:
        st.session_state.pop(geojson_key, None)
        st.session_state.pop(err_key, None)
        return

    raw = decode_text(uploaded.read())
    parsed, err = _validate_ws_geojson(raw)
    if err or parsed is None:
        st.session_state[err_key] = err
        st.session_state.pop(geojson_key, None)
        return

    st.session_state.pop(err_key, None)
    st.session_state[geojson_key] = raw

    file_id = getattr(uploaded, "file_id", None) or (uploaded.name, uploaded.size)
    if st.session_state.get(sentinel_key) != file_id:
        try:
            st.session_state[area_key] = round(geojson_area_ha(parsed), 2)
            st.session_state[sentinel_key] = file_id
        except (ValueError, TypeError, KeyError, AttributeError):
            st.session_state[sentinel_key] = file_id


def _render_ws_map(geojson_data: dict | None) -> None:
    bounds = geojson_bounds(geojson_data) if geojson_data else None
    if bounds:
        center = [(bounds[0][0] + bounds[1][0]) / 2, (bounds[0][1] + bounds[1][1]) / 2]
        m = folium.Map(location=center, zoom_start=16, tiles="OpenStreetMap")
    else:
        m = folium.Map(location=[45.5, -73.6], zoom_start=10, tiles="OpenStreetMap")
    if geojson_data:
        folium.GeoJson(normalize_geojson_for_folium(geojson_data), name="Watershed boundary").add_to(m)
    st_folium(m, height=400, use_container_width=True, returned_objects=[])


_WIZ = "site_wiz"

STEPS = [
    "Site",
    "Process Units",
    "Sampling Locations",
    "Review & Create",
    "Summary",
]

_STEP_PREFIXES: dict[int, list[str]] = {
    0: [f"{_WIZ}_s0_", f"{_WIZ}_loc_", f"{_WIZ}_ws_"],
    1: [f"{_WIZ}_pu_"],
    2: [f"{_WIZ}_sl_"],
    3: [],
    4: [],
}


def _init() -> None:
    if f"{_WIZ}_step" not in st.session_state:
        st.session_state[f"{_WIZ}_step"] = 0


def _cancel() -> None:
    clear_wizard(_WIZ)


def _load_lookups() -> dict | None:
    try:
        return {
            "site_kinds": list_site_kinds(),
            "pu_kinds": list_process_unit_types(),
            "watersheds": list_watersheds(),
        }
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return None


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def _step_site(lookups: dict) -> None:
    restore_snapshot(_WIZ, 0)

    kind_opts = kind_options(lookups["site_kinds"], "id")
    kind_labels = [NONE_LABEL] + [o["label"] for o in kind_opts]

    st.text_input(
        "Site name *",
        key=f"{_WIZ}_s0_name",
        max_chars=max_length("Site", "Name"),
        help=describe("Site", "Name"),
    )
    st.selectbox(
        "Site type",
        kind_labels,
        key=f"{_WIZ}_s0_kind",
        help=describe("Site", "SiteKind_ID"),
    )
    kind_caption(kind_opts, st.session_state.get(f"{_WIZ}_s0_kind"))
    st.text_area(
        "Description",
        key=f"{_WIZ}_s0_description",
        max_chars=max_length("Site", "Description") or 2000,
        help=describe("Site", "Description"),
    )
    st.markdown("#### Location")
    render_location_picker(key_prefix=f"{_WIZ}_loc")

    st.markdown("#### Watershed (optional)")
    st.caption("Does this site drain into a watershed you want to track?")
    ws_mode = st.radio(
        "Watershed",
        ["None", "Select existing", "Create new"],
        key=f"{_WIZ}_ws_mode",
        label_visibility="collapsed",
        help=(
            "None leaves the site unlinked; Select existing attaches it to a watershed "
            "already in the database; Create new adds a watershed record (name, boundary, "
            "area) and attaches the site to it."
        ),
    )

    if ws_mode == "Select existing":
        ws_opts = [{"id": w["watershed_id"], "label": w["name"]} for w in lookups["watersheds"]]
        ws_labels = [NONE_LABEL] + [o["label"] for o in ws_opts]
        st.selectbox(
            "Watershed",
            ws_labels,
            key=f"{_WIZ}_ws_select",
            help=describe("Site", "Watershed_ID"),
        )
    elif ws_mode == "Create new":
        st.text_input(
            "Watershed name *",
            key=f"{_WIZ}_ws_new_name",
            max_chars=max_length("Watershed", "Name"),
            help=describe("Watershed", "Name"),
        )
        st.text_area(
            "Description",
            key=f"{_WIZ}_ws_new_description",
            max_chars=max_length("Watershed", "Description") or 2000,
            help=describe("Watershed", "Description"),
        )
        st.caption("Boundary (optional)")
        uploaded = st.file_uploader(
            "Upload GeoJSON boundary",
            type=["geojson", "json"],
            key=f"{_WIZ}_ws_new_geojson_upload",
            on_change=_on_ws_geojson_upload,
            help="Must contain only Polygon or MultiPolygon geometries.",
        )
        if uploaded is not None:
            if err := st.session_state.get(f"{_WIZ}_ws_new_geojson_error"):
                st.error(err)
            else:
                st.success("GeoJSON validated.")
        st.number_input(
            "Surface area (ha)",
            min_value=0.0,
            key=f"{_WIZ}_ws_new_surface_area",
            help="Auto-filled from uploaded GeoJSON; edit to override.",
        )
        st.number_input(
            "Concentration time (min)",
            min_value=0,
            step=1,
            key=f"{_WIZ}_ws_new_concentration_time",
            help=describe("Watershed", "concentration_time"),
        )
        st.number_input(
            "Impervious surface (%)",
            min_value=0.0,
            max_value=100.0,
            key=f"{_WIZ}_ws_new_impervious_surface",
            help=describe("Watershed", "impervious_surface"),
        )
        if st.session_state.get(f"{_WIZ}_ws_new_geojson"):
            _render_ws_map(json.loads(st.session_state[f"{_WIZ}_ws_new_geojson"]))

    def on_next() -> list[str]:
        errors: list[str] = []
        if not (st.session_state.get(f"{_WIZ}_s0_name") or "").strip():
            errors.append("Site name is required.")
        if st.session_state.get(f"{_WIZ}_ws_mode") == "Create new":
            if not (st.session_state.get(f"{_WIZ}_ws_new_name") or "").strip():
                errors.append("Watershed name is required when creating a new watershed.")
        return errors

    is_dirty = bool(
        (st.session_state.get(f"{_WIZ}_s0_name") or "").strip()
        or (st.session_state.get(f"{_WIZ}_s0_description") or "").strip()
        or st.session_state.get(f"{_WIZ}_s0_kind", NONE_LABEL) != NONE_LABEL
        or st.session_state.get(f"{_WIZ}_ws_mode", "None") != "None"
        or st.session_state.get(f"{_WIZ}_loc_lat_input")
        or st.session_state.get(f"{_WIZ}_loc_lng_input")
    )

    nav(
        wiz_id=_WIZ,
        step=0,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
        is_dirty=is_dirty,
    )


_PU_COLUMNS = ["Name", "P&ID Tag", "Kind"]
_SL_COLUMNS = ["Name", "Description", "Process Unit"]
_REMOVED_UNIT = "(removed process unit)"


def _step_process_units(lookups: dict) -> None:
    kind_opts = kind_options(lookups["pu_kinds"], "process_unit_kind_id")
    kind_labels = [o["label"] for o in kind_opts]

    st.info(
        "Add process units at this site (optional — click Next to skip). "
        "Paste rows from a spreadsheet, or add/remove them below."
    )
    rows = edit_rows(
        _WIZ,
        "pu",
        _PU_COLUMNS,
        lambda _seed: {
            "Name": st.column_config.TextColumn("Name *", help=describe("ProcessUnit", "name")),
            "P&ID Tag": st.column_config.TextColumn("P&ID Tag *", help=describe("ProcessUnit", "tag")),
            "Kind": st.column_config.SelectboxColumn(
                "Kind", options=kind_labels, help=describe("ProcessUnit", "process_unit_kind_id")
            ),
        },
    )

    def on_next() -> list[str]:
        errors: list[str] = []
        for i, row in enumerate(rows, start=1):
            if not row["Name"]:
                errors.append(f"Process Unit row {i}: name is required.")
            if not row["P&ID Tag"]:
                errors.append(
                    f"Process Unit row {i}: the P&ID tag is required. It identifies the unit at this site, "
                    "so it cannot be left to the name."
                )
        return errors

    nav(
        wiz_id=_WIZ,
        step=1,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _unit_labels(unit_rows: list[dict]) -> dict[int, str]:
    """What the dropdown shows for each unit row: its place in the list, its name and tag."""
    labels: dict[int, str] = {}
    for n, row in enumerate(unit_rows, start=1):
        tag = f" ({row['P&ID Tag']})" if row.get("P&ID Tag") else ""
        labels[row["uid"]] = f"{n}. {row['Name']}{tag}"
    return labels


def _unit_problem(row: dict, unit_rows: list[dict]) -> str | None:
    """Why a sampling location's process unit cannot be used, or ``None`` when it can."""
    unit = row["Process Unit"]
    if unit is None:
        return None
    if isinstance(unit, int) and any(r["uid"] == unit for r in unit_rows):
        return None
    if isinstance(unit, int) or unit == _REMOVED_UNIT:
        return "its process unit was removed. Choose a process unit again."
    return f"“{unit}” is not one of this site's process units. Choose one from the list."


def _step_sampling_locations(_lookups: dict) -> None:
    # Only process units created earlier in this wizard — this site doesn't
    # exist yet, so no other site's process units apply.
    unit_rows = st.session_state.get(f"{_WIZ}_pu_rows") or []
    units = _unit_labels(unit_rows)

    st.info(
        "Add sampling locations at this site (optional — click Next to skip). "
        "Paste rows from a spreadsheet, or add/remove them below."
    )
    st.caption(
        "Choose a process unit from the list, or paste it exactly as the list shows it, for example "
        "“1. Tank (T-1)”. The grid drops any other text and leaves the cell empty, which files the "
        "location with no process unit."
    )

    def show(column: str, value: Any) -> Any:
        if column == "Process Unit" and isinstance(value, int):
            return units.get(value, _REMOVED_UNIT)
        return value

    by_label = {label: uid for uid, label in units.items()}

    def read(column: str, text: Any) -> Any:
        return by_label.get(text, text) if column == "Process Unit" else text

    def columns(seed: pd.DataFrame) -> dict:
        # What the seed holds beyond the units' labels (a removed unit, a text that fits none) stays choosable.
        extra = [v for v in dict.fromkeys(seed["Process Unit"].dropna()) if v not in units.values()]
        return {
            "Name": st.column_config.TextColumn("Name *", help=describe("SamplingPoint", "sampling_point")),
            "Description": st.column_config.TextColumn("Description", help=describe("SamplingPoint", "description")),
            "Process Unit": st.column_config.SelectboxColumn(
                "Process Unit",
                options=[*units.values(), *extra],
                help=describe("SamplingPoint", "process_unit_id"),
            ),
        }

    rows = edit_rows(_WIZ, "sl", _SL_COLUMNS, columns, show=show, read=read)
    problems = [(i, row, _unit_problem(row, unit_rows)) for i, row in enumerate(rows, start=1)]
    for _, row, problem in problems:
        if problem:
            st.warning(f"“{row['Name'] or 'A sampling location'}”: {problem}")

    def on_next() -> list[str]:
        errors: list[str] = []
        for i, row, problem in problems:
            if not row["Name"]:
                errors.append(f"Sampling Location row {i}: name is required.")
            if problem:
                errors.append(f"Sampling Location row {i}: {problem}")
        return errors

    nav(
        wiz_id=_WIZ,
        step=2,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _step_review(lookups: dict) -> None:
    # Streamlit clears widget-bound session_state keys for widgets not
    # rendered in the current run; restore them before reading.
    restore_snapshot(_WIZ, 0)

    site_name = st.session_state.get(f"{_WIZ}_s0_name", "")
    kind_label = st.session_state.get(f"{_WIZ}_s0_kind", NONE_LABEL)
    description = st.session_state.get(f"{_WIZ}_s0_description", "")
    lat = st.session_state.get(f"{_WIZ}_loc_lat_input")
    lng = st.session_state.get(f"{_WIZ}_loc_lng_input")
    city = st.session_state.get(f"{_WIZ}_loc_city_input", "")
    country = st.session_state.get(f"{_WIZ}_loc_country_input", "")
    ws_mode = st.session_state.get(f"{_WIZ}_ws_mode", "None")

    st.markdown("### Site")
    st.write(f"**Name:** {site_name}")
    st.write(f"**Type:** {kind_label}")
    if description:
        st.write(f"**Description:** {description}")
    if lat and lng:
        st.write(f"**Location:** {lat:.5f}, {lng:.5f}  {city} {country}".strip())
    if ws_mode == "Select existing":
        ws_label = st.session_state.get(f"{_WIZ}_ws_select", NONE_LABEL)
        st.write(f"**Watershed:** {ws_label}")
    elif ws_mode == "Create new":
        ws_name = st.session_state.get(f"{_WIZ}_ws_new_name", "")
        st.write(f"**Watershed:** {ws_name} (new)")

    pu_rows = st.session_state.get(f"{_WIZ}_pu_rows") or []
    units = _unit_labels(pu_rows)
    if pu_rows:
        st.markdown("### Process Units")
        for row in pu_rows:
            kind = row.get("Kind") or NONE_LABEL
            st.write(f"- **{row['Name']}** (P&ID Tag: {row['P&ID Tag'] or '—'}, kind: {kind})")

    sl_rows = st.session_state.get(f"{_WIZ}_sl_rows") or []
    if sl_rows:
        st.markdown("### Sampling Locations")
        for row in sl_rows:
            unit = row["Process Unit"]
            shown = NONE_LABEL if unit is None else units.get(unit, _REMOVED_UNIT) if isinstance(unit, int) else unit
            st.write(f"- **{row['Name']}** → process unit: {shown}")

    for line in _left_behind(pu_rows, sl_rows):
        st.info(line)
    if _made_any():
        st.info(
            "Some of this was already created. Confirm again to create the rest; "
            "changes you made since are sent to what exists."
        )

    nav(
        wiz_id=_WIZ,
        step=3,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=lambda: _execute_creates(lookups),
        on_cancel=_cancel,
        next_label="Confirm & Create",
        show_spinner=True,
        spinner_text="Creating site and locations…",
    )


def _step_summary(_lookups: dict) -> None:
    render_wizard_result(
        wiz_id=_WIZ,
        title="Site",
        created=_created(),
        errors=[],
        on_restart=lambda: clear_wizard(_WIZ),
        next_links=[
            (page("sites.py").path, "View Sites"),
            (page("sampling_locations.py").path, "View Sampling Locations"),
            (page("field_system_wizard.py").path, "Next: New Field System Wizard"),
        ],
    )


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


_MADE = f"{_WIZ}_made"
_TITLES = {"watershed": "Watershed", "site": "Site", "unit": "Process unit", "point": "Sampling location"}
_SITE_FIELDS = (
    "name", "site_kind_id", "watershed_id", "description", "lat_wgs84", "long_wgs84", "city", "province", "country",
)
_WATERSHED_FIELDS = (
    "name", "description", "surface_area", "concentration_time", "impervious_surface", "geometry_geojson",
)
# Real numbers are stored in single precision, so a figure read back differs from the one sent in its last digits.
_SINGLE_PRECISION = 1e-6
_TAG_SWAP_HINT = (
    " If you swapped the tags of two units, give one of them a temporary tag, confirm, "
    "then put the final tags and confirm again."
)


def _made() -> dict:
    """What this wizard has created so far, by kind and then by the row's ``uid``.

    Each entry keeps the record's id, a label, and the payload last sent for it,
    so a second attempt reuses the record, sends what changed since, and creates
    only what is missing. ``doubt`` maps the entries whose creation went unanswered
    to the payload that was sent.
    """
    return st.session_state.setdefault(_MADE, {"watershed": {}, "site": {}, "unit": {}, "point": {}, "doubt": {}})


def _made_any() -> bool:
    made = _made()
    return any(made[kind] for kind in _TITLES)


def _created() -> list[dict]:
    made = _made()
    return [
        {"label": f"{_TITLES[kind]}: {entry['label']}", "detail": f"id={entry['id']}"}
        for kind in _TITLES
        for entry in made[kind].values()
    ]


def _left_behind(pu_rows: list[dict], sl_rows: list[dict]) -> list[str]:
    """Created records whose row has since been removed from its grid."""
    made = _made()
    listed = {"unit": {r["uid"] for r in pu_rows}, "point": {r["uid"] for r in sl_rows}}
    return [
        f"{_TITLES[kind]} “{entry['label']}” was created earlier and is no longer listed. "
        "It stays recorded; delete it from its own page if it is not wanted."
        for kind in listed
        for uid, entry in made[kind].items()
        if uid not in listed[kind]
    ]


def _in_doubt(exc: APIError) -> bool:
    """Whether the request may have been carried out although no answer came back."""
    return exc.status_code == 504 or "may have been saved" in exc.message


def _same_value(sent: object, found: object) -> bool:
    numbers = (int, float)
    if isinstance(sent, numbers) and isinstance(found, numbers):
        return math.isclose(sent, found, rel_tol=_SINGLE_PRECISION)
    return sent == found


def _same(payload: dict, found: dict, fields: tuple[str, ...]) -> bool:
    return all(_same_value(payload.get(f), found.get(f)) for f in fields)


def _file(
    kind: str,
    uid: int,
    label: str,
    payload: dict,
    *,
    create: Callable[[dict], int],
    update: Callable[[int, dict], object],
    find: Callable[[dict], int | None],
) -> int:
    """Make sure one record exists as ``payload`` says, and return its id.

    A record made earlier is reused, and updated when its entry changed since.
    One whose creation went unanswered is first looked for by its unique key and
    taken as its own only when every field matches what was sent then; it is then
    updated to the entry as it stands. When it is not there, or is someone else's
    record, the entry is created, and creating reports that it already exists.
    """
    made = _made()
    done = made[kind].get(uid)
    if done is None and (kind, uid) in made["doubt"]:
        sent = made["doubt"][(kind, uid)]
        found = find(sent)
        del made["doubt"][(kind, uid)]
        if found is not None:
            done = made[kind][uid] = {"id": found, "sent": sent, "label": label}
    if done is not None:
        if done["sent"] != payload:
            update(done["id"], payload)
            done["sent"] = payload
        done["label"] = label
        return done["id"]
    try:
        record_id = create(payload)
    except APIError as exc:
        if _in_doubt(exc):
            made["doubt"][(kind, uid)] = payload
        raise
    made[kind][uid] = {"id": record_id, "sent": payload, "label": label}
    return record_id


def _report(kind: str, uid: int, what: str, exc: APIError, *, hint: str = "") -> str:
    """One plain message for a record that could not be made or brought up to date."""
    made = _made()
    if (kind, uid) in made["doubt"]:
        return (
            f"{what}: no answer came back, so it may have been saved. Press Confirm again: "
            "it is looked for first and will not be created twice."
        )
    done = uid in made[kind]
    return f"{what}: {explain(exc, action='updated' if done else 'created')}{hint if done and exc.status_code == 409 else ''}"


def _find_watershed(payload: dict) -> int | None:
    return next(
        (
            w["watershed_id"]
            for w in list_watersheds()
            if w["name"] == payload["name"] and _same(payload, w, _WATERSHED_FIELDS)
        ),
        None,
    )


def _find_site(payload: dict) -> int | None:
    return next(
        (s["id"] for s in list_sites() if s["name"] == payload["name"] and _same(payload, s, _SITE_FIELDS)),
        None,
    )


def _find_unit(payload: dict) -> int | None:
    return next(
        (
            u["id"]
            for u in list_process_units(site_id=payload["site_id"])
            if u["tag"] == payload["tag"] and _same(payload, u, ("name", "process_unit_kind_id"))
        ),
        None,
    )


def _find_point(site_id: int, payload: dict) -> int | None:
    return next(
        (
            p["id"]
            for p in list_site_sampling_locations(site_id)
            if p["name"] == payload["name"] and _same(payload, p, ("description", "process_unit_id"))
        ),
        None,
    )


def _execute_creates(lookups: dict) -> list[str]:
    """Create what the entries describe, continuing from what already exists.

    Returns one message for each row that could not be created; the others are
    created regardless. An empty list means everything exists.
    """
    restore_snapshot(_WIZ, 0)
    errors: list[str] = []

    kind_opts = [{"id": k["id"], "label": k["name"]} for k in lookups["site_kinds"]]
    pu_kind_opts = [
        {"id": k["process_unit_kind_id"], "label": k["name"]}
        for k in lookups["pu_kinds"]
    ]
    ws_opts = [{"id": w["watershed_id"], "label": w["name"]} for w in lookups["watersheds"]]

    # 1. Resolve watershed
    watershed_id: int | None = None
    ws_mode = st.session_state.get(f"{_WIZ}_ws_mode", "None")
    if ws_mode == "Create new":
        ws_name = (st.session_state.get(f"{_WIZ}_ws_new_name") or "").strip()
        try:
            watershed_id = _file(
                "watershed",
                0,
                ws_name,
                {
                    "name": ws_name,
                    "description": st.session_state.get(f"{_WIZ}_ws_new_description") or None,
                    "surface_area": st.session_state.get(f"{_WIZ}_ws_new_surface_area") or None,
                    "concentration_time": st.session_state.get(f"{_WIZ}_ws_new_concentration_time") or None,
                    "impervious_surface": st.session_state.get(f"{_WIZ}_ws_new_impervious_surface") or None,
                    "geometry_geojson": st.session_state.get(f"{_WIZ}_ws_new_geojson") or None,
                },
                create=lambda p: create_watershed(p)["watershed_id"],
                update=update_watershed,
                find=_find_watershed,
            )
        except APIError as e:
            return [_report("watershed", 0, "Watershed", e)]
    elif ws_mode == "Select existing":
        ws_label = st.session_state.get(f"{_WIZ}_ws_select") or None
        if ws_label and ws_label != NONE_LABEL:
            watershed_id = resolve_id(ws_label, ws_opts)

    # 2. Create site
    site_kind_label = st.session_state.get(f"{_WIZ}_s0_kind") or None
    site_name = (st.session_state.get(f"{_WIZ}_s0_name") or "").strip()
    try:
        site_id = _file(
            "site",
            0,
            site_name,
            {
                "name": site_name,
                "site_kind_id": (
                    resolve_id(site_kind_label, kind_opts)
                    if site_kind_label and site_kind_label != NONE_LABEL
                    else None
                ),
                "watershed_id": watershed_id,
                "description": st.session_state.get(f"{_WIZ}_s0_description") or None,
                "lat_wgs84": st.session_state.get(f"{_WIZ}_loc_lat_input"),
                "long_wgs84": st.session_state.get(f"{_WIZ}_loc_lng_input"),
                "city": st.session_state.get(f"{_WIZ}_loc_city_input") or None,
                "province": st.session_state.get(f"{_WIZ}_loc_province_input") or None,
                "country": st.session_state.get(f"{_WIZ}_loc_country_input") or None,
            },
            create=lambda p: create_site(p)["id"],
            update=update_site,
            find=_find_site,
        )
    except APIError as e:
        return [_report("site", 0, "Site", e)]

    # 3. Create process units; a row that fails does not hold back the others.
    pu_rows = st.session_state.get(f"{_WIZ}_pu_rows") or []
    unit_ids: dict[int, int] = {}
    for row in pu_rows:
        try:
            unit_ids[row["uid"]] = _file(
                "unit",
                row["uid"],
                row["Name"],
                {
                    "site_id": site_id,
                    "name": row["Name"],
                    "tag": row["P&ID Tag"],
                    "process_unit_kind_id": resolve_id(row["Kind"], pu_kind_opts),
                },
                create=lambda p: create_process_unit(p)["id"],
                update=update_process_unit,
                find=_find_unit,
            )
        except APIError as e:
            errors.append(_report("unit", row["uid"], f"Process unit '{row['Name']}'", e, hint=_TAG_SWAP_HINT))

    # 4. Create sampling locations, each in the unit its row names.
    unit_names = {row["uid"]: row["Name"] for row in pu_rows}
    for row in st.session_state.get(f"{_WIZ}_sl_rows") or []:
        if problem := _unit_problem(row, pu_rows):
            errors.append(f"Sampling location '{row['Name']}': {problem}")
            continue
        unit_uid = row["Process Unit"]
        if unit_uid is not None and unit_uid not in unit_ids:
            errors.append(
                f"Sampling location '{row['Name']}': waits for process unit '{unit_names[unit_uid]}', "
                "which was not created."
            )
            continue
        try:
            _file(
                "point",
                row["uid"],
                row["Name"],
                {
                    "name": row["Name"],
                    "description": row["Description"],
                    "process_unit_id": unit_ids[unit_uid] if unit_uid is not None else None,
                },
                create=lambda p: create_sampling_location(site_id, p)["id"],
                update=update_sampling_location,
                find=lambda p: _find_point(site_id, p),
            )
        except APIError as e:
            errors.append(_report("point", row["uid"], f"Sampling location '{row['Name']}'", e))

    return errors


# ---------------------------------------------------------------------------
# Page entry point
# ---------------------------------------------------------------------------


def main() -> None:
    st.title("New Site Wizard")
    _init()

    with st.spinner("Loading lookup data…"):
        lookups = _load_lookups()
    if lookups is None:
        return

    step = st.session_state[f"{_WIZ}_step"]
    render_wizard_header(step, STEPS)

    {
        0: _step_site,
        1: _step_process_units,
        2: _step_sampling_locations,
        3: _step_review,
        4: _step_summary,
    }[step](lookups)


main()
