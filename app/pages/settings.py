"""Settings — single door to access, vocabularies, plant & lab setup, data health, and admin tools."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.auth import is_platform_admin, org_role
from app.components.schema_registry import describe_table
from app.navigation import AUDIT_LOG, BROWSE_TABLES, PageDef, page

_PEOPLE_AND_ACCESS: tuple[tuple[str, str], ...] = (
    ("organization.py", "Manage organization members, invitations, and service tokens."),
    ("persons.py", ""),
    ("campaign_access.py", "Manage guest and collaborator access per campaign."),
    ("datasets.py", ""),
)

_VOCABULARIES_CORE: tuple[tuple[str, str], ...] = (
    ("parameters.py", ""),
    ("units.py", ""),
    ("parameter_units.py", ""),
    ("quality_codes.py", ""),
    ("laboratories.py", ""),
    ("procedures.py", ""),
    ("equipment_models.py", ""),
    ("equipment_model_associations.py", ""),
)

_VOCABULARIES_KINDS: tuple[tuple[str, str], ...] = (
    ("site_kinds.py", ""),
    ("process_unit_kinds.py", ""),
    ("bin_kinds.py", ""),
    ("operation_kinds.py", ""),
    ("sample_kinds.py", ""),
    ("sample_material_kinds.py", ""),
    ("sample_collection_kinds.py", ""),
    ("annotation_kinds.py", ""),
    ("event_kinds.py", ""),
    ("campaign_kinds.py", ""),
)

_PLANT_AND_LAB_CORE: tuple[tuple[str, str], ...] = (
    ("sites.py", ""),
    ("process_units.py", ""),
    ("sampling_locations.py", ""),
    ("watersheds.py", ""),
    ("equipment.py", ""),
    ("data_acquisition_systems.py", ""),
    ("signal_interfaces.py", ""),
    ("channels.py", ""),
    ("control_loops.py", ""),
    ("binning_axes.py", ""),
    ("lab_panels.py", ""),
)

_PLANT_AND_LAB_TOOLS: tuple[tuple[str, str], ...] = (
    ("site_wizard.py", "Guided setup for a new site, process units, and sampling locations."),
    ("field_system_wizard.py", "Guided setup for a data acquisition system, interfaces, and channels."),
    ("campaign_wizard_page.py", "Guided setup for a new monitoring campaign."),
    ("equipment_move.py", "Record a sensor installation, removal, or relocation."),
    ("events.py", ""),
    ("sensor_calibrations.py", "Active sensors ordered by time since their last recorded calibration."),
    ("catalogue.py", "Full reference table directory with dictionary definitions."),
    ("lab_ingest.py", "Full laboratory entry form with multi-page sheet history."),
    ("import_data.py", "Spreadsheet mapper, reusable recipes, and drop-to-sync workbooks."),
    ("sensor_ingest.py", "Direct upload for scalar, spectral, matrix, and camera sensor files."),
)

_DATA_HEALTH_PAGES: tuple[tuple[str, str], ...] = (
    ("data_health.py", "Structural integrity checks for equipment models, channels, and bindings."),
    ("campaign_story.py", "Narrative overview of a campaign's setup, events, and streams."),
    ("equipment_story.py", "History, placements, calibrations, and channels of one piece of equipment."),
    ("campaign_data.py", "Read-only measurements view scoped to a campaign."),
    ("annotations.py", ""),
)


def _description(entry: PageDef, fallback: str) -> str:
    if entry.table:
        desc = describe_table(entry.table)
        if desc:
            return desc
    return fallback


def _render_links(items: tuple[tuple[str, str], ...]) -> None:
    for file_name, fallback in items:
        entry = page(file_name)
        link_col, desc_col = st.columns([1.2, 2.4], gap="medium")
        link_col.page_link(entry.path, label=entry.title, icon=entry.icon)
        desc = _description(entry, fallback)
        if desc:
            desc_col.caption(desc)


def main() -> None:
    st.title("Settings")
    st.caption(
        "Manage people and sharing, shared vocabularies, plant and laboratory setup, "
        "and structural data health."
    )

    role = org_role()
    if role == "guest":
        st.info("Settings are only available to organization members and administrators.")
        st.stop()

    is_org_admin = role == "admin"
    is_plat_admin = is_platform_admin()
    show_admin = is_org_admin or is_plat_admin

    tab_labels = ["People & Access", "Vocabularies", "Plant & Lab Setup", "Data Health"]
    if show_admin:
        tab_labels.append("Admin")
    tabs = st.tabs(tab_labels)

    with tabs[0]:
        _render_links(_PEOPLE_AND_ACCESS)

    with tabs[1]:
        st.subheader("Core vocabularies")
        _render_links(_VOCABULARIES_CORE)
        st.subheader("Classification kinds")
        _render_links(_VOCABULARIES_KINDS)

    with tabs[2]:
        st.subheader("Places, equipment & lab sheets")
        _render_links(_PLANT_AND_LAB_CORE)
        st.subheader("Wizards, operations & direct tools")
        _render_links(_PLANT_AND_LAB_TOOLS)

    with tabs[3]:
        _render_links(_DATA_HEALTH_PAGES)

    if show_admin:
        with tabs[4]:
            if is_org_admin:
                link_col, desc_col = st.columns([1.2, 2.4], gap="medium")
                link_col.page_link(AUDIT_LOG.path, label=AUDIT_LOG.title, icon=AUDIT_LOG.icon)
                desc_col.caption("Inspect who created, changed, or deleted records in your organization.")
            if is_plat_admin:
                link_col, desc_col = st.columns([1.2, 2.4], gap="medium")
                link_col.page_link(BROWSE_TABLES.path, label=BROWSE_TABLES.title, icon=BROWSE_TABLES.icon)
                desc_col.caption("Direct read-only view of raw database tables for platform administration.")


main()
