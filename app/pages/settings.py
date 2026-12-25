"""Settings — single door to access, vocabularies, plant & lab setup, data health, and admin tools."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.auth import get_current_user, is_platform_admin, org_role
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
    ("parameter_units.py", "Allowed measurement units for each scientific parameter."),
    ("quality_codes.py", ""),
    ("laboratories.py", ""),
    ("procedures.py", ""),
    ("equipment_models.py", ""),
    ("equipment_model_associations.py", ""),
)

_VOCABULARIES_KINDS: tuple[tuple[str, str], ...] = (
    ("site_kinds.py", ""),
    ("process_unit_kinds.py", ""),
    ("bin_kinds.py", "How bins along a spectral or distribution axis are defined."),
    ("operation_kinds.py", "Controlled vocabulary of data-transformation operations."),
    ("sample_kinds.py", "Controlled vocabulary describing the analytical role of a physical sample."),
    ("sample_material_kinds.py", "Controlled vocabulary describing the physical material or matrix of a sample."),
    ("sample_collection_kinds.py", "Controlled vocabulary describing how a sample was collected."),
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
    ("channels.py", "Sensor measurement streams and derived channels tracked across equipment changes."),
    ("control_loops.py", "Control schemes applied to process units, including controller types and fallbacks."),
    ("binning_axes.py", ""),
    ("lab_panels.py", "Named reusable lab sheets grouping analysis series for routine entry."),
)

_PLANT_AND_LAB_TOOLS: tuple[tuple[str, str], ...] = (
    ("site_wizard.py", "Guided setup for a new site, process units, and sampling locations."),
    ("field_system_wizard.py", "Guided setup for a data acquisition system, interfaces, and channels."),
    ("campaign_wizard_page.py", "Guided setup for a new monitoring campaign."),
    ("equipment_move.py", "Record a sensor installation, removal, or relocation."),
    ("events.py", "Operational occurrences such as calibrations, cleanings, outages, and site visits."),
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
    ("annotations.py", "Time-range and point notes attached to sensor channels or laboratory series."),
)


def _description(entry: PageDef, fallback: str) -> str:
    if fallback:
        return fallback
    if entry.table:
        desc = describe_table(entry.table)
        if desc:
            return desc
    return ""


def _render_link_row(entry: PageDef, desc: str, *, show_seam: bool) -> None:
    if show_seam:
        st.markdown('<hr class="deau-row-seam">', unsafe_allow_html=True)
    link_col, desc_col = st.columns([1.05, 2.55], gap="medium", vertical_alignment="top")
    link_col.page_link(entry.path, label=entry.title, icon=entry.icon)
    if desc:
        desc_col.caption(desc)


def _render_links(items: tuple[tuple[str, str], ...]) -> None:
    with st.container(gap="small"):
        for idx, (file_name, fallback) in enumerate(items):
            entry = page(file_name)
            _render_link_row(entry, _description(entry, fallback), show_seam=idx > 0)


def main() -> None:
    st.title("Settings")
    st.caption(
        "Manage people and sharing, shared vocabularies, plant and laboratory setup, "
        "and structural data health."
    )

    user = get_current_user()
    role = org_role()
    if role == "guest" or (user is not None and role not in ("admin", "member")):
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
            admin_rows: list[tuple[PageDef, str]] = []
            if is_org_admin:
                admin_rows.append(
                    (
                        AUDIT_LOG,
                        "Inspect who created, changed, or deleted records in your organization.",
                    )
                )
            if is_plat_admin:
                admin_rows.append(
                    (
                        BROWSE_TABLES,
                        "Direct read-only view of raw database tables for platform administration.",
                    )
                )
            with st.container(gap="small"):
                for idx, (entry, desc) in enumerate(admin_rows):
                    _render_link_row(entry, desc, show_seam=idx > 0)


main()
