"""YAML schema registry: loads table definitions and derives UI form metadata."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from functools import lru_cache

from app.components.wording import words
from open_dateaubase.schema_dictionary import (
    DEFAULT_TABLES_DIR,
    SchemaLoadError,
    load_table_doc,
)

_SCHEMA_DIR = DEFAULT_TABLES_DIR

_LOGICAL_TO_FORM: dict[str, str] = {
    "string": "text",
    "text": "textarea",
    "integer": "number",
    "biginteger": "number",
    "smallinteger": "number",
    "decimal": "number",
    "float": "number",
    "float32": "number",
    "float64": "number",
    "boolean": "checkbox",
    "timestamp": "datetime",
    "timestamptz": "datetime",
    "date": "date",
    "binary": "text",
    "binary_large": "text",
}

_NUMBER_KIND: dict[str, str] = {
    "integer": "int",
    "biginteger": "int",
    "smallinteger": "int",
    "decimal": "float",
    "float": "float",
    "float32": "float",
    "float64": "float",
}


def _to_snake(name: str) -> str:
    """'QualityCode_ID' → 'quality_code_id', 'IsUsable' → 'is_usable', 'LatitudeWGS84' → 'latitude_wgs84'."""
    # Insert _ at lowercase/digit → uppercase boundaries (handles CamelCase)
    s = re.sub(r"([a-z\d])([A-Z])", r"\1_\2", name)
    # Insert _ before a run of capitals followed by a lowercase (e.g. XMLParser → XML_Parser)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return s.lower()


def fk_lookup_fn(table_name: str) -> str:
    """Derive the api_client lookup function name from a referenced table name.

    'SiteKind' → 'list_site_kind_lookup'
    'SignalInterface' → 'list_signal_interface_lookup'
    """
    return f"list_{_to_snake(table_name)}_lookup"


@dataclass
class ColumnMeta:
    name: str  # original YAML column name, e.g. "Unit_ID"
    field: str  # snake_case API field name, e.g. "unit_id"
    logical_type: str
    nullable: bool
    is_pk: bool
    is_identity: bool
    description: str
    max_length: int | None = None
    fk_table: str | None = None
    is_computed: bool = False

    @property
    def form_type(self) -> str:
        if self.fk_table:
            return "select"
        return _LOGICAL_TO_FORM.get(self.logical_type, "text")

    @property
    def number_kind(self) -> str | None:
        """``"int"`` or ``"float"`` for a column that stores a number, else None."""
        return _NUMBER_KIND.get(self.logical_type)

    @property
    def fk_lookup_fn(self) -> str | None:
        return fk_lookup_fn(self.fk_table) if self.fk_table else None


@dataclass
class TableMeta:
    table_name: str
    description: str
    pk_field: str  # snake_case PK field name used in API responses
    columns: list[ColumnMeta]

    def form_columns(self) -> list[ColumnMeta]:
        """Columns to include in create/edit forms.

        Excludes PK identity columns, computed columns, and the columns the
        database fills from the session: ``OrgId`` and ``OwnerAccount_ID``.
        """
        return [
            c
            for c in self.columns
            if not (c.is_pk and c.is_identity)
            and not c.is_computed
            and c.name not in ("OrgId", "OwnerAccount_ID")
        ]

    def build_form_fields(
        self,
        *,
        exclude: Collection[str] = frozenset(),
        overrides: dict[str, dict] | None = None,
    ) -> list[dict]:
        """Return a form_fields list compatible with form_dialog and generic_crud.

        ``exclude``   drops columns by their snake_case field name (e.g. columns
                      the API deliberately doesn't accept for editing).
        ``overrides`` patches a field's entry, keyed by the original snake_case
                      field name. Use to rename a field to the API's name
                      (``{"name": "model_id"}``), fix an ``options_fn``, or swap
                      the widget. Keys naming a non-column are ignored here but
                      are flagged by the form-coverage test.
        """
        overrides = overrides or {}
        fields = []
        for col in self.form_columns():
            if col.is_pk or col.field in exclude:
                continue
            entry: dict = {
                "name": col.field,
                "type": col.form_type,
                "required": not col.nullable,
                "help": col.description,
                "label": words(col.name.removesuffix("_ID") if col.fk_table else col.name),
            }
            if col.max_length:
                entry["max_length"] = col.max_length
            if col.fk_lookup_fn:
                entry["options_fn"] = col.fk_lookup_fn
                entry["fk_table"] = col.fk_table
            if col.field in overrides:
                entry.update(overrides[col.field])
            if entry["type"] == "number" and col.number_kind:
                entry.setdefault("number_kind", col.number_kind)
            fields.append(entry)
        return fields


def list_tables() -> list[str]:
    """Return all table names defined in the YAML schema dictionary, sorted."""
    return sorted(p.stem for p in _SCHEMA_DIR.glob("*.yaml"))


@lru_cache(maxsize=None)
def describe(table: str, field: str) -> str:
    """The dictionary's definition of a column, for use as a widget's ``help``.

    Hand-rolled widgets (wizards, ingest, explore) don't go through
    ``build_form_fields``, so they must ask for the definition themselves —
    ``help=describe("Sample", "sample_kind_id")`` — rather than restate it
    inline, where it would drift from the schema.

    Keyed on (table, field) because the field name alone is ambiguous:
    ``campaign_id`` carries a different definition in each of the ten tables
    that reference it. ``field`` accepts the YAML name or the snake_case API
    name. Returns "" for an unknown column, so a typo degrades to no tooltip
    rather than an exception in the middle of a page.
    """
    try:
        meta = load_table(table)
    except (FileNotFoundError, KeyError, SchemaLoadError):
        return ""
    want = _to_snake(field)
    return next((c.description for c in meta.columns if c.field == want), "")


@lru_cache(maxsize=None)
def max_length(table: str, field: str) -> int | None:
    """The column's character limit, for a widget's ``max_chars``.

    Counterpart to :func:`describe` for hand-rolled forms: without it a page can
    accept more text than the column holds, and the write fails in the database
    instead of in the field the user is typing into. Returns None when the
    column has no length (numbers, dates) or is unknown.
    """
    try:
        meta = load_table(table)
    except (FileNotFoundError, KeyError, SchemaLoadError):
        return None
    want = _to_snake(field)
    return next((c.max_length for c in meta.columns if c.field == want), None)


@lru_cache(maxsize=None)
def describe_table(table: str) -> str:
    """The dictionary's definition of an entity, for a page/section tooltip."""
    try:
        return load_table(table).description.strip()
    except (FileNotFoundError, KeyError, SchemaLoadError):
        return ""


def is_shared(table: str) -> bool:
    """Whether every organization uses the same rows of this table.

    A table without ``OrgId`` belongs to no organization, so only a platform
    admin may write to it.
    """
    return all(c.name != "OrgId" for c in load_table(table).columns)


def load_table(table_name: str) -> TableMeta:
    """Load and parse a YAML table definition into a TableMeta."""
    raw = load_table_doc(table_name, _SCHEMA_DIR)["table"]

    pk_cols: set[str] = set(raw.get("primary_key", []))
    columns: list[ColumnMeta] = []

    for col in raw.get("columns", []):
        col_name: str = col["name"]
        fk = col.get("foreign_key")
        max_length = col.get("max_length")
        columns.append(
            ColumnMeta(
                name=col_name,
                field=_to_snake(col_name),
                logical_type=col.get("logical_type", "string"),
                nullable=col.get("nullable", True),
                is_pk=col_name in pk_cols,
                is_identity=col.get("identity", False),
                description=col.get("description", ""),
                # ``max`` in the dictionary means the column has no limit
                max_length=max_length if isinstance(max_length, int) else None,
                fk_table=fk["table"] if fk else None,
                is_computed="computed" in col,
            )
        )

    pk_col = next((c for c in columns if c.is_pk), None)
    pk_field = pk_col.field if pk_col else "id"

    return TableMeta(
        table_name=raw["name"],
        description=raw.get("description", ""),
        pk_field=pk_field,
        columns=columns,
    )
