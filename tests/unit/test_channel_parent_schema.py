"""Channel.ParentChannel_ID has one meaning: a sub-signal's value channel.

A Status, Alarm or Uncertainty channel names the Value channel it is emitted
alongside. Derivation is recorded by ProducedByStep_ID and ProcessingLineage,
never by a parent. The database enforces both; these tests pin the dictionary
and the DDL generated from it, and that no writer or seed breaks the rule.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from api.v1.repositories import ingestion_repository
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import render_create_script

_ROOT = Path(__file__).parent.parent.parent
_TABLES_DIR = _ROOT / "schema_dictionary" / "tables"


@pytest.fixture(scope="module")
def schema():
    return load_schema(_TABLES_DIR)


@pytest.fixture(scope="module")
def channel(schema):
    return schema["Channel"]["table"]


@pytest.fixture(scope="module")
def ddl(schema):
    return render_create_script(schema, "2.8.0", "mssql")


def test_parent_must_be_a_value_channel_of_the_same_interface(channel, schema):
    cols = {c["name"]: c for c in channel["columns"]}
    assert "foreign_key" not in cols["ParentChannel_ID"]
    fk = next(f for f in channel["foreign_keys"] if f["name"] == "FK_Channel_ParentChannel")
    assert fk["columns"] == ["ParentChannel_ID", "SignalInterface_ID", "ParentChannelKind_ID"]
    assert fk["ref_table"] == "Channel"
    assert fk["ref_columns"] == ["Stream_ID", "SignalInterface_ID", "ChannelKind_ID"]
    assert any(
        u["columns"] == fk["ref_columns"] for u in channel["unique_constraints"]
    ), "the composite foreign key needs a unique target"

    # The kind the parent must have is the seeded Value kind, read by name.
    value_id = next(
        r["ChannelKind_ID"] for r in schema["ChannelKind"]["table"]["seed_data"] if r["Name"] == "Value"
    )
    expression = cols["ParentChannelKind_ID"]["computed"]
    assert cols["ParentChannelKind_ID"]["persisted"] is True
    assert re.search(rf"ELSE {value_id} END", expression)


def test_check_keeps_value_and_derived_channels_parentless(channel, schema):
    check = next(c for c in channel["check_constraints"] if c["name"] == "CK_Channel_ParentIsSubSignal")
    value_id = next(
        r["ChannelKind_ID"] for r in schema["ChannelKind"]["table"]["seed_data"] if r["Name"] == "Value"
    )
    assert check["expression"] == (
        f"[ParentChannel_ID] IS NULL OR ([ChannelKind_ID] <> {value_id} "
        "AND [ProducedByStep_ID] IS NULL AND [SignalInterface_ID] IS NOT NULL)"
    )


def test_rules_are_in_the_generated_ddl(ddl):
    assert "CONSTRAINT [CK_Channel_ParentIsSubSignal] CHECK" in ddl
    assert (
        "ADD CONSTRAINT [FK_Channel_ParentChannel] FOREIGN KEY "
        "([ParentChannel_ID], [SignalInterface_ID], [ParentChannelKind_ID]) "
        "REFERENCES [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [ChannelKind_ID])"
    ) in ddl
    assert "FK_Channel_ParentChannel_ID" not in ddl


def test_demo_seed_gives_derived_channels_no_parent():
    seed = (_ROOT / "sql" / "seed_demo.sql").read_text()
    assert "ParentChannel_ID" not in seed


def test_derived_channel_writer_records_lineage_not_a_parent():
    from unittest.mock import MagicMock

    cursor = MagicMock()
    cursor.fetchone.side_effect = [("tag", 7, 1, 5), None, (900,), (5,)]
    cursor.fetchall.return_value = []
    conn = MagicMock()
    conn.cursor.return_value = cursor

    ingestion_repository.find_or_create_derived_metadata(
        conn, source_channel_id=42, produced_by_step_id=88
    )

    sqls = [c.args[0] for c in cursor.execute.call_args_list]
    assert not any("ParentChannel_ID" in s for s in sqls)
    edge = next(c for c in cursor.execute.call_args_list if "INSERT INTO [dbo].[ProcessingLineage]" in c.args[0])
    assert edge.args[1:3] == (88, 42)


def test_repeated_provisioning_does_not_duplicate_the_lineage_edge():
    from unittest.mock import MagicMock

    cursor = MagicMock()
    cursor.fetchone.side_effect = [("tag", 7, 1, 5), (900,)]
    conn = MagicMock()
    conn.cursor.return_value = cursor

    assert ingestion_repository.find_or_create_derived_metadata(
        conn, source_channel_id=42, produced_by_step_id=88
    ) == 900

    edge = next(c for c in cursor.execute.call_args_list if "ProcessingLineage" in c.args[0])
    assert "WHERE NOT EXISTS" in edge.args[0]


def test_constraint_messages_name_real_constraints(ddl):
    from api.main import _CONSTRAINT_MEANINGS

    for name in ("CK_Channel_ParentIsSubSignal", "FK_Channel_ParentChannel"):
        assert name in _CONSTRAINT_MEANINGS
        assert f"[{name}]" in ddl


def test_computed_columns_are_not_form_fields():
    from app.components.schema_registry import load_table

    names = {f["name"] for f in load_table("Channel").build_form_fields()}
    assert "parent_channel_id" in names
    assert "parent_channel_kind_id" not in names
