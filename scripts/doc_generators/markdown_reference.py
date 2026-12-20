"""Generate Markdown reference documentation from canonical YAML schema dicts."""

from __future__ import annotations

from typing import Any

from tools.schema_migrate.render import render_column_type, resolve_default, resolve_dialect


def _clean_cell(text: Any) -> str:
    """Collapse newlines and escape pipe characters for GFM table cells."""
    if text is None:
        return "-"
    s = " ".join(str(text).split())
    return s.replace("|", "\\|") if s else "-"


def generate_tables_markdown(
    schema: dict[str, dict[str, Any]],
    platform: str = "mssql",
) -> str:
    """Generate ``docs/reference/tables.md`` from canonical table YAML dicts."""
    seeded_tables = {
        name for name, doc in schema.items() if doc.get("table", {}).get("seed_data")
    }

    md = ["# Database Tables\n"]
    md.append(
        "This documentation is auto-generated from the YAML schema dictionary (`schema_dictionary/tables/`).\n"
    )
    md.append("\n## Tables\n")

    for table_name, table_doc in sorted(schema.items()):
        table = table_doc["table"]
        primary_keys: list[str] = table.get("primary_key", [])
        columns: list[dict[str, Any]] = table.get("columns", [])
        description = (table.get("description") or "").strip()

        md.append(f'\n<span id="{table_name}"></span>\n')
        md.append(f"### {table_name}\n")
        if description:
            md.append(f"{description}\n")
        for rule in table.get("no_overlap") or []:
            partition = ", ".join(f"`{c}`" for c in rule["partition_by"])
            start, end = rule["period"]
            message = " ".join(str(rule.get("message") or "").split())
            md.append(
                f"\n**No overlap** (`{rule['name']}`): rows sharing {partition} never have overlapping "
                f"periods from `{start}` up to `{end}`. {message}\n"
            )

        if columns:
            md.append("\n#### Fields\n")
            md.append(
                "| Field | SQL Type | Value Set | Required | Description | Constraints |"
            )
            md.append(
                "|-------|----------|-----------|----------|-------------|-------------|"
            )

            for col in columns:
                col_name = col["name"]
                sql_type = render_column_type(col, platform) or "-"
                if col_name in primary_keys:
                    if len(primary_keys) == 1:
                        sql_type += " **(PK)**"
                    else:
                        idx = primary_keys.index(col_name) + 1
                        sql_type += f" **(CK-{idx})**"

                fk = col.get("foreign_key")
                fk_table = fk["table"] if fk else ""
                fk_col = fk["column"] if fk else ""

                value_set = (
                    f"[{fk_table}](valuesets.md#{fk_table.lower()})"
                    if fk_table in seeded_tables
                    else "-"
                )

                required = "✓" if not col.get("nullable", True) else ""
                col_desc = " ".join((col.get("description") or "").split()).replace(
                    "|", "\\|"
                )
                desc_cell = f'<span id="{col_name}"></span>{col_desc}'

                constraints: list[str] = []
                if fk_table and fk_col:
                    constraints.append(f"FK → [{fk_table}.{fk_col}](#{fk_table})")
                if col.get("default") is not None:
                    raw_default = col["default"]
                    rendered_default = (
                        raw_default
                        if isinstance(raw_default, bool)
                        else resolve_default(
                            raw_default, col.get("logical_type", ""), platform
                        )
                    )
                    constraints.append(f"Default: `{rendered_default}`")
                constraints_str = "<br>".join(constraints) if constraints else "-"

                md.append(
                    f"| {col_name} | {sql_type} | {value_set} | {required} | {desc_cell} | {constraints_str} |"
                )

    return "\n".join(md)


def generate_value_sets_markdown(schema: dict[str, dict[str, Any]]) -> str:
    """Generate ``docs/reference/valuesets.md`` from ``seed_data`` blocks in YAML tables."""
    md = ["# Value Sets\n"]
    md.append(
        "Controlled vocabularies and seeded lookup tables defined in `schema_dictionary/tables/*.yaml`.\n"
    )

    seeded = [
        (name, doc["table"])
        for name, doc in sorted(schema.items())
        if doc.get("table", {}).get("seed_data")
    ]

    if not seeded:
        md.append("No seeded lookup tables currently appear in the schema.")
        return "\n".join(md)

    for table_name, table in seeded:
        seed_rows: list[dict[str, Any]] = table["seed_data"]
        description = (table.get("description") or "").strip()

        md.append(f'\n<span id="{table_name.lower()}"></span>\n')
        md.append(f"## {table_name}\n")
        if description:
            md.append(f"{description}\n")

        # Determine column order from table.columns, keeping only columns present in seed_data
        present_keys: set[str] = set()
        for row in seed_rows:
            present_keys.update(row.keys())
        ordered_cols = [
            c["name"] for c in table.get("columns", []) if c["name"] in present_keys
        ]
        for k in seed_rows[0]:
            if k not in ordered_cols:
                ordered_cols.append(k)

        if ordered_cols:
            md.append("\n| " + " | ".join(ordered_cols) + " |")
            md.append("|" + "|".join(["-------"] * len(ordered_cols)) + "|")
            for row in seed_rows:
                cells = [_clean_cell(row.get(col)) for col in ordered_cols]
                md.append("| " + " | ".join(cells) + " |")

    return "\n".join(md)


def generate_views_markdown(
    views: dict[str, dict[str, Any]],
    platform: str = "mssql",
) -> str:
    """Generate ``docs/reference/views.md`` from canonical view YAML dicts."""
    md = ["# Database Views\n"]
    md.append("Virtual tables defined by SQL queries.\n")

    if not views:
        md.append("No views currently appear in dictionary.")
        return "\n".join(md)

    for view_name, view_doc in sorted(views.items()):
        view = view_doc["view"]
        description = (view.get("description") or "").strip()
        view_def = resolve_dialect(view.get("view_definition") or view.get("sql"), platform)
        columns: list[dict[str, Any]] = view.get("columns", [])

        md.append(f'\n<span id="{view_name}"></span>\n')
        md.append(f"## {view_name}\n")
        if description:
            md.append(f"{description}\n")
        rule = view.get("must_stay_empty")
        if rule:
            tables = ", ".join(f"`{g['table']}`" for g in rule.get("checked_on") or [])
            message = " ".join(str(rule.get("message") or "").split())
            md.append(f"\n**Kept empty:** a write to {tables} that would add a row is rejected. {message}\n")

        md.append("\n**View Definition:**\n")
        md.append(f"```sql\n{view_def}\n```\n")

        if columns:
            md.append("\n#### Columns\n")
            md.append("| Column | SQL Type | Source Field | Description |")
            md.append("|--------|----------|--------------|-------------|")

            for col in columns:
                col_name = col["name"]
                sql_type = col.get("sql_data_type") or "-"
                source_field = col.get("source_column", col_name)
                col_desc = _clean_cell(col.get("description", ""))
                md.append(
                    f"| {col_name} | {sql_type} | `{source_field}` | {col_desc} |"
                )

    return "\n".join(md)
