"""New Site Wizard — create a site with process units and sampling locations."""

from __future__ import annotations

import json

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
    list_site_kinds,
    list_watersheds,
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


def _clean_rows(records: list[dict]) -> list[dict]:
    """Drop fully-blank rows a data_editor leaves behind (e.g. from a paste)."""
    return [r for r in records if any(str(v or "").strip() for v in r.values())]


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


def _step_process_units(lookups: dict) -> None:
    kind_opts = kind_options(lookups["pu_kinds"], "process_unit_kind_id")
    kind_labels = [o["label"] for o in kind_opts]

    st.info(
        "Add process units at this site (optional — click Next to skip). "
        "Paste rows from a spreadsheet, or add/remove them below."
    )
    rows = st.session_state.get(f"{_WIZ}_pu_rows") or []
    base_df = pd.DataFrame(rows, columns=pd.Index(_PU_COLUMNS))
    edited = st.data_editor(
        base_df,
        num_rows="dynamic",
        width="stretch",
        key=f"{_WIZ}_pu_editor",
        column_config={
            "Name": st.column_config.TextColumn("Name *", help=describe("ProcessUnit", "name")),
            "P&ID Tag": st.column_config.TextColumn("P&ID Tag", help=describe("ProcessUnit", "tag")),
            "Kind": st.column_config.SelectboxColumn(
                "Kind", options=kind_labels, help=describe("ProcessUnit", "process_unit_kind_id")
            ),
        },
    )
    st.session_state[f"{_WIZ}_pu_rows"] = edited.to_dict("records")

    def on_next() -> list[str]:
        errors: list[str] = []
        for i, row in enumerate(_clean_rows(edited.to_dict("records")), start=1):
            if not str(row.get("Name") or "").strip():
                errors.append(f"Process Unit row {i}: name is required.")
        return errors

    nav(
        wiz_id=_WIZ,
        step=1,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


_SL_COLUMNS = ["Name", "Description", "Process Unit"]


def _step_sampling_locations(_lookups: dict) -> None:
    # Only process units created earlier in this wizard — this site doesn't
    # exist yet, so no other site's process units apply.
    pu_rows = st.session_state.get(f"{_WIZ}_pu_rows") or []
    pu_labels = [str(r.get("Name") or "").strip() for r in pu_rows if str(r.get("Name") or "").strip()]

    st.info(
        "Add sampling locations at this site (optional — click Next to skip). "
        "Paste rows from a spreadsheet, or add/remove them below."
    )
    rows = st.session_state.get(f"{_WIZ}_sl_rows") or []
    base_df = pd.DataFrame(rows, columns=pd.Index(_SL_COLUMNS))
    edited = st.data_editor(
        base_df,
        num_rows="dynamic",
        width="stretch",
        key=f"{_WIZ}_sl_editor",
        column_config={
            "Name": st.column_config.TextColumn("Name *", help=describe("SamplingPoint", "sampling_point")),
            "Description": st.column_config.TextColumn("Description", help=describe("SamplingPoint", "description")),
            "Process Unit": st.column_config.SelectboxColumn(
                "Process Unit", options=pu_labels, help=describe("SamplingPoint", "process_unit_id")
            ),
        },
    )
    st.session_state[f"{_WIZ}_sl_rows"] = edited.to_dict("records")

    def on_next() -> list[str]:
        errors: list[str] = []
        for i, row in enumerate(_clean_rows(edited.to_dict("records")), start=1):
            if not str(row.get("Name") or "").strip():
                errors.append(f"Sampling Location row {i}: name is required.")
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

    pu_rows = _clean_rows(st.session_state.get(f"{_WIZ}_pu_rows") or [])
    if pu_rows:
        st.markdown("### Process Units")
        for row in pu_rows:
            name = row.get("Name", "")
            tag = row.get("P&ID Tag", "")
            kind = row.get("Kind") or NONE_LABEL
            st.write(f"- **{name}** (P&ID Tag: {tag or '—'}, kind: {kind})")

    sl_rows = _clean_rows(st.session_state.get(f"{_WIZ}_sl_rows") or [])
    if sl_rows:
        st.markdown("### Sampling Locations")
        for row in sl_rows:
            name = row.get("Name", "")
            pu_label = row.get("Process Unit") or NONE_LABEL
            st.write(f"- **{name}** → process unit: {pu_label}")

    def on_next() -> list[str]:
        created, errors = _execute_creates(lookups)
        st.session_state[f"_{_WIZ}_created"] = created
        st.session_state[f"_{_WIZ}_errors"] = errors
        return []

    nav(
        wiz_id=_WIZ,
        step=3,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
        next_label="Confirm & Create",
        show_spinner=True,
        spinner_text="Creating site and locations…",
    )


def _step_summary(_lookups: dict) -> None:
    render_wizard_result(
        wiz_id=_WIZ,
        title="Site",
        created=st.session_state.get(f"_{_WIZ}_created", []),
        errors=st.session_state.get(f"_{_WIZ}_errors", []),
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


def _execute_creates(lookups: dict) -> tuple[list[dict], list[str]]:
    restore_snapshot(_WIZ, 0)

    created: list[dict] = []
    errors: list[str] = []
    pu_id_map: dict[str, int] = {}  # PU name → DB ProcessUnit_ID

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
        try:
            ws = create_watershed(
                {
                    "name": (st.session_state.get(f"{_WIZ}_ws_new_name") or "").strip(),
                    "description": st.session_state.get(f"{_WIZ}_ws_new_description") or None,
                    "surface_area": st.session_state.get(f"{_WIZ}_ws_new_surface_area") or None,
                    "concentration_time": st.session_state.get(f"{_WIZ}_ws_new_concentration_time") or None,
                    "impervious_surface": st.session_state.get(f"{_WIZ}_ws_new_impervious_surface") or None,
                    "geometry_geojson": st.session_state.get(f"{_WIZ}_ws_new_geojson") or None,
                }
            )
            watershed_id = ws["watershed_id"]
            created.append({"label": f"Watershed: {ws['name']}", "detail": f"id={watershed_id}"})
        except APIError as e:
            errors.append(f"Watershed: {explain(e, action='created')}")
            return created, errors
    elif ws_mode == "Select existing":
        ws_label = st.session_state.get(f"{_WIZ}_ws_select") or None
        if ws_label and ws_label != NONE_LABEL:
            watershed_id = resolve_id(ws_label, ws_opts)

    # 2. Create site
    site_kind_label = st.session_state.get(f"{_WIZ}_s0_kind") or None
    site_kind_id = (
        resolve_id(site_kind_label, kind_opts)
        if site_kind_label and site_kind_label != NONE_LABEL
        else None
    )
    try:
        site = create_site(
            {
                "name": (st.session_state.get(f"{_WIZ}_s0_name") or "").strip(),
                "site_kind_id": site_kind_id,
                "watershed_id": watershed_id,
                "description": st.session_state.get(f"{_WIZ}_s0_description") or None,
                "lat_wgs84": st.session_state.get(f"{_WIZ}_loc_lat_input"),
                "long_wgs84": st.session_state.get(f"{_WIZ}_loc_lng_input"),
                "city": st.session_state.get(f"{_WIZ}_loc_city_input") or None,
                "province": st.session_state.get(f"{_WIZ}_loc_province_input") or None,
                "country": st.session_state.get(f"{_WIZ}_loc_country_input") or None,
            }
        )
        site_id: int = site["id"]
        created.append({"label": f"Site: {site['name']}", "detail": f"id={site_id}"})
    except APIError as e:
        errors.append(f"Site: {explain(e, action='created')}")
        return created, errors

    # 3. Create process units
    pu_rows = _clean_rows(st.session_state.get(f"{_WIZ}_pu_rows") or [])
    for row in pu_rows:
        name = str(row.get("Name") or "").strip()
        tag = str(row.get("P&ID Tag") or "").strip()
        kind_label = row.get("Kind") or None
        pu_kind_id = resolve_id(kind_label, pu_kind_opts) if kind_label else None
        if not name:
            continue
        try:
            pu = create_process_unit(
                {
                    "site_id": site_id,
                    "name": name,
                    "tag": tag or name,
                    "process_unit_kind_id": pu_kind_id,
                }
            )
            pu_id_map[name] = pu["id"]
            created.append({"label": f"Process unit: {name}", "detail": f"id={pu['id']}"})
        except APIError as e:
            errors.append(f"Process unit '{name}': {explain(e, action='created')}")

    if errors:
        return created, errors

    # 4. Create sampling locations
    sl_rows = _clean_rows(st.session_state.get(f"{_WIZ}_sl_rows") or [])
    for row in sl_rows:
        name = str(row.get("Name") or "").strip()
        if not name:
            continue
        pu_label = row.get("Process Unit") or None
        pu_db_id = pu_id_map.get(pu_label) if pu_label else None
        try:
            sl = create_sampling_location(
                site_id,
                {
                    "name": name,
                    "description": row.get("Description") or None,
                    "process_unit_id": pu_db_id,
                },
            )
            sl_id = sl.get("id") if isinstance(sl, dict) else None
            created.append({"label": f"Sampling location: {name}", "detail": f"id={sl_id}" if sl_id else None})
        except APIError as e:
            errors.append(f"Sampling location '{name}': {explain(e, action='created')}")

    return created, errors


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
