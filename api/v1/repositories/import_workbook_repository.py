"""Data access for portable ImportRecipes, ImportRecipeShares, and CampaignWorkbooks.

Zero FastAPI imports — dialect-safe SQL for both SQL Server and PostgreSQL.
Row-level security shows a session its own organization's ImportRecipes plus
recipes shared with it via ImportRecipeShare (when Visibility='shared_orgs')
and global public templates (Visibility='public_template'). CampaignWorkbooks
are strictly scoped to a single organization via RLS and owned by a Campaign.
"""

from __future__ import annotations

import json
from typing import Any

from api.dialect import NOW_UTC, Connection


def _parse_int_csv(csv: str | None) -> list[int]:
    return sorted(int(x) for x in csv.split(",")) if csv else []


def _parse_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    parsed = json.loads(raw)
    return parsed if isinstance(parsed, dict) else {}


def _parse_json_str_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    parsed = json.loads(raw)
    return [str(x) for x in parsed] if isinstance(parsed, list) else []


# ---------------------------------------------------------------------------
# ImportRecipe & ImportRecipeShare
# ---------------------------------------------------------------------------


def list_recipes(
    conn: Connection,
    org_id: int,
    *,
    user_id: int | None = None,
    is_org_admin: bool = False,
    recipe_id: int | None = None,
    target_kind: str | None = None,
    visibility: str | None = None,
) -> list[dict[str, Any]]:
    """List ImportRecipes visible to the session, hiding other users' private recipes."""
    where_parts: list[str] = []
    params: list[Any] = [org_id, org_id]

    if not is_org_admin:
        if user_id is not None:
            where_parts.append(
                "(r.[OrgId] <> ? OR r.[Visibility] <> 'private' OR r.[OwnerAccount_ID] = ?)"
            )
            params.extend([org_id, user_id])
        else:
            where_parts.append("(r.[OrgId] <> ? OR r.[Visibility] <> 'private')")
            params.append(org_id)

    if recipe_id is not None:
        where_parts.append("r.[ImportRecipe_ID] = ?")
        params.append(recipe_id)
    if target_kind is not None:
        where_parts.append("r.[TargetKind] = ?")
        params.append(target_kind)
    if visibility is not None:
        where_parts.append("r.[Visibility] = ?")
        params.append(visibility)

    where_clause = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT r.[ImportRecipe_ID],
               r.[Name],
               r.[Description],
               r.[TargetKind],
               r.[Visibility],
               r.[SchemaVersion],
               r.[RecipeJson],
               r.[CreatedAt],
               r.[UpdatedAt],
               r.[OwnerAccount_ID],
               CASE WHEN r.[OrgId] <> ? THEN o.[Name] END,
               CASE WHEN r.[OrgId] = ? THEN (
                   SELECT STRING_AGG(CAST(s.[Organization_ID] AS varchar(12)), ',')
                   FROM [dbo].[ImportRecipeShare] s
                   WHERE s.[ImportRecipe_ID] = r.[ImportRecipe_ID]
               ) END
        FROM [dbo].[ImportRecipe] r
        JOIN [dbo].[Organization] o ON o.[Organization_ID] = r.[OrgId]
        {where_clause}
        ORDER BY r.[ImportRecipe_ID]
        """,
        *params,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [
        {
            "import_recipe_id": r[0],
            "name": r[1],
            "description": r[2],
            "target_kind": r[3],
            "visibility": r[4],
            "schema_version": r[5],
            "recipe_json": _parse_json_dict(r[6]),
            "created_at": r[7],
            "updated_at": r[8],
            "owner_user_id": r[9],
            "shared_by": r[10],
            "shared_with": _parse_int_csv(r[11]),
        }
        for r in rows
    ]


def get_recipe(
    conn: Connection,
    org_id: int,
    recipe_id: int,
    *,
    user_id: int | None = None,
    is_org_admin: bool = False,
) -> dict[str, Any] | None:
    """Return a single visible ImportRecipe or None."""
    found = list_recipes(
        conn,
        org_id,
        user_id=user_id,
        is_org_admin=is_org_admin,
        recipe_id=recipe_id,
    )
    return found[0] if found else None


def create_recipe(conn: Connection, data: dict[str, Any]) -> int:
    """Insert a new ImportRecipe in the session's organization and return its ID."""
    cursor = conn.cursor()
    recipe_json_str = (
        data["recipe_json"]
        if isinstance(data["recipe_json"], str)
        else json.dumps(data["recipe_json"], sort_keys=True)
    )
    values = {
        "Name": data["name"],
        "Description": data.get("description"),
        "TargetKind": data["target_kind"],
        "Visibility": data.get("visibility", "org"),
        "SchemaVersion": data.get("schema_version") or "1.0",
        "RecipeJson": recipe_json_str,
    }
    row = cursor.insert("ImportRecipe", values, returning=["ImportRecipe_ID"]).fetchone()
    cursor.close()
    assert row is not None
    return int(row[0])


