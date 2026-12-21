"""The YAML dictionary is portable and renders PostgreSQL DDL."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from tools.schema_migrate.loader import load_schema, load_views
from tools.schema_migrate.render import (
    render_column_def,
    render_column_type,
    render_create_script_with_views,
    render_security_policy_script,
    render_seed_script,
)
from tools.schema_migrate.validate import validate_schema, validate_views

REPO_ROOT = Path(__file__).resolve().parents[2]
TABLES_DIR = REPO_ROOT / "schema_dictionary" / "tables"
VIEWS_DIR = REPO_ROOT / "schema_dictionary" / "views"
VERSION_YAML = REPO_ROOT / "schema_dictionary" / "version.yaml"


@pytest.fixture(scope="module")
def schema() -> dict:
    return load_schema(TABLES_DIR)


@pytest.fixture(scope="module")
def views() -> dict:
    return load_views(VIEWS_DIR)


@pytest.fixture(scope="module")
def version() -> str:
    return str(yaml.safe_load(VERSION_YAML.read_text(encoding="utf-8"))["schema_version"])


@pytest.fixture(scope="module")
def pg_ddl(schema: dict, views: dict, version: str) -> str:
    return render_create_script_with_views(schema, views, version, platform="postgres")


@pytest.fixture(scope="module")
def pg_rls(schema: dict) -> str:
    return render_security_policy_script(schema, platform="postgres")


@pytest.fixture(scope="module")
def pg_seed(schema: dict, version: str) -> str:
    return render_seed_script(schema, version, platform="postgres")


class TestPostgresDDLGeneration:
    """Verify rendered PostgreSQL DDL, views, seed, and RLS scripts."""

    @pytest.mark.parametrize(
        "artifact",
        [
            "NVARCHAR",
            "VARCHAR(MAX)",
            "SESSION_CONTEXT",
            "SYSUTCDATETIME",
            "GETUTCDATE",
            "HASHBYTES",
            "[dbo]",
            "TIMESTAMP(7)",
            "DATETIMEOFFSET",
            "IDENTITY(1,1)",
            "SET IDENTITY_INSERT",
        ],
    )
    def test_no_tsql_artifacts_in_postgres_ddl_or_rls(
        self, pg_ddl: str, pg_rls: str, pg_seed: str, artifact: str
    ) -> None:
        assert artifact not in pg_ddl, f"Unexpected T-SQL artifact {artifact!r} in Postgres DDL"
        assert artifact not in pg_rls, f"Unexpected T-SQL artifact {artifact!r} in Postgres RLS"
        assert artifact not in pg_seed, f"Unexpected T-SQL artifact {artifact!r} in Postgres seed"

    def test_no_standalone_go_batch_separators_in_postgres(
        self, pg_ddl: str, pg_rls: str
    ) -> None:
        assert re.search(r"(?m)^\s*GO\s*$", pg_ddl) is None
        assert re.search(r"(?m)^\s*GO\s*$", pg_rls) is None

    def test_creates_dbo_schema_and_quotes_schema_and_table_separately(
        self, pg_ddl: str, schema: dict
    ) -> None:
        assert 'CREATE SCHEMA IF NOT EXISTS "dbo";' in pg_ddl
        for table_name in schema:
            assert f'CREATE TABLE "dbo"."{table_name}" (' in pg_ddl
            assert f'"dbo.{table_name}"' not in pg_ddl

    def test_column_types_and_precisions_for_postgres(self, pg_ddl: str) -> None:
        # string max_length: max -> TEXT
        assert '"Description" TEXT' in pg_ddl
        assert '"Notes" TEXT' in pg_ddl
        # timestamp precision clamped to 6
        assert '"Timestamp" TIMESTAMP(6) NOT NULL' in pg_ddl
        # binary -> BYTEA without length
        assert '"MethodParametersHash" BYTEA ' in pg_ddl
        assert "BYTEA(" not in pg_ddl
        # Site & SamplingPoint coordinates -> DOUBLE PRECISION
        assert '"LatitudeWGS84" DOUBLE PRECISION' in pg_ddl
        assert '"LongitudeWGS84" DOUBLE PRECISION' in pg_ddl

    def test_semantic_defaults_and_boolean_defaults_for_postgres(self, pg_ddl: str) -> None:
        assert "DEFAULT (NOW() AT TIME ZONE 'UTC')" in pg_ddl
        assert "DEFAULT NULLIF(current_setting('app.org_id', true), '')::integer" in pg_ddl
        assert "DEFAULT NULLIF(current_setting('app.user_id', true), '')::integer" in pg_ddl
        assert '"IsActive" BOOLEAN NOT NULL DEFAULT TRUE' in pg_ddl
        assert '"IsInstantaneous" BOOLEAN NOT NULL DEFAULT FALSE' in pg_ddl

    def test_computed_columns_render_generated_always_stored(self, pg_ddl: str) -> None:
        assert (
            '"ParentChannelKind_ID" INTEGER GENERATED ALWAYS AS '
            '(CASE WHEN "ParentChannel_ID" IS NULL THEN NULL ELSE 1 END) STORED'
        ) in pg_ddl
        assert (
            '"HasSamplingPoint" BOOLEAN GENERATED ALWAYS AS '
            '(CASE WHEN "SamplingPoint_ID" IS NULL THEN FALSE ELSE TRUE END) STORED NOT NULL'
        ) in pg_ddl
        assert (
            '"MethodParametersHash" BYTEA GENERATED ALWAYS AS '
            '("dbo"."utf8_sha256"("MethodParameters")) STORED'
        ) in pg_ddl

    def test_nulls_not_distinct_emitted_for_four_nullable_unique_keys(
        self, schema: dict, pg_ddl: str
    ) -> None:
        ms_ddl = render_create_script_with_views(schema, {}, "test", platform="mssql")
        assert "NULLS NOT DISTINCT" not in ms_ddl

        expected_constraints = [
            'CONSTRAINT "UQ_Sample_Identity" UNIQUE NULLS NOT DISTINCT (',
            'CONSTRAINT "UQ_AnalysisSeries_Identity" UNIQUE NULLS NOT DISTINCT (',
            'CONSTRAINT "UQ_CalibrationReading_Reference" UNIQUE NULLS NOT DISTINCT (',
            'CREATE UNIQUE INDEX "UQ_Event_Identity" ON "dbo"."Event" (',
        ]
        for snippet in expected_constraints:
            assert snippet in pg_ddl
        assert re.search(
            r'CREATE UNIQUE INDEX "UQ_Event_Identity" ON "dbo"\."Event" \([^)]+\) NULLS NOT DISTINCT;',
            pg_ddl,
        )

    def test_all_views_rendered_with_create_or_replace(self, views: dict, pg_ddl: str) -> None:
        for view_name in views:
            assert f'CREATE OR REPLACE VIEW "dbo"."{view_name}" AS' in pg_ddl
        # Ensure boolean comparison in vw_InactiveParentReferences uses FALSE
        assert 'si."IsActive" = FALSE' in pg_ddl
        assert 'sip."IsActive" = FALSE' in pg_ddl

    def test_postgres_seed_uses_boolean_literals_and_no_n_prefix(self, pg_seed: str) -> None:
        assert 'INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (1, TRUE);' in pg_seed
        assert 'INSERT INTO "dbo"."SampleKindSamplingPoint" ("SampleKind_ID", "HasSamplingPoint") VALUES (2, FALSE);' in pg_seed
        assert "SELECT setval(pg_get_serial_sequence(" in pg_seed

    def test_postgres_rls_enables_forces_and_creates_policies(
        self, schema: dict, pg_rls: str
    ) -> None:
        assert "NULLIF(current_setting('app.org_id', true), '')::integer" in pg_rls
        for tbl in ("AnalysisSeries", "Channel", "Dataset", "DatasetShare", "Observation", "Stream", "Value"):
            assert f'ALTER TABLE "dbo"."{tbl}" ENABLE ROW LEVEL SECURITY;' in pg_rls
            assert f'ALTER TABLE "dbo"."{tbl}" FORCE ROW LEVEL SECURITY;' in pg_rls

        for shared_tbl in ("Channel", "Dataset", "DatasetChannel", "DatasetShare", "Observation", "Stream"):
            assert f'CREATE POLICY org_read ON "dbo"."{shared_tbl}" FOR SELECT' in pg_rls
            assert f'CREATE POLICY org_insert ON "dbo"."{shared_tbl}" FOR INSERT' in pg_rls
            assert f'CREATE POLICY org_update ON "dbo"."{shared_tbl}" FOR UPDATE' in pg_rls
            assert f'CREATE POLICY org_delete ON "dbo"."{shared_tbl}" FOR DELETE' in pg_rls

        # Child tables of shared Observation must restrict writes to parent's OrgId
        assert 'CREATE POLICY org_insert ON "dbo"."Value" FOR INSERT WITH CHECK (EXISTS (SELECT 1 FROM "dbo"."Observation" AS p WHERE p."Observation_ID" = "Value"."Observation_ID" AND p."OrgId" = NULLIF(current_setting(\'app.org_id\', true), \'\')::integer));' in pg_rls


class TestValidationAndPortability:
    """Verify strict logical_type validation and absence of raw T-SQL defaults."""

    @pytest.mark.parametrize("bad_type", ["float", "bogus", "nvarchar", ""])
    def test_validate_rejects_unknown_logical_type(self, bad_type: str) -> None:
        bad_schema = {
            "BadTable": {
                "_format_version": "1.0",
                "table": {
                    "name": "BadTable",
                    "schema": "dbo",
                    "columns": [
                        {"name": "Bad_ID", "logical_type": "integer", "nullable": False},
                        {"name": "BadCol", "logical_type": bad_type, "nullable": True},
                    ],
                    "primary_key": ["Bad_ID"],
                },
            }
        }
        errors = validate_schema(bad_schema)
        assert any("unknown logical_type" in e and bad_type in e for e in errors)

    def test_validate_rejects_incomplete_dialect_map(self) -> None:
        bad_schema = {
            "BadTable": {
                "_format_version": "1.0",
                "table": {
                    "name": "BadTable",
                    "schema": "dbo",
                    "columns": [
                        {"name": "Bad_ID", "logical_type": "integer", "nullable": False},
                    ],
                    "primary_key": ["Bad_ID"],
                    "check_constraints": [
                        {"name": "CK_Bad", "expression": {"mssql": "[Bad_ID] > 0"}}
                    ],
                },
            }
        }
        errors = validate_schema(bad_schema)
        assert any("missing non-empty 'postgres'" in e for e in errors)

    def test_validate_views_rejects_incomplete_dialect_map(self) -> None:
        bad_views = {
            "vw_Bad": {
                "_format_version": "1.0",
                "view": {
                    "name": "vw_Bad",
                    "view_definition": {"mssql": "SELECT 1 AS X"},
                    "columns": [],
                },
            }
        }
        errors = validate_views(bad_views)
        assert any("missing non-empty 'postgres'" in e for e in errors)

    def test_canonical_tables_have_no_raw_tsql_defaults(self, schema: dict) -> None:
        for table_name, doc in schema.items():
            for col in doc["table"].get("columns", []):
                default = col.get("default")
                if isinstance(default, str):
                    for raw in ("SYSUTCDATETIME", "GETUTCDATE", "SESSION_CONTEXT"):
                        assert raw not in default, (
                            f"{table_name}.{col['name']} still embeds raw T-SQL default {default!r}"
                        )

    def test_render_column_type_string_max_and_timestamp_clamp(self) -> None:
        assert render_column_type({"logical_type": "string", "max_length": "max"}, "postgres") == "TEXT"
        assert render_column_type({"logical_type": "string", "max_length": "max"}, "mssql") == "NVARCHAR(MAX)"
        assert render_column_type({"logical_type": "timestamp", "precision": 7}, "postgres") == "TIMESTAMP(6)"
        assert render_column_type({"logical_type": "timestamp", "precision": 3}, "postgres") == "TIMESTAMP(3)"
        assert render_column_type({"logical_type": "binary", "max_length": 32}, "postgres") == "BYTEA"

    def test_render_column_def_semantic_defaults(self) -> None:
        col_now = {"name": "CreatedAt", "logical_type": "timestamp", "precision": 7, "nullable": False, "default": "now_utc"}
        assert render_column_def(col_now, "mssql") == "[CreatedAt] DATETIME2(7) NOT NULL DEFAULT SYSUTCDATETIME()"
        assert render_column_def(col_now, "postgres") == '"CreatedAt" TIMESTAMP(6) NOT NULL DEFAULT (NOW() AT TIME ZONE \'UTC\')'

        col_org = {"name": "OrgId", "logical_type": "integer", "nullable": False, "default": "session_org_id"}
        assert "CAST(SESSION_CONTEXT(N'OrgId') AS int)" in render_column_def(col_org, "mssql")
        assert "NULLIF(current_setting('app.org_id', true), '')::integer" in render_column_def(col_org, "postgres")

        col_usr = {"name": "OwnerAccount_ID", "logical_type": "integer", "nullable": True, "default": "session_user_id"}
        assert "CAST(SESSION_CONTEXT(N'UserId') AS int)" in render_column_def(col_usr, "mssql")
        assert "NULLIF(current_setting('app.user_id', true), '')::integer" in render_column_def(col_usr, "postgres")


_NON_IMMUTABLE_CALLS = ("convert_to(", "textsend(", "now(", "current_setting(", "current_timestamp")


def test_generated_columns_use_only_immutable_expressions(pg_ddl: str) -> None:
    """PostgreSQL rejects a stored generated column whose expression is not IMMUTABLE."""
    expressions = re.findall(r"GENERATED ALWAYS AS \((.*)\) STORED", pg_ddl)
    assert expressions
    for expression in expressions:
        lowered = expression.lower()
        assert not any(call in lowered for call in _NON_IMMUTABLE_CALLS), expression


def test_utf8_sha256_is_defined_immutable_before_any_table(pg_ddl: str) -> None:
    helper = pg_ddl.index('CREATE OR REPLACE FUNCTION "dbo"."utf8_sha256"')
    assert "IMMUTABLE" in pg_ddl[helper : pg_ddl.index(";", helper)]
    assert helper < pg_ddl.index("CREATE TABLE")


def test_application_role_cannot_bypass_row_level_security(pg_rls: str) -> None:
    assert "CREATE ROLE dateaubase_app NOLOGIN NOSUPERUSER NOBYPASSRLS;" in pg_rls
    assert 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "dbo" TO dateaubase_app;' in pg_rls
    assert 'GRANT USAGE ON ALL SEQUENCES IN SCHEMA "dbo" TO dateaubase_app;' in pg_rls
    assert pg_rls.index("CREATE ROLE") > pg_rls.rindex("CREATE POLICY")


def test_sql_server_application_role_reads_and_writes_rows_only(schema: dict) -> None:
    rls = render_security_policy_script(schema)
    assert "IF DATABASE_PRINCIPAL_ID(N'dateaubase_app') IS NULL\n    CREATE ROLE [dateaubase_app];" in rls
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON SCHEMA::[dbo] TO [dateaubase_app];" in rls
    assert rls.index("CREATE SECURITY POLICY") < rls.index("CREATE ROLE [dateaubase_app]")
