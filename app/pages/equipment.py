"""Equipment CRUD page with form-based editing."""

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
    create_equipment,
    delete_equipment,
    list_equipment,
    list_equipment_models_lookup,
    patch_equipment,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.problems import explain
from app.components.schema_registry import describe_table


st.title("Equipment")
st.caption(describe_table("Equipment"))

# Load equipment and models for dropdown
try:
    with st.spinner("Loading..."):
        equipment_data = list_equipment()
        equipment = (
            equipment_data.get("items", [])
            if isinstance(equipment_data, dict)
            else equipment_data
        )
        models = list_equipment_models_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

# Prepare model options for dropdown
model_options = [
    {"id": m["model_id"], "label": f"{m['manufacturer']} - {m['model_name']}"}
    for m in models
]


def _equipment_fields() -> list[dict]:
    """Schema-derived fields (names guarded against EquipmentIn), with the model
    FK wired to a live dropdown."""
    fields = []
    for f in get_form_fields("equipment"):
        f = dict(f)
        if f["name"] == "model_id":
            f.pop("options_fn", None)
            f["type"] = "select"
            f["options"] = model_options
        fields.append(f)
    return fields


# Handler functions
def handle_create_equipment(data: dict) -> bool:
    try:
        create_equipment(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Equipment created.")
    return True


def handle_patch_equipment(equipment_id: int, data: dict) -> bool:
    try:
        patch_equipment(equipment_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Equipment updated.")
    return True


def handle_delete_equipment(equipment_id: int) -> bool:
    try:
        delete_equipment(equipment_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Equipment deleted.")
    return True


# Action buttons
actions = st.container(horizontal=True)
with actions:
    if st.button("New", type="primary"):
        create_form_dialog(
            fields=_equipment_fields(),
            on_submit=lambda data: handle_create_equipment(data),
            title="Create New Equipment",
        )

# Store selected row
if "selected_equipment_id" not in st.session_state:
    st.session_state.selected_equipment_id = None

# Display table
selected_item = None
if equipment:
    df = pd.DataFrame(display_order(equipment, "equipment_id"))
    selection = st.dataframe(
        record_frame(df, pk_field="equipment_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selection or {}).get("selection", {}).get("rows", [])
    selected_item = selected_row(equipment, "equipment_id", rows)
    st.session_state.selected_equipment_id = (
        selected_item["equipment_id"] if selected_item else None
    )
else:
    st.info("No equipment found. Click 'New' to create one.")

with actions:
    if st.button("Edit", disabled=selected_item is None):
        if selected_item:
            edit_form_dialog(
                item_data=selected_item,
                fields=_equipment_fields(),
                on_submit=lambda data: handle_patch_equipment(
                    selected_item["equipment_id"], data
                ),
                title=f"Edit Equipment: {selected_item.get('identifier', '')}",
            )

with actions:
    if st.button("Delete", disabled=selected_item is None, type="secondary"):
        if selected_item:
            confirm_delete_dialog(
                title="Equipment",
                item_label=selected_item.get("identifier") or str(selected_item["equipment_id"]),
                on_confirm=lambda: handle_delete_equipment(selected_item["equipment_id"]),
            )

# Deep-link the selected row into the Equipment Story report.
if selected_item:
    if st.button("View story", help="Open this equipment's lifetime story"):
        st.session_state["equipment_story_target"] = selected_item["equipment_id"]
        st.switch_page("pages/equipment_story.py")
