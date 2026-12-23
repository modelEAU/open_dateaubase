"""Watersheds — entity admin page with map and GeoJSON support."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from app.api_client import (
    APIError,
    create_watershed,
    delete_watershed,
    get_land_use,
    list_watersheds,
    update_watershed,
    upsert_land_use,
)
from app.auth import is_platform_admin, require_auth
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.geo_utils import maybe_prefill_area, normalize_geojson_for_folium, validate_geojson
from app.components.id_format import record_frame
from app.components.labels import NONE_LABEL
from app.components.problems import explain
from app.components.schema_registry import describe, describe_table, max_length
from app.components.sheet_block import decode_text

require_auth()

_LAND_USE_FIELDS = [
    ("commercial", "Commercial"),
    ("green_spaces", "Green Spaces"),
    ("industrial", "Industrial"),
    ("institutional", "Institutional"),
    ("residential", "Residential"),
    ("agricultural", "Agricultural"),
    ("recreational", "Recreational"),
]

# Shown once on the run after a create, which empties the form.
_FLASH_KEY = "ws_create_problem"
# Part of every Create widget's key: bumping it empties the form.
_GENERATION_KEY = "ws_create_generation"

st.title("Watersheds")
_read_only = not is_platform_admin()
_intro = [describe_table("Watershed")]
if _read_only:
    _intro.append("Shared by every organization; only a platform admin can change it.")
st.caption("\n\n".join(_intro))


def _render_map(
    geojson_data: dict | None, *, key: str, center: tuple[float, float] = (45.5, -73.6)
) -> None:
    m = folium.Map(location=center, zoom_start=10, tiles="OpenStreetMap")
    if geojson_data:
        gj = folium.GeoJson(normalize_geojson_for_folium(geojson_data), name="Watershed boundary")
        gj.add_to(m)
    # Keyed, or the Create and Edit maps collide when both show the same boundary.
    st_folium(m, height=350, use_container_width=True, key=key)


def _geojson_uploader(
    key: str,
    existing_geojson: str | None,
    *,
    area_target_key: str,
) -> tuple[str | None, dict | None]:
    """Render upload widget + current GeoJSON string display.

    Returns (geojson_str, parsed_dict) where both are None if no valid GeoJSON.

    The first time a given file is uploaded its geodesic surface area (ha) is
    written to ``area_target_key``, so call this *above* that number_input:
    Streamlit refuses to set the state of a widget already drawn.
    """
    uploaded = st.file_uploader(
        "Upload GeoJSON boundary",
        type=["geojson", "json"],
        key=f"{key}_uploader",
        help="Must contain only Polygon or MultiPolygon geometries.",
    )
    if uploaded is not None:
        raw = decode_text(uploaded.getvalue())
        parsed, err = validate_geojson(raw)
        if err:
            st.error(f"Invalid GeoJSON: {err}")
            return existing_geojson, None
        st.success("GeoJSON validated — Polygon/MultiPolygon geometry detected.")
        if parsed:
            maybe_prefill_area(
                uploaded,
                parsed,
                target_key=area_target_key,
                sentinel_key=f"{key}_area_sentinel",
            )
        return raw, parsed

    if existing_geojson:
        parsed, _ = validate_geojson(existing_geojson)
        return existing_geojson, parsed

    return None, None


def _land_use_inputs(key_prefix: str, existing: dict | None) -> tuple[dict[str, float | None], bool]:
    """The seven land-use percentages with their running total.

    Returns the values and whether they can be saved (total at most 100%).
    """
    values: dict[str, float | None] = {}
    columns = st.columns(3)
    for i, (field, label) in enumerate(_LAND_USE_FIELDS):
        stored = existing.get(field) if existing else None
        values[field] = columns[i % 3].number_input(
            label,
            min_value=0.0,
            max_value=100.0,
            value=float(stored) if stored is not None else None,
            key=f"{key_prefix}_{field}",
            help=describe("LandUse", field),
        )
    total = round(sum(v for v in values.values() if v is not None), 6)
    st.caption(f"Total land use: {total:g}%")
    if total > 100:
        st.error(
            f"Land use adds up to {total:g}%, more than 100%. Lower a value before saving."
        )
    return values, total <= 100


def _parent_select(names: dict[int, str], current: int | None, key: str) -> int | None:
    labels = {f"{name} (#{pk})": pk for pk, name in names.items()}
    options = [NONE_LABEL, *labels]
    index = next((i for i, text in enumerate(options) if labels.get(text) == current), 0)
    picked = st.selectbox(
        "Parent watershed",
        options,
        index=index,
        key=key,
        help=describe("Watershed", "parent_watershed_id"),
    )
    return labels.get(picked)


def _delete(watershed_id: int) -> bool:
    try:
        delete_watershed(watershed_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Watershed deleted.")
    return True


# ---------------------------------------------------------------------------
# Load data
# ---------------------------------------------------------------------------

try:
    items: list[dict] = list_watersheds()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

id_to_name = {w["watershed_id"]: w["name"] or f"#{w['watershed_id']}" for w in items}

if _FLASH_KEY in st.session_state:
    st.error(st.session_state.pop(_FLASH_KEY))

# ---------------------------------------------------------------------------
# Create form
# ---------------------------------------------------------------------------

with st.expander("Create new watershed", expanded=False):
    generation = st.session_state.get(_GENERATION_KEY, 0)
    surface_key = f"ws_create_surface_{generation}"

    # The boundary comes first: it fills in the surface area below it.
    st.caption("Boundary (optional)")
    c_geojson_str, c_geojson_parsed = _geojson_uploader(
        f"ws_create_{generation}", None, area_target_key=surface_key
    )
    if c_geojson_parsed:
        _render_map(c_geojson_parsed, key="ws_create_map")

    c_name = st.text_input(
        "Name",
        key=f"ws_create_name_{generation}",
        max_chars=max_length("Watershed", "name"),
        help=describe("Watershed", "name"),
    )
    c_desc = st.text_area(
        "Description",
        key=f"ws_create_description_{generation}",
        max_chars=max_length("Watershed", "description"),
        help=describe("Watershed", "description"),
    )
    c_surface = st.number_input(
        "Surface area (ha)",
        min_value=0.0,
        value=None,
        key=surface_key,
        help=f'{describe("Watershed", "surface_area")} Auto-filled from uploaded GeoJSON; edit to override.',
    )
    c_conc = st.number_input(
        "Concentration time (min)",
        min_value=0,
        step=1,
        value=None,
        key=f"ws_create_concentration_{generation}",
        help=describe("Watershed", "concentration_time"),
    )
    c_imp = st.number_input(
        "Impervious surface (%)",
        min_value=0.0,
        max_value=100.0,
        value=None,
        key=f"ws_create_impervious_{generation}",
        help=describe("Watershed", "impervious_surface"),
    )
    c_parent_id = _parent_select(id_to_name, None, f"ws_create_parent_{generation}")

    st.subheader("Land Use (%)", divider=False)
    st.caption("Leave blank if unknown. Values represent percentage of watershed area.")
    c_land_use, c_land_use_ok = _land_use_inputs(f"c_lu_{generation}", None)

    if st.button("Create", disabled=_read_only or not c_land_use_ok):
        if not c_name.strip():
            st.error("Name is required.")
        else:
            try:
                new_ws = create_watershed(
                    {
                        "name": c_name.strip(),
                        "description": c_desc.strip() or None,
                        "surface_area": c_surface,
                        "concentration_time": int(c_conc) if c_conc is not None else None,
                        "impervious_surface": c_imp,
                        "parent_watershed_id": c_parent_id,
                        "geometry_geojson": c_geojson_str,
                    }
                )
            except APIError as e:
                st.error(explain(e, action="created"))
            else:
                if any(v is not None for v in c_land_use.values()):
                    try:
                        upsert_land_use(new_ws["watershed_id"], c_land_use)
                    except APIError as e:
                        st.session_state[_FLASH_KEY] = (
                            "The watershed was created without its land use. "
                            f"{explain(e, action='saved')}"
                        )
                st.session_state[_GENERATION_KEY] = generation + 1
                st.toast("Watershed created.")
                st.rerun()

# ---------------------------------------------------------------------------
# List + select for edit/delete
# ---------------------------------------------------------------------------

if not items:
    st.info("No watersheds yet.")
    st.stop()

df = pd.DataFrame(
    [
        {
            "ID": w["watershed_id"],
            "Name": w["name"] or "",
            "Surface (ha)": w["surface_area"],
            "Conc. time (min)": w["concentration_time"],
            "Impervious (%)": w["impervious_surface"],
            "parent_watershed_id": w["parent_watershed_id"],
            "Has boundary": w["geometry_geojson"] is not None,
        }
        for w in display_order(items, "watershed_id")
    ]
)

sel = st.dataframe(
    record_frame(df, resolvers={"parent_watershed_id": id_to_name}),
    width="stretch",
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
)
rows = (sel or {}).get("selection", {}).get("rows", [])
selected = selected_row(items, "watershed_id", rows)

if selected is None:
    st.caption("Select a row to edit or view its boundary.")
    st.stop()

st.divider()
ws_id = selected["watershed_id"]
_ws_label = selected["name"] or f"Watershed #{ws_id}"
st.subheader(f"Edit: {_ws_label}")

# Load existing land use (None if not yet set)
land_use_loaded = True
try:
    existing_land_use: dict | None = get_land_use(ws_id)
except APIError as e:
    st.error(explain(e, action="loaded"))
    existing_land_use = None
    land_use_loaded = False

# Map for currently stored geometry
existing_geojson_str: str | None = selected.get("geometry_geojson")
existing_parsed: dict | None = None
if existing_geojson_str:
    existing_parsed = json.loads(existing_geojson_str)

col_form, col_map = st.columns([1, 1])

with col_form:
    e_surface_key = f"ws_edit_{ws_id}_surface"
    # Seeded through session state, not ``value=``, so the uploader can overwrite it.
    st.session_state.setdefault(
        e_surface_key,
        float(selected["surface_area"]) if selected["surface_area"] is not None else None,
    )

    st.caption("Replace boundary (upload new GeoJSON, or leave blank to keep existing)")
    e_geojson_str, e_geojson_parsed = _geojson_uploader(
        f"ws_edit_{ws_id}",
        existing_geojson_str,
        area_target_key=e_surface_key,
    )

    e_name = st.text_input(
        "Name",
        value=selected.get("name") or "",
        key=f"ws_edit_{ws_id}_name",
        max_chars=max_length("Watershed", "name"),
        help=describe("Watershed", "name"),
    )
    e_desc = st.text_area(
        "Description",
        value=selected.get("description") or "",
        key=f"ws_edit_{ws_id}_description",
        max_chars=max_length("Watershed", "description"),
        help=describe("Watershed", "description"),
    )
    e_surface = st.number_input(
        "Surface area (ha)",
        min_value=0.0,
        value=None,
        key=e_surface_key,
        help=f'{describe("Watershed", "surface_area")} Auto-filled when you upload a new GeoJSON; edit to override.',
    )
    e_conc = st.number_input(
        "Concentration time (min)",
        min_value=0,
        step=1,
        value=int(selected["concentration_time"]) if selected["concentration_time"] is not None else None,
        key=f"ws_edit_{ws_id}_concentration",
        help=describe("Watershed", "concentration_time"),
    )
    e_imp = st.number_input(
        "Impervious surface (%)",
        min_value=0.0,
        max_value=100.0,
        value=float(selected["impervious_surface"]) if selected["impervious_surface"] is not None else None,
        key=f"ws_edit_{ws_id}_impervious",
        help=describe("Watershed", "impervious_surface"),
    )
    other_ws = {k: v for k, v in id_to_name.items() if k != ws_id}
    e_parent_id = _parent_select(other_ws, selected.get("parent_watershed_id"), f"ws_edit_{ws_id}_parent")

    st.subheader("Land Use (%)", divider=False)
    st.caption("Leave blank if unknown.")
    e_land_use, e_land_use_ok = _land_use_inputs(f"e_lu_{ws_id}", existing_land_use)

    actions = st.container(horizontal=True)
    with actions:
        save_btn = st.button(
            "Save changes", disabled=_read_only or not e_land_use_ok or not land_use_loaded
        )
        del_btn = st.button("Delete", type="secondary", disabled=_read_only)

with col_map:
    st.caption("Watershed boundary")
    display_geojson = e_geojson_parsed if e_geojson_parsed else existing_parsed
    _render_map(display_geojson, key=f"ws_edit_map_{ws_id}")

# Handle save
if save_btn:
    if not e_name.strip():
        st.error("Name is required.")
    else:
        # Keep existing GeoJSON if no new file was uploaded
        final_geojson = e_geojson_str if e_geojson_str is not None else existing_geojson_str
        try:
            update_watershed(
                ws_id,
                {
                    "name": e_name.strip(),
                    "description": e_desc.strip() or None,
                    "surface_area": e_surface,
                    "concentration_time": int(e_conc) if e_conc is not None else None,
                    "impervious_surface": e_imp,
                    "parent_watershed_id": e_parent_id,
                    "geometry_geojson": final_geojson,
                },
            )
            upsert_land_use(ws_id, e_land_use)
        except APIError as e:
            st.error(explain(e, action="saved"))
        else:
            st.toast("Watershed updated.")
            st.rerun()

if del_btn:
    confirm_delete_dialog(
        title="Watersheds",
        item_label=_ws_label,
        on_confirm=lambda: _delete(ws_id),
    )
