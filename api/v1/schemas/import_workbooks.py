"""Pydantic schemas for portable ImportRecipes and CampaignWorkbooks."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from open_dateaubase.import_recipes import (
    PORTABLE_RECIPE_SCHEMA_VERSION,
    PortableRecipePayload,
    RecipeVisibility,
    TargetKind,
    validate_and_sanitize_portable_recipe,
    validate_workbook_config,
)

from .common import UtcDatetime, UtcDatetimeOut


def _normalize_recipe_with_target(
    recipe_json: dict[str, Any] | str,
    target_kind: TargetKind | None,
) -> dict[str, Any]:
    """Validate portable recipe payload and align its target_kind with the request."""
    if isinstance(recipe_json, dict) and "target_kind" not in recipe_json and target_kind is not None:
        recipe_json = {**recipe_json, "target_kind": target_kind}
    sanitized = validate_and_sanitize_portable_recipe(recipe_json)
    if target_kind is not None and sanitized["target_kind"] != target_kind:
        raise ValueError(
            f"recipe_json.target_kind ({sanitized['target_kind']!r}) must match "
            f"target_kind ({target_kind!r})."
        )
    return sanitized


# ---------------------------------------------------------------------------
# ImportRecipe schemas
# ---------------------------------------------------------------------------


class ImportRecipeIn(BaseModel):
    """Create a portable import recipe."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_kind: TargetKind
    visibility: RecipeVisibility = "org"
    schema_version: str | None = Field(default=None, max_length=20)
    recipe_json: dict[str, Any] | str

    @model_validator(mode="after")
    def _validate_recipe(self) -> ImportRecipeIn:
        sanitized = _normalize_recipe_with_target(self.recipe_json, self.target_kind)
        if self.schema_version is not None:
            sanitized["schema_version"] = self.schema_version
        else:
            self.schema_version = sanitized["schema_version"]
        self.recipe_json = sanitized
        return self


class ImportRecipePatch(BaseModel):
    """Partial update of an organization-owned import recipe."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_kind: TargetKind | None = None
    visibility: RecipeVisibility | None = None
    schema_version: str | None = Field(default=None, max_length=20)
    recipe_json: dict[str, Any] | str | None = None

    @model_validator(mode="after")
    def _validate_partial_recipe(self) -> ImportRecipePatch:
        if self.recipe_json is not None:
            sanitized = _normalize_recipe_with_target(self.recipe_json, self.target_kind)
            if self.schema_version is not None:
                sanitized["schema_version"] = self.schema_version
            self.recipe_json = sanitized
        return self


class ImportRecipeOut(BaseModel):
    """Import recipe representation returned by the API."""

    import_recipe_id: int
    name: str
    description: str | None
    target_kind: TargetKind
    visibility: RecipeVisibility
    schema_version: str
    recipe_json: dict[str, Any]
    created_at: UtcDatetimeOut
    updated_at: UtcDatetimeOut
    owner_user_id: int | None
    shared_by: str | None = Field(
        default=None,
        description="Owning organization's name when the recipe belongs to another organization",
    )
    shared_with: list[int] = Field(
        default_factory=list,
        description="Organization IDs this recipe is explicitly shared with (owning organization only)",
    )


class ImportRecipeExport(BaseModel):
    """Strictly stripped portable recipe JSON for cross-organization file export.

    Never contains org_id, owner_user_id, import_recipe_id, shared_with, data
    rows, or org-local entity IDs.
    """

    model_config = ConfigDict(extra="forbid")

    format: Literal["open_dateaubase_import_recipe"] = "open_dateaubase_import_recipe"
    schema_version: str = Field(default=PORTABLE_RECIPE_SCHEMA_VERSION, max_length=20)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_kind: TargetKind
    recipe: PortableRecipePayload


class ImportRecipeImportIn(BaseModel):
    """Import a portable recipe JSON envelope into the caller's organization."""

    model_config = ConfigDict(extra="forbid")

    format: Literal["open_dateaubase_import_recipe"] = "open_dateaubase_import_recipe"
    schema_version: str = Field(default=PORTABLE_RECIPE_SCHEMA_VERSION, max_length=20)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_kind: TargetKind | None = None
    visibility: RecipeVisibility = "org"
    recipe: dict[str, Any] | str

    @model_validator(mode="after")
    def _validate_imported_recipe(self) -> ImportRecipeImportIn:
        sanitized = _normalize_recipe_with_target(self.recipe, self.target_kind)
        self.target_kind = sanitized["target_kind"]
        if self.schema_version:
            sanitized["schema_version"] = self.schema_version
        else:
            self.schema_version = sanitized["schema_version"]
        self.recipe = sanitized
        return self


