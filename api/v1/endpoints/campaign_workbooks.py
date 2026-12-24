"""Campaign-owned Import Workbooks (many workbooks per campaign, org-isolated).

Mounted under ``campaign_scoped`` so both organization members/admins and
campaign collaborators (guests holding a campaign role) reach campaign
workbooks with proper role enforcement:
- ``viewer``: read workbooks
- ``editor`` / ``admin`` (and org members/admins): create, edit, commit row hashes
- owner, campaign ``admin``, or org ``admin``: delete
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response

from api.database import get_db
from open_dateaubase.datetime_utils import utc_isoformat
from open_dateaubase.import_recipes import (
    PortableRecipePayload,
    WorkbookConfigPayload,
    validate_and_sanitize_portable_recipe,
    validate_workbook_config,
)

from ..dependencies import campaign_role
from ..repositories import import_workbook_repository
from ..schemas.import_workbooks import (
    CampaignWorkbookIn,
    CampaignWorkbookOut,
    CampaignWorkbookPatch,
    WorkbookCommitHashesIn,
    WorkbookCommitHashesOut,
)

router = APIRouter()

campaign_viewer = campaign_role("viewer")
campaign_editor = campaign_role("editor")


def _get_workbook_or_404(conn, campaign_id: int, workbook_id: int) -> dict:
    wb = import_workbook_repository.get_campaign_workbook(conn, campaign_id, workbook_id)
    if wb is None:
        raise HTTPException(
            status_code=404,
            detail=f"Workbook {workbook_id} not found in campaign {campaign_id}.",
        )
    return wb


@router.get(
    "/{campaign_id:int}/workbooks",
    response_model=list[CampaignWorkbookOut],
    dependencies=[Depends(campaign_viewer)],
)
def list_campaign_workbooks(
    campaign_id: int,
    conn=Depends(get_db, scope="function"),
):
    """List all workbooks owned by ``campaign_id``."""
    return import_workbook_repository.list_campaign_workbooks(conn, campaign_id)


@router.post(
    "/{campaign_id:int}/workbooks",
    response_model=CampaignWorkbookOut,
    status_code=201,
)
def create_campaign_workbook(
    campaign_id: int,
    body: CampaignWorkbookIn,
    user: dict = Depends(campaign_editor),
    conn=Depends(get_db, scope="function"),
):
    """Create a workbook on ``campaign_id``, optionally instantiating a visible ImportRecipe.

    Instantiating from a recipe (own org, shared_orgs, or public_template)
    copies only the stripped portable recipe structure and starts with clean
    empty local entity bindings bound to this campaign.
    """
    target_kind = body.target_kind
    recipe_json = body.recipe_json

    if body.import_recipe_id is not None:
        source = import_workbook_repository.get_recipe(
            conn,
            user["org_id"],
            body.import_recipe_id,
            user_id=user.get("user_id"),
            is_org_admin=(user.get("role") == "admin"),
        )
        if source is None:
            raise HTTPException(
                status_code=404,
                detail=f"ImportRecipe {body.import_recipe_id} not found.",
            )
        if target_kind is not None and target_kind != source["target_kind"]:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"target_kind ({target_kind!r}) does not match ImportRecipe "
                    f"{body.import_recipe_id} ({source['target_kind']!r})."
                ),
            )
        target_kind = source["target_kind"]
        if recipe_json is None:
            recipe_json = validate_and_sanitize_portable_recipe(
                source["recipe_json"], strip_forbidden=True
            )
    else:
        assert target_kind is not None
        if recipe_json is None:
            recipe_json = PortableRecipePayload(target_kind=target_kind).model_dump(mode="json")

    if isinstance(body.config_json, dict):
        config_json: dict[str, Any] = dict(body.config_json)
        config_json.setdefault("default_campaign_id", campaign_id)
    elif body.config_json is not None:
        config_json = validate_workbook_config(body.config_json)
        config_json.setdefault("default_campaign_id", campaign_id)
    else:
        config_json = WorkbookConfigPayload(
            default_campaign_id=campaign_id,
            entity_bindings={},
        ).model_dump(mode="json")

    workbook_id = import_workbook_repository.create_campaign_workbook(
        conn,
        campaign_id,
        {
            "import_recipe_id": body.import_recipe_id,
            "name": body.name,
            "description": body.description,
            "target_kind": target_kind,
            "recipe_json": recipe_json,
            "config_json": config_json,
        },
    )
    return _get_workbook_or_404(conn, campaign_id, workbook_id)


@router.get(
    "/{campaign_id:int}/workbooks/{workbook_id:int}",
    response_model=CampaignWorkbookOut,
    dependencies=[Depends(campaign_viewer)],
)
def get_campaign_workbook(
    campaign_id: int,
    workbook_id: int,
    conn=Depends(get_db, scope="function"),
):
    """Read a single campaign workbook."""
    return _get_workbook_or_404(conn, campaign_id, workbook_id)


@router.patch(
    "/{campaign_id:int}/workbooks/{workbook_id:int}",
    response_model=CampaignWorkbookOut,
    dependencies=[Depends(campaign_editor)],
)
def patch_campaign_workbook(
    campaign_id: int,
    workbook_id: int,
    body: CampaignWorkbookPatch,
    conn=Depends(get_db, scope="function"),
):
    """Update a workbook's name, description, recipe snapshot, or local bindings."""
    existing = _get_workbook_or_404(conn, campaign_id, workbook_id)
    changes = body.model_dump(exclude_unset=True)
    if "recipe_json" in changes and changes["recipe_json"]["target_kind"] != existing["target_kind"]:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot change workbook target_kind from {existing['target_kind']!r} "
                f"to {changes['recipe_json']['target_kind']!r}."
            ),
        )
    import_workbook_repository.patch_campaign_workbook(conn, campaign_id, workbook_id, changes)
    return _get_workbook_or_404(conn, campaign_id, workbook_id)


