"""Vocabulary the demo data refers to.

Small closed vocabularies (kinds, roles, codes) ship with every database at
fixed identifiers, so they are named here once. Units, parameters, equipment
models and procedures are looked up by name, and added when the shared catalog
lacks them: every organization of an install reads the same catalog.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from open_dateaubase.client import DateaubaseClient

# SiteKind
MUNICIPAL_WWTP = 1
PUMPING_STATION = 8
NETWORK_ACCESS_POINT = 11
EXPERIMENTAL_WWTP = 12

# ProcessUnitKind
AREA = 1
PUMP = 6
CLARIFIER = 8
BLOWER = 10
TRAIN = 12
STORAGE_TANK = 13
AEROBIC_REACTOR = 15
ANOXIC_REACTOR = 16
SCREEN = 22

# TreatmentStage
PRELIMINARY = 1
PRIMARY = 2
SECONDARY = 3

# PersonRole
POSTDOC = 2
INTERN = 3
PHD = 4
PROFESSOR = 5
RESEARCH_PROFESSIONAL = 6
TECHNICIAN = 7
ADMINISTRATOR = 8

# CampaignKind
EXPERIMENT = 1
REGULAR_OPERATION = 2

# EquipmentKind
ONLINE_SENSOR = 1
OFFLINE_ANALYZER = 2
SAMPLER = 3

# EventKind
CALIBRATION = 1
CLEANING = 2
REPAIR = 3
PART_REPLACEMENT = 4
REPLACEMENT = 5
SOFTWARE_UPDATE = 6
VALIDATION = 7
INSPECTION = 9
COMMISSIONING = 10
DECOMMISSIONING = 11
OUT_OF_SERVICE = 12
POWER_OUTAGE = 13
CONTROLLER_CRASH = 14
OPERATIONAL_CHANGE = 15
WEATHER = 16
FAILURE = 17

# DASKind
SCADA = 1
PLC = 2
FIELD_STATION = 3
MANUAL_ENTRY = 5
OTHER_SYSTEM = 6

# DataProvenanceKind
SENSOR = 1
CONTROLLER_OUTPUT = 3
EXTERNAL_SOURCE = 5
DERIVED = 7

# ChannelKind
STATUS = 2

# ValueKind
VECTOR = 2
MATRIX = 3
IMAGE = 4

# OperationKind
OUTLIER_REMOVAL = 2
FAULT_REMOVAL = 4
SMOOTHING = 5
INTERPOLATION = 6

# QualityCode
ACCEPTED = 1
SUSPECT = 2
REJECTED = 3
BELOW_LOD = 4
ABOVE_RANGE = 5
OUTLIER = 6

# AnnotationKind
ANOMALY = 4
DATA_QUALITY = 7
NOTE = 8
EXCLUSION = 9
CONFIRMED = 10

# SampleKind
FIELD_SAMPLE = 1
MASTER_STANDARD = 3
BLANK = 5

# SampleMaterialKind
DOMESTIC_WASTEWATER = 2
PRELIMINARY_EFFLUENT = 5
PRIMARY_EFFLUENT = 6
SECONDARY_EFFLUENT = 7
MIXED_LIQUOR = 9

# SampleCollectionKind
GRAB = 1
COMPOSITE_24H = 2

# ProcedureKind
MAINTENANCE_PROCEDURE = 1
CALIBRATION_PROCEDURE = 2
VALIDATION_PROCEDURE = 3
LABORATORY_METHOD = 4

# ControllerKind / ControlLoopPortKind
PID = 1
FEEDFORWARD = 2
MANUAL = 5
MEASURED_VARIABLE = 1
MANIPULATED_VARIABLE = 2
SET_POINT = 3

# BinKind (the API takes its name)
NOMINAL = "nominal"

FLOW = "Flow"
AIR_FLOW = "Air flow"
OXYGEN = "Dissolved oxygen concentration"
AMMONIUM = "Ammonium-N concentration"
NITRATE = "Nitrate-N concentration"
SOLIDS = "TSS concentration"
COD = "COD concentration"
SOLUBLE_COD = "COD filtered concentration"
TURBIDITY = "Turbidity"
TEMPERATURE = "Temperature"
CONDUCTIVITY = "Conductivity"
PH = "pH"
VALVE = "Valve position"
PRECIPITATION = "Precipitation depth"
N2_GENE = "SARS-CoV-2 N2 gene concentration"
N2_CT = "SARS-CoV-2 N2 gene threshold cycle"
PMMOV = "PMMoV concentration"
RECOVERY = "BRSV surrogate recovery"
N2_LOAD = "SARS-CoV-2 N2 gene daily load"
N2_RATIO = "SARS-CoV-2 N2 to PMMoV ratio"

# Parameters an install does not ship with: description and unit.
ADDED_PARAMETERS: dict[str, tuple[str, str]] = {
    PRECIPITATION: ("Depth of rain or melted snow fallen over the reporting interval", "mm"),
    N2_GENE: ("Copies of the SARS-CoV-2 nucleocapsid N2 gene fragment by RT-qPCR", "gc/mL"),
    N2_CT: ("RT-qPCR threshold cycle of the N2 assay; higher means less target", "cycles"),
    PMMOV: ("Copies of pepper mild mottle virus RNA by RT-qPCR, an indicator of faecal strength", "gc/mL"),
    RECOVERY: ("Share of the spiked bovine respiratory syncytial virus recovered by the extraction", "%"),
    N2_LOAD: ("N2 gene copies passing the sampling point in a day: concentration times daily flow", "gc/d"),
    N2_RATIO: ("N2 gene concentration divided by PMMoV concentration of the same sample", "-"),
}
ADDED_UNITS = ("mm", "gc/mL", "gc/d", "cycles")


@dataclass(frozen=True)
class Model:
    """An instrument as its manufacturer sells it."""

    manufacturer: str
    name: str
    method: str
    kind: int
    parameters: tuple[str, ...]


MODELS: dict[str, Model] = {
    "flow meter": Model(
        "Endress+Hauser", "Proline Promag W 400", "Electromagnetic flow metering", ONLINE_SENSOR, (FLOW,)
    ),
    "area-velocity meter": Model(
        "Teledyne ISCO", "2150", "Area-velocity: Doppler velocity and pressure level", ONLINE_SENSOR, (FLOW,)
    ),
    "air flow meter": Model(
        "Endress+Hauser", "Proline t-mass I 300", "Thermal mass flow metering", ONLINE_SENSOR, (AIR_FLOW,)
    ),
    "oxygen probe": Model("Hach", "LDO sc", "Luminescent dissolved oxygen", ONLINE_SENSOR, (OXYGEN, TEMPERATURE)),
    "oxygen probe IQ": Model("Xylem WTW", "FDO 701 IQ", "Optical dissolved oxygen", ONLINE_SENSOR, (OXYGEN, TEMPERATURE)),
    "ammonium probe": Model(
        "Hach", "AN-ISE sc", "Ion-selective electrodes for ammonium and nitrate, compensated for potassium and chloride",
        ONLINE_SENSOR, (AMMONIUM, NITRATE),
    ),
    "ammonium probe IQ": Model(
        "Xylem WTW", "VARiON Plus 700 IQ", "Ion-selective electrodes, compensated for potassium",
        ONLINE_SENSOR, (AMMONIUM, NITRATE),
    ),
    "nitrate probe": Model("Hach", "Nitratax sc", "UV absorbance at 220 nm", ONLINE_SENSOR, (NITRATE,)),
    "solids probe": Model("Hach", "SOLITAX sc", "Infrared scattered light and backscatter", ONLINE_SENSOR, (SOLIDS, TURBIDITY)),
    "turbidity probe": Model("Endress+Hauser", "Turbimax CUS52D", "Scattered light at 90°", ONLINE_SENSOR, (TURBIDITY,)),
    "thermometer": Model("Endress+Hauser", "iTHERM TM411", "Pt100 resistance thermometer", ONLINE_SENSOR, (TEMPERATURE,)),
    "conductivity probe": Model(
        "Xylem WTW", "TetraCon 700 IQ", "Four-electrode conductivity cell", ONLINE_SENSOR, (CONDUCTIVITY, TEMPERATURE)
    ),
    "spectrometer": Model(
        "s::can", "spectro::lyser V3", "Submersible UV-Vis spectrometer, 200 to 750 nm", ONLINE_SENSOR,
        ("Absorbance spectrum",),
    ),
    "rain gauge": Model("OTT HydroMet", "Pluvio² L", "Weighing precipitation gauge", ONLINE_SENSOR, (PRECIPITATION,)),
    "portable meter": Model(
        "Hach", "HQ40d", "Portable meter with LDO, pH and conductivity probes", OFFLINE_ANALYZER,
        (OXYGEN, PH, CONDUCTIVITY, TEMPERATURE),
    ),
    "autosampler": Model("Teledyne ISCO", "Avalanche", "Refrigerated automatic sampler", SAMPLER, ()),
    "portable sampler": Model("Hach", "AS950", "Portable automatic sampler with an ice jacket", SAMPLER, ()),
    "photometer": Model(
        "Hach", "DR3900", "Laboratory spectrophotometer for cuvette tests", OFFLINE_ANALYZER, (COD, SOLUBLE_COD, AMMONIUM, NITRATE)
    ),
    "balance": Model("Mettler Toledo", "XPR205", "Analytical balance, 0.01 mg", OFFLINE_ANALYZER, (SOLIDS,)),
    "qPCR instrument": Model(
        "Bio-Rad", "CFX Opus 96", "Real-time quantitative PCR", OFFLINE_ANALYZER, (N2_GENE, N2_CT, PMMOV, RECOVERY)
    ),
    "spectrofluorometer": Model(
        "Agilent", "Cary Eclipse", "Fluorescence excitation-emission scans", OFFLINE_ANALYZER, ("Fluorescence",)
    ),
    "microscope": Model("Olympus", "CX43", "Phase-contrast microscopy with a digital camera", OFFLINE_ANALYZER, ("floc_morphology",)),
}


@dataclass
class Vocabulary:
    """Resolves shared vocabulary by name, once each, adding what the catalog lacks."""

    client: DateaubaseClient
    _units: dict[str, int] = field(default_factory=dict)
    _parameters: dict[str, int] = field(default_factory=dict)
    _models: dict[tuple[str, str], int] = field(default_factory=dict)
    _procedures: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._units = {u["unit"]: u["unit_id"] for u in self.client.lookups.units()}
        self._parameters = {p["parameter_name"]: p["parameter_id"] for p in self.client.lookups.parameters()}
        self._models = {
            (m["manufacturer"], m["model_name"]): m["model_id"] for m in self.client.equipment.list_models_lookup()
        }
        self._procedures = {p["procedure_name"]: p["procedure_id"] for p in self.client.lookups.procedures()}

    def unit(self, name: str) -> int:
        if name not in self._units and name in ADDED_UNITS:
            self._units[name] = self.client.lookups.create_unit({"unit": name})["unit_id"]
        try:
            return self._units[name]
        except KeyError:
            raise LookupError(f"Unit {name!r} is not in the vocabulary.") from None

    def parameter(self, name: str) -> int:
        if name not in self._parameters and name in ADDED_PARAMETERS:
            description, unit = ADDED_PARAMETERS[name]
            parameter = self.client.lookups.create_parameter({"parameter": name, "description": description})
            self._parameters[name] = parameter["parameter_id"]
            self.client.lookups.add_parameter_unit(parameter["parameter_id"], self.unit(unit))
        try:
            return self._parameters[name]
        except KeyError:
            raise LookupError(f"Parameter {name!r} is not in the vocabulary.") from None

    def model(self, name: str) -> int:
        model = MODELS[name]
        key = (model.manufacturer, model.name)
        if key not in self._models:
            model_id = self.client.equipment.create_model(
                {
                    "manufacturer": model.manufacturer,
                    "equipment_model": model.name,
                    "method": model.method,
                    "equipment_kind_id": model.kind,
                }
            )["model_id"]
            for parameter in model.parameters:
                self.client.equipment.add_model_parameter(model_id, self.parameter(parameter))
            self._models[key] = model_id
        return self._models[key]

    def procedure(self, name: str, kind: int, description: str) -> int:
        if name not in self._procedures:
            self._procedures[name] = self.client.lookups.create_procedure(
                {"procedure_name": name, "procedure_kind_id": kind, "description": description}
            )["procedure_id"]
        return self._procedures[name]