# ---------------------------------------------------------------------------
# CampaignWorkbook schemas
# ---------------------------------------------------------------------------


class CampaignWorkbookIn(BaseModel):
    """Create a campaign workbook directly or by instantiating a visible ImportRecipe."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    import_recipe_id: int | None = None
    target_kind: TargetKind | None = None
    recipe_json: dict[str, Any] | str | None = None
    config_json: dict[str, Any] | str | None = None

    @model_validator(mode="after")
    def _validate_inputs(self) -> CampaignWorkbookIn:
        if self.import_recipe_id is None and self.target_kind is None and self.recipe_json is None:
            raise ValueError(
                "Provide either import_recipe_id, or target_kind (optionally with recipe_json)."
            )
        if self.recipe_json is not None:
            sanitized = _normalize_recipe_with_target(self.recipe_json, self.target_kind)
            self.target_kind = sanitized["target_kind"]
            self.recipe_json = sanitized
        if self.config_json is not None:
            self.config_json = validate_workbook_config(self.config_json)
        return self


class InstantiateWorkbookIn(BaseModel):
    """Instantiate a new campaign workbook from an existing visible ImportRecipe."""

    model_config = ConfigDict(extra="forbid")

    import_recipe_id: int
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    config_json: dict[str, Any] | str | None = None

    @model_validator(mode="after")
    def _validate_config(self) -> InstantiateWorkbookIn:
        if self.config_json is not None:
            self.config_json = validate_workbook_config(self.config_json)
        return self


class CampaignWorkbookPatch(BaseModel):
    """Update a campaign workbook's metadata, local recipe snapshot, or local bindings."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    recipe_json: dict[str, Any] | str | None = None
    config_json: dict[str, Any] | str | None = None

    @model_validator(mode="after")
    def _validate_patch(self) -> CampaignWorkbookPatch:
        if self.recipe_json is not None:
            self.recipe_json = validate_and_sanitize_portable_recipe(self.recipe_json)
        if self.config_json is not None:
            self.config_json = validate_workbook_config(self.config_json)
        return self


class CampaignWorkbookOut(BaseModel):
    """Campaign workbook representation returned by the API."""

    campaign_workbook_id: int
    campaign_id: int
    import_recipe_id: int | None
    name: str
    description: str | None
    target_kind: TargetKind
    recipe_json: dict[str, Any]
    config_json: dict[str, Any]
    committed_hashes: list[str]
    created_at: UtcDatetimeOut
    updated_at: UtcDatetimeOut
    owner_user_id: int | None


class WorkbookCommitHashesIn(BaseModel):
    """Merge newly committed deterministic row hashes into a campaign workbook."""

    model_config = ConfigDict(extra="forbid")

    row_hashes: list[str] = Field(min_length=1)
    last_synced_at: UtcDatetime | None = None

    @field_validator("row_hashes")
    @classmethod
    def _clean_hashes(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in values:
            item = raw.strip()
            if not item:
                raise ValueError("row_hashes must not contain empty strings.")
            if item not in seen:
                seen.add(item)
                cleaned.append(item)
        if not cleaned:
            raise ValueError("row_hashes must contain at least one non-empty hash.")
        return cleaned


class WorkbookCommitHashesOut(BaseModel):
    """Summary returned after recording committed row hashes on a workbook."""

    campaign_workbook_id: int
    campaign_id: int
    added_count: int
    skipped_count: int
    total_committed: int
    committed_hashes: list[str]
    last_synced_at: str | None
    updated_at: UtcDatetimeOut
