"""Every page of the app: its file, its title and where it is reached from.

The sidebar, the links on Home and the Catalogue all read this registry, so a page
is called the same thing everywhere and no link can point at a page that is not
registered.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PageDef:
    """One page. ``table`` is the dictionary entity it edits, when it edits one."""

    file: str
    title: str
    icon: str | None = None
    table: str | None = None

    @property
    def path(self) -> str:
        """The page's path as ``st.page_link`` takes it (relative to ``app/``)."""
        return f"pages/{self.file}"


CATALOGUE = PageDef("catalogue.py", "Catalogue", ":material/list_alt:")
CAMPAIGN_REPORT = PageDef("campaign_story.py", "Campaign Report", ":material/menu_book:")
CAMPAIGN_DATA = PageDef("campaign_data.py", "Campaign Data", ":material/monitoring:")
EQUIPMENT_REPORT = PageDef("equipment_story.py", "Equipment Report", ":material/precision_manufacturing:")
CAMPAIGN_ACCESS = PageDef("campaign_access.py", "Campaign Access", ":material/key:")
AUDIT_LOG = PageDef("Audit_Log.py", "Audit Log", ":material/history:")
BROWSE_TABLES = PageDef("browse_tables.py", "Browse Tables", ":material/table_view:")

# Listed in the sidebar, section by section.
SIDEBAR: dict[str, tuple[PageDef, ...]] = {
    "Record": (
        PageDef("sensor_ingest.py", "Insert Sensor Data", ":material/sensors:"),
        PageDef("lab_ingest.py", "Insert Lab Data", ":material/science:"),
        PageDef("import_data.py", "Import Data", ":material/upload_file:"),
        PageDef("events.py", "Events", ":material/bolt:", "Event"),
        PageDef("equipment_move.py", "Move a Sensor", ":material/move_up:"),
        PageDef("calibration_fouling.py", "Calibration & Fouling", ":material/trending_down:"),
    ),
    "Explore": (
        PageDef("explore.py", "Visualize Data", ":material/query_stats:"),
        CAMPAIGN_REPORT,
        CAMPAIGN_DATA,
        EQUIPMENT_REPORT,
        PageDef("sensor_calibrations.py", "Last Calibrations", ":material/event_available:"),
        PageDef("data_health.py", "Data Health", ":material/monitor_heart:"),
    ),
    "Set up": (
        PageDef("site_wizard.py", "New Site Wizard", ":material/assistant:"),
        PageDef("field_system_wizard.py", "New Field System Wizard", ":material/assistant:"),
        PageDef("campaign_wizard_page.py", "New Campaign Wizard", ":material/assistant:"),
        PageDef("campaigns.py", "Campaigns", ":material/campaign:", "Campaign"),
        PageDef("sites.py", "Sites", ":material/location_on:", "Site"),
        PageDef("sampling_locations.py", "Sampling Locations", ":material/pin_drop:", "SamplingPoint"),
        PageDef("equipment.py", "Equipment", ":material/precision_manufacturing:", "Equipment"),
        PageDef("channels.py", "Channels", ":material/stacked_line_chart:", "Channel"),
        PageDef("parameters.py", "Parameters", ":material/tune:", "Parameter"),
        PageDef("persons.py", "Persons", ":material/person:", "Person"),
        CATALOGUE,
    ),
    "Access": (
        CAMPAIGN_ACCESS,
        PageDef("organization.py", "Organization", ":material/corporate_fare:"),
        PageDef("datasets.py", "Datasets", ":material/folder_copy:", "Dataset"),
    ),
}

