"""Loader for schema dictionary YAML table and view files.

Re-exports the canonical implementation from :mod:`open_dateaubase.schema_dictionary`.
"""

from open_dateaubase.schema_dictionary import (
    DEFAULT_SCHEMA_DIR,
    DEFAULT_TABLES_DIR,
    DEFAULT_VIEWS_DIR,
    SchemaLoadError,
    load_schema,
    load_table_doc,
    load_views,
)

__all__ = [
    "DEFAULT_SCHEMA_DIR",
    "DEFAULT_TABLES_DIR",
    "DEFAULT_VIEWS_DIR",
    "SchemaLoadError",
    "load_schema",
    "load_table_doc",
    "load_views",
]
