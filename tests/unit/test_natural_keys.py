"""Every real-world thing the schema records has a natural key the database enforces."""

from __future__ import annotations

from pathlib import Path

import pytest

from api.main import _CONSTRAINT_MEANINGS
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import render_create_script

_TABLES_DIR = Path(__file__).resolve().parents[2] / "schema_dictionary" / "tables"

# (table, index name, key columns, NULLs compare equal)
NATURAL_KEYS: list[tuple[str, str, list[str], bool]] = [
    ("ProcessingStep", "UQ_ProcessingStep_Run", ["OrgId", "MethodName", "MethodParametersHash", "ExecutedDateTime"], True),
    ("LabExperiment", "UQ_LabExperiment_Session", ["OrgId", "Name", "ExperimentDateTime"], False),
    ("Laboratory", "UQ_Laboratory_Name", ["OrgId", "Name"], False),
    ("Campaign", "UQ_Campaign_Name", ["OrgId", "Name"], False),
    ("LabPanel", "UQ_LabPanel_Name", ["OrgId", "Name"], False),
    ("ValueBinningAxis", "UQ_ValueBinningAxis_Name", ["OrgId", "Name"], False),
    ("Watershed", "UQ_Watershed_Name", ["OrgId", "Name"], False),
    ("Site", "UQ_Site_Name", ["OrgId", "Name"], False),
    ("Equipment", "UQ_Equipment_Identifier", ["OrgId", "Identifier"], False),
    ("EquipmentModel", "UQ_EquipmentModel_Name", ["Manufacturer", "EquipmentModel"], False),
    ("Procedures", "UQ_Procedures_Name", ["OrgId", "ProcedureName"], True),
    ("DataAcquisitionSystem", "UQ_DataAcquisitionSystem_Name", ["OrgId", "Name"], False),
    ("SamplingPoint", "UQ_SamplingPoint_Name", ["Site_ID", "SamplingPoint"], False),
    ("Annotation", "UQ_Annotation_Identity", ["Stream_ID", "AnnotationKind_ID", "StartTime"], False),
    ("EquipmentWiringHistory", "UQ_EquipmentWiringHistory_Start", ["Equipment_ID", "ValidFrom"], False),
    ("EquipmentLocationHistory", "UQ_EquipmentLocationHistory_Start", ["Equipment_ID", "ValidFrom"], False),
    ("DASLocationHistory", "UQ_DASLocationHistory_Start", ["DataAcquisitionSystem_ID", "ValidFrom"], False),
    ("ChannelPortHistory", "UQ_ChannelPortHistory_Start", ["Channel_ID", "ValidFrom"], False),
]

# (table, rule name, subject column) for histories whose periods never overlap
NO_OVERLAP: list[tuple[str, str, str]] = [
    ("EquipmentWiringHistory", "EX_EquipmentWiringHistory_NoOverlap", "Equipment_ID"),
    ("EquipmentLocationHistory", "EX_EquipmentLocationHistory_NoOverlap", "Equipment_ID"),
    ("DASLocationHistory", "EX_DASLocationHistory_NoOverlap", "DataAcquisitionSystem_ID"),
    ("ChannelPortHistory", "EX_ChannelPortHistory_NoOverlap", "Channel_ID"),
]


@pytest.fixture(scope="module")
def schema() -> dict[str, dict]:
    return load_schema(_TABLES_DIR)


def _index(schema: dict[str, dict], table: str, name: str) -> dict:
    for idx in schema[table]["table"].get("indexes", []) or []:
        if idx["name"] == name:
            return idx
    raise AssertionError(f"{table} declares no index {name}")


@pytest.mark.parametrize(("table", "name", "columns", "nulls_equal"), NATURAL_KEYS)
def test_the_natural_key_is_a_unique_index(schema, table, name, columns, nulls_equal):
    idx = _index(schema, table, name)
    assert idx.get("unique") is True
    assert idx["columns"] == columns
    assert "filter" not in idx
    assert bool(idx.get("nulls_not_distinct")) is nulls_equal


