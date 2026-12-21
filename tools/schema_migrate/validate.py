"""Schema validator: checks referential integrity and type constraints."""

import re

from .render import LOGICAL_TYPE_MAP, resolve_dialect

ALLOWED_LOGICAL_TYPES: frozenset[str] = frozenset(LOGICAL_TYPE_MAP["mssql"])
_REQUIRED_DIALECTS: tuple[str, ...] = ("mssql", "postgres")


def _validate_dialect_expr(value: object, label: str, errors: list[str]) -> None:
    """Validate a per-dialect expression mapping when provided as a dict."""
    if not isinstance(value, dict):
        return
    for dialect in _REQUIRED_DIALECTS:
        expr = value.get(dialect)
        if not isinstance(expr, str) or not expr.strip():
            errors.append(
                f"{label}: dialect map is missing non-empty '{dialect}' expression."
            )


def _is_tenant_scoped(
    columns: list[str],
    col_by_name: dict[str, dict],
    table_columns: dict[str, set[str]],
    filter_expr: str = "",
) -> bool:
    """Return True if a unique key on an OrgId table is scoped to one organization.

    Passes when ``OrgId`` is in ``columns`` or at least one key column is a
    guaranteed-non-null FK to another table that owns an ``OrgId`` column.
    """
    if "OrgId" in columns:
        return True

    for col_name in columns:
        col_def = col_by_name.get(col_name)
        if not col_def:
            continue
        fk = col_def.get("foreign_key")
        if not fk:
            continue
        ref_table = fk.get("table")
        if "OrgId" not in table_columns.get(ref_table, set()):
            continue
        if col_def.get("nullable", True) is False:
            return True
        if filter_expr and re.search(
            rf"(?:\[{re.escape(col_name)}\]|\b{re.escape(col_name)}\b)\s+IS\s+NOT\s+NULL",
            filter_expr,
            re.IGNORECASE,
        ):
            return True

    return False


def validate_views(views: dict[str, dict]) -> list[str]:
    """Validate a loaded views dict and return a list of error strings.

    Checks performed:
    1. Each view has a non-empty ``view_definition``.
    2. Each column entry has a ``name`` and ``sql_data_type``.
    3. A ``must_stay_empty`` rule has a message and checks tables on known
       events, matching on columns of the view; a guard's ``lock`` holds
       PostgreSQL statements for a guard that sees rows written.

    Args:
        views: Views dict returned by :func:`~tools.schema_migrate.loader.load_views`.

    Returns:
        List of human-readable error strings; empty if all views are valid.
    """
    errors: list[str] = []

    for view_name, data in views.items():
        v = data.get("view", {})

        raw_def = v.get("view_definition") if v.get("view_definition") is not None else v.get("sql")
        if isinstance(raw_def, dict):
            _validate_dialect_expr(raw_def, f"{view_name}.view_definition", errors)
        elif not isinstance(raw_def, str) or not raw_def.strip():
            errors.append(f"{view_name}: view_definition is missing or empty.")

        for col in v.get("columns", []) or []:
            col_name = col.get("name", "<unnamed>")
            if not col.get("name"):
                errors.append(f"{view_name}: a column entry is missing 'name'.")
            if not col.get("sql_data_type"):
                errors.append(
                    f"{view_name}.{col_name}: sql_data_type is required for view columns."
                )

        rule = v.get("must_stay_empty")
        if rule is not None:
            errors += _validate_rule(view_name, rule, {c.get("name") for c in v.get("columns", []) or []})

    return errors


_RULE_EVENTS = ("insert", "update", "delete")


