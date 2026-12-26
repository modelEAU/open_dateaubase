"""Cross-org RLS isolation for ImportRecipe, ImportRecipeShare, and CampaignWorkbook."""

from __future__ import annotations

import uuid

import pyodbc
import pytest

from api import database
from api.dialect import DatabaseError


@pytest.fixture
def peer_orgs(odbc_str):
    """Two isolated organizations: ``(receiving, bystander)``."""
    raw = pyodbc.connect(odbc_str, autocommit=True)
    ids = [
        raw.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"recipe-{key}-{uuid.uuid4().hex[:8]}",
        ).fetchone()[0]
        for key in ("in", "out")
    ]
    yield tuple(ids)
    for org_id in ids:
        raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


@pytest.fixture
def org_recipes(demo_org):
    """Create one private, one org, one shared_orgs, and one public_template recipe in demo_org."""
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    tag = uuid.uuid4().hex[:8]
    ids: dict[str, int] = {}
    for vis in ("private", "org", "shared_orgs", "public_template"):
        rid = cur.execute(
            "INSERT INTO dbo.ImportRecipe (Name, TargetKind, Visibility, RecipeJson) "
            "OUTPUT INSERTED.ImportRecipe_ID VALUES (?, 'lab', ?, ?)",
            f"rls-{vis}-{tag}",
            vis,
            '{"schema_version":"1.0","target_kind":"lab"}',
        ).fetchone()[0]
        ids[vis] = rid
    conn.commit()
    conn.close()
    yield ids
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    for rid in ids.values():
        cur.execute("DELETE FROM dbo.ImportRecipeShare WHERE ImportRecipe_ID = ?", rid)
        cur.execute("DELETE FROM dbo.ImportRecipe WHERE ImportRecipe_ID = ?", rid)
    conn.commit()
    conn.close()


def _visible_recipe_ids(org_id: int | None, candidate_ids: list[int]) -> set[int]:
    conn = database.get_connection(org_id)
    try:
        marks = ", ".join("?" * len(candidate_ids))
        rows = conn.cursor().execute(
            f"SELECT ImportRecipe_ID FROM dbo.ImportRecipe WHERE ImportRecipe_ID IN ({marks})",
            *candidate_ids,
        ).fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def test_recipe_rls_respects_visibility_and_shares(demo_org, peer_orgs, org_recipes):
    receiving, bystander = peer_orgs
    all_ids = list(org_recipes.values())

    # Unstamped session sees nothing, not even public_template
    assert _visible_recipe_ids(None, all_ids) == set()

    # Before sharing: peers see ONLY public_template
    assert _visible_recipe_ids(receiving, all_ids) == {org_recipes["public_template"]}
    assert _visible_recipe_ids(bystander, all_ids) == {org_recipes["public_template"]}

    # Share the shared_orgs recipe with receiving org
    conn = database.get_connection(demo_org)
    conn.cursor().execute(
        "INSERT INTO dbo.ImportRecipeShare (ImportRecipe_ID, Organization_ID) VALUES (?, ?)",
        org_recipes["shared_orgs"],
        receiving,
    )
    conn.commit()
    conn.close()

    assert _visible_recipe_ids(receiving, all_ids) == {
        org_recipes["shared_orgs"],
        org_recipes["public_template"],
    }
    assert _visible_recipe_ids(bystander, all_ids) == {org_recipes["public_template"]}

    # Revoking the share hides it on the very next query
    conn = database.get_connection(demo_org)
    conn.cursor().execute(
        "DELETE FROM dbo.ImportRecipeShare WHERE ImportRecipe_ID = ? AND Organization_ID = ?",
        org_recipes["shared_orgs"],
        receiving,
    )
    conn.commit()
    conn.close()
    assert _visible_recipe_ids(receiving, all_ids) == {org_recipes["public_template"]}


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE dbo.ImportRecipe SET Name = N'Hijacked' WHERE ImportRecipe_ID = ?",
        "UPDATE dbo.ImportRecipe SET OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS INT) WHERE ImportRecipe_ID = ?",
        "DELETE FROM dbo.ImportRecipe WHERE ImportRecipe_ID = ?",
    ],
    ids=["rename", "claim", "delete"],
)
def test_receiving_org_cannot_modify_or_delete_foreign_recipe(demo_org, peer_orgs, org_recipes, statement):
    receiving, _ = peer_orgs
    conn = database.get_connection(receiving)
    try:
        with pytest.raises(DatabaseError):
            conn.cursor().execute(statement, org_recipes["public_template"])
    finally:
        conn.rollback()
        conn.close()


def test_bystander_cannot_grant_itself_share_on_another_orgs_recipe(demo_org, peer_orgs, org_recipes):
    _, bystander = peer_orgs
    conn = database.get_connection(bystander)
    try:
        with pytest.raises(DatabaseError, match="FK_ImportRecipeShare_ImportRecipe_ID"):
            conn.cursor().execute(
                "INSERT INTO dbo.ImportRecipeShare (ImportRecipe_ID, Organization_ID) VALUES (?, ?)",
                org_recipes["shared_orgs"],
                bystander,
            )
    finally:
        conn.rollback()
        conn.close()


def test_campaign_workbook_is_strictly_org_isolated_and_supports_cross_org_recipe_instantiation(
    demo_org, peer_orgs, org_recipes
):
    receiving, bystander = peer_orgs
    tag = uuid.uuid4().hex[:8]

    # Create a campaign in receiving org and instantiate a workbook from demo_org's public_template
    conn_recv = database.get_connection(receiving)
    cur_recv = conn_recv.cursor()
    camp_id = cur_recv.execute(
        "INSERT INTO dbo.Campaign (CampaignKind_ID, Name) OUTPUT INSERTED.Campaign_ID VALUES (1, ?)",
        f"recv-camp-{tag}",
    ).fetchone()[0]
    wb_id = cur_recv.execute(
        "INSERT INTO dbo.CampaignWorkbook (Campaign_ID, ImportRecipe_ID, Name, TargetKind, RecipeJson, ConfigJson) "
        "OUTPUT INSERTED.CampaignWorkbook_ID VALUES (?, ?, ?, 'lab', ?, ?)",
        camp_id,
        org_recipes["public_template"],
        f"wb-{tag}",
        '{"schema_version":"1.0","target_kind":"lab"}',
        '{"entity_bindings":{}}',
    ).fetchone()[0]
    conn_recv.commit()
    conn_recv.close()

    try:
        # Bystander sees 0 workbooks and cannot attach a workbook to receiving org's campaign
        conn_by = database.get_connection(bystander)
        try:
            assert (
                conn_by.cursor()
                .execute("SELECT COUNT(*) FROM dbo.CampaignWorkbook WHERE CampaignWorkbook_ID = ?", wb_id)
                .fetchone()[0]
                == 0
            )
            with pytest.raises(DatabaseError, match="FK_CampaignWorkbook_Campaign_ID"):
                conn_by.cursor().execute(
                    "INSERT INTO dbo.CampaignWorkbook (Campaign_ID, Name, TargetKind, RecipeJson, ConfigJson) "
                    "VALUES (?, ?, 'lab', '{}', '{}')",
                    camp_id,
                    f"cross-{tag}",
                )
        finally:
            conn_by.rollback()
            conn_by.close()
    finally:
        conn_clean = database.get_connection(receiving)
        conn_clean.cursor().execute("DELETE FROM dbo.CampaignWorkbook WHERE CampaignWorkbook_ID = ?", wb_id)
        conn_clean.cursor().execute("DELETE FROM dbo.Campaign WHERE Campaign_ID = ?", camp_id)
        conn_clean.commit()
        conn_clean.close()
