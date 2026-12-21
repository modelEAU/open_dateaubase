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




CURATED = {
    "Owner": _table(
        "Owner",
        [{"name": "Owner_ID", "logical_type": "integer"}, {"name": "OrgId", "logical_type": "integer", "nullable": True}],
        row_level_security={"shared_when_unowned": True},
    ),
    "Child": SCHEMA["Child"],
}


def test_rows_without_an_org_are_read_by_every_org_and_written_by_none():
    sql = render_security_policy_script(CURATED)
    assert "CREATE FUNCTION rls.fn_read_Owner(@OrgId int)" in sql
    assert "OR @OrgId IS NULL;" in sql
    assert "ADD FILTER PREDICATE rls.fn_read_Owner([OrgId]) ON dbo.[Owner]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] AFTER INSERT" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] BEFORE DELETE" in sql
    assert "ADD FILTER PREDICATE rls.fn_Owner([Owner_ID]) ON dbo.[Child]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_Owner_write([Owner_ID]) ON dbo.[Child] AFTER INSERT" in sql


def test_postgres_reads_rows_without_an_org_and_writes_own_rows_only():
    sql = render_security_policy_script(CURATED, "postgres")
    assert 'USING ("OrgId" = NULLIF(current_setting(\'app.org_id\', true), \'\')::integer OR "OrgId" IS NULL)' in sql
    assert 'CREATE POLICY org_insert ON "dbo"."Owner" FOR INSERT WITH CHECK ("OrgId" = ' in sql
    assert 'CREATE POLICY org_read ON "dbo"."Child" FOR SELECT USING (EXISTS (SELECT 1 FROM "dbo"."Owner" AS p' in sql


def test_rows_read_through_a_share_cannot_be_taken_over_by_an_update():
    for schema in (SHARED, CURATED):
        sql = render_security_policy_script(schema)
        assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Owner] BEFORE UPDATE" in sql
        assert "ADD BLOCK PREDICATE rls.fn_Owner_write([Owner_ID]) ON dbo.[Child] BEFORE UPDATE" in sql


def test_unshared_tables_need_no_delete_or_pre_update_block():
    sql = render_security_policy_script(SCHEMA)
    assert "BEFORE DELETE" not in sql
    assert "BEFORE UPDATE" not in sql


REFERRING = {
    "Shared": CURATED["Owner"],
    "Ref": _table(
        "Ref",
        [
            {"name": "Ref_ID", "logical_type": "integer"},
            {"name": "OrgId", "logical_type": "integer", "nullable": False},
            {"name": "Owner_ID", "logical_type": "integer", "foreign_key": {"table": "Shared", "column": "Owner_ID"}},
        ],
    ),
}


def test_a_reference_to_shared_rows_may_point_at_unowned_or_own_rows_only():
    sql = render_security_policy_script(REFERRING)
    assert "CREATE FUNCTION rls.fn_write_Ref(@OrgId int, @Owner_ID INT)" in sql
    assert (
        "AND (@Owner_ID IS NULL OR EXISTS (SELECT 1 FROM dbo.[Shared] AS r WHERE r.[Owner_ID] = @Owner_ID"
        " AND (r.[OrgId] IS NULL OR r.[OrgId] = @OrgId)));"
    ) in sql
    assert "ADD FILTER PREDICATE rls.fn_org([OrgId]) ON dbo.[Ref]" in sql
    assert "ADD BLOCK PREDICATE rls.fn_write_Ref([OrgId], [Owner_ID]) ON dbo.[Ref] AFTER INSERT" in sql
    assert "ADD BLOCK PREDICATE rls.fn_write_Ref([OrgId], [Owner_ID]) ON dbo.[Ref] AFTER UPDATE" in sql
    assert "ON dbo.[Ref] BEFORE" not in sql


def test_postgres_checks_a_reference_to_shared_rows_on_write():
    sql = render_security_policy_script(REFERRING, "postgres")
    check = (
        '("Owner_ID" IS NULL OR EXISTS (SELECT 1 FROM "dbo"."Shared" AS r WHERE r."Owner_ID" = "Ref"."Owner_ID" '
        'AND (r."OrgId" IS NULL OR r."OrgId" = "Ref"."OrgId")))'
    )
    assert 'CREATE POLICY org_isolation ON "dbo"."Ref" FOR ALL USING ("OrgId" = ' in sql
    assert f"::integer AND {check});" in sql


def test_shared_table_referring_to_shared_rows_guards_the_old_row_with_its_own_org():
    schema = {**REFERRING, "Ref": {"table": {**REFERRING["Ref"]["table"], "row_level_security": {"shared_when_unowned": True}}}}
    schema["Ref"]["table"]["columns"] = [
        {**c, "nullable": True} if c["name"] == "OrgId" else c for c in schema["Ref"]["table"]["columns"]
    ]
    sql = render_security_policy_script(schema)
    assert "ADD BLOCK PREDICATE rls.fn_write_Ref([OrgId], [Owner_ID]) ON dbo.[Ref] AFTER INSERT" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Ref] BEFORE UPDATE" in sql
    assert "ADD BLOCK PREDICATE rls.fn_org([OrgId]) ON dbo.[Ref] BEFORE DELETE" in sql
