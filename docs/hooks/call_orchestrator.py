import json
import os
import secrets
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

package_version = version("open-dateaubase")

# Make scripts, src, and project root importable
_project_root = Path(__file__).parent.parent.parent
_scripts_dir = _project_root / "scripts"
for _p in [str(_project_root), str(_project_root / "src"), str(_scripts_dir)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import yaml as _yaml
from generate_from_yaml import generate_all_from_yaml
from open_dateaubase.schema_dictionary import DEFAULT_TABLES_DIR, DEFAULT_VIEWS_DIR

# The docs only need the OpenAPI spec, never a real token-signing secret.
os.environ.setdefault("APP_AUTH_SECRET", secrets.token_urlsafe(48))
from api.main import app as _fastapi_app


def _read_schema_version(schema_dir: Path) -> str:
    version_yaml = schema_dir / "version.yaml"
    if version_yaml.exists():
        with version_yaml.open(encoding="utf-8") as fh:
            return str(_yaml.safe_load(fh).get("schema_version", "0.1.0"))
    return "0.1.0"


def _copy_assets(assets_dir: Path) -> None:
    erd_path = assets_dir / "erd_interactive.html"
    if not erd_path.exists():
        print(f"Warning: {erd_path} not found, skipping asset copy.")
        return
    try:
        import mkdocs_gen_files

        content = erd_path.read_text(encoding="utf-8")
        with mkdocs_gen_files.open("assets/erd_interactive.html", "w") as fh:
            fh.write(content)
        print("Copied erd_interactive.html -> assets/erd_interactive.html")
    except ImportError:
        print("Warning: mkdocs_gen_files not available, skipping asset copy.")


def _generate_openapi(api_dir: Path) -> None:
    """Export FastAPI's OpenAPI spec so MkDocs can render it."""
    api_dir.mkdir(parents=True, exist_ok=True)
    spec = _fastapi_app.openapi()
    spec_path = api_dir / "openapi.json"
    spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    print(f"Generated OpenAPI spec: {spec_path}")


def on_pre_build(config):
    """MkDocs hook: generate all docs from YAML schema before the build."""
    project_root = Path(config["config_file_path"]).parent
    docs_dir = Path(config["docs_dir"])
    output_path = docs_dir / "reference"
    assets_path = docs_dir / "assets"
    api_path = output_path / "api"

    schema_version = _read_schema_version(project_root / "schema_dictionary")

    print(f"Generating docs from YAML schema v{schema_version}...")

    with tempfile.TemporaryDirectory() as tmp_sql_dir:
        generate_all_from_yaml(
            tables_dir=DEFAULT_TABLES_DIR,
            views_dir=DEFAULT_VIEWS_DIR,
            docs_dir=output_path,
            assets_dir=assets_path,
            sql_dir=Path(tmp_sql_dir),
            platform="mssql",
            version=schema_version,
        )

    # OpenAPI spec — exported from FastAPI without a running database
    _generate_openapi(api_path)

    # Copy ERD asset into MkDocs virtual filesystem
    _copy_assets(assets_path)

    print("Documentation generation complete.")
