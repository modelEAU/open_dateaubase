"""CI tests for schema dictionary integrity.

These tests run without a database and validate:
1. All YAML table definitions pass the schema validator (no broken FK references).
2. Every forward migration has a corresponding rollback script.
3. The schema_dictionary version.yaml version matches the latest migration target.
"""

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).parent.parent.parent
TABLES_DIR = REPO_ROOT / "schema_dictionary" / "tables"
VERSION_YAML = REPO_ROOT / "schema_dictionary" / "version.yaml"
MIGRATIONS_DIR = REPO_ROOT / "migrations"


# ---------------------------------------------------------------------------
# Test 1: All YAML definitions are structurally valid
# ---------------------------------------------------------------------------


def test_yaml_schema_validates_cleanly() -> None:
    """Load every table YAML and run the schema validator — must return no errors."""
    from tools.schema_migrate.loader import load_schema
    from tools.schema_migrate.validate import validate_schema

    schema = load_schema(TABLES_DIR)
    errors = validate_schema(schema)
    assert errors == [], "\n".join(errors)


def test_all_yaml_files_have_format_version() -> None:
    """Every .yaml file in tables/ must declare _format_version."""
    for yaml_file in TABLES_DIR.glob("*.yaml"):
        with yaml_file.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        assert "_format_version" in data, f"{yaml_file.name} missing _format_version"


