"""Campaigns CRUD page with form-based editing."""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st
import pandas as pd

from app.api_client import (
    APIError,
    create_campaign,
    create_campaign_deployment,
    delete_campaign,
    delete_campaign_deployment,
    list_campaign_deployments,
    list_campaigns,
    list_campaign_kinds,
    list_equipment_lookup,
    list_persons_lookup,
    list_sampling_points_lookup,
    list_sites_lookup,
    patch_campaign,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.labels import ALL_LABEL
from app.components.moments import day
from app.components.problems import explain
from app.components.schema_registry import describe_table, max_length


@st.dialog("Add Deployment")
def add_deployment_dialog(
    campaign_id: int,
    equipment_opts: list[dict],
    sp_opts: list[dict],
    deployed_equipment_ids: set[int],
):
    """Dialog for adding a new deployment to a campaign.

    Filters out equipment that is already deployed in this campaign.
    """
    st.write("Pair equipment with a sampling point for this campaign.")

    # Filter out already-deployed equipment
    available_equipment = [
        e for e in equipment_opts if e["equipment_id"] not in deployed_equipment_ids
    ]

    if not available_equipment:
        st.warning("All available equipment is already deployed for this campaign.")
        if st.button("Close"):
            st.rerun()
        return

    equipment_options = [
        {"id": e["equipment_id"], "label": e["identifier"]} for e in available_equipment
    ]
    sp_options = [
        {"id": sp["sampling_point_id"], "label": sp["label"]} for sp in sp_opts
    ]

    selected_equipment = st.selectbox(
        "Equipment *",
        options=[opt["label"] for opt in equipment_options],
        index=0 if equipment_options else None,
        help="Equipment deployed during the campaign",
    )
    equipment_id = next(
        (opt["id"] for opt in equipment_options if opt["label"] == selected_equipment),
        None,
    )

    selected_sp = st.selectbox(
        "Sampling Point *",
        options=[opt["label"] for opt in sp_options],
        index=0 if sp_options else None,
        help="Sampling location where this equipment is deployed",
    )
    sampling_point_id = next(
        (opt["id"] for opt in sp_options if opt["label"] == selected_sp),
        None,
    )

    role = st.text_input(
        "Role",
        max_chars=max_length("CampaignEquipment", "role"),
        help="Role of this equipment in the campaign (e.g., 'Primary sensor', 'Auto-sampler')",
    )
    notes = st.text_area("Notes", help="Free-text notes about this deployment")

    if st.button("Add Deployment", type="primary"):
        if equipment_id is None or sampling_point_id is None:
            st.error("Please select both equipment and sampling point.")
            return
        try:
            create_campaign_deployment(
                campaign_id,
                {
                    "equipment_id": equipment_id,
                    "sampling_point_id": sampling_point_id,
                    "role": role if role else None,
                    "notes": notes if notes else None,
                },
            )
            st.toast("Deployment added.")
            st.rerun()
        except APIError as e:
            if e.status_code == 400:
                if "already deployed" in e.message.lower():
                    st.error("This equipment is already deployed in this campaign.")
                else:
                    st.error(
                        "Campaign must have a start date before creating deployments"
                    )
            else:
                st.error(explain(e, action="added"))


st.title("Campaigns")
st.caption(describe_table("Campaign"))

# Load campaigns, sites, campaign types, equipment, and sampling points
try:
    with st.spinner("Loading..."):
        campaigns = list_campaigns()
        sites = list_sites_lookup()
        campaign_types = list_campaign_kinds()
        equipment_lookup = list_equipment_lookup()
        sampling_points_lookup = list_sampling_points_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

# Prepare dropdown options
# ponytail: two sites can share a name; suffix the id so the label stays a
# unique, selectable key instead of silently colliding in the dropdown.
_site_name_counts = Counter(s["name"] for s in sites)
site_options = [
    {
        "id": s["site_id"],
        "label": s["name"]
        if _site_name_counts[s["name"]] == 1
        else f"{s['name']} (#{s['site_id']})",
    }
    for s in sites
]
type_options = [
    {"id": t["campaign_kind_id"], "label": t["name"]} for t in campaign_types
]
try:
    _persons = list_persons_lookup()
except APIError:
    _persons = []
person_options = [{"id": p["person_id"], "label": p["label"]} for p in _persons]

# Shared field list (names guarded against CampaignIn), with FK dropdowns wired.
_CAMPAIGN_OVERLAYS = {
    "name": {"label": "Name", "help": "Human-readable name for the campaign"},
    "campaign_kind_id": {"options": type_options, "label": "Campaign Kind",
        "help": "Kind of campaign (Experiment, Operations, Commissioning)"},
    "description": {"label": "Description", "help": "Objectives and scope"},
    "start_date": {"label": "Start Date", "help": "Date the campaign began"},
    "end_date": {"label": "End Date", "help": "Date the campaign ended; blank if ongoing"},
    "responsible_person_id": {"options": person_options, "label": "Responsible Person",
        "help": "Person accountable for the campaign"},
}


def _campaign_fields() -> list[dict]:
    return [
        {**f, **_CAMPAIGN_OVERLAYS.get(f["name"], {})}
        for f in get_form_fields("campaign")
    ]

# Site filter for list view
site_filter_col, _ = st.columns([2, 8])
with site_filter_col:
    filter_options = [{"id": None, "label": ALL_LABEL}] + site_options
    selected_site_filter = st.selectbox(
        "Filter by site",
        options=[opt["label"] for opt in filter_options],
        index=0,
        help="Show only campaigns belonging to this site",
    )
    site_id_filter = next(
        (opt["id"] for opt in filter_options if opt["label"] == selected_site_filter),
        None,
    )

# Filter campaigns
if site_id_filter is not None:
    filtered_campaigns = [
        c for c in campaigns if site_id_filter in (c.get("site_ids") or [])
    ]
else:
    filtered_campaigns = campaigns


# Handler functions
def _date_order_problem(data: dict) -> str | None:
    start, end = data.get("start_date"), data.get("end_date")
    if start and end and day(end) < day(start):
        return (
            f"The end date ({day(end)}) is before the start date ({day(start)}). "
            "Choose an end date on or after the start date."
        )
    return None


def handle_create_campaign(data: dict) -> bool:
    if problem := _date_order_problem(data):
        st.error(problem)
        return False
    try:
        create_campaign(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Campaign created.")
    return True


def handle_patch_campaign(campaign_id: int, data: dict) -> bool:
    if problem := _date_order_problem(data):
        st.error(problem)
        return False
    try:
        patch_campaign(campaign_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Campaign updated.")
    return True


def handle_delete_campaign(campaign_id: int) -> bool:
    try:
        delete_campaign(campaign_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Campaign deleted.")
    return True


def handle_remove_deployment(campaign_id: int, installation_id: int) -> bool:
    try:
        delete_campaign_deployment(campaign_id, installation_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Deployment removed.")
    return True


# Action buttons
actions = st.container(horizontal=True)
with actions:
    if st.button("New", type="primary"):
        create_form_dialog(
            fields=_campaign_fields(),
            on_submit=lambda data: handle_create_campaign(data),
            title="Create New Campaign",
        )

# Store selected row
if "selected_campaign_id" not in st.session_state:
    st.session_state.selected_campaign_id = None

# Display table
selected_campaign = None
if filtered_campaigns:
    df = pd.DataFrame(display_order(filtered_campaigns, "campaign_id"))
    selection = st.dataframe(
        record_frame(df, pk_field="campaign_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selection or {}).get("selection", {}).get("rows", [])
    selected_campaign = selected_row(filtered_campaigns, "campaign_id", rows)
    st.session_state.selected_campaign_id = (
        selected_campaign["campaign_id"] if selected_campaign else None
    )
else:
    st.info("No campaigns found. Click 'New' to create one.")

with actions:
    if st.button("Edit", disabled=selected_campaign is None):
        if selected_campaign:
            edit_form_dialog(
                item_data=selected_campaign,
                fields=_campaign_fields(),
                on_submit=lambda data: handle_patch_campaign(
                    selected_campaign["campaign_id"], data
                ),
                title=f"Edit Campaign: {selected_campaign.get('name', '')}",
            )

with actions:
    if st.button("Delete", disabled=selected_campaign is None, type="secondary"):
        if selected_campaign:
            confirm_delete_dialog(
                title="Campaigns",
                item_label=selected_campaign.get("name") or str(selected_campaign["campaign_id"]),
                on_confirm=lambda: handle_delete_campaign(selected_campaign["campaign_id"]),
            )


# Deployments panel (shown when a campaign is selected)
if selected_campaign is not None:
    st.divider()
    with st.expander("Deployments", expanded=True):
        st.subheader(f"Deployments for: {selected_campaign.get('name', '')}")

        selected_campaign_id = selected_campaign["campaign_id"]

        # Load deployments for this campaign
        try:
            deployments = list_campaign_deployments(selected_campaign_id)
        except APIError as e:
            st.error(explain(e, action="loaded"))
            deployments = []

        # Show deployments table
        selected_deploy = None
        if deployments:
            deploy_selection = st.dataframe(
                record_frame(pd.DataFrame(deployments)),
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                # A selection must not carry over to another campaign or a shorter list.
                key=f"deploy_table_{selected_campaign_id}_{len(deployments)}",
            )
            deploy_rows = (deploy_selection or {}).get("selection", {}).get("rows", [])
            if deploy_rows and deploy_rows[0] < len(deployments):
                selected_deploy = deployments[deploy_rows[0]]
        else:
            st.info("No deployments yet.")

        with st.container(horizontal=True):
            if st.button("Add Deployment", type="primary"):
                deployed_ids = {d["equipment_id"] for d in deployments}
                add_deployment_dialog(
                    selected_campaign_id,
                    equipment_lookup,
                    sampling_points_lookup,
                    deployed_ids,
                )

            if st.button(
                "Remove Deployment",
                disabled=selected_deploy is None,
                type="secondary",
                help="Detaches the equipment from the campaign; it does not delete the equipment.",
            ):
                if selected_deploy is not None:
                    installation_id = selected_deploy.get("installation_id")
                    if installation_id is None:
                        st.warning("Cannot remove deployment: missing installation ID")
                    else:
                        confirm_delete_dialog(
                            title="Deployments",
                            item_label=(
                                f"{selected_deploy.get('equipment_identifier') or 'Unknown'} at "
                                f"{selected_deploy.get('sampling_point_name') or 'Unknown'}"
                            ),
                            on_confirm=lambda: handle_remove_deployment(
                                selected_campaign_id, installation_id
                            ),
                            singular="deployment of",
                        )
