"""Unit tests for temporal pedigree and status SQL views (DAT-03 / #102).

Validates the YAML view definitions, generated v2.9.0 CREATE script, v2.9.0
forward/rollback migrations, and views reference docs without needing a live
SQL Server instance.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
VIEWS_DIR = REPO_ROOT / "schema_dictionary" / "views"
V280_CREATE_SQL = REPO_ROOT / "sql_generation_scripts" / "v2.8.0_create_mssql.sql"
V290_CREATE_SQL = REPO_ROOT / "sql_generation_scripts" / "v2.10.0_create_mssql.sql"
MIG_FORWARD = REPO_ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql.sql"
MIG_ROLLBACK = REPO_ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql_rollback.sql"
VIEWS_DOC = REPO_ROOT / "docs" / "reference" / "views.md"

TEMPORAL_PEDIGREE_VIEWS = (
    "vw_ChannelEquipmentAtTime",
    "vw_ChannelStatus",
    "vw_DeviceStatus",
)


def _load_view_definition(view_name: str) -> str:
    from tools.schema_migrate.render import resolve_dialect

    doc = yaml.safe_load((VIEWS_DIR / f"{view_name}.yaml").read_text(encoding="utf-8"))
    return resolve_dialect(doc["view"]["view_definition"], "mssql")


def _extract_view_sql(script_text: str, view_name: str) -> str:
    pattern = re.compile(
        rf"CREATE OR ALTER VIEW \[dbo\]\.\[{re.escape(view_name)}\] AS\n(.*?)(?=\nGO\b|\Z)",
        re.DOTALL,
    )
    match = pattern.search(script_text)
    assert match is not None, f"View {view_name} not found in SQL script"
    return match.group(0).strip()


def _extract_doc_view_sql(doc_text: str, view_name: str) -> str:
    pattern = re.compile(
        rf"## {re.escape(view_name)}\b.*?```sql\n(.*?)\n```",
        re.DOTALL,
    )
    match = pattern.search(doc_text)
    assert match is not None, f"View {view_name} SQL block not found in views.md"
    return match.group(1).strip()


@pytest.mark.parametrize("view_name", TEMPORAL_PEDIGREE_VIEWS)
def test_temporal_view_yaml_does_not_pin_current_port_or_wiring(view_name: str) -> None:
    sql = _load_view_definition(view_name)

    assert "vw_ChannelResolved" not in sql
    # Must temporally bracket both ChannelPortHistory and EquipmentWiringHistory at o.[Timestamp]
    assert "ChannelPortHistory" in sql
    assert re.search(r"cph\.\[ValidFrom\]\s*<=\s*o\.\[Timestamp\]", sql)
    assert re.search(r"cph\.\[ValidTo\]\s*IS NULL\s*OR\s*cph\.\[ValidTo\]\s*>\s*o\.\[Timestamp\]", sql)
    assert re.search(r"ewh\.\[ValidFrom\]\s*<=\s*o\.\[Timestamp\]", sql)
    assert re.search(r"ewh\.\[ValidTo\]\s*IS NULL\s*OR\s*ewh\.\[ValidTo\]\s*>\s*o\.\[Timestamp\]", sql)

    # No bare ewh.[ValidTo] IS NULL outside an OR ... > o.[Timestamp] bracket
    bare_active_ewh = re.findall(
        r"AND\s+ewh\.\[ValidTo\]\s*IS\s*NULL(?!\s*OR\b)",
        sql,
        flags=re.IGNORECASE,
    )
    assert bare_active_ewh == []


@pytest.mark.parametrize("view_name", TEMPORAL_PEDIGREE_VIEWS)
def test_temporal_view_yaml_counts_wiring_rows_not_star_and_dedups(view_name: str) -> None:
    sql = _load_view_definition(view_name)

    assert "COUNT(*)" not in sql
    assert "COUNT(ewh.[EquipmentWiringHistory_ID])" in sql
    assert "ROW_NUMBER() OVER" in sql
    assert "PARTITION BY o.[Observation_ID]" in sql
    assert re.search(r"\.rn\s*=\s*1\b", sql)


def test_ambiguous_wiring_nulls_both_equipment_id_and_name() -> None:
    cea_sql = _load_view_definition("vw_ChannelEquipmentAtTime")
    assert re.search(
        r"CASE\s+WHEN\s+cw\.match_count\s*>\s*1\s+AND\s+cw\.\[SignalInterfacePort_ID\]\s+IS\s+NULL\s+THEN\s+NULL\s+ELSE\s+cw\.EquipmentID\s+END\s+AS\s+EquipmentID",
        cea_sql,
    )
    assert re.search(
        r"CASE\s+WHEN\s+cw\.match_count\s*>\s*1\s+AND\s+cw\.\[SignalInterfacePort_ID\]\s+IS\s+NULL\s+THEN\s+NULL\s+ELSE\s+e\.\[Identifier\]\s+END\s+AS\s+EquipmentName",
        cea_sql,
    )

    cs_sql = _load_view_definition("vw_ChannelStatus")
    assert re.search(
        r"CASE\s+WHEN\s+sw\.match_count\s*>\s*1\s+AND\s+sw\.\[SignalInterfacePort_ID\]\s+IS\s+NULL\s+THEN\s+NULL\s+ELSE\s+sw\.EquipmentID\s+END\s+AS\s+EquipmentID",
        cs_sql,
    )
    assert re.search(
        r"CASE\s+WHEN\s+sw\.match_count\s*>\s*1\s+AND\s+sw\.\[SignalInterfacePort_ID\]\s+IS\s+NULL\s+THEN\s+NULL\s+ELSE\s+e\.\[Identifier\]\s+END\s+AS\s+EquipmentName",
        cs_sql,
    )

    ds_sql = _load_view_definition("vw_DeviceStatus")
    assert re.search(
        r"CASE\s+WHEN\s+dw\.match_count\s*>\s*1\s+AND\s+dw\.\[SignalInterfacePort_ID\]\s+IS\s+NULL\s+THEN\s+NULL\s+ELSE\s+dw\.EquipmentID\s+END",
        ds_sql,
    )


def test_vw_channel_resolved_documents_current_state_only_scope() -> None:
    doc = yaml.safe_load((VIEWS_DIR / "vw_ChannelResolved.yaml").read_text(encoding="utf-8"))["view"]
    desc = doc["description"]
    assert "current" in desc.lower()
    assert "ValidTo IS NULL" in desc
    assert "ChannelPortHistory" in desc
    assert "o.[Timestamp]" in desc


@pytest.mark.parametrize("view_name", TEMPORAL_PEDIGREE_VIEWS)
def test_generated_sql_migration_and_docs_match_yaml(view_name: str) -> None:
    yaml_sql = _load_view_definition(view_name).strip()
    v290_text = V290_CREATE_SQL.read_text(encoding="utf-8")
    fwd_text = MIG_FORWARD.read_text(encoding="utf-8")
    rbk_text = MIG_ROLLBACK.read_text(encoding="utf-8")
    v280_text = V280_CREATE_SQL.read_text(encoding="utf-8")
    docs_text = VIEWS_DOC.read_text(encoding="utf-8")

    expected_stmt = f"CREATE OR ALTER VIEW [dbo].[{view_name}] AS\n{yaml_sql};"
    assert _extract_view_sql(v290_text, view_name) == expected_stmt
    assert _extract_view_sql(fwd_text, view_name) == expected_stmt
    assert _extract_view_sql(rbk_text, view_name) == _extract_view_sql(v280_text, view_name)
    assert _extract_doc_view_sql(docs_text, view_name) == yaml_sql
