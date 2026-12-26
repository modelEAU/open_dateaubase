"""Portable import recipe and campaign workbook contracts & tenant-isolation sanitizer.

This module lives in the core ``open_dateaubase`` package (stdlib + pydantic only)
so both the API and any client/importer/UI can share the exact same validation
and sanitization rules.

Tenant-isolation invariant:
    An ``ImportRecipe`` (portable template) may be shared across collaborating
    organizations (``visibility='shared_orgs'``) or globally as a
    ``public_template``, or exported/imported as JSON. Therefore a portable
    recipe payload MUST NEVER contain org-local data rows, committed row hashes,
    local entity bindings, or org-local numeric entity IDs.
"""

from __future__ import annotations

import json
import re
import zoneinfo
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TargetKind = Literal["lab", "sensor", "event", "calibration"]
RecipeVisibility = Literal["private", "org", "shared_orgs", "public_template"]
SyncMode = Literal["manual", "drop_to_sync", "live_sheet"]

PORTABLE_RECIPE_SCHEMA_VERSION = "1.0"

# Canonical snake_case keys that must NEVER appear anywhere inside a portable
# ImportRecipe payload or exported recipe JSON.
FORBIDDEN_PORTABLE_KEYS: frozenset[str] = frozenset(
    {
        # Local data rows & workbook state
        "rows",
        "data_rows",
        "raw_rows",
        "sample_rows",
        "committed_hashes",
        "committed_hashes_json",
        "entity_bindings",
        "local_bindings",
        # Org / account / tenant identity
        "org_id",
        "organization_id",
        "owner_account_id",
        "owner_user_id",
        "user_account_id",
        "user_id",
        "created_by_person_id",
        "responsible_person_id",
        "shared_by",
        "shared_with",
        # Org-local domain entity IDs
        "campaign_id",
        "campaign_workbook_id",
        "sampling_point_id",
        "equipment_id",
        "channel_id",
        "stream_id",
        "laboratory_id",
        "person_id",
        "site_id",
        "process_unit_id",
        "signal_interface_id",
        "signal_interface_port_id",
        "data_acquisition_system_id",
        "das_id",
        "analysis_series_id",
        "lab_experiment_id",
        "lab_panel_id",
        "sample_id",
        "observation_id",
        "watershed_id",
        "dataset_id",
        "event_id",
        "annotation_id",
        "control_loop_id",
        "value_binning_axis_id",
        "default_campaign_id",
        "default_site_id",
        "default_laboratory_id",
        "default_equipment_id",
        "default_channel_id",
        "default_sampling_point_id",
        "default_person_id",
    }
)

_CAMEL_1_RE = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_2_RE = re.compile(r"([a-z0-9])([A-Z])")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")


def _normalize_key(key: str) -> str:
    """Normalize CamelCase / PascalCase / hyphenated keys to lowercase snake_case."""
    s = key.strip().replace("-", "_").replace(" ", "_")
    s = _CAMEL_1_RE.sub(r"\1_\2", s)
    s = _CAMEL_2_RE.sub(r"\1_\2", s)
    s = _MULTI_UNDERSCORE_RE.sub("_", s)
    return s.lower()


def _is_forbidden_key(key: str) -> bool:
    return _normalize_key(key) in FORBIDDEN_PORTABLE_KEYS


def _find_forbidden_keys(obj: Any, path: str = "") -> list[str]:
    """Recursively collect dotted paths to any forbidden keys in ``obj``."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            current = f"{path}.{key_str}" if path else key_str
            if _is_forbidden_key(key_str):
                hits.append(current)
            hits.extend(_find_forbidden_keys(v, current))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_find_forbidden_keys(item, f"{path}[{idx}]"))
    return hits


def _strip_forbidden_keys(obj: Any) -> Any:
    """Recursively remove any forbidden keys from nested dicts/lists."""
    if isinstance(obj, dict):
        return {
            k: _strip_forbidden_keys(v)
            for k, v in obj.items()
            if not _is_forbidden_key(str(k))
        }
    if isinstance(obj, list):
        return [_strip_forbidden_keys(item) for item in obj]
    return obj


class PortableRecipePayload(BaseModel):
    """Portable sheet-import recipe (structure + transform DAG + target wiring ONLY).

    Contains zero data rows, zero committed row hashes, and zero org-local entity IDs.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=PORTABLE_RECIPE_SCHEMA_VERSION, min_length=1, max_length=20)
    target_kind: TargetKind
    header_row: int = Field(default=0, ge=0)
    header_end_row: int | None = Field(default=None, ge=0)  # last row of a header spanning several
    data_start_row: int = Field(default=1, ge=0)
    sheet_pattern: str | None = Field(default=None, max_length=500)
    timezone: str | None = None  # IANA zone of the times in the file; None when the recipe does not say
    dayfirst: bool | None = None  # whether 03/04/2025 is 3 April; None when the recipe does not say
    virtual_columns: list[dict[str, Any]] = Field(default_factory=list)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    target_mappings: dict[str, str | dict[str, Any]] = Field(default_factory=dict)
    default_values_by_name: dict[str, str] = Field(default_factory=dict)
    column_signatures: list[str] | dict[str, Any] = Field(default_factory=list)
    validation_rules: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str | None) -> str | None:
        if value is not None and value not in zoneinfo.available_timezones():
            raise ValueError(f"Unknown timezone {value!r}; use an IANA name such as 'America/Toronto'.")
        return value

    @field_validator("default_values_by_name", mode="before")
    @classmethod
    def _validate_defaults_by_name(cls, value: Any) -> dict[str, str]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("default_values_by_name must be a mapping of field name to string label.")
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            key_str = str(k)
            norm = _normalize_key(key_str)
            if norm in FORBIDDEN_PORTABLE_KEYS or norm.endswith("_id"):
                raise ValueError(
                    f"default_values_by_name must use canonical names, never ID key {key_str!r}."
                )
            if not isinstance(v, str):
                raise ValueError(
                    f"default_values_by_name[{key_str!r}] must be a string name, never a numeric or object ID."
                )
            cleaned[key_str] = v
        return cleaned

    @model_validator(mode="after")
    def _validate_rows_and_isolation(self) -> PortableRecipePayload:
        if self.data_start_row < self.header_row:
            raise ValueError("data_start_row must be greater than or equal to header_row.")
        if self.header_end_row is not None and not self.header_row <= self.header_end_row < self.data_start_row:
            raise ValueError("header_end_row must be between header_row and data_start_row.")
        hits = _find_forbidden_keys(self.model_dump(mode="python"))
        if hits:
            raise ValueError(
                "Portable recipe payload contains forbidden org-local or data keys: "
                + ", ".join(sorted(hits))
            )
        return self


