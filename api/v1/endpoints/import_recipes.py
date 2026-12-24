"""Portable ImportRecipe CRUD, cross-org sharing, and stripped JSON export/import."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.database import get_db
from open_dateaubase.import_recipes import (
    PortableRecipePayload,
    RecipeVisibility,
    TargetKind,
    validate_and_sanitize_portable_recipe,
)

from ..dependencies import get_current_user
from ..repositories import import_workbook_repository
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..schemas.import_workbooks import (
    ImportRecipeExport,
    ImportRecipeImportIn,
    ImportRecipeIn,
    ImportRecipeOut,
    ImportRecipePatch,
)

router = APIRouter()


def _is_org_admin(user: dict) -> bool:
    return user.get("role") == "admin"


def _visible_recipe(conn, user: dict, recipe_id: int) -> dict:
    """Return a recipe visible to ``user``, or raise 404."""
    recipe = import_workbook_repository.get_recipe(
        conn,
        user["org_id"],
        recipe_id,
        user_id=user.get("user_id"),
        is_org_admin=_is_org_admin(user),
    )
    if recipe is None:
        raise HTTPException(status_code=404, detail=f"ImportRecipe {recipe_id} not found.")
    return recipe


def _writable_own_recipe(conn, user: dict, recipe_id: int) -> dict:
    """Return a recipe if the caller owns it (or is org admin) within their own org.

    Foreign recipes (shared_orgs / public_template) are always read-only (403).
    """
    recipe = _visible_recipe(conn, user, recipe_id)
    if recipe["shared_by"] is not None:
        raise HTTPException(
            status_code=403,
            detail=f"ImportRecipe {recipe_id} belongs to another organization and is read-only.",
        )
    if not _is_org_admin(user) and recipe["owner_user_id"] != user.get("user_id"):
        raise HTTPException(
            status_code=403,
            detail="Only the ImportRecipe's owner or an organization admin may modify or share it.",
        )
    return recipe


@router.get("", response_model=list[ImportRecipeOut])
def list_import_recipes(
    target_kind: TargetKind | None = Query(None),
    visibility: RecipeVisibility | None = Query(None),
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """List portable import recipes visible to the caller's organization.

    Includes own org's visible recipes (hiding other users' private recipes
    unless caller is owner or org admin), recipes shared with this org via
    ``ImportRecipeShare``, and global ``public_template`` recipes. Foreign
    recipes have ``shared_by`` set to the owning organization's name.
    """
    return import_workbook_repository.list_recipes(
        conn,
        user["org_id"],
        user_id=user.get("user_id"),
        is_org_admin=_is_org_admin(user),
        target_kind=target_kind,
        visibility=visibility,
    )


@router.post("", response_model=ImportRecipeOut, status_code=201)
def create_import_recipe(
    body: ImportRecipeIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Create a portable import recipe after strictly sanitizing its JSON payload."""
    recipe_id = import_workbook_repository.create_recipe(conn, body.model_dump())
    return _visible_recipe(conn, user, recipe_id)


