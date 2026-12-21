"""SQL migration script renderer for MSSQL and PostgreSQL."""

import copy
import re
from datetime import datetime, timezone

from .diff import SchemaDiff, composite_fks

LOGICAL_TYPE_MAP: dict[str, dict[str, str]] = {
    "mssql": {
        "integer": "INT",
        "biginteger": "BIGINT",
        "smallinteger": "SMALLINT",
        "float64": "FLOAT",
        "float32": "REAL",
        "boolean": "BIT",
        "timestamp": "DATETIME2",
        "timestamptz": "DATETIMEOFFSET",
        "date": "DATE",
        "text": "NVARCHAR(MAX)",
        "binary": "VARBINARY",
        "binary_large": "VARBINARY(MAX)",
        "decimal": "NUMERIC",
        "string": "NVARCHAR",
    },
    "postgres": {
        "integer": "INTEGER",
        "biginteger": "BIGINT",
        "smallinteger": "SMALLINT",
        "float64": "DOUBLE PRECISION",
        "float32": "REAL",
        "boolean": "BOOLEAN",
        "timestamp": "TIMESTAMP",
        "timestamptz": "TIMESTAMPTZ",
        "date": "DATE",
        "text": "TEXT",
        "binary": "BYTEA",
        "binary_large": "BYTEA",
        "decimal": "NUMERIC",
        "string": "VARCHAR",
    },
}


_DEFAULT_TOKENS: dict[str, dict[str, str]] = {
    "mssql": {
        "now_utc": "SYSUTCDATETIME()",
        "session_org_id": "CAST(SESSION_CONTEXT(N'OrgId') AS int)",
        "session_user_id": "CAST(SESSION_CONTEXT(N'UserId') AS int)",
    },
    "postgres": {
        "now_utc": "(NOW() AT TIME ZONE 'UTC')",
        "session_org_id": "NULLIF(current_setting('app.org_id', true), '')::integer",
        "session_user_id": "NULLIF(current_setting('app.user_id', true), '')::integer",
    },
}


# convert_to() is only STABLE because its input depends on the server encoding;
# with the target encoding pinned to UTF8 the result is fixed, so generated
# columns may use it.
_POSTGRES_UTF8_SHA256 = (
    'CREATE OR REPLACE FUNCTION "dbo"."utf8_sha256"(value text) RETURNS bytea\n'
    "    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE\n"
    "    AS $$ SELECT sha256(convert_to(value, 'UTF8')) $$;"
)


def resolve_dialect(value: object, platform: str) -> str:
    """Resolve a scalar SQL expression or per-dialect mapping to a string."""
    if value is None:
        return ""
    if isinstance(value, dict):
        if platform not in value:
            raise ValueError(f"Missing dialect '{platform}' in expression map: {list(value)}")
        return str(value[platform] or "")
    return str(value)


def resolve_default(default: object, logical_type: str, platform: str) -> str:
    """Resolve a column default (semantic token, boolean, or scalar) for ``platform``."""
    if isinstance(default, str) and default in _DEFAULT_TOKENS[platform]:
        if default == "now_utc" and logical_type == "timestamptz":
            return "SYSDATETIMEOFFSET()" if platform == "mssql" else "CURRENT_TIMESTAMP"
        return _DEFAULT_TOKENS[platform][default]
    if str(default).upper() == "CURRENT_TIMESTAMP":
        if logical_type == "timestamptz" and platform == "mssql":
            return "SYSDATETIMEOFFSET()"
        return "CURRENT_TIMESTAMP"
    if isinstance(default, bool):
        if platform == "postgres":
            return "TRUE" if default else "FALSE"
        return "1" if default else "0"
    return str(default)


def _q(identifier: str, platform: str) -> str:
    """Quote an SQL identifier for the target platform.

    Args:
        identifier: The raw identifier (table or column name).
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        Quoted identifier string.
    """
    if platform == "mssql":
        return f"[{identifier}]"
    return f'"{identifier}"'


def render_column_type(col: dict, platform: str) -> str:
    """Convert logical type + modifiers to platform SQL type string.

    Args:
        col: Column definition dict from the schema YAML.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL type string (e.g. ``NVARCHAR(255)``, ``NUMERIC(10,2)``).
    """
    logical = col.get("logical_type") or ""
    type_map = LOGICAL_TYPE_MAP[platform]
    base = type_map.get(logical, logical.upper() if logical else "/* UNMAPPED TYPE */")

    if logical == "string":
        max_length = col.get("max_length", "MAX")
        if str(max_length).lower() == "max":
            if platform == "mssql":
                return "NVARCHAR(MAX)"
            return "TEXT"
        return f"{base}({max_length})"

    if logical == "decimal":
        precision = col.get("precision")
        scale = col.get("scale")
        if precision is not None and scale is not None:
            return f"NUMERIC({precision},{scale})"
        return "NUMERIC"

    if logical in ("timestamp", "timestamptz"):
        precision = col.get("precision")
        if precision is not None:
            if platform == "postgres":
                precision = min(int(precision), 6)
            return f"{base}({precision})"
        return base

    if logical == "binary":
        max_length = col.get("max_length")
        if max_length is not None:
            if platform == "mssql":
                return f"VARBINARY({max_length})"
            return "BYTEA"
        return base

    return base


def render_column_def(col: dict, platform: str) -> str:
    """Render a full column definition for CREATE TABLE or ADD COLUMN.

    Args:
        col: Column definition dict from the schema YAML.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL fragment suitable for use inside CREATE TABLE or ALTER TABLE ADD.
    """
    nullable = col.get("nullable", True)
    expression = resolve_dialect(col.get("computed"), platform)
    if expression:
        not_null = "" if nullable else " NOT NULL"
        declared = render_column_type(col, platform)
        if platform == "mssql":
            persisted = " PERSISTED" if col.get("persisted") else ""
            return f"{_q(col['name'], platform)} AS (CAST({expression} AS {declared})){persisted}{not_null}"
        return f"{_q(col['name'], platform)} {declared} GENERATED ALWAYS AS ({expression}) STORED{not_null}"

    parts: list[str] = [_q(col["name"], platform), render_column_type(col, platform)]

    identity = col.get("identity", False)

    if identity:
        if platform == "mssql":
            parts.append("IDENTITY(1,1)")
        else:
            # For PostgreSQL replace type with SERIAL/BIGSERIAL when identity
            logical = col.get("logical_type", "")
            if logical == "biginteger":
                parts[1] = "BIGSERIAL"
            else:
                parts[1] = "SERIAL"
            # Remove the IDENTITY marker — handled by type replacement
            identity = False  # no extra keyword needed

    if not nullable:
        parts.append("NOT NULL")

    default = col.get("default")
    if default is not None:
        resolved_default = resolve_default(default, col.get("logical_type", ""), platform)
        parts.append(f"DEFAULT {resolved_default}")

    return " ".join(parts)


def _render_create_table(table_name: str, table_dict: dict, platform: str) -> str:
    """Render a CREATE TABLE statement for a table definition.

    Args:
        table_name: Name of the table.
        table_dict: Full file-level dict (including ``_format_version`` key).
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        Complete CREATE TABLE SQL statement string (no trailing newline).
    """
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    columns: list[dict] = tbl.get("columns", [])
    primary_key: list[str] = tbl.get("primary_key", [])
    check_constraints: list[dict] = tbl.get("check_constraints", []) or []
    unique_constraints: list[dict] = tbl.get("unique_constraints", []) or []
    # Also collect unique constraints declared via the generic `constraints` list
    for c in tbl.get("constraints", []) or []:
        if c.get("type") == "unique":
            unique_constraints = [*unique_constraints, c]

    col_defs: list[str] = [f"    {render_column_def(col, platform)}" for col in columns]

    if primary_key:
        pk_cols = ", ".join(_q(c, platform) for c in primary_key)
        pk_name = f"PK_{table_name}"
        col_defs.append(f"    CONSTRAINT {_q(pk_name, platform)} PRIMARY KEY ({pk_cols})")

    for uq in unique_constraints:
        uq_name = uq.get("name", "")
        uq_cols = ", ".join(_q(c, platform) for c in uq["columns"])
        nnd = " NULLS NOT DISTINCT" if (platform == "postgres" and uq.get("nulls_not_distinct")) else ""
        col_defs.append(f"    CONSTRAINT {_q(uq_name, platform)} UNIQUE{nnd} ({uq_cols})")

    for ck in check_constraints:
        ck_name = ck.get("name", "")
        expr = resolve_dialect(ck.get("expression"), platform)
        col_defs.append(f"    CONSTRAINT {_q(ck_name, platform)} CHECK ({expr})")

    body = ",\n".join(col_defs)
    full_table = f"{_q(schema, platform)}.{_q(table_name, platform)}"
    return f"CREATE TABLE {full_table} (\n{body}\n);"