def _validate_rule(view_name: str, rule: dict, view_columns: set[str]) -> list[str]:
    """Errors in a view's ``must_stay_empty`` rule."""
    errors: list[str] = []
    where = f"{view_name}.must_stay_empty"
    if not str(rule.get("message") or "").strip():
        errors.append(f"{where}: message is required.")
    guards = rule.get("checked_on") or []
    if not guards:
        errors.append(f"{where}: checked_on must name at least one table.")
    for guard in guards:
        table = guard.get("table") or "<unnamed>"
        events = guard.get("events") or []
        if not guard.get("table"):
            errors.append(f"{where}: a checked_on entry is missing 'table'.")
        if not events or any(e not in _RULE_EVENTS for e in events):
            errors.append(f"{where}.{table}: 'events' must list events among {', '.join(_RULE_EVENTS)}.")
        elif list(events) != [e for e in _RULE_EVENTS if e in events]:
            errors.append(f"{where}.{table}: 'events' must list its events in the order {', '.join(_RULE_EVENTS)}.")
        match = guard.get("match") or []
        if not match:
            errors.append(f"{where}.{table}: 'match' must name at least one column.")
        errors += [
            f"{where}.{table}: match column '{col}' is not a column of the view."
            for col in match
            if col not in view_columns
        ]
        lock = guard.get("lock")
        if lock is not None:
            if not isinstance(lock, dict) or set(lock) != {"postgres"} or not str(lock["postgres"] or "").strip():
                errors.append(f"{where}.{table}: 'lock' must map postgres to the statements locking what the check reads.")
            if events == ["delete"]:
                errors.append(f"{where}.{table}: 'lock' runs for rows a write brings in, so it needs an insert or update event.")
    return errors


def _validate_no_overlap(table_name: str, tbl: dict) -> list[str]:
    """Errors in a table's ``no_overlap`` rules."""
    errors: list[str] = []
    columns = {c["name"]: c for c in tbl.get("columns", []) or [] if "name" in c}
    for rule in tbl.get("no_overlap", []) or []:
        where = f"{table_name}.no_overlap.{rule.get('name') or '<unnamed>'}"
        if not str(rule.get("name") or "").strip():
            errors.append(f"{where}: name is required.")
        if not str(rule.get("message") or "").strip():
            errors.append(f"{where}: message is required.")
        if not tbl.get("primary_key"):
            errors.append(f"{where}: the table needs a primary key to tell a row from the others.")
        partition = rule.get("partition_by") or []
        if not partition:
            errors.append(f"{where}: 'partition_by' must name at least one column.")
        period = rule.get("period") or []
        if len(period) != 2:
            errors.append(f"{where}: 'period' must name a start and an end column.")
            period = []
        for col_name in partition:
            col = columns.get(col_name)
            if col is None:
                errors.append(f"{where}: '{col_name}' is not a column of the table.")
            elif col.get("nullable", True):
                errors.append(f"{where}: partition column '{col_name}' must be NOT NULL.")
        for i, col_name in enumerate(period):
            col = columns.get(col_name)
            if col is None:
                errors.append(f"{where}: '{col_name}' is not a column of the table.")
                continue
            if col.get("logical_type") not in ("timestamp", "timestamptz"):
                errors.append(f"{where}: period column '{col_name}' must be a timestamp.")
            if i == 0 and col.get("nullable", True):
                errors.append(f"{where}: period start '{col_name}' must be NOT NULL.")
        if len({columns.get(c, {}).get("logical_type") for c in period}) > 1:
            errors.append(f"{where}: both period columns must have the same type.")
    return errors


