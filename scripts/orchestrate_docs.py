#!/usr/bin/env python3
"""
Documentation generation orchestrator.

Generates all documentation, API base schemas, and SQL artifacts from the YAML schema dictionary.

Usage:
    python scripts/orchestrate_docs.py <docs_dir> <sql_dir> <assets_dir> [platform]
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

# Add project root, src, and scripts to path
project_root = Path(__file__).parent.parent
scripts_dir = Path(__file__).parent
for _p in (str(project_root), str(project_root / "src"), str(scripts_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from generate_from_yaml import generate_all_from_yaml
from open_dateaubase.schema_dictionary import DEFAULT_TABLES_DIR, DEFAULT_VIEWS_DIR


def copy_generated_assets(assets_dir: Path) -> None:
    """Copy generated HTML assets to be served by MkDocs."""
    generated_files = ["erd_interactive.html"]
    print(f"Checking for assets in {assets_dir.absolute()}")
    for filename in generated_files:
        source_path = assets_dir / filename
        if source_path.exists():
            target_path = f"assets/{filename}"
            print(f"Copying {filename} -> {target_path}")
            try:
                import mkdocs_gen_files

                content = source_path.read_text(encoding="utf-8")
                with mkdocs_gen_files.open(target_path, "w") as f:
                    f.write(content)
            except ImportError:
                print("Warning: mkdocs_gen_files not available")
            except Exception as e:
                print(f"Error copying {filename}: {e}")
        else:
            print(f"Warning: Expected asset {filename} not found in {assets_dir}")


def _read_schema_version(schema_dir: Path) -> str:
    version_yaml = schema_dir / "version.yaml"
    if version_yaml.exists():
        with version_yaml.open(encoding="utf-8") as fh:
            return str(yaml.safe_load(fh).get("schema_version", "0.1.0"))
    return "0.1.0"


def main() -> None:
    if len(sys.argv) < 4:
        print("Usage: python orchestrate_docs.py <docs_dir> <sql_dir> <assets_dir> [platform]")
        sys.exit(1)

    docs_dir = Path(sys.argv[1])
    sql_dir = Path(sys.argv[2])
    assets_dir = Path(sys.argv[3])
    platform = sys.argv[4] if len(sys.argv) > 4 else "mssql"

    docs_dir.mkdir(parents=True, exist_ok=True)
    sql_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    schema_version = _read_schema_version(project_root / "schema_dictionary")
    schemas_output = project_root / "api" / "v1" / "schemas" / "_generated.py"

    print(f"Schema version: {schema_version}")
    print(f"Platform: {platform}")

    print("\n=== Generating from YAML Schema ===")
    generate_all_from_yaml(
        tables_dir=DEFAULT_TABLES_DIR,
        views_dir=DEFAULT_VIEWS_DIR,
        docs_dir=docs_dir,
        assets_dir=assets_dir,
        sql_dir=sql_dir,
        platform=platform,
        version=schema_version,
        schemas_output=schemas_output,
    )

    print("\n=== Copying Assets ===")
    copy_generated_assets(assets_dir)

    print("\n=== Documentation Generation Complete ===")


if __name__ == "__main__":
    main()