def _parse_json_object(raw: dict[str, Any] | str, *, label: str) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label} is not valid JSON: {exc}") from exc
    elif isinstance(raw, dict):
        parsed = raw
    else:
        raise ValueError(f"{label} must be a JSON object or JSON string.")
    if not isinstance(parsed, dict):
        raise ValueError(f"{label} must decode to a JSON object.")
    return parsed


def validate_and_sanitize_portable_recipe(
    raw: dict[str, Any] | str,
    *,
    strip_forbidden: bool = False,
) -> dict[str, Any]:
    """Validate and sanitize a portable import recipe payload.

    By default (``strip_forbidden=False``), any forbidden org-local ID, local
    binding, committed hash, or data-row key anywhere in the structure raises
    ``ValueError``.

    When ``strip_forbidden=True`` (used defensively on export), forbidden keys
    and unknown top-level keys are recursively stripped before validating
    through :class:`PortableRecipePayload`.
    """
    data = _parse_json_object(raw, label="recipe_json")
    if strip_forbidden:
        allowed_top = set(PortableRecipePayload.model_fields)
        stripped = _strip_forbidden_keys(data)
        # Also clean default_values_by_name of any *_id keys or non-string values
        raw_defaults = stripped.get("default_values_by_name")
        if isinstance(raw_defaults, dict):
            stripped["default_values_by_name"] = {
                str(k): v
                for k, v in raw_defaults.items()
                if not _normalize_key(str(k)).endswith("_id") and isinstance(v, str)
            }
        data = {k: v for k, v in stripped.items() if k in allowed_top}
    else:
        hits = _find_forbidden_keys(data)
        if hits:
            raise ValueError(
                "Portable recipe payload contains forbidden org-local or data keys: "
                + ", ".join(sorted(hits))
            )

    payload = PortableRecipePayload.model_validate(data)
    return payload.model_dump(mode="json")


class WorkbookConfigPayload(BaseModel):
    """Campaign-scoped local workbook configuration (NEVER shared cross-org).

    Holds local overrides to the recipe, local entity bindings mapping source
    labels to organization-local entity IDs, default org-local entity IDs, and
    synchronization metadata.
    """

    model_config = ConfigDict(extra="allow")

    recipe_overrides: dict[str, Any] = Field(default_factory=dict)
    entity_bindings: dict[str, Any] = Field(default_factory=dict)
    default_campaign_id: int | None = None
    default_site_id: int | None = None
    default_laboratory_id: int | None = None
    default_equipment_id: int | None = None
    default_channel_id: int | None = None
    default_sampling_point_id: int | None = None
    default_person_id: int | None = None
    sync_mode: SyncMode = "manual"
    last_synced_at: str | None = None


def validate_workbook_config(raw: dict[str, Any] | str | None) -> dict[str, Any]:
    """Validate and normalize a campaign workbook config payload."""
    if raw is None:
        return WorkbookConfigPayload().model_dump(mode="json")
    data = _parse_json_object(raw, label="config_json")
    return WorkbookConfigPayload.model_validate(data).model_dump(mode="json")


__all__ = [
    "FORBIDDEN_PORTABLE_KEYS",
    "PORTABLE_RECIPE_SCHEMA_VERSION",
    "PortableRecipePayload",
    "RecipeVisibility",
    "SyncMode",
    "TargetKind",
    "WorkbookConfigPayload",
    "validate_and_sanitize_portable_recipe",
    "validate_workbook_config",
]