def patch_recipe(conn: Connection, recipe_id: int, data: dict[str, Any]) -> bool:
    """Update supplied columns of an ImportRecipe; returns True if a row was updated."""
    values: dict[str, Any] = {}
    if "name" in data:
        values["Name"] = data["name"]
    if "description" in data:
        values["Description"] = data["description"]
    if "target_kind" in data:
        values["TargetKind"] = data["target_kind"]
    if "visibility" in data:
        values["Visibility"] = data["visibility"]
    if "schema_version" in data:
        values["SchemaVersion"] = data["schema_version"]
    if "recipe_json" in data:
        raw = data["recipe_json"]
        values["RecipeJson"] = raw if isinstance(raw, str) else json.dumps(raw, sort_keys=True)

    if not values:
        return True

    values["UpdatedAt"] = NOW_UTC
    cursor = conn.cursor()
    cursor.update("ImportRecipe", values, where={"ImportRecipe_ID": recipe_id})
    updated = cursor.rowcount > 0
    cursor.close()
    return updated


def delete_recipe(conn: Connection, recipe_id: int) -> bool:
    """Delete an ImportRecipe and any of its ImportRecipeShare rows."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[ImportRecipeShare] WHERE [ImportRecipe_ID] = ?",
        recipe_id,
    )
    cursor.execute(
        "DELETE FROM [dbo].[ImportRecipe] WHERE [ImportRecipe_ID] = ?",
        recipe_id,
    )
    deleted = cursor.rowcount > 0
    cursor.close()
    return deleted


def org_exists(conn: Connection, org_id: int) -> bool:
    """Return True if an Organization with ``org_id`` exists."""
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT 1 FROM [dbo].[Organization] WHERE [Organization_ID] = ?",
        org_id,
    ).fetchone()
    cursor.close()
    return row is not None


def share_recipe(conn: Connection, recipe_id: int, target_org_id: int) -> None:
    """Grant read-only access to ``recipe_id`` to ``target_org_id``; idempotent."""
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO [dbo].[ImportRecipeShare] ([ImportRecipe_ID], [Organization_ID])
        SELECT ?, ? WHERE NOT EXISTS (
            SELECT 1 FROM [dbo].[ImportRecipeShare]
            WHERE [ImportRecipe_ID] = ? AND [Organization_ID] = ?
        )
        """,
        recipe_id,
        target_org_id,
        recipe_id,
        target_org_id,
    )
    cursor.close()


def unshare_recipe(conn: Connection, recipe_id: int, target_org_id: int) -> bool:
    """Revoke ``target_org_id``'s share on ``recipe_id``; returns True if removed."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[ImportRecipeShare] WHERE [ImportRecipe_ID] = ? AND [Organization_ID] = ?",
        recipe_id,
        target_org_id,
    )
    removed = cursor.rowcount > 0
    cursor.close()
    return removed


# ---------------------------------------------------------------------------
# CampaignWorkbook
# ---------------------------------------------------------------------------


def _workbook_row_to_dict(row) -> dict[str, Any]:
    return {
        "campaign_workbook_id": row[0],
        "campaign_id": row[1],
        "import_recipe_id": row[2],
        "name": row[3],
        "description": row[4],
        "target_kind": row[5],
        "recipe_json": _parse_json_dict(row[6]),
        "config_json": _parse_json_dict(row[7]),
        "committed_hashes": _parse_json_str_list(row[8]),
        "created_at": row[9],
        "updated_at": row[10],
        "owner_user_id": row[11],
    }


def list_campaign_workbooks(
    conn: Connection,
    campaign_id: int,
    *,
    workbook_id: int | None = None,
) -> list[dict[str, Any]]:
    """List workbooks belonging to ``campaign_id`` (optionally filtered to one ID)."""
    where_parts = ["w.[Campaign_ID] = ?"]
    params: list[Any] = [campaign_id]
    if workbook_id is not None:
        where_parts.append("w.[CampaignWorkbook_ID] = ?")
        params.append(workbook_id)

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT w.[CampaignWorkbook_ID],
               w.[Campaign_ID],
               w.[ImportRecipe_ID],
               w.[Name],
               w.[Description],
               w.[TargetKind],
               w.[RecipeJson],
               w.[ConfigJson],
               w.[CommittedHashesJson],
               w.[CreatedAt],
               w.[UpdatedAt],
               w.[OwnerAccount_ID]
        FROM [dbo].[CampaignWorkbook] w
        WHERE {' AND '.join(where_parts)}
        ORDER BY w.[CampaignWorkbook_ID]
        """,
        *params,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [_workbook_row_to_dict(r) for r in rows]


