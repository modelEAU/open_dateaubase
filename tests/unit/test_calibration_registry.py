"""Unit tests for open_dateaubase.calibration.registry, boundary guards, and FunctionInfo metadata."""

from __future__ import annotations

import ast
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from open_dateaubase.calibration import (
    FunctionInfo,
    ReconstructionMethod,
    get_method,
    list_methods,
)
from open_dateaubase.meteaudata_bridge import record_processing
from tests.fake_db import recording_cursor

REPO_ROOT = Path(__file__).resolve().parents[2]
CALIBRATION_PKG_DIR = REPO_ROOT / "src" / "open_dateaubase" / "calibration"
FORBIDDEN_IMPORTS = {"streamlit", "fastapi", "pyodbc"}


# ---------------------------------------------------------------------------
# Import boundary guard (AST check, runs even without import-linter installed)
# ---------------------------------------------------------------------------


def test_calibration_package_has_no_ui_api_or_db_imports() -> None:
    """Every module under src/open_dateaubase/calibration/ must stay free of streamlit, fastapi, pyodbc."""
    py_files = sorted(CALIBRATION_PKG_DIR.rglob("*.py"))
    assert py_files, "Expected Python modules under src/open_dateaubase/calibration/"

    offenders: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in FORBIDDEN_IMPORTS:
                        offenders.append(f"{py_file.name}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    offenders.append(f"{py_file.name}:{node.lineno}: from {node.module} import ...")

    assert offenders == [], "Forbidden imports in calibration core:\n" + "\n".join(offenders)


# ---------------------------------------------------------------------------
# Registry lookup and FunctionInfo metadata
# ---------------------------------------------------------------------------


def test_undo_adjustments_is_registered_with_meteaudata_metadata() -> None:
    spec = get_method("undo_adjustments", "2.0.0")
    assert isinstance(spec, FunctionInfo)
    assert ReconstructionMethod is FunctionInfo
    assert spec.name == "undo_adjustments"
    assert spec.version == "2.0.0"
    assert spec.author == "modelEAU"
    assert spec.reference == "https://github.com/modelEAU/open_dateaubase"
    assert spec.requires_calibration is True
    assert spec.suffix == "RECON"
    assert spec.description
    assert callable(spec.fn)


def test_list_methods_includes_undo_adjustments() -> None:
    methods = list_methods()
    assert any(m.name == "undo_adjustments" and m.version == "2.0.0" for m in methods)


@pytest.mark.parametrize(
    "name, version",
    [
        ("unknown_method", "1.0.0"),
        ("undo_adjustments", "9.9.9"),
    ],
)
def test_get_method_raises_value_error_for_unknown_method_or_version(name: str, version: str) -> None:
    with pytest.raises(ValueError, match="Unknown reconstruction method"):
        get_method(name, version)


@pytest.mark.parametrize("superseded", ["1", "1.0.0"])
def test_superseded_undo_adjustments_versions_are_not_served(superseded: str) -> None:
    """Earlier versions inverted curves differently; a new run must not reuse their stamp."""
    with pytest.raises(ValueError, match="Unknown reconstruction method"):
        get_method("undo_adjustments", superseded)


def test_undo_adjustments_fn_handles_utc_datetimes_and_counts_left_out() -> None:
    spec = get_method("undo_adjustments", "2.0.0")
    events = [
        {
            "event_id": 10,
            "event_kind_name": "Calibration",
            "start_datetime": datetime(2026, 2, 1, 9, 0),
            "readings": [],
            "curve": {
                "input_unit_id": 1,
                "input_min": 0.0,
                "input_max": 5.0,
                "coefficients": [{"power": 1, "value": 1.0}, {"power": 2, "value": 0.01}],
            },
        }
    ]
    rows = [
        {"timestamp": datetime(2026, 1, 31, 12, 0, tzinfo=timezone.utc), "value": 2.0},
        {"timestamp": datetime(2026, 2, 2, 12, 0, tzinfo=timezone.utc), "value": 3.0},
        {"timestamp": datetime(2026, 2, 3, 12, 0, tzinfo=timezone.utc), "value": 500.0},
        {"timestamp": datetime(2026, 2, 4, 12, 0, tzinfo=timezone.utc), "value": None},
    ]

    rebuilt, params, left_out = spec.fn(rows, events, 1)

    assert len(rebuilt) == 2
    assert left_out == 1
    assert params == {
        "adjustments": [{"event_id": 10, "basis": "reported"}],
        "left_out": 1,
    }


# ---------------------------------------------------------------------------
# meteaudata_bridge.record_processing optional FunctionInfo columns
# ---------------------------------------------------------------------------


def test_record_processing_persists_function_info_metadata() -> None:
    cursor = recording_cursor()
    cursor.fetchall.return_value = []
    cursor.fetchone.side_effect = [(42,)]
    conn = MagicMock()
    conn.cursor.return_value = cursor

    step_id = record_processing(
        source_metadata_ids=[5],
        method_name="undo_adjustments",
        method_version="2.0.0",
        operation_kind_id=8,
        method_parameters={"adjustments": []},
        executed_at=datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc),
        executed_by_person_id=3,
        conn=conn,
        description="Undo calibration adjustments",
        method_author="modelEAU",
        method_reference="https://github.com/modelEAU/open_dateaubase",
        requires_calibration=True,
        output_suffix="RECON",
    )

    assert step_id == 42
    insert_sql, *insert_params = cursor.execute.call_args_list[1].args
    assert "[MethodAuthor]" in insert_sql
    assert "[MethodReference]" in insert_sql
    assert "[RequiresCalibration]" in insert_sql
    assert "[OutputSuffix]" in insert_sql
    assert "[Description]" in insert_sql
    assert "Undo calibration adjustments" in insert_params
    assert "modelEAU" in insert_params
    assert "https://github.com/modelEAU/open_dateaubase" in insert_params
    assert True in insert_params
    assert "RECON" in insert_params


# ---------------------------------------------------------------------------
# ProcessingStep YAML & v2.11.0 migration alignment
# ---------------------------------------------------------------------------


def test_processing_step_yaml_and_v211_migration_cover_function_info_columns() -> None:
    from open_dateaubase.schema_dictionary import load_schema

    schema = load_schema(REPO_ROOT / "schema_dictionary" / "tables")
    cols = {c["name"]: c for c in schema["ProcessingStep"]["table"]["columns"]}

    assert cols["MethodAuthor"]["logical_type"] == "string"
    assert cols["MethodAuthor"]["max_length"] == 200
    assert cols["MethodAuthor"]["nullable"] is True

    assert cols["MethodReference"]["logical_type"] == "string"
    assert cols["MethodReference"]["max_length"] == 500
    assert cols["MethodReference"]["nullable"] is True

    assert cols["RequiresCalibration"]["logical_type"] == "boolean"
    assert cols["RequiresCalibration"]["nullable"] is True

    assert cols["OutputSuffix"]["logical_type"] == "string"
    assert cols["OutputSuffix"]["max_length"] == 50
    assert cols["OutputSuffix"]["nullable"] is True

    fwd = (REPO_ROOT / "migrations" / "v2.10.0_to_v2.11.0_mssql.sql").read_text(encoding="utf-8")
    rbk = (REPO_ROOT / "migrations" / "v2.10.0_to_v2.11.0_mssql_rollback.sql").read_text(encoding="utf-8")
    for col_name in ("MethodAuthor", "MethodReference", "RequiresCalibration", "OutputSuffix"):
        assert col_name in fwd
        assert col_name in rbk
