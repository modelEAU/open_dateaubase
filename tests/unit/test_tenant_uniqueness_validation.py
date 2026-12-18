"""Unit tests for tenant-scoped uniqueness validation and DAT-04 schema updates."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.validate import validate_schema

REPO_ROOT = Path(__file__).parent.parent.parent
TABLES_DIR = REPO_ROOT / "schema_dictionary" / "tables"
CREATE_SQL = REPO_ROOT / "sql_generation_scripts" / "v2.10.0_create_mssql.sql"
FWD_MIGRATION = REPO_ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql.sql"
RBK_MIGRATION = REPO_ROOT / "migrations" / "v2.9.0_to_v2.10.0_mssql_rollback.sql"


def _col(name: str, logical_type: str = "integer", **kwargs) -> dict:
    base: dict = {"name": name, "logical_type": logical_type, "nullable": True}
    base.update(kwargs)
    return base


def _org_col() -> dict:
    return {
        "name": "OrgId",
        "logical_type": "integer",
        "nullable": False,
        "foreign_key": {"table": "Organization", "column": "Organization_ID"},
    }


def _table(
    name: str,
    columns: list[dict],
    *,
    unique_constraints: list[dict] | None = None,
    constraints: list[dict] | None = None,
    indexes: list[dict] | None = None,
) -> dict:
    tbl: dict = {
        "name": name,
        "schema": "dbo",
        "description": f"Synthetic {name}",
        "columns": columns,
        "primary_key": [columns[0]["name"]],
        "indexes": indexes or [],
    }
    if unique_constraints is not None:
        tbl["unique_constraints"] = unique_constraints
    if constraints is not None:
        tbl["constraints"] = constraints
    return {"_format_version": "1.0", "table": tbl}


def _base_schema() -> dict[str, dict]:
    return {
        "Organization": _table(
            "Organization",
            [_col("Organization_ID", nullable=False, identity=True)],
        ),
        "Lookup": _table(
            "Lookup",
            [
                _col("Lookup_ID", nullable=False, identity=True),
                _col("Code", "string", max_length=32, nullable=False),
            ],
        ),
        "TenantParent": _table(
            "TenantParent",
            [
                _col("TenantParent_ID", nullable=False, identity=True),
                _org_col(),
            ],
        ),
    }


class TestTenantScopedUniquenessValidation:
    def test_current_schema_passes_with_zero_errors(self) -> None:
        schema = load_schema(TABLES_DIR)
        assert validate_schema(schema) == []

    def test_unique_constraint_without_orgid_or_tenant_fk_fails(self) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col(
                    "Lookup_ID",
                    nullable=False,
                    foreign_key={"table": "Lookup", "column": "Lookup_ID"},
                ),
                _col(
                    "Parent_ID",
                    nullable=True,
                    foreign_key={"table": "TenantParent", "column": "TenantParent_ID"},
                ),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            unique_constraints=[
                {"name": "UQ_Widget_Code", "columns": ["Lookup_ID", "Parent_ID", "Code"]}
            ],
        )

        errors = validate_schema(schema)
        assert len(errors) == 1
        assert "Widget" in errors[0]
        assert "UQ_Widget_Code" in errors[0]
        assert "OrgId" in errors[0]

    def test_generic_unique_constraint_without_orgid_fails(self) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            constraints=[{"type": "unique", "name": "UQ_Widget_Generic", "columns": ["Code"]}],
        )

        errors = validate_schema(schema)
        assert len(errors) == 1
        assert "Widget" in errors[0]
        assert "UQ_Widget_Generic" in errors[0]
        assert "OrgId" in errors[0]

    def test_unique_index_with_nullable_tenant_fk_and_no_not_null_filter_fails(self) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col(
                    "Parent_ID",
                    nullable=True,
                    foreign_key={"table": "TenantParent", "column": "TenantParent_ID"},
                ),
                _col("Other_ID", nullable=True),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            indexes=[
                {
                    "name": "UQ_Widget_NullableParent",
                    "columns": ["Parent_ID", "Code"],
                    "unique": True,
                    "filter": "[Other_ID] IS NOT NULL",
                }
            ],
        )

        errors = validate_schema(schema)
        assert len(errors) == 1
        assert "Widget" in errors[0]
        assert "UQ_Widget_NullableParent" in errors[0]
        assert "OrgId" in errors[0]

    def test_unique_constraint_with_nonnull_tenant_fk_passes(self) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col(
                    "Parent_ID",
                    nullable=False,
                    foreign_key={"table": "TenantParent", "column": "TenantParent_ID"},
                ),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            unique_constraints=[{"name": "UQ_Widget_ParentCode", "columns": ["Parent_ID", "Code"]}],
        )

        assert validate_schema(schema) == []

    @pytest.mark.parametrize(
        "filter_expr",
        [
            "[Parent_ID] IS NOT NULL",
            "parent_id is not null",
            "[Other] = 1 AND Parent_ID is not null",
        ],
    )
    def test_filtered_unique_index_with_not_null_tenant_fk_passes(self, filter_expr: str) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col(
                    "Parent_ID",
                    nullable=True,
                    foreign_key={"table": "TenantParent", "column": "TenantParent_ID"},
                ),
                _col("Other", nullable=True),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            indexes=[
                {
                    "name": "UQ_Widget_FilteredParent",
                    "columns": ["Parent_ID", "Code"],
                    "unique": True,
                    "filter": filter_expr,
                }
            ],
        )

        assert validate_schema(schema) == []

    def test_unique_constraint_with_orgid_and_non_unique_index_without_orgid_pass(self) -> None:
        schema = _base_schema()
        schema["Widget"] = _table(
            "Widget",
            [
                _col("Widget_ID", nullable=False, identity=True),
                _col("Code", "string", max_length=50, nullable=False),
                _org_col(),
            ],
            unique_constraints=[{"name": "UQ_Widget_OrgCode", "columns": ["OrgId", "Code"]}],
            indexes=[{"name": "IX_Widget_Code", "columns": ["Code"], "unique": False}],
        )

        assert validate_schema(schema) == []


class TestDat04UpdatedConstraintsAndMigrations:
    @pytest.mark.parametrize(
        ("table_name", "kind", "name", "expected_cols", "expected_filter"),
        [
            (
                "AnalysisSeries",
                "unique_constraints",
                "UQ_AnalysisSeries_Identity",
                ["OrgId", "Parameter_ID", "SamplingPoint_ID", "ValueKind_ID", "Laboratory_ID"],
                None,
            ),
            (
                "Sample",
                "unique_constraints",
                "UQ_Sample_Identity",
                [
                    "OrgId",
                    "SamplingPoint_ID",
                    "SampleDateTimeStart",
                    "SampleKind_ID",
                    "Replicate",
                    "ParentSample_ID",
                    "Identifier",
                ],
                None,
            ),
            (
                "Sample",
                "indexes",
                "UQ_Sample_MasterStandardLot",
                ["OrgId", "Identifier", "SampleKind_ID"],
                "[SampleKind_ID] = 3 AND [Identifier] IS NOT NULL",
            ),
            (
                "ProcessingStep",
                "indexes",
                "UQ_ProcessingStep_Reconstruction",
                ["OrgId", "MethodName", "MethodParametersHash"],
                "[OperationKind_ID] = 8",
            ),
            (
                "Event",
                "indexes",
                "UQ_Event_Identity",
                [
                    "OrgId",
                    "EventKind_ID",
                    "Channel_ID",
                    "Equipment_ID",
                    "SignalInterface_ID",
                    "DataAcquisitionSystem_ID",
                    "SamplingPoint_ID",
                    "ProcessUnit_ID",
                    "Site_ID",
                    "Campaign_ID",
                    "EventDateTimeStart",
                ],
                None,
            ),
            (
                "Channel",
                "indexes",
                "UQ_Channel_SignalStream",
                ["OrgId", "SignalInterface_ID", "TagName", "Parameter_ID", "DataProvenanceKind_ID"],
                "[ProducedByStep_ID] IS NULL",
            ),
        ],
    )
    def test_six_constraints_start_with_orgid(
        self,
        table_name: str,
        kind: str,
        name: str,
        expected_cols: list[str],
        expected_filter: str | None,
    ) -> None:
        from tools.schema_migrate.render import resolve_dialect

        schema = load_schema(TABLES_DIR)
        entries = {e["name"]: e for e in schema[table_name]["table"][kind]}
        entry = entries[name]
        assert entry["columns"] == expected_cols
        assert entry["columns"][0] == "OrgId"
        if expected_filter is not None:
            assert resolve_dialect(entry["filter"], "mssql") == expected_filter

    def test_v290_create_and_migrations_include_orgid_keys(self) -> None:
        create_sql = CREATE_SQL.read_text(encoding="utf-8")
        fwd_sql = FWD_MIGRATION.read_text(encoding="utf-8")
        rbk_sql = RBK_MIGRATION.read_text(encoding="utf-8")

        expected_snippets = [
            "CONSTRAINT [UQ_AnalysisSeries_Identity] UNIQUE ([OrgId], [Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Laboratory_ID])",
            "CONSTRAINT [UQ_Sample_Identity] UNIQUE ([OrgId], [SamplingPoint_ID], [SampleDateTimeStart], [SampleKind_ID], [Replicate], [ParentSample_ID], [Identifier])",
            "CREATE UNIQUE INDEX [UQ_Sample_MasterStandardLot] ON [dbo].[Sample] ([OrgId], [Identifier], [SampleKind_ID]) WHERE [SampleKind_ID] = 3 AND [Identifier] IS NOT NULL;",
            "CREATE UNIQUE INDEX [UQ_ProcessingStep_Reconstruction] ON [dbo].[ProcessingStep] ([OrgId], [MethodName], [MethodParametersHash]) WHERE [OperationKind_ID] = 8;",
            "CREATE UNIQUE INDEX [UQ_Event_Identity] ON [dbo].[Event] ([OrgId], [EventKind_ID], [Channel_ID], [Equipment_ID], [SignalInterface_ID], [DataAcquisitionSystem_ID], [SamplingPoint_ID], [ProcessUnit_ID], [Site_ID], [Campaign_ID], [EventDateTimeStart]);",
            "CREATE UNIQUE INDEX [UQ_Channel_SignalStream] ON [dbo].[Channel] ([OrgId], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID]) WHERE [ProducedByStep_ID] IS NULL;",
        ]
        for snippet in expected_snippets:
            assert snippet in create_sql
            assert snippet in fwd_sql

        for name in (
            "UQ_AnalysisSeries_Identity",
            "UQ_Sample_Identity",
            "UQ_Sample_MasterStandardLot",
            "UQ_ProcessingStep_Reconstruction",
            "UQ_Event_Identity",
            "UQ_Channel_SignalStream",
        ):
            assert name in rbk_sql
