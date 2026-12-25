"""Lab Panels management page."""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_lab_panel,
    delete_lab_panel,
    get_lab_panel,
    list_analysis_series_lookup,
    list_campaigns_lookup,
    list_lab_panels,
    list_parameters_lookup,
    list_persons_lookup,
    list_sample_collection_kinds,
    list_sample_kind_lookup,
    list_sample_material_kind_lookup,
    list_sampler_equipment_lookup,
    list_sampling_points_lookup,
    list_units_lookup,
    patch_lab_panel,
)
from app.auth import current_person_id
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.moments import moment
from app.components.problems import explain
from app.components.schema_registry import describe_table
from app.components.series_picker import render_series_picker

st.title("Lab Panels")
st.caption(describe_table("LabPanel"))

try:
    with st.spinner("Loading…"):
        _panels = list_lab_panels()
        _all_series = list_analysis_series_lookup()
        _campaigns = list_campaigns_lookup()
        _parameters = list_parameters_lookup()
        _sp = list_sampling_points_lookup()
        _units = list_units_lookup()
        _collection_kinds = list_sample_collection_kinds()
        _sample_kinds = list_sample_kind_lookup()
        _material_kinds = list_sample_material_kind_lookup()
        _equipment = list_sampler_equipment_lookup()
        _persons = list_persons_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

_ck_options = [
    {
        "id": c.get("sample_collection_kind_id") or c.get("id"),
        "label": c.get("name", ""),
    }
    for c in _collection_kinds
]

_eq_options = [
    {
        "id": e.get("equipment_id") or e.get("id"),
        "label": e.get("identifier", str(e)),
    }
    for e in _equipment
]

_sk_options = [
    {"id": k.get("sample_kind_id"), "label": k.get("name", "")} for k in _sample_kinds
]

_mk_options = [
    {"id": m.get("sample_material_kind_id"), "label": m.get("name", "")}
    for m in _material_kinds
]

_person_options = [{"id": p["person_id"], "label": p["label"]} for p in _persons]


def _series_render_fn(ctx):
    return render_series_picker(
        ctx,
        series_list=_all_series,
        campaigns=_campaigns,
        parameters=_parameters,
        sampling_points=_sp,
        units=_units,
    )


# Names guarded against LabPanelCreateRequest; widgets/options overlaid here.
_PANEL_OVERLAYS = {
    "name": {"label": "Panel name"},
    "description": {"label": "Description"},
    "created_by_person_id": {
        "options": _person_options,
        "label": "Created by",
        "value": current_person_id(_persons),
    },
    "default_sample_collection_kind_id": {
        "options": _ck_options,
        "label": "Default collection kind",
        "fk_table": "SampleCollectionKind",
    },
    "default_sample_equipment_id": {
        "options": _eq_options,
        "label": "Default equipment",
        "fk_table": "Equipment",
    },
    "default_sample_kind_id": {
        "options": _sk_options,
        "label": "Default sample kind",
        "fk_table": "SampleKind",
    },
    "default_sample_material_kind_id": {
        "options": _mk_options,
        "label": "Default sample material",
        "fk_table": "SampleMaterialKind",
    },
    "series_ids": {"label": "Lab series", "render_fn": _series_render_fn},
}
_fields = [
    {**f, **_PANEL_OVERLAYS.get(f["name"], {})} for f in get_form_fields("lab_panel")
]


def _handle_create(data: dict) -> bool:
    try:
        create_lab_panel(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Lab panel created.")
    return True


def _handle_patch(panel_id: int, data: dict) -> bool:
    try:
        patch_lab_panel(panel_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Lab panel updated.")
    return True


def _handle_delete(panel_id: int) -> bool:
    try:
        delete_lab_panel(panel_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Lab panel deleted.")
    return True


# ---------------------------------------------------------------------------
# Action buttons (New / Edit / Delete)
# ---------------------------------------------------------------------------

actions = st.container(horizontal=True, vertical_alignment="center")
with actions:
    if st.button("New", type="primary"):
        create_form_dialog(
            fields=_fields,
            on_submit=_handle_create,
            title="New lab panel",
        )

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------

selected_item: dict | None = None
if _panels:
    shown = display_order(_panels, "lab_panel_id")
    df = pd.DataFrame(
        [
            {
                "lab_panel_id": p["lab_panel_id"],
                "name": p["name"],
                "description": p.get("description") or "",
                "series": p["series_count"],
                "last_entered": (
                    moment(p["last_entered_at"])
                    if p.get("last_entered_at")
                    else "Never entered"
                ),
            }
            for p in shown
        ]
    )
    selection = st.dataframe(
        record_frame(df, pk_field="lab_panel_id"),
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        hide_index=True,
    )
    rows = (selection or {}).get("selection", {}).get("rows", [])
    selected_item = selected_row(_panels, "lab_panel_id", rows)
else:
    st.info("No panels defined yet. Click ‘New’ to create one.")

item_label = str(selected_item["name"]) if selected_item else ""

with actions:
    btn_edit = st.button("Edit", disabled=selected_item is None)
    btn_del = st.button("Delete", disabled=selected_item is None, type="secondary")
    if _panels:
        note = f"Selected: {item_label or 'none'}"
        st.markdown(
            f'<div class="deau-stage-note">{escape(note)}</div>',
            unsafe_allow_html=True,
        )

if btn_edit and selected_item:
    try:
        detail = get_lab_panel(selected_item["lab_panel_id"])
        item_data = {
            **selected_item,
            "id": selected_item["lab_panel_id"],
            "series_ids": [s["analysis_series_id"] for s in detail.get("series", [])],
        }
        edit_form_dialog(
            item_data=item_data,
            fields=_fields,
            on_submit=lambda data: _handle_patch(
                selected_item["lab_panel_id"], data
            ),
            title=f"Edit lab panel: {item_label}",
        )
    except APIError as e:
        st.error(explain(e, action="loaded"))

if btn_del and selected_item:
    confirm_delete_dialog(
        title="Lab Panels",
        item_label=item_label,
        on_confirm=lambda: _handle_delete(selected_item["lab_panel_id"]),
    )