# Reached from the Catalogue: edited while setting up, rarely while recording.
CATALOGUE_GROUPS: dict[str, tuple[PageDef, ...]] = {
    "Places": (
        PageDef("watersheds.py", "Watersheds", ":material/water:", "Watershed"),
        PageDef("process_units.py", "Process Units", ":material/widgets:", "ProcessUnit"),
        PageDef("site_kinds.py", "Site Kinds", None, "SiteKind"),
        PageDef("process_unit_kinds.py", "Process Unit Kinds", None, "ProcessUnitKind"),
    ),
    "Equipment and signals": (
        PageDef("equipment_models.py", "Equipment Models", ":material/inventory_2:", "EquipmentModel"),
        PageDef(
            "equipment_model_associations.py", "Equipment Model Associations", None, "EquipmentModelHasParameter"
        ),
        PageDef(
            "data_acquisition_systems.py",
            "Data Acquisition Systems",
            ":material/settings_input_antenna:",
            "DataAcquisitionSystem",
        ),
        PageDef("signal_interfaces.py", "Signal Interfaces", ":material/cable:", "SignalInterface"),
        PageDef("control_loops.py", "Control Loops", ":material/loop:", "ControlLoop"),
    ),
    "Measurements": (
        PageDef("units.py", "Units", None, "Unit"),
        PageDef("parameter_units.py", "Parameter – Unit Associations", None, "ParameterHasUnit"),
        PageDef("binning_axes.py", "Binning Axes", ":material/view_column:", "ValueBinningAxis"),
        PageDef("bin_kinds.py", "Bin Kinds", None, "BinKind"),
        PageDef("quality_codes.py", "Quality Codes", None, "QualityCode"),
        PageDef("operation_kinds.py", "Operation Kinds", None, "OperationKind"),
    ),
    "Laboratory": (
        PageDef("laboratories.py", "Laboratories", ":material/biotech:", "Laboratory"),
        PageDef("lab_panels.py", "Lab Panels", ":material/grid_on:", "LabPanel"),
        PageDef("procedures.py", "Procedures", ":material/checklist:", "Procedures"),
        PageDef("sample_kinds.py", "Sample Kinds", None, "SampleKind"),
        PageDef("sample_material_kinds.py", "Sample Materials", None, "SampleMaterialKind"),
        PageDef("sample_collection_kinds.py", "Sample Collection Kinds", None, "SampleCollectionKind"),
    ),
    "Context": (
        PageDef("annotations.py", "Annotations", ":material/label:", "Annotation"),
        PageDef("annotation_kinds.py", "Annotation Kinds", None, "AnnotationKind"),
        PageDef("event_kinds.py", "Event Kinds", None, "EventKind"),
        PageDef("campaign_kinds.py", "Campaign Kinds", None, "CampaignKind"),
    ),
}


def sidebar_for(role: str | None, platform_admin: bool) -> dict[str, tuple[PageDef, ...]]:
    """The sidebar sections an account may use; the API enforces the same limits."""
    if role == "guest":
        return {"Campaigns": (CAMPAIGN_REPORT, EQUIPMENT_REPORT, CAMPAIGN_DATA, CAMPAIGN_ACCESS)}
    sections = dict(SIDEBAR)
    admin: tuple[PageDef, ...] = ()
    if role == "admin":
        admin += (AUDIT_LOG,)
    if platform_admin:
        # Browse Tables shows the raw schema: it is no part of a researcher's work.
        admin += (BROWSE_TABLES,)
    if admin:
        sections["Admin"] = admin
    return sections


def hidden_for(role: str | None) -> tuple[PageDef, ...]:
    """Pages an account may open that the sidebar does not list."""
    if role == "guest":
        return ()
    return tuple(p for group in CATALOGUE_GROUPS.values() for p in group)


_BY_FILE = {
    p.file: p
    for p in (
        *(p for group in SIDEBAR.values() for p in group),
        *(p for group in CATALOGUE_GROUPS.values() for p in group),
        AUDIT_LOG,
        BROWSE_TABLES,
    )
}


def page(file: str) -> PageDef:
    """The registered page for ``file``; an unknown file is a programming error."""
    return _BY_FILE[file]


def all_pages() -> tuple[PageDef, ...]:
    """Every registered page."""
    return tuple(_BY_FILE.values())