@router.post("/import", response_model=ImportRecipeOut, status_code=201)
def import_recipe_json(
    body: ImportRecipeImportIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Create a new organization-owned recipe from a portable recipe JSON envelope."""
    recipe_id = import_workbook_repository.create_recipe(
        conn,
        {
            "name": body.name,
            "description": body.description,
            "target_kind": body.target_kind,
            "visibility": body.visibility,
            "schema_version": body.schema_version,
            "recipe_json": body.recipe,
        },
    )
    return _visible_recipe(conn, user, recipe_id)


@router.get("/{recipe_id:int}", response_model=ImportRecipeOut)
def get_import_recipe(
    recipe_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Read a single visible import recipe."""
    return _visible_recipe(conn, user, recipe_id)


@router.get("/{recipe_id:int}/export", response_model=ImportRecipeExport)
def export_import_recipe(
    recipe_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Export a strictly stripped portable recipe JSON (zero org/owner/entity IDs)."""
    recipe = _visible_recipe(conn, user, recipe_id)
    sanitized = validate_and_sanitize_portable_recipe(
        recipe["recipe_json"], strip_forbidden=True
    )
    return ImportRecipeExport(
        schema_version=recipe["schema_version"],
        name=recipe["name"],
        description=recipe["description"],
        target_kind=recipe["target_kind"],
        recipe=PortableRecipePayload.model_validate(sanitized),
    )


@router.patch("/{recipe_id:int}", response_model=ImportRecipeOut)
def patch_import_recipe(
    recipe_id: int,
    body: ImportRecipePatch,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Modify an import recipe (owner or org admin only; foreign recipes are 403)."""
    existing = _writable_own_recipe(conn, user, recipe_id)
    changes = body.model_dump(exclude_unset=True)

    target_kind = changes.get("target_kind", existing["target_kind"])
    if "recipe_json" in changes:
        if changes["recipe_json"]["target_kind"] != target_kind:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"recipe_json.target_kind ({changes['recipe_json']['target_kind']!r}) "
                    f"must match target_kind ({target_kind!r})."
                ),
            )
    elif "target_kind" in changes and changes["target_kind"] != existing["target_kind"]:
        # Keep stored portable JSON's target_kind aligned with the column.
        updated_recipe = validate_and_sanitize_portable_recipe(
            {**existing["recipe_json"], "target_kind": changes["target_kind"]}
        )
        changes["recipe_json"] = updated_recipe

    import_workbook_repository.patch_recipe(conn, recipe_id, changes)
    return _visible_recipe(conn, user, recipe_id)


@router.delete("/{recipe_id:int}", status_code=204)
def delete_import_recipe(
    recipe_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Delete an import recipe (owner or org admin only; foreign recipes are 403)."""
    _writable_own_recipe(conn, user, recipe_id)
    import_workbook_repository.delete_recipe(conn, recipe_id)
    return Response(status_code=204)


@router.put("/{recipe_id:int}/shares/{org_id:int}", response_model=ImportRecipeOut)
def share_import_recipe(
    recipe_id: int,
    org_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Share a portable import recipe read-only with another organization."""
    recipe = _writable_own_recipe(conn, user, recipe_id)
    if org_id == user["org_id"]:
        raise HTTPException(
            status_code=400,
            detail="An import recipe is already visible to its own organization.",
        )
    if recipe["visibility"] != "shared_orgs":
        raise HTTPException(
            status_code=409,
            detail="Set the recipe's visibility to 'shared_orgs' before sharing it with specific organizations.",
        )
    if not import_workbook_repository.org_exists(conn, org_id):
        raise HTTPException(status_code=404, detail=f"Organization {org_id} not found.")
    import_workbook_repository.share_recipe(conn, recipe_id, org_id)
    AuditRepository(conn).log(
        action="IMPORT_RECIPE_SHARE",
        resource_type="ImportRecipe",
        resource_id=str(recipe_id),
        **audit_actor_kwargs(user, {"organization_id": org_id}),
    )
    return _visible_recipe(conn, user, recipe_id)


@router.delete("/{recipe_id:int}/shares/{org_id:int}", status_code=204)
def unshare_import_recipe(
    recipe_id: int,
    org_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Revoke a collaborating organization's read-only share on an import recipe."""
    _writable_own_recipe(conn, user, recipe_id)
    if not import_workbook_repository.unshare_recipe(conn, recipe_id, org_id):
        raise HTTPException(
            status_code=404,
            detail=f"ImportRecipe {recipe_id} is not shared with organization {org_id}.",
        )
    AuditRepository(conn).log(
        action="IMPORT_RECIPE_UNSHARE",
        resource_type="ImportRecipe",
        resource_id=str(recipe_id),
        **audit_actor_kwargs(user, {"organization_id": org_id}),
    )
    return Response(status_code=204)
