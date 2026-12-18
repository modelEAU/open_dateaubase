"""Canonical loader for schema dictionary YAML table and view files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

DEFAULT_SCHEMA_DIR = Path(__file__).resolve().parents[2] / "schema_dictionary"
DEFAULT_TABLES_DIR = DEFAULT_SCHEMA_DIR / "tables"
DEFAULT_VIEWS_DIR = DEFAULT_SCHEMA_DIR / "views"


class SchemaLoadError(Exception):
    """Raised when a YAML table or view file fails validation during load."""


def _parse_yaml_mapping(yaml_path: Path) -> dict[str, Any]:
    try:
        with yaml_path.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except yaml.YAMLError as exc:
        raise SchemaLoadError(f"{yaml_path.name}: YAML parse error — {exc}") from exc

    if not isinstance(data, dict):
        raise SchemaLoadError(
            f"{yaml_path.name}: file did not parse to a YAML mapping."
        )

    if "_format_version" not in data:
        raise SchemaLoadError(
            f"{yaml_path.name}: missing required key '_format_version'."
        )

    return data


def _validate_table_doc(yaml_path: Path, data: dict[str, Any]) -> str:
    table_dict = data.get("table")
    if not isinstance(table_dict, dict):
        raise SchemaLoadError(f"{yaml_path.name}: missing or invalid 'table' key.")

    table_name: str | None = table_dict.get("name")
    stem = yaml_path.stem
    if not table_name or table_name != stem:
        raise SchemaLoadError(
            f"{yaml_path.name}: table.name '{table_name}' does not match "
            f"filename stem '{stem}' (case-sensitive)."
        )
    return table_name


def load_table_doc(
    table_name: str, tables_dir: Path | None = None
) -> dict[str, Any]:
    """Load and validate a single table YAML document by table name."""
    base_dir = Path(tables_dir) if tables_dir is not None else DEFAULT_TABLES_DIR
    yaml_path = base_dir / f"{table_name}.yaml"
    if not yaml_path.exists():
        raise FileNotFoundError(yaml_path)
    data = _parse_yaml_mapping(yaml_path)
    _validate_table_doc(yaml_path, data)
    return data


def load_views(views_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all *.yaml files from views_dir; return {view_name: view_dict}.

    Args:
        views_dir: Path to the directory containing view YAML files.
            Defaults to the repository's ``schema_dictionary/views`` directory.

    Returns:
        A dict mapping view name (str) to the parsed view dict.
        Returns an empty dict if the directory does not exist.

    Raises:
        SchemaLoadError: If any file is missing ``_format_version`` or the
            ``view.name`` value does not match the filename stem.
    """
    resolved_dir = Path(views_dir) if views_dir is not None else DEFAULT_VIEWS_DIR
    if not resolved_dir.exists():
        return {}

    views: dict[str, dict[str, Any]] = {}
    for yaml_path in sorted(resolved_dir.glob("*.yaml")):
        data = _parse_yaml_mapping(yaml_path)

        view_dict = data.get("view")
        if not isinstance(view_dict, dict):
            raise SchemaLoadError(
                f"{yaml_path.name}: missing or invalid 'view' key."
            )

        view_name: str | None = view_dict.get("name")
        stem = yaml_path.stem
        if not view_name or view_name != stem:
            raise SchemaLoadError(
                f"{yaml_path.name}: view.name '{view_name}' does not match "
                f"filename stem '{stem}' (case-sensitive)."
            )

        views[view_name] = data

    return views


def load_schema(tables_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Load all *.yaml files from tables_dir; return {table_name: table_dict}.

    Args:
        tables_dir: Path to the directory containing table YAML files.
            Defaults to the repository's ``schema_dictionary/tables`` directory.

    Returns:
        A dict mapping table name (str) to the parsed table dict.

    Raises:
        SchemaLoadError: If any file is missing ``_format_version`` or the
            ``table.name`` value does not match the filename stem.
    """
    resolved_dir = Path(tables_dir) if tables_dir is not None else DEFAULT_TABLES_DIR
    schema: dict[str, dict[str, Any]] = {}

    for yaml_path in sorted(resolved_dir.glob("*.yaml")):
        data = _parse_yaml_mapping(yaml_path)
        table_name = _validate_table_doc(yaml_path, data)
        schema[table_name] = data

    return schema


def load_schema_version(schema_dir: Path | None = None) -> str:
    """Return the canonical schema_version from schema_dictionary/version.yaml."""
    base_dir = Path(schema_dir) if schema_dir is not None else DEFAULT_SCHEMA_DIR
    version_path = base_dir / "version.yaml"
    with version_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or "schema_version" not in data:
        raise SchemaLoadError(
            f"{version_path.name}: missing required key 'schema_version'."
        )
    return str(data["schema_version"])