def test_yaml_table_name_matches_filename() -> None:
    """table.name in each YAML file must match the filename stem."""
    for yaml_file in TABLES_DIR.glob("*.yaml"):
        with yaml_file.open(encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
        table_name = data.get("table", {}).get("name")
        assert table_name == yaml_file.stem, (
            f"{yaml_file.name}: table.name '{table_name}' does not match filename stem '{yaml_file.stem}'"
        )


# ---------------------------------------------------------------------------
# Test 2: Every forward migration has a rollback
# ---------------------------------------------------------------------------


def _forward_migrations() -> list[Path]:
    """Return all forward migration SQL files (exclude rollbacks and create scripts)."""
    if not MIGRATIONS_DIR.exists():
        return []
    return [f for f in MIGRATIONS_DIR.glob("v*_to_v*.sql") if "_rollback" not in f.name]


def test_every_migration_has_a_rollback() -> None:
    """For each v{from}_to_v{to}_{platform}.sql, a rollback counterpart must exist."""
    forward = _forward_migrations()
    if not forward:
        pytest.skip("No migration scripts found — skipping rollback check.")

    missing = []
    for fwd in forward:
        # e.g. v1.0.0_to_v1.0.1_mssql.sql  → v1.0.0_to_v1.0.1_mssql_rollback.sql
        rollback_name = fwd.stem + "_rollback" + fwd.suffix
        rollback_path = fwd.parent / rollback_name
        if not rollback_path.exists():
            missing.append(fwd.name)

    assert missing == [], "Migrations missing a rollback script:\n" + "\n".join(missing)


def test_migration_files_have_header_comment() -> None:
    """Every migration SQL file must start with a -- Migration: header comment."""
    all_sql = list(MIGRATIONS_DIR.glob("*.sql")) if MIGRATIONS_DIR.exists() else []
    if not all_sql:
        pytest.skip("No migration SQL files found.")

    for sql_file in all_sql:
        content = sql_file.read_text(encoding="utf-8")
        assert content.startswith("--"), (
            f"{sql_file.name} does not start with a comment header"
        )


# ---------------------------------------------------------------------------
# Test 3: version.yaml version matches the latest migration target
# ---------------------------------------------------------------------------


def _latest_migration_target_version() -> str | None:
    """Return the highest version found in migration filenames or init.sql references, or None."""
    versions: list[tuple[int, ...]] = []

    # 1) Forward migrations: v{from}_to_v{to}_{platform}.sql
    forward = _forward_migrations()
    for f in forward:
        parts = f.stem.split("_to_v")
        if len(parts) == 2:
            to_part = parts[1].split("_")[0]  # strip platform suffix
            try:
                versions.append(tuple(int(x) for x in to_part.split(".")))
            except ValueError:
                pass

    # 2) Direct version scripts referenced in sql/init.sql (e.g. v4.0.0_signal_interface.sql)
    init_sql = REPO_ROOT / "sql" / "init.sql"
    if init_sql.exists():
        import re

        for line in init_sql.read_text(encoding="utf-8").splitlines():
            m = re.search(r":r\s+/migrations/v(\d+\.\d+\.\d+)", line)
            if m:
                try:
                    versions.append(tuple(int(x) for x in m.group(1).split(".")))
                except ValueError:
                    pass

    if not versions:
        return None
    return ".".join(str(x) for x in max(versions))


def test_version_description_fits_schemaversion_column() -> None:
    """version.yaml description must fit SchemaVersion.Description, or db-init's
    INSERT truncates and fails (Msg 2628). Guards against discovering this only
    in docker."""
    desc = (yaml.safe_load(VERSION_YAML.read_text(encoding="utf-8")).get("description") or "").strip()
    sv = yaml.safe_load((TABLES_DIR / "SchemaVersion.yaml").read_text(encoding="utf-8"))
    max_len = next(
        c["max_length"] for c in sv["table"]["columns"] if c["name"] == "Description"
    )
    assert len(desc) <= max_len, (
        f"version.yaml description is {len(desc)} chars but SchemaVersion."
        f"Description holds {max_len}. Shorten it or the stamp INSERT truncates."
    )


def test_version_yaml_matches_latest_migration_target() -> None:
    """schema_dictionary/version.yaml schema_version should equal the highest migration target."""
    latest = _latest_migration_target_version()
    if latest is None:
        pytest.skip("No migration scripts found — skipping version check.")

    with VERSION_YAML.open(encoding="utf-8") as fh:
        version_data = yaml.safe_load(fh)

    current = str(version_data.get("schema_version", ""))
    assert current == latest, (
        f"version.yaml declares schema_version '{current}' but latest migration target is '{latest}'. "
        "Update schema_dictionary/version.yaml to match."
    )


# ---------------------------------------------------------------------------
# Test 4: Retired legacy artifacts & single canonical YAML source guards
# ---------------------------------------------------------------------------


def test_retired_legacy_artifacts_removed() -> None:
    """dictionary.json, data_model/, scripts/legacy/, and value_set: must stay retired."""
    import re

    assert not (REPO_ROOT / "src" / "open_dateaubase" / "dictionary.json").exists()
    assert not (REPO_ROOT / "src" / "open_dateaubase" / "data_model").exists()
    assert not (REPO_ROOT / "scripts" / "legacy").exists()

    from open_dateaubase.schema_dictionary import load_schema

    schema = load_schema(TABLES_DIR)
    for table_name, doc in schema.items():
        for col in doc["table"].get("columns", []):
            assert "value_set" not in col, (
                f"{table_name}.{col['name']} still uses retired 'value_set:'"
            )

    legacy_pattern = re.compile(
        r"(dictionary\.json|\bscripts\.legacy\b|\bfrom\s+legacy\b|\bimport\s+legacy\b|\bopen_dateaubase\.data_model\b)"
    )
    active_dirs = ("src", "scripts", "docs/hooks", "api", "app", "tools")
    offenders: list[str] = []
    for rel_dir in active_dirs:
        base = REPO_ROOT / rel_dir
        if not base.exists():
            continue
        for py_file in sorted(base.rglob("*.py")):
            text = py_file.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if legacy_pattern.search(line):
                    offenders.append(f"{py_file.relative_to(REPO_ROOT)}:{lineno}: {line.strip()}")

    assert offenders == [], "Legacy references found in active code:\n" + "\n".join(offenders)


def test_logical_to_form_covers_all_yaml_types() -> None:
    """schema_registry._LOGICAL_TO_FORM must explicitly map every logical_type in YAML."""
    from app.components.schema_registry import _LOGICAL_TO_FORM
    from open_dateaubase.schema_dictionary import load_schema

    schema = load_schema(TABLES_DIR)
    used_types = {
        col.get("logical_type")
        for doc in schema.values()
        for col in doc["table"].get("columns", [])
        if col.get("logical_type")
    }
    missing = sorted(used_types - set(_LOGICAL_TO_FORM))
    assert missing == [], f"logical_type(s) missing from _LOGICAL_TO_FORM: {missing}"


def test_form_specs_has_no_duplicate_keys() -> None:
    """FORM_FIELD_BUILDERS dict literal in app/components/form_specs.py has no duplicate keys."""
    import ast

    form_specs_path = REPO_ROOT / "app" / "components" / "form_specs.py"
    tree = ast.parse(form_specs_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if node.target.id == "FORM_FIELD_BUILDERS" and isinstance(node.value, ast.Dict):
                keys = [
                    k.value
                    for k in node.value.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                ]
                dups = sorted({k for k in keys if keys.count(k) > 1})
                assert dups == [], f"Duplicate keys in FORM_FIELD_BUILDERS: {dups}"
                return
    raise AssertionError("FORM_FIELD_BUILDERS dict literal not found in form_specs.py")


def test_timestamp_defaults_use_sysutcdatetime() -> None:
    """All timestamp columns with defaults must use SYSUTCDATETIME(), never CURRENT_TIMESTAMP/GETDATE()/GETUTCDATE()."""
    from tools.schema_migrate.loader import load_schema

    forbidden = {"CURRENT_TIMESTAMP", "GETDATE", "GETUTCDATE"}
    schema = load_schema(TABLES_DIR)
    offenders: list[str] = []
    for table_name, doc in schema.items():
        for col in doc.get("table", {}).get("columns", []) or []:
            if col.get("logical_type") in ("timestamp", "timestamptz") and col.get("default") is not None:
                norm = str(col["default"]).strip().upper().rstrip("()")
                if norm in forbidden:
                    offenders.append(f"{table_name}.{col['name']}={col['default']!r}")
    assert offenders == [], f"Disallowed timestamp defaults found: {offenders}"


def test_api_settings_schema_version_matches_version_yaml() -> None:
    """api.config.settings.schema_version must match schema_dictionary/version.yaml."""
    from api.config import settings

    expected = yaml.safe_load(VERSION_YAML.read_text(encoding="utf-8"))["schema_version"]
    assert settings.schema_version == str(expected)
