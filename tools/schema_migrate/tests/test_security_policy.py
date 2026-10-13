"""Row-level security policy generation."""

from __future__ import annotations

import pytest

from tools.schema_migrate.render import org_scoped_tables, render_security_policy_script


def _table(name: str, columns: list[dict], **extra) -> dict:
    return {"table": {"name": name, "columns": columns, "primary_key": [columns[0]["name"]], **extra}}


SCHEMA = {
    "Owner": _table("Owner", [{"name": "Owner_ID", "logical_type": "integer"}, {"name": "OrgId", "logical_type": "integer"}]),
    "Child": _table(
        "Child",
        [{"name": "Owner_ID", "logical_type": "integer", "foreign_key": {"table": "Owner", "column": "Owner_ID"}}],
        row_level_security={"parent": "Owner"},
    ),
    "Vocab": _table("Vocab", [{"name": "Vocab_ID", "logical_type": "integer"}]),
}


def test_owners_and_children_are_read_from_the_dictionary():
    assert org_scoped_tables(SCHEMA) == (["Owner"], {"Child": ("Owner", "Owner_ID")})


def test_child_predicate_reapplies_the_parent_predicate():
    sql = render_security_policy_script(SCHEMA)
    assert "CROSS APPLY rls.fn_org(p.[OrgId])" in sql
    assert "ADD FILTER PREDICATE rls.fn_Owner([Owner_ID]) ON dbo.[Child]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] AFTER UPDATE" in sql
    assert "dbo.[Vocab]" not in sql


def test_child_of_unowned_parent_is_rejected():
    schema = {**SCHEMA, "Child": {**SCHEMA["Child"]}}
    schema["Child"]["table"] = {**SCHEMA["Child"]["table"], "row_level_security": {"parent": "Vocab"}}
    with pytest.raises(ValueError, match="no OrgId"):
        org_scoped_tables(schema)


SHARED = {
    "Owner": _table(
        "Owner",
        [
            {"name": "Owner_ID", "logical_type": "integer"},
            {"name": "OrgId", "logical_type": "integer"},
            {"name": "Stamp", "logical_type": "timestamp", "precision": 7},
        ],
        row_level_security={
            "shared_read": {"columns": ["Owner_ID", "Stamp"], "exists": "SELECT 1 FROM dbo.Grant WHERE g = @Owner_ID"}
        },
    ),
    "Child": SCHEMA["Child"],
}


def test_shared_read_widens_the_filter_but_not_the_block():
    sql = render_security_policy_script(SHARED)
    assert "CREATE FUNCTION rls.fn_read_Owner(@OrgId int, @Owner_ID INT, @Stamp DATETIME2(7))" in sql
    assert "OR EXISTS (SELECT 1 FROM dbo.Grant WHERE g = @Owner_ID)" in sql
    assert "ADD FILTER PREDICATE rls.fn_read_Owner([OrgId], [Owner_ID], [Stamp]) ON dbo.[Owner]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] AFTER UPDATE" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] BEFORE DELETE" in sql


def test_child_of_shared_parent_reads_through_the_share_and_writes_through_the_owner():
    sql = render_security_policy_script(SHARED)
    assert "CROSS APPLY rls.fn_read_Owner(p.[OrgId], p.[Owner_ID], p.[Stamp])" in sql
    assert "ADD FILTER PREDICATE rls.fn_Owner([Owner_ID]) ON dbo.[Child]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_Owner_write([Owner_ID]) ON dbo.[Child] AFTER INSERT" in sql
    assert "ADD BLOCK PREDICATE rls.fn_Owner_write([Owner_ID]) ON dbo.[Child] BEFORE DELETE" in sql


def test_unshared_tables_need_no_delete_block():
    assert "BEFORE DELETE" not in render_security_policy_script(SCHEMA)
