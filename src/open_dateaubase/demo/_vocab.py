"""Vocabulary the demo data refers to.

Small closed vocabularies (kinds, roles, codes) ship with every database at
fixed identifiers, so they are named here once. Units and parameters are
looked up by name: an organization's database may hold more of them.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from open_dateaubase.client import DateaubaseClient

# SiteKind
EXPERIMENTAL_WWTP = 12

# ProcessUnitKind
AREA = 1
ZONE = 2
REACTOR = 4
CLARIFIER = 8
SEQUENCING_BATCH_REACTOR = 18

# TreatmentStage
PRIMARY = 2
SECONDARY = 3

# PersonRole
PHD = 4
PROFESSOR = 5
TECHNICIAN = 7

# CampaignKind
EXPERIMENT = 1
REGULAR_OPERATION = 2

# EquipmentKind
ONLINE_SENSOR = 1
OFFLINE_ANALYZER = 2

# EventKind
CALIBRATION = 1
CLEANING = 2
VALIDATION = 7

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
OUTLIER = 6

# AnnotationKind
ANOMALY = 4
DATA_QUALITY = 7
NOTE = 8
EXCLUSION = 9
CONFIRMED = 10

# SampleKind / SampleMaterialKind / SampleCollectionKind
FIELD_SAMPLE = 1
MIXED_LIQUOR = 9
GRAB = 1

# BinKind (the API takes its name)
NOMINAL = "nominal"


@dataclass
class Vocabulary:
    """Resolves units and parameters by name, once each."""

    client: DateaubaseClient
    _units: dict[str, int] = field(default_factory=dict)
    _parameters: dict[str, int] = field(default_factory=dict)

    def unit(self, name: str) -> int:
        if not self._units:
            self._units = {u["unit"]: u["unit_id"] for u in self.client.lookups.units()}
        try:
            return self._units[name]
        except KeyError:
            raise LookupError(f"Unit {name!r} is not in the vocabulary.") from None

    def parameter(self, name: str) -> int:
        if name not in self._parameters:
            self._parameters[name] = self.client.lookups.get_parameter_by_name(name)["parameter_id"]
        return self._parameters[name]
