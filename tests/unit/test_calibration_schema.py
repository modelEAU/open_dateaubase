"""Schema dictionary and generated DDL for calibration readings and curves."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import (
    org_scoped_tables,
    render_create_script,
    render_security_policy_script,
)

TABLES_DIR = Path(__file__).parent.parent.parent / "schema_dictionary" / "tables"
TABLES = ["CalibrationReading", "CalibrationCurve", "CalibrationCurveCoefficient"]


@pytest.fixture(scope="module")
def schema() -> dict:
    return load_schema(TABLES_DIR)


def _cols(schema: dict, table: str) -> dict[str, dict]:
    return {c["name"]: c for c in schema[table]["table"]["columns"]}


@pytest.mark.parametrize("table", TABLES)
def test_table_is_described_and_org_owned(schema: dict, table: str) -> None:
    tbl = schema[table]["table"]
    assert tbl["description"].strip()
    assert all(c.get("description") for c in tbl["columns"])
    owners, _ = org_scoped_tables(schema)
    assert table in owners
    org = _cols(schema, table)["OrgId"]
    assert org["nullable"] is False
    assert "SESSION_CONTEXT" in org["default"]


def test_reading_columns(schema: dict) -> None:
    cols = _cols(schema, "CalibrationReading")
    assert schema["CalibrationReading"]["table"]["primary_key"] == ["CalibrationReading_ID"]
    assert cols["CalibrationReading_ID"]["identity"] is True
    for name, ref in [
        ("Event_ID", "Event"),
        ("Channel_ID", "Channel"),
        ("ReferenceObservation_ID", "Observation"),
        ("RawSignalUnit_ID", "Unit"),
    ]:
        assert cols[name]["foreign_key"]["table"] == ref
    assert cols["Event_ID"]["nullable"] is False
    assert cols["Channel_ID"]["nullable"] is False
    assert cols["AsFoundValue"]["nullable"] is False
    for name in ("ReferenceObservation_ID", "AsLeftValue", "RawSignal", "RawSignalUnit_ID"):
        assert cols[name]["nullable"] is True


def test_reading_raw_signal_check(schema: dict) -> None:
    checks = {c["name"]: c["expression"] for c in schema["CalibrationReading"]["table"]["check_constraints"]}
    expr = checks["CK_CalibrationReading_RawSignal"]
    assert "RawSignal" in expr and "RawSignalUnit_ID" in expr


def test_curve_columns_and_uniqueness(schema: dict) -> None:
    tbl = schema["CalibrationCurve"]["table"]
    cols = _cols(schema, "CalibrationCurve")
    assert tbl["primary_key"] == ["CalibrationCurve_ID"]
    assert cols["InputUnit_ID"]["foreign_key"]["table"] == "Unit"
    assert cols["InputUnit_ID"]["nullable"] is False
    assert cols["InputMin"]["nullable"] is True and cols["InputMax"]["nullable"] is True
    uniques = [c for c in tbl.get("constraints", []) if c["type"] == "unique"]
    assert any(c["columns"] == ["Event_ID", "Channel_ID"] for c in uniques)


def test_coefficient_key_and_power_check(schema: dict) -> None:
    tbl = schema["CalibrationCurveCoefficient"]["table"]
    assert tbl["primary_key"] == ["CalibrationCurve_ID", "Power"]
    cols = _cols(schema, "CalibrationCurveCoefficient")
    assert cols["CalibrationCurve_ID"]["foreign_key"]["table"] == "CalibrationCurve"
    assert cols["Value"]["nullable"] is False
    exprs = " ".join(c["expression"] for c in tbl["check_constraints"])
    assert "Power" in exprs and ">= 0" in exprs


def test_ddl_carries_constraints(schema: dict) -> None:
    sql = render_create_script(schema, version="0.0.0", platform="mssql")
    assert "CK_CalibrationReading_RawSignal" in sql
    assert "UQ_CalibrationCurve_EventChannel" in sql
    assert "CK_CalibrationCurveCoefficient_Power" in sql
    for table in TABLES:
        assert f"[{table}]" in sql


def test_security_policy_covers_new_tables(schema: dict) -> None:
    sql = render_security_policy_script(schema)
    for table in TABLES:
        assert f"ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[{table}]" in sql
        assert f"ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[{table}] AFTER INSERT" in sql
