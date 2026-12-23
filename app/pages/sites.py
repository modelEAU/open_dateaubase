"""Sites CRUD page with form-based editing."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st
import pandas as pd

from app.api_client import (
    APIError,
    create_site,
    delete_site,
    list_sites,
    list_watershed_lookup,
    patch_site,
    list_site_kinds,
    get_sampling_point_picture,
    upload_sampling_point_picture,
    delete_sampling_point_picture,
)
from app.api_client import list_site_sampling_locations
from app.components.crud_form import render_form_field
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.problems import explain
from app.components.schema_registry import describe, describe_table, max_length
from app.components.id_format import record_frame
from app.components.kind_select import kind_select, pick_id
from app.components.location_picker import render_location_picker, _clear_location_state


# --- Session state init ---
if "sites_mode" not in st.session_state:
    st.session_state.sites_mode = None  # None | "create" | "edit"
if "sites_edit_target" not in st.session_state:
    st.session_state.sites_edit_target = None


def _go_table() -> None:
    _clear_location_state("create_site")
    _clear_location_state("edit_site")
    st.session_state.sites_mode = None
    st.session_state.sites_edit_target = None
    st.rerun()


def _site_kind(default_id: int | None, key: str) -> int | None:
    """The site's Type, with the picked kind's definition under it."""
    try:
        kinds = list_site_kinds()
    except APIError as e:
        st.error(explain(e, action="loaded"))
        st.stop()
    return kind_select(
        "Type",
        kinds,
        key=key,
        default_id=default_id,
        allow_empty=True,
        help=describe("Site", "site_kind_id"),
    )


# ── CREATE FORM ──────────────────────────────────────────────────────────────

def _render_create_form() -> None:
    st.title("New Site")
    if st.button("← Back to sites"):
        _go_table()
        return

    name_error = st.empty()
    name = render_form_field(
        "name",
        "text",
        required=True,
        label="Name",
        help_text="Name of the site",
        max_length=max_length("Site", "name"),
    )

    site_kind_id = _site_kind(None, "create_site_kind")

    try:
        watersheds = list_watershed_lookup()
    except APIError as e:
        st.error(explain(e, action="loaded"))
        watersheds = []
    watershed_id = pick_id(
        "Watershed",
        {w["watershed_id"]: w["name"] or f"#{w['watershed_id']}" for w in watersheds},
        key="create_site_watershed",
        help=describe("Site", "watershed_id"),
    )

    description = render_form_field(
        "description",
        "textarea",
        required=False,
        label="Description",
        help_text="Description of the site",
        max_length=max_length("Site", "description"),
    )

    st.divider()
    st.subheader("Location")
    location = render_location_picker(key_prefix="create_site")

    st.divider()
    if st.button("Create site", type="primary"):
        name = (name or "").strip()
        if not name:
            name_error.error("Name is required.")
        else:
            try:
                create_site({
                    "name": name,
                    "site_kind_id": site_kind_id,
                    "watershed_id": watershed_id,
                    "description": description or None,
                    **location,
                })
                st.toast("Site created.")
                _go_table()
            except APIError as e:
                st.error(explain(e, action="created"))


# ── SAMPLING LOCATIONS PHOTO PANEL ───────────────────────────────────────────

def _render_sampling_locations(site_id: int) -> None:
    try:
        locations = list_site_sampling_locations(site_id)
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return

    if not locations:
        st.info("No sampling locations found for this site.")
        return

    for sp in locations:
        sp_id = sp["id"]
        with st.expander(f"{sp['name']} (ID {sp_id})", expanded=False):
            col_img, col_controls = st.columns([2, 3])

            with col_img:
                if sp.get("picture_path"):
                    try:
                        img_bytes = get_sampling_point_picture(site_id, sp_id)
                        st.image(img_bytes, width=200)
                    except APIError:
                        st.caption("Photo unavailable.")
                else:
                    st.caption("No photo.")

            with col_controls:
                _photo_upload(site_id, sp_id)

                if sp.get("picture_path"):
                    if st.button("Remove photo", key=f"sp_delete_{sp_id}"):
                        confirm_delete_dialog(
                            title="Photos",
                            item_label=sp["name"],
                            on_confirm=lambda sp_id=sp_id: _remove_photo(site_id, sp_id),
                            singular="photo of",
                        )


def _photo_upload(site_id: int, sp_id: int) -> None:
    # A file stays in the uploader across reruns, so the upload waits for its own
    # button, and a new key empties the uploader once the file is stored.
    generation_key = f"sp_upload_generation_{sp_id}"
    generation = st.session_state.get(generation_key, 0)
    uploaded = st.file_uploader(
        "Photo",
        type=["jpg", "jpeg", "png"],
        key=f"sp_upload_{sp_id}_{generation}",
        help=describe("SamplingPoint", "picture_path"),
    )
    if st.button("Upload photo", key=f"sp_upload_button_{sp_id}", disabled=uploaded is None):
        if uploaded is None:
            return
        try:
            upload_sampling_point_picture(site_id, sp_id, uploaded.getvalue(), uploaded.name)
        except APIError as e:
            st.error(explain(e, action="uploaded"))
            return
        st.session_state[generation_key] = generation + 1
        st.toast("Photo uploaded.")
        st.rerun()


def _remove_photo(site_id: int, sp_id: int) -> bool:
    try:
        delete_sampling_point_picture(site_id, sp_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Photo removed.")
    return True


# ── EDIT FORM ─────────────────────────────────────────────────────────────────

def _render_edit_form(site: dict) -> None:
    st.title(f"Edit Site: {site.get('name', '')}")
    if st.button("← Back to sites"):
        _go_table()
        return

    name_error = st.empty()
    name = render_form_field(
        "name",
        "text",
        value=site.get("name"),
        required=True,
        label="Name",
        help_text="Name of the site",
        max_length=max_length("Site", "name"),
    )

    site_kind_id = _site_kind(site.get("site_kind_id"), f"edit_site_kind_{site['id']}")

    description = render_form_field(
        "description",
        "textarea",
        value=site.get("description"),
        required=False,
        label="Description",
        help_text="Description of the site",
        max_length=max_length("Site", "description"),
    )

    st.divider()
    st.subheader("Location")
    location = render_location_picker(
        lat=site.get("lat_wgs84"),
        lng=site.get("long_wgs84"),
        city=site.get("city"),
        province=site.get("province"),
        country=site.get("country"),
        key_prefix="edit_site",
    )

    st.divider()
    if st.button("Save changes", type="primary"):
        name = (name or "").strip()
        if not name:
            name_error.error("Name is required.")
        else:
            try:
                patch_site(site["id"], {
                    "name": name,
                    "site_kind_id": site_kind_id,
                    "description": description or None,
                    **location,
                })
                st.toast("Site updated.")
                _go_table()
            except APIError as e:
                st.error(explain(e, action="updated"))

    st.divider()
    st.subheader("Sampling Locations")
    _render_sampling_locations(site["id"])


# ── TABLE VIEW ────────────────────────────────────────────────────────────────

def _render_table() -> None:
    st.title("Sites")
    st.caption(describe_table("Site"))

    try:
        with st.spinner("Loading sites..."):
            sites_data = list_sites()
            sites = (
                sites_data.get("items", []) if isinstance(sites_data, dict) else sites_data
            )
    except APIError as e:
        st.error(explain(e, action="loaded"))
        st.stop()

    actions = st.container(horizontal=True)
    with actions:
        if st.button("New", type="primary"):
            st.session_state.sites_mode = "create"
            st.rerun()

    if "selected_site_id" not in st.session_state:
        st.session_state.selected_site_id = None

    selected_site = None
    if sites:
        df = pd.DataFrame(display_order(sites, "id"))
        selection = st.dataframe(
            record_frame(df, pk_field="id"),
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
        )
        rows = (selection or {}).get("selection", {}).get("rows", [])
        selected_site = selected_row(sites, "id", rows)
        st.session_state.selected_site_id = selected_site["id"] if selected_site else None
    else:
        st.info("No sites found. Click 'New' to create one.")

    with actions:
        if st.button("Edit", disabled=selected_site is None):
            if selected_site:
                st.session_state.sites_mode = "edit"
                st.session_state.sites_edit_target = selected_site
                st.rerun()

    with actions:
        if st.button("Delete", disabled=selected_site is None, type="secondary"):
            if selected_site:
                confirm_delete_dialog(
                    title="Site",
                    item_label=selected_site.get("name") or str(selected_site["id"]),
                    on_confirm=lambda: _delete(selected_site["id"]),
                )


def _delete(site_id: int) -> bool:
    try:
        delete_site(site_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Site deleted.")
    return True


# ── ROUTER ────────────────────────────────────────────────────────────────────

if st.session_state.sites_mode == "create":
    _render_create_form()
elif st.session_state.sites_mode == "edit" and st.session_state.sites_edit_target:
    _render_edit_form(st.session_state.sites_edit_target)
else:
    _render_table()