@pytest.mark.parametrize(("table", "name", "columns", "nulls_equal"), NATURAL_KEYS)
def test_the_natural_key_columns_are_required_unless_nulls_compare_equal(schema, table, name, columns, nulls_equal):
    cols = {c["name"]: c for c in schema[table]["table"]["columns"]}
    nullable = [c for c in columns if cols[c].get("nullable", True)]
    if not nulls_equal:
        assert nullable == []


@pytest.mark.parametrize(("table", "name", "columns", "nulls_equal"), NATURAL_KEYS)
def test_the_natural_key_is_rendered_on_both_platforms(schema, table, name, columns, nulls_equal):
    mssql = render_create_script(schema, version="0.0.0", platform="mssql")
    postgres = render_create_script(schema, version="0.0.0", platform="postgres")
    assert f"CREATE UNIQUE INDEX [{name}] ON [dbo].[{table}] ({', '.join(f'[{c}]' for c in columns)});" in mssql
    nnd = " NULLS NOT DISTINCT" if nulls_equal else ""
    cols = ", ".join(f'"{c}"' for c in columns)
    assert f'CREATE UNIQUE INDEX "{name}" ON "dbo"."{table}" ({cols}){nnd};' in postgres


@pytest.mark.parametrize(("table", "name", "columns", "nulls_equal"), NATURAL_KEYS)
def test_a_duplicate_is_explained_to_the_user(table, name, columns, nulls_equal):
    assert name in _CONSTRAINT_MEANINGS


@pytest.mark.parametrize(("table", "name", "subject"), NO_OVERLAP)
def test_a_history_keeps_its_periods_apart_on_both_platforms(schema, table, name, subject):
    (rule,) = schema[table]["table"]["no_overlap"]
    assert (rule["name"], rule["partition_by"], rule["period"]) == (name, [subject], ["ValidFrom", "ValidTo"])
    mssql = render_create_script(schema, version="0.0.0", platform="mssql")
    postgres = render_create_script(schema, version="0.0.0", platform="postgres")
    assert f"CREATE OR ALTER TRIGGER [dbo].[{name}] ON [dbo].[{table}]" in mssql
    assert f'ADD CONSTRAINT "{name}" EXCLUDE USING gist ("{subject}" WITH =, tsrange("ValidFrom", "ValidTo") WITH &&);' in postgres


@pytest.mark.parametrize(("table", "name", "subject"), NO_OVERLAP)
def test_an_overlap_is_explained_to_the_user(table, name, subject):
    assert name in _CONSTRAINT_MEANINGS


def test_a_processing_step_is_one_run_at_a_known_time(schema):
    cols = {c["name"]: c for c in schema["ProcessingStep"]["table"]["columns"]}
    assert cols["ExecutedDateTime"]["nullable"] is False


def test_new_equipment_needs_an_identifier():
    from pydantic import ValidationError

    from api.v1.schemas.equipment import EquipmentIn

    with pytest.raises(ValidationError):
        EquipmentIn.model_validate({"serial_number": "S-1"})
    with pytest.raises(ValidationError):
        EquipmentIn.model_validate({"identifier": ""})
    assert EquipmentIn.model_validate({"identifier": "EQ-1"}).identifier == "EQ-1"


def test_a_new_model_needs_a_manufacturer_and_a_name():
    from pydantic import ValidationError

    from api.v1.schemas.equipment import EquipmentModelIn

    with pytest.raises(ValidationError):
        EquipmentModelIn.model_validate({"equipment_model": "sc200"})
    with pytest.raises(ValidationError):
        EquipmentModelIn.model_validate({"manufacturer": "Hach"})
    EquipmentModelIn.model_validate({"equipment_model": "sc200", "manufacturer": "Hach"})


@pytest.mark.parametrize(
    ("schema_path", "field"),
    [("api.v1.schemas.equipment:EquipmentPatch", "identifier"), ("api.v1.schemas.metadata:SitePatch", "name")],
)
def test_a_patch_cannot_clear_a_natural_key(schema_path, field):
    import importlib

    from pydantic import ValidationError

    module, name = schema_path.split(":")
    schema = getattr(importlib.import_module(module), name)
    with pytest.raises(ValidationError):
        schema.model_validate({field: None})
    assert field not in schema.model_validate({}).model_dump(exclude_unset=True)