@router.post(
    "/{campaign_id:int}/workbooks/{workbook_id:int}/commits",
    response_model=WorkbookCommitHashesOut,
    dependencies=[Depends(campaign_editor)],
)
def record_workbook_commits(
    campaign_id: int,
    workbook_id: int,
    body: WorkbookCommitHashesIn,
    conn=Depends(get_db, scope="function"),
):
    """Merge committed deterministic row hashes into a campaign workbook's history."""
    synced_at = body.last_synced_at or datetime.now(timezone.utc)
    synced_iso = utc_isoformat(synced_at)
    assert synced_iso is not None
    result = import_workbook_repository.merge_committed_hashes(
        conn,
        campaign_id,
        workbook_id,
        body.row_hashes,
        last_synced_at_iso=synced_iso,
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"Workbook {workbook_id} not found in campaign {campaign_id}.",
        )
    return result


@router.delete(
    "/{campaign_id:int}/workbooks/{workbook_id:int}",
    status_code=204,
)
def delete_campaign_workbook(
    campaign_id: int,
    workbook_id: int,
    user: dict = Depends(campaign_viewer),
    conn=Depends(get_db, scope="function"),
):
    """Delete a campaign workbook (owner, campaign admin, or organization admin only)."""
    existing = _get_workbook_or_404(conn, campaign_id, workbook_id)
    is_allowed = (
        user.get("role") == "admin"
        or user.get("campaign_role") == "admin"
        or (existing["owner_user_id"] is not None and existing["owner_user_id"] == user.get("user_id"))
    )
    if not is_allowed:
        raise HTTPException(
            status_code=403,
            detail="Only the workbook's owner, a campaign admin, or an organization admin may delete it.",
        )
    import_workbook_repository.delete_campaign_workbook(conn, campaign_id, workbook_id)
    return Response(status_code=204)
