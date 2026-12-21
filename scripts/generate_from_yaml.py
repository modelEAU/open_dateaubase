#!/usr/bin/env python3
"""
Generate all documentation, API base schemas, and SQL artifacts from the YAML schema dictionary.

Usage:
    python scripts/generate_from_yaml.py <tables_dir> <views_dir> <docs_dir> <assets_dir> <sql_dir> [platform] [version] [schemas_output]

Example:
    python scripts/generate_from_yaml.py \\
        schema_dictionary/tables \\
        schema_dictionary/views \\
        docs/reference \\
        docs/assets \\
        sql_generation_scripts \\
        mssql \\
        0.2.0
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

# Add project root, src, and scripts dirs to path for local execution
project_root = Path(__file__).parent.parent
scripts_dir = Path(__file__).parent
for _p in (str(project_root), str(project_root / "src"), str(scripts_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from doc_generators.api_schemas import generate_api_schemas
from doc_generators.erd import (
    generate_erd_data,
    generate_erd_html,
    generate_erd_markdown,
    load_erd_groups,
)
from doc_generators.markdown_reference import (
    generate_tables_markdown,
    generate_value_sets_markdown,
    generate_views_markdown,
)
from open_dateaubase.schema_dictionary import load_schema, load_views
from tools.ontology_query import build_parameter_has_unit_inserts
from tools.schema_migrate.render import (
    render_create_script_with_views,
    render_security_policy_script,
    render_seed_script,
)


def generate_all_from_yaml(
    tables_dir: Path,
    views_dir: Path,
    docs_dir: Path,
    assets_dir: Path,
    sql_dir: Path,
    platform: str = "mssql",
    version: str = "0.1.0",
    schemas_output: Path | None = None,
) -> None:
    """Orchestrate generation of all documentation, schemas, and SQL artifacts from YAML.

    Steps performed:
    1. Load canonical YAML schema and view definitions via ``open_dateaubase.schema_dictionary``.
    2. Write ``docs_dir/tables.md`` via ``generate_tables_markdown``.
    3. Write ``docs_dir/views.md`` via ``generate_views_markdown``.
    4. Write ``docs_dir/valuesets.md`` via ``generate_value_sets_markdown``.
    5. Write ``assets_dir/erd_interactive.html`` and ``docs_dir/erd.md``.
    6. Write ``sql_dir/v{version}_create_{platform}.sql`` (with SchemaVersion stamp).
    7. Write ``sql_dir/v{version}_seed_{platform}.sql`` (plus ``ParameterHasUnit`` rows).
    8. Write ``sql_dir/v{version}_security_{platform}.sql`` (MSSQL only).
    9. Optionally write ``schemas_output`` (e.g. ``api/v1/schemas/_generated.py``).
    """
    tables_dir = Path(tables_dir)
    views_dir = Path(views_dir)
    docs_dir = Path(docs_dir)
    assets_dir = Path(assets_dir)
    sql_dir = Path(sql_dir)

    docs_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)
    sql_dir.mkdir(parents=True, exist_ok=True)

    schema = load_schema(tables_dir)
    views = load_views(views_dir)

    # Step 1: tables.md
    tables_md = generate_tables_markdown(schema, platform=platform)
    tables_path = docs_dir / "tables.md"
    tables_path.write_text(tables_md, encoding="utf-8")
    print(f"Generated tables documentation: {tables_path}")

    # Step 2: views.md
    views_md = generate_views_markdown(views, platform=platform)
    views_path = docs_dir / "views.md"
    views_path.write_text(views_md, encoding="utf-8")
    print(f"Generated views documentation: {views_path}")

    # Step 3: valuesets.md (from seed_data blocks in YAML tables)
    valuesets_md = generate_value_sets_markdown(schema)
    valuesets_path = docs_dir / "valuesets.md"
    valuesets_path.write_text(valuesets_md, encoding="utf-8")
    print(f"Generated value sets documentation: {valuesets_path}")

    # Step 4: interactive ERD HTML
    groups_yaml = tables_dir.parent / "erd_groups.yaml"
    groups_config = load_erd_groups(groups_yaml)
    erd_data = generate_erd_data(schema, views, groups_config, platform=platform)
    erd_html_path = assets_dir / "erd_interactive.html"
    generate_erd_html(erd_data, erd_html_path, library="jointjs", groups_config=groups_config)
    print(f"Generated interactive ERD: {erd_html_path}")

    # Step 5: erd.md
    erd_md = generate_erd_markdown(schema, views, erd_data)
    erd_md_path = docs_dir / "erd.md"
    erd_md_path.write_text(erd_md, encoding="utf-8")
    print(f"Generated ERD documentation page: {erd_md_path}")

    # Step 6: SQL CREATE script
    sql_script = render_create_script_with_views(schema, views, version, platform)
    sql_path = sql_dir / f"v{version}_create_{platform}.sql"
    sql_path.write_text(sql_script, encoding="utf-8")
    print(f"Generated SQL CREATE script: {sql_path}")

    # Append SchemaVersion stamp so the health endpoint reports the correct version.
    version_yaml_path = tables_dir.parent / "version.yaml"
    if version_yaml_path.exists():
        with version_yaml_path.open(encoding="utf-8") as fh:
            ver_meta = yaml.safe_load(fh)
        description = (ver_meta.get("description") or "").strip().replace("'", "''")
        with sql_path.open("a", encoding="utf-8") as fh:
            if platform == "mssql":
                fh.write(
                    f"\nGO\n"
                    f"-- Schema version stamp (from schema_dictionary/version.yaml)\n"
                    f"INSERT INTO [dbo].[SchemaVersion] ([Version], [Description])\n"
                    f"VALUES (N'{version}', N'{description}');\n"
                )
            else:
                fh.write(
                    f"\n-- Schema version stamp (from schema_dictionary/version.yaml)\n"
                    f'INSERT INTO "dbo"."SchemaVersion" ("Version", "Description")\n'
                    f"VALUES ('{version}', '{description}');\n"
                )

    # Step 7: SQL seed script
    seed_script = render_seed_script(schema, version, platform)
    seed_path = sql_dir / f"v{version}_seed_{platform}.sql"
    seed_path.write_text(seed_script, encoding="utf-8")
    print(f"Generated SQL seed script: {seed_path}")

    # Step 8: Append ParameterHasUnit rows (QUDT + manual_units)
    phu_sql = build_parameter_has_unit_inserts(schema, platform)
    if phu_sql:
        with seed_path.open("a", encoding="utf-8") as f:
            f.write("\n" + phu_sql)
        print("Appended ParameterHasUnit rows to seed script")

    # Step 9: row-level security policy (loaded after all seeds)
    if platform in ("mssql", "postgres"):
        security_path = sql_dir / f"v{version}_security_{platform}.sql"
        security_path.write_text(
            render_security_policy_script(schema, platform=platform),
            encoding="utf-8",
        )
        print(f"Generated SQL security script: {security_path}")

    # Step 10: Pydantic API base schemas
    if schemas_output is not None:
        generated_path = generate_api_schemas(schema, schemas_output)
        print(f"Generated API base schemas: {generated_path}")


def main() -> None:
    """CLI entry point."""
    if len(sys.argv) < 6:
        print(
            "Usage: python generate_from_yaml.py "
            "<tables_dir> <views_dir> <docs_dir> <assets_dir> <sql_dir> "
            "[platform] [version] [schemas_output]"
        )
        print(
            "Example: python scripts/generate_from_yaml.py "
            "schema_dictionary/tables schema_dictionary/views "
            "docs/reference docs/assets sql_generation_scripts "
            "mssql 0.1.0"
        )
        sys.exit(1)

    tables_dir = Path(sys.argv[1])
    views_dir = Path(sys.argv[2])
    docs_dir = Path(sys.argv[3])
    assets_dir = Path(sys.argv[4])
    sql_dir = Path(sys.argv[5])
    platform = sys.argv[6] if len(sys.argv) > 6 else "mssql"
    version = sys.argv[7] if len(sys.argv) > 7 else "0.1.0"
    schemas_output = (
        Path(sys.argv[8])
        if len(sys.argv) > 8
        else project_root / "api" / "v1" / "schemas" / "_generated.py"
    )

    generate_all_from_yaml(
        tables_dir=tables_dir,
        views_dir=views_dir,
        docs_dir=docs_dir,
        assets_dir=assets_dir,
        sql_dir=sql_dir,
        platform=platform,
        version=version,
        schemas_output=schemas_output,
    )


if __name__ == "__main__":
    main()
