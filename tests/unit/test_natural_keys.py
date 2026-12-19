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
    ("Procedures", "UQ_Procedures_Name", ["OrgId", "ProcedureName"], True),
    ("DataAcquisitionSystem", "UQ_DataAcquisitionSystem_Name", ["OrgId", "Name"], False),
    ("SamplingPoint", "UQ_SamplingPoint_Name", ["Site_ID", "SamplingPoint"], False),
    ("Annotation", "UQ_Annotation_Identity", ["Stream_ID", "AnnotationKind_ID", "StartTime"], False),
    ("EquipmentWiringHistory", "UQ_EquipmentWiringHistory_Start", ["Equipment_ID", "ValidFrom"], False),
    ("EquipmentLocationHistory", "UQ_EquipmentLocationHistory_Start", ["Equipment_ID", "ValidFrom"], False),
    ("DASLocationHistory", "UQ_DASLocationHistory_Start", ["DataAcquisitionSystem_ID", "ValidFrom"], False),
    ("ChannelPortHistory", "UQ_ChannelPortHistory_Start", ["Channel_ID", "ValidFrom"], False),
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


def test_a_processing_step_is_one_run_at_a_known_time(schema):
    cols = {c["name"]: c for c in schema["ProcessingStep"]["table"]["columns"]}
    assert cols["ExecutedDateTime"]["nullable"] is False