def validate_schema(schema: dict[str, dict]) -> list[str]:
    """Validate a loaded schema dict and return a list of error strings.

    An empty list means the schema is valid.

    Checks performed:
    1. All FK table references point to a table that exists in the schema.
    2. All FK column references exist in the referenced table.
    3. All ``primary_key`` columns exist in the table's ``columns`` list.
    4. All index columns exist in the table's ``columns`` list.
    5. ``identity: true`` only on ``integer`` or ``biginteger`` columns.
    6. ``max_length`` present when ``logical_type`` is ``string``.
    7. ``precision`` and ``scale`` present when ``logical_type`` is ``decimal``.
    8. Every unique constraint and unique index on an ``OrgId`` table is
       tenant-scoped (contains ``OrgId`` or a non-null FK to an ``OrgId`` table).

    Args:
        schema: Schema dict returned by :func:`~tools.schema_migrate.loader.load_schema`.

    Returns:
        List of human-readable error strings; empty if the schema is fully valid.
    """
    errors: list[str] = []

    # Build a lookup: table_name -> set of column names
    table_columns: dict[str, set[str]] = {}
    for table_name, data in schema.items():
        cols = data.get("table", {}).get("columns", []) or []
        table_columns[table_name] = {col["name"] for col in cols}

    for table_name, data in schema.items():
        tbl = data.get("table", {})
        columns: list[dict] = tbl.get("columns", []) or []
        col_names = table_columns[table_name]

        # ── Per-column checks ────────────────────────────────────────────────
        for col in columns:
            col_name = col.get("name", "<unnamed>")
            logical_type = col.get("logical_type", "")

            if logical_type not in ALLOWED_LOGICAL_TYPES:
                errors.append(
                    f"{table_name}.{col_name}: unknown logical_type '{logical_type}'. "
                    f"Allowed: {', '.join(sorted(ALLOWED_LOGICAL_TYPES))}."
                )

            if "computed" in col:
                _validate_dialect_expr(col.get("computed"), f"{table_name}.{col_name}.computed", errors)

            # Check 5: identity only on integer/biginteger
            if col.get("identity") and logical_type not in ("integer", "biginteger"):
                errors.append(
                    f"{table_name}.{col_name}: identity: true is only valid "
                    f"on integer or biginteger columns (found '{logical_type}')."
                )

            # Check 6: max_length required for string
            if logical_type == "string" and col.get("max_length") is None:
                errors.append(
                    f"{table_name}.{col_name}: max_length is required when "
                    f"logical_type is 'string'."
                )

            # Check 7: precision and scale required for decimal
            if logical_type == "decimal":
                if col.get("precision") is None:
                    errors.append(
                        f"{table_name}.{col_name}: precision is required when "
                        f"logical_type is 'decimal'."
                    )
                if col.get("scale") is None:
                    errors.append(
                        f"{table_name}.{col_name}: scale is required when "
                        f"logical_type is 'decimal'."
                    )

            # Check 8: timestamp columns must not use local/non-standard defaults
            if logical_type in ("timestamp", "timestamptz") and col.get("default") is not None:
                default_norm = str(col["default"]).strip().upper().rstrip("()")
                if default_norm in ("CURRENT_TIMESTAMP", "GETDATE", "GETUTCDATE"):
                    errors.append(
                        f"{table_name}.{col_name}: timestamp default '{col['default']}' "
                        "is disallowed; use 'SYSUTCDATETIME()'."
                    )

            # Check 1 & 2: FK table and column references
            fk = col.get("foreign_key")
            if fk:
                ref_table = fk.get("table")
                ref_col = fk.get("column")

                if ref_table not in schema:
                    errors.append(
                        f"{table_name}.{col_name}: FK references table "
                        f"'{ref_table}' which does not exist in the schema."
                    )
                elif ref_col not in table_columns.get(ref_table, set()):
                    errors.append(
                        f"{table_name}.{col_name}: FK references column "
                        f"'{ref_col}' in table '{ref_table}' which does not exist."
                    )

        for fk in tbl.get("foreign_keys", []) or []:
            fk_name = fk.get("name", "<unnamed>")
            for fk_col in fk.get("columns", []):
                if fk_col not in col_names:
                    errors.append(
                        f"{table_name}: foreign key '{fk_name}' references column "
                        f"'{fk_col}' which does not exist in the table's columns list."
                    )
            ref_table = fk.get("ref_table")
            if ref_table not in schema:
                errors.append(
                    f"{table_name}: foreign key '{fk_name}' references table "
                    f"'{ref_table}' which does not exist in the schema."
                )
            else:
                for ref_col in fk.get("ref_columns", []):
                    if ref_col not in table_columns.get(ref_table, set()):
                        errors.append(
                            f"{table_name}: foreign key '{fk_name}' references column "
                            f"'{ref_col}' in table '{ref_table}' which does not exist."
                        )

        # ── Check 3: primary_key columns exist ───────────────────────────────
        primary_key: list[str] = tbl.get("primary_key", []) or []
        for pk_col in primary_key:
            if pk_col not in col_names:
                errors.append(
                    f"{table_name}: primary_key column '{pk_col}' does not "
                    f"exist in the table's columns list."
                )

        # ── Check 4: index columns exist ─────────────────────────────────────
        for idx in tbl.get("indexes", []) or []:
            idx_name = idx.get("name", "<unnamed>")
            if "filter" in idx:
                _validate_dialect_expr(idx.get("filter"), f"{table_name}.index.{idx_name}.filter", errors)
            for idx_col in idx.get("columns", []):
                if idx_col not in col_names:
                    errors.append(
                        f"{table_name}: index '{idx_name}' references column "
                        f"'{idx_col}' which does not exist in the table's columns list."
                    )

        errors += _validate_no_overlap(table_name, tbl)

        for ck in tbl.get("check_constraints", []) or []:
            ck_name = ck.get("name", "<unnamed>")
            _validate_dialect_expr(ck.get("expression"), f"{table_name}.check.{ck_name}", errors)

        rls = tbl.get("row_level_security") or {}
        shared_read = rls.get("shared_read")
        if isinstance(shared_read, dict) and "exists" in shared_read:
            _validate_dialect_expr(shared_read.get("exists"), f"{table_name}.rls.shared_read.exists", errors)
        org_col = next((c for c in columns if c.get("name") == "OrgId"), None)
        shared_unowned = bool(rls.get("shared_when_unowned"))
        if shared_unowned and shared_read:
            errors.append(f"{table_name}: row_level_security cannot combine shared_read and shared_when_unowned.")
        if org_col is not None and bool(org_col.get("nullable")) != shared_unowned:
            errors.append(
                f"{table_name}: a nullable OrgId and row_level_security.shared_when_unowned go together; "
                f"rows without an organization are read by every organization."
            )

        # ── Check 4: unique_constraint columns exist ─────────────────────────
        for uq in tbl.get("unique_constraints", []) or []:
            uq_name = uq.get("name", "<unnamed>")
            for uq_col in uq.get("columns", []):
                if uq_col not in col_names:
                    errors.append(
                        f"{table_name}: unique_constraint '{uq_name}' references "
                        f"column '{uq_col}' which does not exist in the table's columns list."
                    )

        # ── Check 8: tenant-scoped uniqueness on OrgId tables ────────────────
        if "OrgId" in col_names:
            col_by_name = {c["name"]: c for c in columns if "name" in c}
            pk_set = set(primary_key)
            unique_entries = [
                *(tbl.get("unique_constraints", []) or []),
                *[c for c in (tbl.get("constraints", []) or []) if c.get("type") == "unique"],
            ]
            for uq in unique_entries:
                uq_name = uq.get("name", "<unnamed>")
                uq_cols = uq.get("columns", []) or []
                if pk_set and pk_set.issubset(uq_cols):
                    continue
                if not _is_tenant_scoped(uq_cols, col_by_name, table_columns):
                    errors.append(
                        f"{table_name}: unique constraint '{uq_name}' must include 'OrgId' "
                        f"(or a guaranteed non-null FK to an OrgId table)."
                    )

            for idx in tbl.get("indexes", []) or []:
                if not idx.get("unique"):
                    continue
                idx_name = idx.get("name", "<unnamed>")
                idx_cols = idx.get("columns", []) or []
                if pk_set and pk_set.issubset(idx_cols):
                    continue
                filter_expr = resolve_dialect(idx.get("filter"), "mssql")
                if not _is_tenant_scoped(idx_cols, col_by_name, table_columns, filter_expr):
                    errors.append(
                        f"{table_name}: unique index '{idx_name}' must include 'OrgId' "
                        f"(or a guaranteed non-null FK to an OrgId table)."
                    )

    return errors
