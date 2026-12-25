"""Ids of the vocabulary rows the API refers to by meaning.

Each constant names the row it points at; a test checks them against the
schema dictionary's seed data, so a reordered seed cannot silently change what
the API writes.
"""

from __future__ import annotations

EVENT_KIND_CALIBRATION = 1
EVENT_KIND_CLEANING = 2
EVENT_KIND_VALIDATION = 7
EQUIPMENT_KIND_ONLINE_SENSOR = 1
SAMPLE_KIND_FIELD = 1
SAMPLE_KIND_MASTER_STANDARD = 3
SAMPLE_COLLECTION_KIND_IN_SITU = 6
PROCEDURE_MANUFACTURER_CERTIFICATE = 4
OPERATION_KIND_ADJUSTMENT_REVERSAL = 8
VALUE_KIND_SCALAR = 1
DATA_PROVENANCE_KIND_DERIVED = 7

#: constant -> (dictionary table, name column, expected name)
EXPECTED_NAMES = {
    "EVENT_KIND_CALIBRATION": ("EventKind", "Name", "Calibration"),
    "EVENT_KIND_CLEANING": ("EventKind", "Name", "Cleaning"),
    "EVENT_KIND_VALIDATION": ("EventKind", "Name", "Validation"),
    "EQUIPMENT_KIND_ONLINE_SENSOR": ("EquipmentKind", "Name", "Online sensor"),
    "SAMPLE_KIND_FIELD": ("SampleKind", "Name", "Field"),
    "SAMPLE_KIND_MASTER_STANDARD": ("SampleKind", "Name", "Master Standard"),
    "SAMPLE_COLLECTION_KIND_IN_SITU": ("SampleCollectionKind", "Name", "In situ"),
    "PROCEDURE_MANUFACTURER_CERTIFICATE": ("Procedures", "ProcedureName", "Manufacturer certificate"),
    "OPERATION_KIND_ADJUSTMENT_REVERSAL": ("OperationKind", "Name", "AdjustmentReversal"),
    "VALUE_KIND_SCALAR": ("ValueKind", "Name", "Scalar"),
    "DATA_PROVENANCE_KIND_DERIVED": ("DataProvenanceKind", "Name", "Derived"),
}