def _render_drop_table(table_name: str, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    if platform == "postgres":
        full_table = f'"{schema}"."{table_name}"'
    else:
        full_table = f"[{schema}].[{table_name}]"
    return f"DROP TABLE {full_table};"


def _render_add_fk(table_name: str, fk: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    child_col = fk["column"]
    ref_table = fk["ref_table"]
    ref_col = fk["ref_column"]
    fk_name = fk.get("constraint_name") or f"FK_{table_name}_{child_col}"
    children = ", ".join(_q(c, platform) for c in fk.get("columns", [child_col]))
    parents = ", ".join(_q(c, platform) for c in fk.get("ref_columns", [ref_col]))

    if platform == "mssql":
        return (
            f"ALTER TABLE [{schema}].[{table_name}] "
            f"ADD CONSTRAINT [{fk_name}] "
            f"FOREIGN KEY ({children}) "
            f"REFERENCES [{schema}].[{ref_table}] ({parents});"
        )
    return (
        f'ALTER TABLE "{schema}"."{table_name}" '
        f'ADD CONSTRAINT "{fk_name}" '
        f'FOREIGN KEY ({children}) '
        f'REFERENCES "{schema}"."{ref_table}" ({parents});'
    )


def _render_drop_fk(table_name: str, fk: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    child_col = fk["column"]
    fk_name = fk.get("constraint_name") or f"FK_{table_name}_{child_col}"

    if platform == "mssql":
        return (
            f"ALTER TABLE [{schema}].[{table_name}] "
            f"DROP CONSTRAINT [{fk_name}];"
        )
    return (
        f'ALTER TABLE "{schema}"."{table_name}" '
        f'DROP CONSTRAINT "{fk_name}";'
    )


def _render_add_unique(table_name: str, uq: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    cols = ", ".join(_q(c, platform) for c in uq["columns"])
    nnd = " NULLS NOT DISTINCT" if (platform == "postgres" and uq.get("nulls_not_distinct")) else ""
    return (
        f"ALTER TABLE {_q(schema, platform)}.{_q(table_name, platform)} "
        f"ADD CONSTRAINT {_q(uq['name'], platform)} UNIQUE{nnd} ({cols});"
    )


def _render_drop_unique(table_name: str, uq: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    keyword = "CONSTRAINT" if platform == "mssql" else "CONSTRAINT"
    return (
        f"ALTER TABLE {_q(schema, platform)}.{_q(table_name, platform)} "
        f"DROP {keyword} {_q(uq['name'], platform)};"
    )


def _render_add_check(table_name: str, ck: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    expr = resolve_dialect(ck.get("expression"), platform)
    return (
        f"ALTER TABLE {_q(schema, platform)}.{_q(table_name, platform)} "
        f"ADD CONSTRAINT {_q(ck['name'], platform)} CHECK ({expr});"
    )


def _render_drop_check(table_name: str, ck: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    return (
        f"ALTER TABLE {_q(schema, platform)}.{_q(table_name, platform)} "
        f"DROP CONSTRAINT {_q(ck['name'], platform)};"
    )


def render_no_overlap(table_name: str, rule: dict, table_dict: dict, platform: str) -> str:
    """Render a ``no_overlap`` rule: no two rows sharing ``partition_by`` have overlapping periods.

    A period runs from its start up to, not including, its end; a NULL end
    leaves it open. PostgreSQL keeps the rule with an exclusion constraint;
    SQL Server with a trigger that rejects the write, reading the table under
    a range lock so two writers can't both miss the other's row.
    """
    tbl = table_dict["table"]
    sch = _q(tbl.get("schema", "dbo"), platform)
    target = f"{sch}.{_q(table_name, platform)}"
    start, end = (_q(c, platform) for c in rule["period"])
    if platform == "postgres":
        start_type = next(c["logical_type"] for c in tbl["columns"] if c["name"] == rule["period"][0])
        range_fn = "tstzrange" if start_type == "timestamptz" else "tsrange"
        parts = [f"{_q(c, platform)} WITH =" for c in rule["partition_by"]]
        parts.append(f"{range_fn}({start}, {end}) WITH &&")
        return f"ALTER TABLE {target} ADD CONSTRAINT {_q(rule['name'], platform)} EXCLUDE USING gist ({', '.join(parts)});"
    same = " AND ".join(f"t.{_q(c, platform)} = i.{_q(c, platform)}" for c in rule["partition_by"])
    itself = " AND ".join(f"t.{_q(c, platform)} = i.{_q(c, platform)}" for c in tbl["primary_key"])
    return (
        f"CREATE OR ALTER TRIGGER {sch}.{_q(rule['name'], platform)} ON {target}\n"
        "AFTER INSERT, UPDATE\n"
        "AS\n"
        "BEGIN\n"
        "    SET NOCOUNT ON;\n"
        f"    IF EXISTS (SELECT 1 FROM inserted AS i JOIN {target} AS t WITH (UPDLOCK, HOLDLOCK)\n"
        f"        ON {same} AND NOT ({itself})\n"
        f"        WHERE (i.{end} IS NULL OR t.{start} < i.{end}) AND (t.{end} IS NULL OR i.{start} < t.{end}))\n"
        f"        THROW {RULE_ERROR}, N'The rule \"{rule['name']}\" was broken: {_sql_literal(rule['message'])}', 1;\n"
        "END;"
    )


def render_drop_no_overlap(table_name: str, rule: dict, table_dict: dict, platform: str) -> str:
    """Render the drop of :func:`render_no_overlap`'s constraint or trigger."""
    sch = _q(table_dict["table"].get("schema", "dbo"), platform)
    if platform == "mssql":
        return f"DROP TRIGGER IF EXISTS {sch}.{_q(rule['name'], platform)};"
    return f"ALTER TABLE {sch}.{_q(table_name, platform)} DROP CONSTRAINT IF EXISTS {_q(rule['name'], platform)};"


def _no_overlap_rules(table_dict: dict) -> list[dict]:
    return table_dict["table"].get("no_overlap") or []


# The PostgreSQL extension that lets an exclusion constraint compare plain
# columns for equality next to a range overlap.
_BTREE_GIST = "CREATE EXTENSION IF NOT EXISTS btree_gist;"


def _render_drop_default_constraint(table_name: str, col_name: str, schema: str = "dbo") -> str:
    """Render a dynamic-SQL block dropping a column's DEFAULT constraint, if any.

    MSSQL auto-names DEFAULT constraints (e.g. ``DF__Table__Col__1A2B3C4D``)
    unless one is explicitly named in the CREATE TABLE, so the exact name
    can't be predicted at generation time. A column can't be dropped while
    such a constraint references it, so this looks the name up from
    ``sys.default_constraints`` and drops it if present — a no-op otherwise.
    """
    return (
        "DECLARE @df NVARCHAR(200);\n"
        "SELECT @df = dc.name FROM sys.default_constraints dc\n"
        "JOIN sys.columns c ON c.default_object_id = dc.object_id AND c.object_id = dc.parent_object_id\n"
        f"WHERE dc.parent_object_id = OBJECT_ID('{schema}.{table_name}') AND c.name = '{col_name}';\n"
        f"IF @df IS NOT NULL EXEC('ALTER TABLE [{schema}].[{table_name}] DROP CONSTRAINT [' + @df + ']');"
    )


def _render_delete_seed_rows(
    table_name: str, table_dict: dict, rows: list[dict], platform: str
) -> str:
    """Render a DELETE statement removing seed rows by primary-key value.

    Args:
        table_name: Name of the table.
        table_dict: Full file-level dict (including ``_format_version`` key).
        rows: Seed rows to delete (each must contain the table's PK column).
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        A single DELETE statement, or ``""`` if the table has no primary key
        or ``rows`` is empty.
    """
    tbl = table_dict["table"]
    pk = (tbl.get("primary_key") or [None])[0]
    if not pk or not rows:
        return ""
    schema = tbl.get("schema", "dbo")
    ids = ", ".join(_render_seed_value(row[pk], platform) for row in rows if pk in row)
    return (
        f"DELETE FROM {_q(schema, platform)}.{_q(table_name, platform)} "
        f"WHERE {_q(pk, platform)} IN ({ids});"
    )


def _render_create_index(table_name: str, idx: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    idx_name = idx["name"]
    cols = ", ".join(_q(c, platform) for c in idx["columns"])
    unique = "UNIQUE " if idx.get("unique") else ""
    filter_expr = resolve_dialect(idx.get("filter"), platform)
    where = f" WHERE {filter_expr}" if filter_expr else ""
    nnd = (
        " NULLS NOT DISTINCT"
        if (platform == "postgres" and idx.get("unique") and idx.get("nulls_not_distinct"))
        else ""
    )

    if platform == "mssql":
        return (
            f"CREATE {unique}INDEX [{idx_name}] "
            f"ON [{schema}].[{table_name}] ({cols}){where};"
        )
    return (
        f'CREATE {unique}INDEX "{idx_name}" '
        f'ON "{schema}"."{table_name}" ({cols}){nnd}{where};'
    )


def _render_drop_index(table_name: str, idx: dict, table_dict: dict, platform: str) -> str:
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    idx_name = idx["name"]
    if platform == "mssql":
        return f"DROP INDEX [{idx_name}] ON [{schema}].[{table_name}];"
    return f'DROP INDEX "{schema}"."{idx_name}";'


def _table_fks(table_dict: dict) -> list[dict]:
    """Collect all FK dicts from a table definition."""
    fks: list[dict] = []
    for col in table_dict.get("table", {}).get("columns", []) or []:
        fk = col.get("foreign_key")
        if fk:
            entry: dict = {
                "column": col["name"],
                "ref_table": fk["table"],
                "ref_column": fk["column"],
            }
            if "constraint_name" in fk:
                entry["constraint_name"] = fk["constraint_name"]
            fks.append(entry)
    fks.extend(composite_fks(table_dict))
    return fks


def _sort_tables_fk_safe(table_names: list[str], schema: dict[str, dict]) -> list[str]:
    """Return table_names sorted so tables with no FKs come first."""
    no_fk = [t for t in table_names if not _table_fks(schema.get(t, {}))]
    has_fk = [t for t in table_names if _table_fks(schema.get(t, {}))]
    return no_fk + has_fk


def _column_defs_by_name(table_dict: dict) -> dict[str, dict]:
    """Return {column_name: column_dict} for a table, or {} if not given."""
    return {
        col["name"]: col
        for col in table_dict.get("table", {}).get("columns", []) or []
    }


def _header(from_version: str, to_version: str, platform: str, is_rollback: bool = False) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if is_rollback:
        rollback_ref = f"v{to_version}_to_v{from_version}_{platform}_rollback.sql"
        direction = f"v{to_version} -> v{from_version} (ROLLBACK)"
    else:
        rollback_ref = f"v{from_version}_to_v{to_version}_{platform}_rollback.sql"
        direction = f"v{from_version} -> v{to_version}"

    return (
        f"-- Migration: {direction}\n"
        f"-- Platform: {platform}\n"
        f"-- Generated: {now}\n"
        f"-- Rollback: {rollback_ref}\n"
    )


def render_migration(
    diff: SchemaDiff,
    new_schema: dict[str, dict],
    from_version: str,
    to_version: str,
    platform: str,
    old_schema: dict[str, dict] | None = None,
    old_views: dict[str, dict] | None = None,
    new_views: dict[str, dict] | None = None,
    description: str = "",
) -> tuple[str, str]:
    """Render forward migration and rollback SQL scripts.

    Args:
        diff: The :class:`~tools.schema_migrate.diff.SchemaDiff` describing changes.
        new_schema: The new (target) schema dict, needed for CREATE TABLE bodies.
        from_version: Source schema version string (e.g. ``'1.0.0'``).
        to_version: Target schema version string (e.g. ``'1.0.1'``).
        platform: ``'mssql'`` or ``'postgres'``.
        old_schema: The old (source) schema dict. Required to actually drop
            (rather than just comment) removed tables and to restore them —
            plus removed columns — on rollback. Omit only for callers that
            don't have it; the migration still renders, just with manual-TODO
            placeholders for those two cases.
        old_views: Old (source) views dict from ``load_views``, needed to
            render view drops/restores.
        new_views: New (target) views dict from ``load_views``, needed to
            render view creates/alters.
        description: Human-readable description stamped into the
            ``dbo.SchemaVersion`` row this migration inserts.

    Returns:
        A tuple ``(migration_sql, rollback_sql)`` — both as plain strings.
    """
    old_schema = old_schema or {}
    fwd: list[str] = [_header(from_version, to_version, platform, is_rollback=False)]
    rbk: list[str] = [_header(from_version, to_version, platform, is_rollback=True)]

    # ── CREATE new tables (no-FK tables first) ──────────────────────────────
    sorted_new = _sort_tables_fk_safe(diff.new_tables, new_schema)
    for table_name in sorted_new:
        fwd.append(_render_create_table(table_name, new_schema[table_name], platform))

    # ── ADD COLUMN ───────────────────────────────────────────────────────────
    for table_name, cols in diff.new_columns.items():
        tbl = new_schema[table_name]["table"]
        schema = tbl.get("schema", "dbo")
        for col in cols:
            col_def = render_column_def(col, platform)
            if platform == "mssql":
                fwd.append(f"ALTER TABLE [{schema}].[{table_name}] ADD {col_def};")
            else:
                fwd.append(f'ALTER TABLE "{schema}"."{table_name}" ADD COLUMN {col_def};')
    if platform == "mssql" and diff.new_columns:
        fwd.append("GO")

    # ── ALTER COLUMN ─────────────────────────────────────────────────────────
    for table_name, alterations in diff.altered_columns.items():
        tbl = new_schema[table_name]["table"]
        schema = tbl.get("schema", "dbo")
        for alt in alterations:
            col_name = alt["column"]
            new_type = render_column_type(alt["new"], platform)
            old_type = render_column_type(alt["old"], platform)
            if platform == "mssql":
                fwd.append(
                    f"ALTER TABLE [{schema}].[{table_name}] "
                    f"ALTER COLUMN [{col_name}] {new_type};"
                )
            else:
                fwd.append(
                    f'ALTER TABLE "{schema}"."{table_name}" '
                    f'ALTER COLUMN "{col_name}" TYPE {new_type};'
                )

    # ── DROP FK (existing tables) — must precede DROP INDEX/COLUMN/TABLE ────
    for table_name, fks in diff.dropped_fks.items():
        for fk in fks:
            fwd.append(_render_drop_fk(table_name, fk, new_schema[table_name], platform))

    # ── DROP UNIQUE CONSTRAINT (existing tables) ─────────────────────────────
    for table_name, uqs in diff.dropped_unique_constraints.items():
        for uq in uqs:
            fwd.append(_render_drop_unique(table_name, uq, new_schema[table_name], platform))

    # ── DROP CHECK CONSTRAINT (existing tables) ──────────────────────────────
    for table_name, cks in diff.dropped_check_constraints.items():
        for ck in cks:
            fwd.append(_render_drop_check(table_name, ck, new_schema[table_name], platform))

    # ── DROP NO-OVERLAP RULE (existing tables) ───────────────────────────────
    for table_name, rules in diff.dropped_no_overlap.items():
        for rule in rules:
            fwd.append(render_drop_no_overlap(table_name, rule, new_schema[table_name], platform))

    # ── DROP INDEX ───────────────────────────────────────────────────────────
    for table_name, indexes in diff.dropped_indexes.items():
        for idx in indexes:
            fwd.append(_render_drop_index(table_name, idx, new_schema[table_name], platform))

    # ── DROP COLUMN ──────────────────────────────────────────────────────────
    for table_name, col_names in diff.dropped_columns.items():
        tbl = new_schema.get(table_name, {}).get("table", {})
        schema = tbl.get("schema", "dbo")
        for col_name in col_names:
            if platform == "mssql":
                # MSSQL auto-names DEFAULT constraints, so the exact name
                # can't be known at generation time — look it up and drop it
                # dynamically before dropping a column that might carry one.
                # Each such block gets its own batch (GO) since the same
                # @df variable name is reused across dropped columns.
                fwd.append("GO")
                fwd.append(_render_drop_default_constraint(table_name, col_name, schema))
                fwd.append("GO")
                fwd.append(f"ALTER TABLE [{schema}].[{table_name}] DROP COLUMN [{col_name}];")
            else:
                fwd.append(f'ALTER TABLE "{schema}"."{table_name}" DROP COLUMN "{col_name}";')

    # ── DROP TABLE (FK-safe order: a table FKing another dropped table first) ─
    if diff.dropped_tables and old_schema:
        drop_order = list(reversed(_sort_tables_fk_safe(diff.dropped_tables, old_schema)))
        for table_name in drop_order:
            fwd.append(_render_drop_table(table_name, old_schema[table_name], platform))
    else:
        for table_name in diff.dropped_tables:
            fwd.append(f"-- DROP TABLE {table_name} (was removed from schema)")

    # ── CREATE INDEX (existing tables) ───────────────────────────────────────
    for table_name, indexes in diff.new_indexes.items():
        for idx in indexes:
            fwd.append(_render_create_index(table_name, idx, new_schema[table_name], platform))

    # ── CREATE INDEX (new tables) ────────────────────────────────────────────
    for table_name in sorted_new:
        tbl = new_schema[table_name]["table"]
        for idx in tbl.get("indexes", []) or []:
            fwd.append(_render_create_index(table_name, idx, new_schema[table_name], platform))

    # ── ADD UNIQUE CONSTRAINT (existing tables; new tables get theirs inline) ─
    for table_name, uqs in diff.new_unique_constraints.items():
        for uq in uqs:
            fwd.append(_render_add_unique(table_name, uq, new_schema[table_name], platform))

    # ── ADD CHECK CONSTRAINT (existing tables; new tables get theirs inline) ──
    # MSSQL binds a CHECK expression's column references against the schema
    # as of the start of the batch, not incrementally — so a column added
    # earlier in this same script isn't visible yet without a fresh batch.
    for table_name, cks in diff.new_check_constraints.items():
        for ck in cks:
            if platform == "mssql":
                fwd.append("GO")
            fwd.append(_render_add_check(table_name, ck, new_schema[table_name], platform))
            if platform == "mssql":
                fwd.append("GO")

    # ── ADD FK (existing tables) ─────────────────────────────────────────────
    for table_name, fks in diff.new_fks.items():
        for fk in fks:
            fwd.append(_render_add_fk(table_name, fk, new_schema[table_name], platform))

    # ── ADD FK (new tables) ──────────────────────────────────────────────────
    for table_name in sorted_new:
        for fk in _table_fks(new_schema[table_name]):
            fwd.append(_render_add_fk(table_name, fk, new_schema[table_name], platform))

    # ── ADD NO-OVERLAP RULE (existing tables, then new tables) ───────────────
    added_rules = [
        render_no_overlap(table_name, rule, new_schema[table_name], platform)
        for table_name, rules in [
            *diff.new_no_overlap.items(),
            *((t, _no_overlap_rules(new_schema[t])) for t in sorted_new),
        ]
        for rule in rules
    ]
    if added_rules and platform == "postgres":
        fwd.append(_BTREE_GIST)
    fwd += _batches(added_rules, platform)

    # ── SEED DATA: insert new vocab rows, delete rows removed from surviving
    #    tables (rows on fully-dropped tables already vanished with the table) ─
    for table_name in _sort_tables_fk_safe(list(diff.new_seed_rows), new_schema):
        fwd.append(
            _render_insert_block(
                table_name, new_schema[table_name], platform, rows=diff.new_seed_rows[table_name]
            )
        )
    for table_name, rows in diff.dropped_seed_rows.items():
        if table_name in diff.dropped_tables:
            continue
        stmt = _render_delete_seed_rows(table_name, new_schema[table_name], rows, platform)
        if stmt:
            fwd.append(stmt)

    # ── VIEWS: drop obsolete, then create/alter to their final definition ────
    # CREATE (OR ALTER) VIEW must be the sole statement in its sqlcmd batch on
    # MSSQL, so each one gets wrapped in its own GO...GO block.
    if old_views:
        for view_name in sorted(set(diff.dropped_views) | set(diff.altered_views)):
            if view_name in old_views:
                fwd += _batches(render_drop_view_triggers(view_name, old_views[view_name], platform), platform)
    if old_views and diff.dropped_views:
        for view_name in reversed(_order_views_by_dependency(old_views, platform)):
            if view_name in diff.dropped_views:
                if platform == "mssql":
                    fwd.append("GO")
                fwd.append(render_drop_view(view_name, old_views[view_name], platform))
                if platform == "mssql":
                    fwd.append("GO")
    if new_views:
        for view_name in _order_views_by_dependency(new_views, platform):
            if view_name in diff.new_views or view_name in diff.altered_views:
                if platform == "mssql":
                    fwd.append("GO")
                fwd.append(render_create_view(view_name, new_views[view_name], platform))
                if platform == "mssql":
                    fwd.append("GO")
        for view_name in sorted(set(diff.new_views) | set(diff.altered_views)):
            fwd += _batches(render_view_triggers(view_name, new_views[view_name], platform), platform)

    # ── SchemaVersion bookkeeping ─────────────────────────────────────────────
    version_desc = _render_seed_value(description or f"Migration v{from_version} -> v{to_version}")
    if platform == "mssql":
        fwd.append(
            f"INSERT INTO [dbo].[SchemaVersion] ([Version], [Description]) "
            f"VALUES (N'{to_version}', {version_desc});"
        )
    else:
        fwd.append(
            f'INSERT INTO "dbo"."SchemaVersion" ("Version", "Description") '
            f"VALUES ('{to_version}', {version_desc});"
        )

    # ── ROLLBACK (built separately for correct dependency ordering) ──────────

    # 0. Remove the SchemaVersion row this migration stamped.
    if platform == "mssql":
        rbk.append(f"DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'{to_version}';")
    else:
        rbk.append(f"DELETE FROM \"dbo\".\"SchemaVersion\" WHERE \"Version\" = '{to_version}';")

    # 1. Seed data: delete rows this migration inserted into surviving tables
    #    (rows on brand-new tables disappear when the table itself is dropped).
    for table_name, rows in diff.new_seed_rows.items():
        if table_name in diff.new_tables:
            continue
        stmt = _render_delete_seed_rows(table_name, new_schema[table_name], rows, platform)
        if stmt:
            rbk.append(stmt)

    # 2. Drop FKs first (from new tables, then from existing tables)
    for table_name in sorted_new:
        for fk in _table_fks(new_schema[table_name]):
            rbk.append(_render_drop_fk(table_name, fk, new_schema[table_name], platform))
    for table_name, fks in diff.new_fks.items():
        for fk in fks:
            rbk.append(_render_drop_fk(table_name, fk, new_schema[table_name], platform))

    # 3. Re-adding dropped FKs waits until after column restoration below —
    #    one may reference a column, like AnalysisSeries.ProcessingKind_ID,
    #    that doesn't exist again yet.

    # 4. Drop unique/check constraints this migration added. (Re-adding the
    #    ones it dropped waits until after column restoration below — they
    #    may reference a column, like Annotation.Channel_ID, that doesn't
    #    exist again yet.)
    for table_name, uqs in diff.new_unique_constraints.items():
        for uq in uqs:
            rbk.append(_render_drop_unique(table_name, uq, new_schema[table_name], platform))
    for table_name, cks in diff.new_check_constraints.items():
        for ck in cks:
            rbk.append(_render_drop_check(table_name, ck, new_schema[table_name], platform))
    for table_name, rules in diff.new_no_overlap.items():
        for rule in rules:
            rbk.append(render_drop_no_overlap(table_name, rule, new_schema[table_name], platform))

    # 5. Drop new indexes (on new tables and on existing tables)
    for table_name in sorted_new:
        tbl = new_schema[table_name]["table"]
        for idx in tbl.get("indexes", []) or []:
            rbk.append(_render_drop_index(table_name, idx, new_schema[table_name], platform))
    for table_name, indexes in diff.new_indexes.items():
        for idx in indexes:
            rbk.append(_render_drop_index(table_name, idx, new_schema[table_name], platform))

    # 6. Re-adding dropped indexes waits until after column restoration below
    #    — one may cover a column, like Annotation.Channel_ID, that doesn't
    #    exist again yet.

    # 7. Restore dropped columns (from old_schema when available)
    for table_name, col_names in diff.dropped_columns.items():
        old_cols = _column_defs_by_name(old_schema.get(table_name, {}))
        tbl = new_schema[table_name]["table"]
        schema = tbl.get("schema", "dbo")
        for col_name in col_names:
            old_col = old_cols.get(col_name)
            if not old_col:
                rbk.append(f"-- TODO: restore dropped column {col_name} on {table_name} manually.")
                continue
            col_def = render_column_def(old_col, platform)
            if platform == "mssql":
                rbk.append(f"ALTER TABLE [{schema}].[{table_name}] ADD {col_def};")
            else:
                rbk.append(f'ALTER TABLE "{schema}"."{table_name}" ADD COLUMN {col_def};')

    # 7a. Re-add indexes this migration dropped — now that any column they
    #     cover has been restored above. (FKs wait until after step 11: one
    #     may reference a fully-dropped table, like ProcessingKind, that
    #     doesn't exist again until then.)
    for table_name, indexes in diff.dropped_indexes.items():
        for idx in indexes:
            rbk.append(_render_create_index(table_name, idx, new_schema[table_name], platform))

    # 7b. Re-add unique/check constraints this migration dropped — now that
    #     any column they reference has been restored above.
    for table_name, uqs in diff.dropped_unique_constraints.items():
        for uq in uqs:
            rbk.append(_render_add_unique(table_name, uq, new_schema[table_name], platform))
    for table_name, cks in diff.dropped_check_constraints.items():
        for ck in cks:
            if platform == "mssql":
                rbk.append("GO")
            rbk.append(_render_add_check(table_name, ck, new_schema[table_name], platform))
            if platform == "mssql":
                rbk.append("GO")
    # 8. Reverse column type/nullability changes
    for table_name, alterations in diff.altered_columns.items():
        tbl = new_schema[table_name]["table"]
        schema = tbl.get("schema", "dbo")
        for alt in alterations:
            col_name = alt["column"]
            old_type = render_column_type(alt["old"], platform)
            if platform == "mssql":
                rbk.append(
                    f"ALTER TABLE [{schema}].[{table_name}] "
                    f"ALTER COLUMN [{col_name}] {old_type};"
                )
            else:
                rbk.append(
                    f'ALTER TABLE "{schema}"."{table_name}" '
                    f'ALTER COLUMN "{col_name}" TYPE {old_type};'
                )

    # 8a. Re-add no_overlap rules this migration dropped, on their columns as
    #     they were.
    rbk += _batches(
        [
            render_no_overlap(table_name, rule, (old_schema or new_schema)[table_name], platform)
            for table_name, rules in diff.dropped_no_overlap.items()
            for rule in rules
        ],
        platform,
    )

    # 9. Drop columns this migration added
    for table_name, cols in diff.new_columns.items():
        tbl = new_schema[table_name]["table"]
        schema = tbl.get("schema", "dbo")
        for col in cols:
            if platform == "mssql":
                rbk.append("GO")
                rbk.append(_render_drop_default_constraint(table_name, col["name"], schema))
                rbk.append("GO")
                rbk.append(f"ALTER TABLE [{schema}].[{table_name}] DROP COLUMN [{col['name']}];")
            else:
                rbk.append(f'ALTER TABLE "{schema}"."{table_name}" DROP COLUMN "{col["name"]}";')

    # 10. Drop new tables (reverse FK-safe order so dependent tables drop first)
    for table_name in reversed(sorted_new):
        rbk.append(_render_drop_table(table_name, new_schema[table_name], platform))

    # 11. Restore dropped tables (bodies, then indexes, then FKs) — parent-first
    if diff.dropped_tables and old_schema:
        restore_order = _sort_tables_fk_safe(diff.dropped_tables, old_schema)
        for table_name in restore_order:
            rbk.append(_render_create_table(table_name, old_schema[table_name], platform))
        for table_name in restore_order:
            tbl = old_schema[table_name]["table"]
            for idx in tbl.get("indexes", []) or []:
                rbk.append(_render_create_index(table_name, idx, old_schema[table_name], platform))
        for table_name in restore_order:
            for fk in _table_fks(old_schema[table_name]):
                rbk.append(_render_add_fk(table_name, fk, old_schema[table_name], platform))
        rbk += _batches(
            [
                render_no_overlap(table_name, rule, old_schema[table_name], platform)
                for table_name in restore_order
                for rule in _no_overlap_rules(old_schema[table_name])
            ],
            platform,
        )
    else:
        for table_name in diff.dropped_tables:
            rbk.append(f"-- TODO: restore dropped table {table_name} manually.")

    # 11a. Re-add FKs this migration dropped — deferred until every table and
    #      column they might reference (including a fully-dropped table
    #      restored just above) exists again.
    for table_name, fks in diff.dropped_fks.items():
        for fk in fks:
            rbk.append(_render_add_fk(table_name, fk, new_schema[table_name], platform))

    # 12. Restore seed rows removed by this migration (on now-restored dropped
    #     tables and on surviving tables that lost specific rows)
    for table_name, rows in diff.dropped_seed_rows.items():
        table_dict = new_schema.get(table_name) or old_schema.get(table_name)
        if not table_dict:
            continue
        block = _render_insert_block(table_name, table_dict, platform, rows=rows)
        if block:
            rbk.append(block)

    # 13. Views: undo — drop what forward created, restore old definitions
    if new_views:
        for view_name in sorted(set(diff.new_views) | set(diff.altered_views)):
            rbk += _batches(render_drop_view_triggers(view_name, new_views[view_name], platform), platform)
    if new_views and diff.new_views:
        for view_name in reversed(_order_views_by_dependency(new_views, platform)):
            if view_name in diff.new_views:
                if platform == "mssql":
                    rbk.append("GO")
                rbk.append(render_drop_view(view_name, new_views[view_name], platform))
                if platform == "mssql":
                    rbk.append("GO")
    if old_views:
        for view_name in _order_views_by_dependency(old_views, platform):
            if view_name in diff.altered_views or view_name in diff.dropped_views:
                if platform == "mssql":
                    rbk.append("GO")
                rbk.append(render_create_view(view_name, old_views[view_name], platform))
                if platform == "mssql":
                    rbk.append("GO")
        for view_name in sorted(set(diff.altered_views) | set(diff.dropped_views)):
            rbk += _batches(render_view_triggers(view_name, old_views[view_name], platform), platform)

    return "\n\n".join(fwd) + "\n", "\n\n".join(rbk) + "\n"


def render_create_script(
    schema: dict[str, dict],
    version: str,
    platform: str,
) -> str:
    """Render a full CREATE script for all tables in schema (baseline).

    Args:
        schema: Full schema dict from ``load_schema``.
        version: Schema version string.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL string containing all CREATE TABLE and CREATE INDEX statements,
        plus ALTER TABLE ADD CONSTRAINT for all foreign keys.
    """
    schema = tenant_keys(schema)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines: list[str] = [
        f"-- Baseline CREATE script for schema v{version}",
        f"-- Platform: {platform}",
        f"-- Generated: {now}",
        "",
    ]

    if platform == "postgres":
        schemas = sorted({(doc["table"].get("schema") or "dbo") for doc in schema.values()} or {"dbo"})
        for sch in schemas:
            lines.append(f"CREATE SCHEMA IF NOT EXISTS {_q(sch, platform)};")
        lines.append("")
        lines.append(_POSTGRES_UTF8_SHA256)
        lines.append("")
        if any(_no_overlap_rules(doc) for doc in schema.values()):
            lines += [_BTREE_GIST, ""]

    sorted_tables = _sort_tables_fk_safe(sorted(schema.keys()), schema)

    for table_name in sorted_tables:
        lines.append(_render_create_table(table_name, schema[table_name], platform))
        lines.append("")

    # Indexes
    for table_name in sorted_tables:
        tbl = schema[table_name]["table"]
        for idx in tbl.get("indexes", []) or []:
            lines.append(_render_create_index(table_name, idx, schema[table_name], platform))
        lines.append("")

    # Foreign keys (after all tables exist)
    for table_name in sorted_tables:
        for fk in _table_fks(schema[table_name]):
            lines.append(_render_add_fk(table_name, fk, schema[table_name], platform))

    rules = [
        render_no_overlap(table_name, rule, schema[table_name], platform)
        for table_name in sorted_tables
        for rule in _no_overlap_rules(schema[table_name])
    ]
    if rules:
        lines += ["", "-- Periods that must not overlap", *_batches(rules, platform)]

    return "\n".join(lines) + "\n"


def render_create_view(view_name: str, view_dict: dict, platform: str) -> str:
    """Render a CREATE OR ALTER VIEW (MSSQL) or CREATE OR REPLACE VIEW (PostgreSQL).

    Args:
        view_name: Name of the view.
        view_dict: Full file-level dict (including ``_format_version`` key).
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        Complete CREATE VIEW SQL statement string.
    """
    v = view_dict["view"]
    schema = v.get("schema", "dbo")
    definition = resolve_dialect(v.get("view_definition") or v.get("sql"), platform).strip()

    full_view = (
        f"[{schema}].[{view_name}]" if platform == "mssql"
        else f'"{schema}"."{view_name}"'
    )

    if platform == "mssql":
        return f"CREATE OR ALTER VIEW {full_view} AS\n{definition};"
    return f"CREATE OR REPLACE VIEW {full_view} AS\n{definition};"


def render_drop_view(view_name: str, view_dict: dict, platform: str) -> str:
    """Render a DROP VIEW statement.

    Args:
        view_name: Name of the view.
        view_dict: Full file-level dict.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        DROP VIEW SQL statement string.
    """
    v = view_dict["view"]
    schema = v.get("schema", "dbo")

    full_view = (
        f"[{schema}].[{view_name}]" if platform == "mssql"
        else f'"{schema}"."{view_name}"'
    )
    return f"DROP VIEW {full_view};"


# SQL Server error number a broken ``must_stay_empty`` or ``no_overlap`` rule
# raises. On PostgreSQL a broken ``must_stay_empty`` rule raises SQLSTATE 23514
# (check_violation) naming the view as the constraint, and a ``no_overlap``
# rule is an exclusion constraint (23P01).
RULE_ERROR = 51001



def _guards(view_dict: dict) -> list[dict]:
    return (view_dict["view"].get("must_stay_empty") or {}).get("checked_on") or []


def _guard_trigger_name(view_name: str, table: str) -> str:
    return f"TR_{table}_{view_name.removeprefix('vw_')}"


def _sql_literal(text: str) -> str:
    return " ".join(text.split()).replace("'", "''")


def render_view_triggers(view_name: str, view_dict: dict, platform: str) -> list[str]:
    """Render the triggers that keep a ``must_stay_empty`` view empty, one statement each.

    The view lists the rows that break a rule spanning several rows or tables.
    Each table in ``checked_on`` gets a statement-level trigger on its listed
    events that rejects the statement when the view holds a row sharing the
    ``match`` columns with a row the statement wrote or removed.

    Two writers must not both miss the other's rows. Each trigger runs after
    its statement, so a writer already holds its own rows when it checks. SQL
    Server reads the view under shared row locks held to the end of the
    transaction: a writer that changes a row the check read waits for it, and
    a check that reaches a row another writer holds waits for that writer.
    Range locks would add nothing but would stop writers appending to the
    same index from going on side by side. PostgreSQL reads a snapshot, so a guard's ``lock`` first takes the locks a conflicting
    writer also needs, and the check then reads the rows that writer committed.

    Args:
        view_name: Name of the view.
        view_dict: Full file-level dict.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        The trigger DDL, one batch per entry (empty when the view has no rule).
    """
    rule = view_dict["view"].get("must_stay_empty")
    if not rule:
        return []
    sch = view_dict["view"].get("schema", "dbo")
    view = f"{_q(sch, platform)}.{_q(view_name, platform)}"
    message = _sql_literal(rule["message"])
    lock = " WITH (REPEATABLEREAD)" if platform == "mssql" else ""
    out: list[str] = []
    for guard in _guards(view_dict):
        table, events, match = guard["table"], guard["events"], guard["match"]
        name = _guard_trigger_name(view_name, table)
        target = f"{_q(sch, platform)}.{_q(table, platform)}"
        same = " AND ".join(f"c.{_q(col, platform)} = v.{_q(col, platform)}" for col in match)

        # Driven from the rows written, so the check seeks the view by their keys.
        def touched(rows: str, same: str = same) -> str:
            return f"SELECT 1 FROM {rows} AS c WHERE EXISTS (SELECT 1 FROM {view} AS v{lock} WHERE {same})"

        if platform == "mssql":
            checks = [touched("inserted")] if events != ["delete"] else []
            if events != ["insert"]:
                checks.append(touched("deleted"))
            condition = "\n        OR ".join(f"EXISTS ({c})" for c in checks)
            out.append(
                f"CREATE OR ALTER TRIGGER {_q(sch, platform)}.{_q(name, platform)} ON {target}\n"
                f"AFTER {', '.join(e.upper() for e in events)}\n"
                "AS\n"
                "BEGIN\n"
                "    SET NOCOUNT ON;\n"
                f"    IF {condition}\n"
                f"        THROW {RULE_ERROR}, N'The rule \"{view_name}\" was broken: {message}', 1;\n"
                "END;"
            )
            continue
        fn = f"{_q(sch, platform)}.{_q('fn_' + name, platform)}"
        raise_rule = (
            f"RAISE EXCEPTION USING ERRCODE = 'check_violation', CONSTRAINT = '{view_name}', "
            f"MESSAGE = 'The rule \"{view_name}\" was broken: {message}';"
        )
        # PL/pgSQL plans an expression whole, so a check reading a transition
        # table the event lacks sits in its own IF, reached only by events
        # that have it. The locks come first, in statements of their own, so
        # the check's snapshot is taken once they are held.
        take_locks = "".join(
            f"        {line}\n" for line in resolve_dialect(guard.get("lock"), platform).strip().splitlines()
        )
        out.append(
            f"CREATE OR REPLACE FUNCTION {fn}() RETURNS trigger LANGUAGE plpgsql AS $$\n"
            "BEGIN\n"
            "    IF TG_OP <> 'DELETE' THEN\n"
            f"{take_locks}"
            f"        IF EXISTS ({touched('inserted')}) THEN\n"
            f"            {raise_rule}\n"
            "        END IF;\n"
            "    END IF;\n"
            "    IF TG_OP <> 'INSERT' THEN\n"
            f"        IF EXISTS ({touched('deleted')}) THEN\n"
            f"            {raise_rule}\n"
            "        END IF;\n"
            "    END IF;\n"
            "    RETURN NULL;\n"
            "END;\n"
            "$$;"
        )
        transition = {
            "insert": "NEW TABLE AS inserted",
            "update": "OLD TABLE AS deleted NEW TABLE AS inserted",
            "delete": "OLD TABLE AS deleted",
        }
        for event in events:
            out.append(
                f"CREATE TRIGGER {_q(f'{name}_{event}', platform)} AFTER {event.upper()} ON {target}\n"
                f"    REFERENCING {transition[event]}\n"
                f"    FOR EACH STATEMENT EXECUTE FUNCTION {fn}();"
            )
    return out


def render_drop_view_triggers(view_name: str, view_dict: dict, platform: str) -> list[str]:
    """Render the drops of :func:`render_view_triggers`' triggers, one statement each."""
    sch = view_dict["view"].get("schema", "dbo")
    out: list[str] = []
    for guard in _guards(view_dict):
        name = _guard_trigger_name(view_name, guard["table"])
        if platform == "mssql":
            out.append(f"DROP TRIGGER IF EXISTS {_q(sch, platform)}.{_q(name, platform)};")
            continue
        target = f"{_q(sch, platform)}.{_q(guard['table'], platform)}"
        out += [f"DROP TRIGGER IF EXISTS {_q(f'{name}_{e}', platform)} ON {target};" for e in guard["events"]]
        out.append(f"DROP FUNCTION IF EXISTS {_q(sch, platform)}.{_q('fn_' + name, platform)}();")
    return out


def _batches(statements: list[str], platform: str) -> list[str]:
    """``statements`` as MSSQL batches (each alone between GOs) or as they are."""
    if platform != "mssql":
        return statements
    out: list[str] = []
    for stmt in statements:
        out += ["GO", stmt]
    return out + ["GO"] if out else out


def _order_views_by_dependency(views: dict[str, dict], platform: str = "mssql") -> list[str]:
    """View names in creation order: a view that selects from another comes after it.

    SQL Server resolves view references at CREATE (OR ALTER) time — there is no
    deferral across views — so emitting them alphabetically breaks whenever one
    view sits on top of another (e.g. vw_ChannelEquipmentAtTime on
    vw_ChannelResolved). Dependencies are read straight from each view's SQL text
    (whole-word match on the other view names), so no manual bookkeeping is
    needed. Kahn's algorithm with an alphabetical tiebreak keeps output stable.
    """
    names = list(views)

    def _definition(name: str) -> str:
        v = views[name].get("view", {})
        return resolve_dialect(v.get("view_definition") or v.get("sql"), platform)

    deps = {
        name: {
            other
            for other in names
            if other != name and re.search(rf"\b{re.escape(other)}\b", _definition(name))
        }
        for name in names
    }
    ordered: list[str] = []
    remaining = set(names)
    while remaining:
        ready = sorted(n for n in remaining if deps[n] <= set(ordered))
        if not ready:  # a dependency cycle — surface it rather than emit broken SQL
            raise ValueError(f"Cyclic view dependencies among: {sorted(remaining)}")
        ordered.extend(ready)
        remaining -= set(ready)
    return ordered


def render_create_script_with_views(
    schema: dict[str, dict],
    views: dict[str, dict],
    version: str,
    platform: str,
) -> str:
    """Render a full CREATE script for all tables and views (baseline).

    Args:
        schema: Full schema dict from ``load_schema``.
        views: Full views dict from ``load_views``.
        version: Schema version string.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL string containing all CREATE TABLE, CREATE INDEX, ALTER TABLE FK,
        and CREATE VIEW statements.
    """
    # Reuse existing table CREATE script
    sql = render_create_script(schema, version, platform).rstrip("\n")

    if views:
        view_lines: list[str] = ["", "-- Views"]
        for view_name in _order_views_by_dependency(views, platform):
            if platform == "mssql":
                view_lines.append("GO")
            view_lines.append(render_create_view(view_name, views[view_name], platform))
            view_lines.append("")
        triggers = [
            stmt
            for view_name in sorted(views)
            for stmt in render_view_triggers(view_name, views[view_name], platform)
        ]
        if triggers:
            if platform == "mssql":
                view_lines.append("GO")
            view_lines += ["-- Rules kept by must_stay_empty views", *_batches(triggers, platform), ""]
        sql += "\n" + "\n".join(view_lines)

    return sql + "\n"


def _render_seed_value(value: object, platform: str = "mssql") -> str:
    """Convert a Python YAML value to an SQL literal.

    Args:
        value: Python value from a seed_data row dict.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL literal string:
        - ``None``  → ``NULL``
        - ``bool``  → ``1`` / ``0`` on MSSQL, ``TRUE`` / ``FALSE`` on PostgreSQL
        - ``int`` / ``float`` → decimal string
        - ``str``   → ``N'...'`` on MSSQL, ``'...'`` on PostgreSQL
    """
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        if platform == "postgres":
            return "TRUE" if value else "FALSE"
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    # str
    escaped = str(value).replace("'", "''")
    return f"N'{escaped}'" if platform == "mssql" else f"'{escaped}'"


def _render_insert_block(
    table_name: str, table_dict: dict, platform: str, rows: list[dict] | None = None
) -> str:
    """Render INSERT statements for a table's seed_data (or an explicit row subset).

    Args:
        table_name: Name of the table.
        table_dict: Full file-level dict (including ``_format_version`` key).
        platform: ``'mssql'`` or ``'postgres'``.
        rows: Explicit rows to render (e.g. only the rows added by a
            migration). Defaults to the table's full ``seed_data``.

    Returns:
        Multi-line SQL string with all INSERTs (and IDENTITY_INSERT wrappers
        where needed), or ``""`` if there are no rows to render.
    """
    tbl = table_dict["table"]
    schema = tbl.get("schema", "dbo")
    seed_rows: list[dict] = rows if rows is not None else (tbl.get("seed_data") or [])

    if not seed_rows:
        return ""

    # Detect whether any column uses IDENTITY
    has_identity = any(col.get("identity", False) for col in tbl.get("columns", []) or [])

    # Build quoted table reference
    if platform == "mssql":
        full_table = f"[{schema}].[{table_name}]"
    else:
        full_table = f'"{schema}"."{table_name}"'

    lines: list[str] = [f"-- {table_name}"]

    if has_identity and platform == "mssql":
        lines.append(f"SET IDENTITY_INSERT {full_table} ON;")

    # Collect declared column names and logical types so build-time-only keys are dropped.
    col_types: dict[str, str] = {
        col["name"]: col.get("logical_type", "") for col in tbl.get("columns", []) or []
    }

    for row in seed_rows:
        # Filter to only declared column keys (drops e.g. manual_units)
        filtered = {k: v for k, v in row.items() if k in col_types}
        if platform == "mssql":
            cols = ", ".join(f"[{col}]" for col in filtered)
        else:
            cols = ", ".join(f'"{col}"' for col in filtered)
        rendered_vals: list[str] = []
        for col_name, v in filtered.items():
            if platform == "postgres" and col_types.get(col_name) == "boolean" and isinstance(v, int) and not isinstance(v, bool):
                v = bool(v)
            rendered_vals.append(_render_seed_value(v, platform))
        vals = ", ".join(rendered_vals)
        lines.append(f"INSERT INTO {full_table} ({cols}) VALUES ({vals});")

    if has_identity:
        if platform == "mssql":
            lines.append(f"SET IDENTITY_INSERT {full_table} OFF;")
        else:
            pk = (tbl.get("primary_key") or [None])[0]
            if pk:
                lines.append(
                    f"SELECT setval(pg_get_serial_sequence('{full_table}', '{pk}'), "
                    f'COALESCE((SELECT MAX("{pk}") FROM {full_table}), 1));'
                )

    return "\n".join(lines)


def render_seed_script(
    schema: dict[str, dict],
    version: str,
    platform: str,
) -> str:
    """Render a seed INSERT script for all tables in the schema that have seed_data.

    Args:
        schema: Full schema dict from ``load_schema``.
        version: Schema version string.
        platform: ``'mssql'`` or ``'postgres'``.

    Returns:
        SQL string containing all INSERT statements for vocabulary tables,
        with IDENTITY_INSERT wrappers where needed.
    """
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines: list[str] = [
        f"-- Seed data for schema v{version}",
        f"-- Platform: {platform}",
        f"-- Generated: {now}",
        "",
    ]

    sorted_tables = _sort_tables_fk_safe(sorted(schema.keys()), schema)

    blocks: list[str] = []
    for table_name in sorted_tables:
        block = _render_insert_block(table_name, schema[table_name], platform)
        if block:
            blocks.append(block)

    return "\n".join(lines) + "\n".join(blocks) + "\n"


ORG_COLUMN = "OrgId"


def org_scoped_tables(schema: dict[str, dict]) -> tuple[list[str], dict[str, tuple[str, str]]]:
    """Split the tables row-level security covers into owners and children.

    Owners carry an ``OrgId`` column. Children have none and declare
    ``row_level_security: {parent: <owner>}``; they are visible exactly when
    their parent row is, through the foreign key that references it.

    Returns:
        ``(owners, children)`` where ``children`` maps each child table to
        ``(parent_table, fk_column)``.

    Raises:
        ValueError: If a child names a parent that is not an owner, or has no
            foreign key to it.
    """
    owners = sorted(
        name
        for name, doc in schema.items()
        if any(c["name"] == ORG_COLUMN for c in doc["table"].get("columns", []))
    )
    children: dict[str, tuple[str, str]] = {}
    for name, doc in sorted(schema.items()):
        rls = doc["table"].get("row_level_security") or {}
        if "parent" not in rls:
            continue
        parent = rls["parent"]
        if parent not in owners:
            raise ValueError(f"{name}: row_level_security parent '{parent}' has no {ORG_COLUMN} column")
        fk_col = next(
            (
                c["name"]
                for c in doc["table"].get("columns", [])
                if (c.get("foreign_key") or {}).get("table") == parent
            ),
            None,
        )
        if fk_col is None:
            raise ValueError(f"{name}: row_level_security parent '{parent}' is not referenced by a foreign key")
        children[name] = (parent, fk_col)
    return owners, children


def _shared_read(schema: dict[str, dict], table: str) -> dict | None:
    return (schema[table]["table"].get("row_level_security") or {}).get("shared_read")


def _shared_when_unowned(schema: dict[str, dict], table: str) -> bool:
    return bool((schema[table]["table"].get("row_level_security") or {}).get("shared_when_unowned"))


def _widens_read(schema: dict[str, dict], table: str) -> bool:
    return bool(_shared_read(schema, table)) or _shared_when_unowned(schema, table)


def _org_required(doc: dict) -> bool:
    """Whether the table has an ``OrgId`` column that every row fills."""
    return any(c["name"] == ORG_COLUMN and not c.get("nullable", True) for c in doc["table"].get("columns", []))


def _org_unique_key(doc: dict) -> list[str] | None:
    """The table's declared unique key over exactly ``(OrgId, <primary key>)``, in its column order."""
    tbl = doc["table"]
    wanted = {ORG_COLUMN, *tbl.get("primary_key", [])}
    keys = [
        *(tbl.get("unique_constraints") or []),
        *(c for c in tbl.get("constraints") or [] if c.get("type") == "unique"),
        *(i for i in tbl.get("indexes") or [] if i.get("unique") and not i.get("filter")),
    ]
    return next((list(k["columns"]) for k in keys if len(k["columns"]) == 2 and set(k["columns"]) == wanted), None)


# The first schema version whose create script derives the same-organization keys.
TENANT_KEYS_SINCE = (2, 11, 0)


def derives_tenant_keys(version: str) -> bool:
    """Whether the database of schema ``version`` was created with the same-organization keys."""
    return tuple(int(part) for part in version.split(".")) >= TENANT_KEYS_SINCE


def tenant_keys(schema: dict[str, dict]) -> dict[str, dict]:
    """Return a copy of ``schema`` in which no row can reference another organization's row.

    A foreign key from a table whose ``OrgId`` is required to another such table
    becomes a composite key over ``(OrgId, <column>)`` and keeps its name. The
    referenced table gets the unique key ``UQ_<table>_Org`` over
    ``(OrgId, <primary key>)`` unless it already declares one over those
    columns. A NULL reference is still not checked. References to a table whose
    unowned rows every organization shares are checked by the security policy
    instead (see :func:`render_security_policy_script`).

    Both the CREATE script and the migration differ use the result, so the
    dictionary states each reference once, as a plain column foreign key.

    Raises:
        ValueError: If a table whose ``OrgId`` may be NULL references a table
            whose ``OrgId`` is required, which no key can confine.
    """
    out = copy.deepcopy(schema)
    for name, doc in sorted(out.items()):
        tbl = doc["table"]
        has_org = any(c["name"] == ORG_COLUMN for c in tbl.get("columns", []))
        for col in tbl.get("columns", []):
            fk = col.get("foreign_key")
            if not fk or col["name"] == ORG_COLUMN:
                continue
            target = out.get(fk["table"])
            if target is None or not _org_required(target):
                continue
            if not _org_required(doc):
                if has_org:
                    raise ValueError(
                        f"{name}.{col['name']}: a table whose {ORG_COLUMN} may be NULL cannot reference "
                        f"{fk['table']}, whose rows all belong to an organization"
                    )
                continue
            key = _org_unique_key(target)
            if key is None:
                key = [ORG_COLUMN, *target["table"]["primary_key"]]
                target["table"].setdefault("unique_constraints", []).append(
                    {"name": f"UQ_{fk['table']}_Org", "columns": key}
                )
            del col["foreign_key"]
            tbl.setdefault("foreign_keys", []).append(
                {
                    "name": fk.get("constraint_name") or f"FK_{name}_{col['name']}",
                    "columns": [ORG_COLUMN if k == ORG_COLUMN else col["name"] for k in key],
                    "ref_table": fk["table"],
                    "ref_columns": key,
                }
            )
    return out


def _shared_references(schema: dict[str, dict], table: str) -> list[tuple[str, str, str]]:
    """``(column, table, primary key)`` for each reference to a table with shared unowned rows."""
    refs: list[tuple[str, str, str]] = []
    for col in schema[table]["table"].get("columns", []):
        target = (col.get("foreign_key") or {}).get("table")
        if target in schema and _shared_when_unowned(schema, target):
            refs.append((col["name"], target, schema[target]["table"]["primary_key"][0]))
    return refs


APP_ROLE = "dateaubase_app"


def _render_postgres_security_policy_script(schema: dict[str, dict]) -> str:
    """Render PostgreSQL row-level security DDL for organization-scoped tables."""
    owners, children = org_scoped_tables(schema)
    session_org = "NULLIF(current_setting('app.org_id', true), '')::integer"
    lines: list[str] = [
        "-- Row-level security: generated from schema_dictionary/tables/*.yaml",
        "",
    ]

    for table in owners:
        tbl_schema = schema[table]["table"].get("schema", "dbo")
        full_tbl = f'"{tbl_schema}"."{table}"'
        lines.append(f"ALTER TABLE {full_tbl} ENABLE ROW LEVEL SECURITY;")
        lines.append(f"ALTER TABLE {full_tbl} FORCE ROW LEVEL SECURITY;")
        own = f'"{ORG_COLUMN}" = {session_org}'
        write = " AND ".join(
            [
                own,
                *(
                    f'("{col}" IS NULL OR EXISTS (SELECT 1 FROM '
                    f'"{schema[ref]["table"].get("schema", "dbo")}"."{ref}" AS r '
                    f'WHERE r."{pk}" = "{table}"."{col}" '
                    f'AND (r."{ORG_COLUMN}" IS NULL OR r."{ORG_COLUMN}" = "{table}"."{ORG_COLUMN}")))'
                    for col, ref, pk in _shared_references(schema, table)
                ),
            ]
        )
        shared = _shared_read(schema, table)
        if shared or _shared_when_unowned(schema, table):
            if shared:
                exists_sql = " ".join(resolve_dialect(shared["exists"], "postgres").split())
                widened = f"EXISTS ({exists_sql})"
            else:
                widened = f'"{ORG_COLUMN}" IS NULL'
            lines.append(f"CREATE POLICY org_read ON {full_tbl} FOR SELECT USING ({own} OR {widened});")
            lines.append(f"CREATE POLICY org_insert ON {full_tbl} FOR INSERT WITH CHECK ({write});")
            lines.append(f"CREATE POLICY org_update ON {full_tbl} FOR UPDATE USING ({own}) WITH CHECK ({write});")
            lines.append(f"CREATE POLICY org_delete ON {full_tbl} FOR DELETE USING ({own});")
        else:
            lines.append(f"CREATE POLICY org_isolation ON {full_tbl} FOR ALL USING ({own}) WITH CHECK ({write});")
        lines.append("")

    for table, (parent, fk) in sorted(children.items()):
        tbl_schema = schema[table]["table"].get("schema", "dbo")
        parent_schema = schema[parent]["table"].get("schema", "dbo")
        full_tbl = f'"{tbl_schema}"."{table}"'
        full_parent = f'"{parent_schema}"."{parent}"'
        pk = schema[parent]["table"]["primary_key"][0]
        lines.append(f"ALTER TABLE {full_tbl} ENABLE ROW LEVEL SECURITY;")
        lines.append(f"ALTER TABLE {full_tbl} FORCE ROW LEVEL SECURITY;")
        own_check = (
            f'EXISTS (SELECT 1 FROM {full_parent} AS p '
            f'WHERE p."{pk}" = "{table}"."{fk}" AND p."{ORG_COLUMN}" = {session_org})'
        )
        if _widens_read(schema, parent):
            read_check = (
                f'EXISTS (SELECT 1 FROM {full_parent} AS p '
                f'WHERE p."{pk}" = "{table}"."{fk}")'
            )
            lines.append(f"CREATE POLICY org_read ON {full_tbl} FOR SELECT USING ({read_check});")
            lines.append(f"CREATE POLICY org_insert ON {full_tbl} FOR INSERT WITH CHECK ({own_check});")
            lines.append(
                f"CREATE POLICY org_update ON {full_tbl} FOR UPDATE "
                f"USING ({own_check}) WITH CHECK ({own_check});"
            )
            lines.append(f"CREATE POLICY org_delete ON {full_tbl} FOR DELETE USING ({own_check});")
        else:
            lines.append(
                f"CREATE POLICY org_isolation ON {full_tbl} FOR ALL "
                f"USING ({own_check}) WITH CHECK ({own_check});"
            )
        lines.append("")

    schemas = sorted({doc["table"].get("schema", "dbo") for doc in schema.values()})
    lines += [
        "-- The application connects as a login granted this role. The role neither",
        "-- owns the tables nor bypasses row-level security.",
        "DO $$",
        "BEGIN",
        f"    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN",
        f"        CREATE ROLE {APP_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS;",
        "    END IF;",
        "END",
        "$$;",
    ]
    for sch in schemas:
        lines += [
            f'GRANT USAGE ON SCHEMA "{sch}" TO {APP_ROLE};',
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{sch}" TO {APP_ROLE};',
            f'GRANT USAGE ON ALL SEQUENCES IN SCHEMA "{sch}" TO {APP_ROLE};',
        ]

    return "\n".join(lines).rstrip() + "\n"


def render_security_policy_script(schema: dict[str, dict], platform: str = "mssql") -> str:
    """Render the row-level security policy for organization-scoped tables.

    Args:
        schema: Full schema dict from ``load_schema``.
        platform: ``'mssql'`` or ``'postgres'``.

    On MSSQL, a session sees and writes only rows whose ``OrgId`` equals
    ``SESSION_CONTEXT(N'OrgId')``; an unstamped session sees nothing. Child
    tables re-apply their parent's predicate inside their own, because a
    predicate function's lookups are not themselves filtered by row-level
    security. Run after seeding: the policy filters every login, sysadmin
    included.

    Both platforms also get the role the application's login is granted: it
    reads and writes rows, and owns nothing.

    A table with ``row_level_security: {shared_read: {columns, exists}}`` is
    also readable by other sessions when ``exists`` (a subquery over the named
    columns, passed as ``@<column>``) finds a row. Writes, deletes included,
    stay with the owning organization.

    A table with ``row_level_security: {shared_when_unowned: true}`` has a
    nullable ``OrgId``: every session reads the rows without one, which only
    the seed (run before the policy) writes. A row of another table that
    references it may reference those rows or its own organization's, and no
    others; foreign keys between other organization tables are confined by
    :func:`tenant_keys`.
    """
    if platform == "postgres":
        return _render_postgres_security_policy_script(schema)
    if platform != "mssql":
        raise ValueError(f"Unsupported platform '{platform}' for security policy script.")

    owners, children = org_scoped_tables(schema)
    session_org = f"CAST(SESSION_CONTEXT(N'{ORG_COLUMN}') AS int)"
    lines: list[str] = [
        "-- Row-level security: generated from schema_dictionary/tables/*.yaml",
        "CREATE SCHEMA rls;",
        "GO",
        "",
        "CREATE FUNCTION rls.fn_org(@OrgId int)",
        "RETURNS TABLE",
        "WITH SCHEMABINDING",
        "AS RETURN",
        "    SELECT 1 AS allowed",
        f"    WHERE @OrgId = {session_org};",
        "GO",
        "",
    ]

    read_predicate: dict[str, tuple[str, list[str]]] = {}
    for table in owners:
        if _shared_when_unowned(schema, table):
            lines += [
                f"CREATE FUNCTION rls.fn_read_{table}(@{ORG_COLUMN} int)",
                "RETURNS TABLE",
                "WITH SCHEMABINDING",
                "AS RETURN",
                "    SELECT 1 AS allowed",
                f"    WHERE @{ORG_COLUMN} = {session_org}",
                f"       OR @{ORG_COLUMN} IS NULL;",
                "GO",
                "",
            ]
            read_predicate[table] = (f"rls.fn_read_{table}", [ORG_COLUMN])
            continue
        shared = _shared_read(schema, table)
        if not shared:
            continue
        cols = _column_defs_by_name(schema[table])
        params = ", ".join(f"@{c} {render_column_type(cols[c], 'mssql')}" for c in shared["columns"])
        exists_sql = " ".join(resolve_dialect(shared["exists"], "mssql").split())
        lines += [
            f"CREATE FUNCTION rls.fn_read_{table}(@{ORG_COLUMN} int, {params})",
            "RETURNS TABLE",
            "WITH SCHEMABINDING",
            "AS RETURN",
            "    SELECT 1 AS allowed",
            f"    WHERE @{ORG_COLUMN} = {session_org}",
            f"       OR EXISTS ({exists_sql});",
            "GO",
            "",
        ]
        read_predicate[table] = (f"rls.fn_read_{table}", [ORG_COLUMN, *shared["columns"]])

    def lookup(parent: str, name: str, fn: str, args: list[str]) -> list[str]:
        pk = schema[parent]["table"]["primary_key"][0]
        pk_type = render_column_type(_column_defs_by_name(schema[parent])[pk], "mssql")
        return [
            f"CREATE FUNCTION rls.{name}(@{pk} {pk_type})",
            "RETURNS TABLE",
            "WITH SCHEMABINDING",
            "AS RETURN",
            "    SELECT 1 AS allowed",
            f"    FROM dbo.[{parent}] AS p",
            f"    CROSS APPLY {fn}({', '.join(f'p.[{a}]' for a in args)})",
            f"    WHERE p.[{pk}] = @{pk};",
            "GO",
            "",
        ]

    for parent in sorted({p for p, _ in children.values()}):
        if parent in read_predicate:
            lines += lookup(parent, f"fn_{parent}", *read_predicate[parent])
            lines += lookup(parent, f"fn_{parent}_write", "rls.fn_org", [ORG_COLUMN])
        else:
            lines += lookup(parent, f"fn_{parent}", "rls.fn_org", [ORG_COLUMN])

    # A row may reference a shared table's unowned rows or its own
    # organization's, never another organization's.
    write_predicate: dict[str, str] = {}
    for table in owners:
        refs = _shared_references(schema, table)
        if not refs:
            continue
        cols = _column_defs_by_name(schema[table])
        params = ", ".join(f"@{c} {render_column_type(cols[c], 'mssql')}" for c, _, _ in refs)
        lines += [
            f"CREATE FUNCTION rls.fn_write_{table}(@{ORG_COLUMN} int, {params})",
            "RETURNS TABLE",
            "WITH SCHEMABINDING",
            "AS RETURN",
            "    SELECT 1 AS allowed",
            f"    WHERE @{ORG_COLUMN} = {session_org}",
        ]
        lines += [
            f"      AND (@{col} IS NULL OR EXISTS (SELECT 1 FROM dbo.[{ref}] AS r WHERE r.[{pk}] = @{col}"
            f" AND (r.[{ORG_COLUMN}] IS NULL OR r.[{ORG_COLUMN}] = @{ORG_COLUMN})))"
            for col, ref, pk in refs
        ]
        lines[-1] += ";"
        lines += ["GO", ""]
        args = ", ".join(f"[{a}]" for a in [ORG_COLUMN, *(c for c, _, _ in refs)])
        write_predicate[table] = f"rls.fn_write_{table}({args})"

    # (table, filter predicate, block predicate, block predicate on the old row)
    targets: list[tuple[str, str, str, str | None]] = []
    for t in owners:
        own = f"rls.fn_org([{ORG_COLUMN}])"
        write = write_predicate.get(t, own)
        if t in read_predicate:
            fn, args = read_predicate[t]
            targets.append((t, f"{fn}({', '.join(f'[{a}]' for a in args)})", write, own))
        else:
            targets.append((t, own, write, None))
    for t, (parent, fk) in sorted(children.items()):
        read = f"rls.fn_{parent}([{fk}])"
        if parent in read_predicate:
            own = f"rls.fn_{parent}_write([{fk}])"
            targets.append((t, read, own, own))
        else:
            targets.append((t, read, read, None))

    clauses: list[str] = []
    for table, read, write, old_row in targets:
        clauses += [
            f"    ADD FILTER PREDICATE {read} ON dbo.[{table}]",
            f"    ADD BLOCK PREDICATE {write} ON dbo.[{table}] AFTER INSERT",
            f"    ADD BLOCK PREDICATE {write} ON dbo.[{table}] AFTER UPDATE",
        ]
        if old_row:
            # A row read through a share must not be changed or removed: AFTER
            # UPDATE alone would let an update move it into the session's org.
            clauses += [
                f"    ADD BLOCK PREDICATE {old_row} ON dbo.[{table}] BEFORE UPDATE",
                f"    ADD BLOCK PREDICATE {old_row} ON dbo.[{table}] BEFORE DELETE",
            ]
    lines += [
        "CREATE SECURITY POLICY rls.OrgPolicy",
        ",\n".join(clauses),
        "    WITH (STATE = ON);",
        "GO",
        "",
        "-- The application connects as a database user in this role. The role reads",
        "-- and writes rows but owns nothing, so it can neither alter a table nor turn",
        "-- the security policy off.",
        f"IF DATABASE_PRINCIPAL_ID(N'{APP_ROLE}') IS NULL",
        f"    CREATE ROLE [{APP_ROLE}];",
        "GO",
    ]
    for sch in sorted({doc["table"].get("schema", "dbo") for doc in schema.values()}):
        lines.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::[{sch}] TO [{APP_ROLE}];")
    lines.append("GO")
    return "\n".join(lines) + "\n"