def get_campaign_workbook(
    conn: Connection,
    campaign_id: int,
    workbook_id: int,
) -> dict[str, Any] | None:
    """Return a single workbook owned by ``campaign_id``, or None."""
    found = list_campaign_workbooks(conn, campaign_id, workbook_id=workbook_id)
    return found[0] if found else None


def create_campaign_workbook(
    conn: Connection,
    campaign_id: int,
    data: dict[str, Any],
) -> int:
    """Create a workbook on ``campaign_id`` and return its CampaignWorkbook_ID."""
    recipe_raw = data["recipe_json"]
    config_raw = data["config_json"]
    values = {
        "Campaign_ID": campaign_id,
        "ImportRecipe_ID": data.get("import_recipe_id"),
        "Name": data["name"],
        "Description": data.get("description"),
        "TargetKind": data["target_kind"],
        "RecipeJson": recipe_raw if isinstance(recipe_raw, str) else json.dumps(recipe_raw, sort_keys=True),
        "ConfigJson": config_raw if isinstance(config_raw, str) else json.dumps(config_raw, sort_keys=True),
        "CommittedHashesJson": "[]",
    }
    cursor = conn.cursor()
    row = cursor.insert("CampaignWorkbook", values, returning=["CampaignWorkbook_ID"]).fetchone()
    cursor.close()
    assert row is not None
    return int(row[0])


def patch_campaign_workbook(
    conn: Connection,
    campaign_id: int,
    workbook_id: int,
    data: dict[str, Any],
) -> bool:
    """Update supplied fields on a CampaignWorkbook."""
    values: dict[str, Any] = {}
    if "name" in data:
        values["Name"] = data["name"]
    if "description" in data:
        values["Description"] = data["description"]
    if "recipe_json" in data:
        raw = data["recipe_json"]
        values["RecipeJson"] = raw if isinstance(raw, str) else json.dumps(raw, sort_keys=True)
    if "config_json" in data:
        raw = data["config_json"]
        values["ConfigJson"] = raw if isinstance(raw, str) else json.dumps(raw, sort_keys=True)

    if not values:
        return True

    values["UpdatedAt"] = NOW_UTC
    cursor = conn.cursor()
    cursor.update(
        "CampaignWorkbook",
        values,
        where={"Campaign_ID": campaign_id, "CampaignWorkbook_ID": workbook_id},
    )
    updated = cursor.rowcount > 0
    cursor.close()
    return updated


def merge_committed_hashes(
    conn: Connection,
    campaign_id: int,
    workbook_id: int,
    row_hashes: list[str],
    *,
    last_synced_at_iso: str,
) -> dict[str, Any] | None:
    """Merge deterministic row hashes into CommittedHashesJson and update last_synced_at.

    Returns a summary dict or None if the workbook does not exist in ``campaign_id``.
    """
    existing = get_campaign_workbook(conn, campaign_id, workbook_id)
    if existing is None:
        return None

    merged = list(existing["committed_hashes"])
    seen = set(merged)
    added = 0
    skipped = 0
    for h in row_hashes:
        if h in seen:
            skipped += 1
        else:
            seen.add(h)
            merged.append(h)
            added += 1

    updated_config = dict(existing["config_json"])
    updated_config["last_synced_at"] = last_synced_at_iso

    cursor = conn.cursor()
    cursor.update(
        "CampaignWorkbook",
        {
            "CommittedHashesJson": json.dumps(merged),
            "ConfigJson": json.dumps(updated_config, sort_keys=True),
            "UpdatedAt": NOW_UTC,
        },
        where={"Campaign_ID": campaign_id, "CampaignWorkbook_ID": workbook_id},
    )
    cursor.close()

    refreshed = get_campaign_workbook(conn, campaign_id, workbook_id)
    assert refreshed is not None
    return {
        "campaign_workbook_id": workbook_id,
        "campaign_id": campaign_id,
        "added_count": added,
        "skipped_count": skipped,
        "total_committed": len(merged),
        "committed_hashes": refreshed["committed_hashes"],
        "last_synced_at": updated_config.get("last_synced_at"),
        "updated_at": refreshed["updated_at"],
    }


def delete_campaign_workbook(conn: Connection, campaign_id: int, workbook_id: int) -> bool:
    """Delete a CampaignWorkbook owned by ``campaign_id``."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[CampaignWorkbook] WHERE [Campaign_ID] = ? AND [CampaignWorkbook_ID] = ?",
        campaign_id,
        workbook_id,
    )
    deleted = cursor.rowcount > 0
    cursor.close()
    return deleted
