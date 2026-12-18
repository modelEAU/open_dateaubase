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
from tools.schema_migrate.render import render_create_script, resolve_dialect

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
    expression = resolve_dialect(cols["ParentChannelKind_ID"]["computed"], "mssql")
    assert cols["ParentChannelKind_ID"]["persisted"] is True
    assert re.search(rf"ELSE {value_id} END", expression)


def test_check_keeps_value_and_derived_channels_parentless(channel, schema):
    check = next(c for c in channel["check_constraints"] if c["name"] == "CK_Channel_ParentIsSubSignal")
    value_id = next(
        r["ChannelKind_ID"] for r in schema["ChannelKind"]["table"]["seed_data"] if r["Name"] == "Value"
    )
    assert resolve_dialect(check["expression"], "mssql") == (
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
    cursor.fetchone.side_effect = [(7, 1, 5), None, (900,), (5,)]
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
    cursor.fetchone.side_effect = [(7, 1, 5), (900,)]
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


def test_a_channel_is_on_an_interface_or_produced_by_a_step_and_only_raw_channels_have_tags(channel, ddl):
    tag = next(c for c in channel["columns"] if c["name"] == "TagName")
    assert tag["nullable"] is True
    checks = {
        c["name"]: resolve_dialect(c["expression"], "mssql")
        for c in channel["check_constraints"]
    }
    assert checks["CK_Channel_HasOrigin"] == "[SignalInterface_ID] IS NOT NULL OR [ProducedByStep_ID] IS NOT NULL"
    assert checks["CK_Channel_TagIffNotDerived"] == (
        "([ProducedByStep_ID] IS NULL AND [TagName] IS NOT NULL) "
        "OR ([ProducedByStep_ID] IS NOT NULL AND [TagName] IS NULL)"
    )
    assert "CONSTRAINT [CK_Channel_HasOrigin] CHECK" in ddl
    assert "CONSTRAINT [CK_Channel_TagIffNotDerived] CHECK" in ddl


def test_derived_outputs_are_identified_by_step_parameter_and_kind(ddl):
    assert (
        "CREATE UNIQUE INDEX [UQ_Channel_StepOutput] ON [dbo].[Channel] "
        "([ProducedByStep_ID], [Parameter_ID], [ChannelKind_ID]) WHERE [ProducedByStep_ID] IS NOT NULL;"
    ) in ddl
    # raw channels keep their tag identity; a derived channel has no tag to compare
    assert (
        "CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] "
        "([OrgId], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;"
    ) in ddl


def test_a_step_consumes_a_stream_once(ddl):
    assert "CONSTRAINT [UQ_ProcessingLineage_StepStream] UNIQUE ([ProcessingStep_ID], [Stream_ID])" in ddl


def test_demo_seed_gives_derived_channels_no_tag():
    seed = (_ROOT / "sql" / "seed_demo.sql").read_text()
    inserts = re.findall(r"INSERT INTO \[dbo\]\.\[Channel\][^;]*?VALUES \(@CH_(?:Clean|Smooth|Recon), NULL, (\w+)", seed, re.S)
    assert inserts == ["NULL", "NULL", "NULL"]


def test_a_derived_channel_cannot_be_provisioned_without_its_step():
    from pydantic import ValidationError

    from api.v1.schemas.channel import ChannelDerivedIn

    with pytest.raises(ValidationError):
        ChannelDerivedIn(source_channel_id=1)  # pyright: ignore[reportCallIssue]


def test_derived_writer_names_no_tag_and_looks_up_by_step_parameter_and_kind():
    from unittest.mock import MagicMock

    cursor = MagicMock()
    cursor.fetchone.side_effect = [(7, 1, 5), None, (900,), (5,)]
    cursor.fetchall.return_value = []
    conn = MagicMock()
    conn.cursor.return_value = cursor

    ingestion_repository.find_or_create_derived_metadata(conn, source_channel_id=42, produced_by_step_id=88)

    sqls = [c.args[0] for c in cursor.execute.call_args_list]
    assert not any("TagName" in s for s in sqls)
    lookup = next(s for s in sqls if "SELECT [Stream_ID] FROM [dbo].[Channel]" in s)
    assert "[ProducedByStep_ID] = ?" in lookup and "[ChannelKind_ID] = ?" in lookup
