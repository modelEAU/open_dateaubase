"""Unit tests for tools.schema_migrate.render."""

import pytest

from tools.schema_migrate.diff import SchemaDiff, diff_schemas, diff_views
from tools.schema_migrate.render import (
    RULE_ERROR,
    _render_create_index,
    render_column_def,
    render_column_type,
    render_create_script,
    render_create_script_with_views,
    render_drop_no_overlap,
    render_migration,
    render_no_overlap,
    render_view_triggers,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _table(
    name: str,
    columns: list[dict],
    schema: str = "dbo",
    check_constraints: list[dict] | None = None,
    indexes: list[dict] | None = None,
) -> dict:
    return {
        "_format_version": "1.0",
        "table": {
            "name": name,
            "schema": schema,
            "description": f"Test {name}",
            "columns": columns,
            "primary_key": [columns[0]["name"]] if columns else [],
            "indexes": indexes or [],
            "check_constraints": check_constraints or [],
        },
    }


def _col(name: str, logical_type: str = "integer", **kwargs) -> dict:
    return {"name": name, "logical_type": logical_type, "nullable": True, **kwargs}


# ---------------------------------------------------------------------------
# Type mapping tests
# ---------------------------------------------------------------------------

class TestMSSQLTypeMapping:
    def test_integer(self):
        assert render_column_type(_col("X", "integer"), "mssql") == "INT"

    def test_biginteger(self):
        assert render_column_type(_col("X", "biginteger"), "mssql") == "BIGINT"

    def test_float64(self):
        assert render_column_type(_col("X", "float64"), "mssql") == "FLOAT"

    def test_text(self):
        assert render_column_type(_col("X", "text"), "mssql") == "NVARCHAR(MAX)"

    def test_boolean(self):
        assert render_column_type(_col("X", "boolean"), "mssql") == "BIT"

    def test_string_with_length(self):
        col = _col("X", "string", max_length=255)
        assert render_column_type(col, "mssql") == "NVARCHAR(255)"

    def test_string_max(self):
        col = _col("X", "string", max_length="max")
        assert render_column_type(col, "mssql") == "NVARCHAR(MAX)"

    def test_decimal_with_precision_scale(self):
        col = _col("X", "decimal", precision=10, scale=2)
        assert render_column_type(col, "mssql") == "NUMERIC(10,2)"

    def test_timestamp_with_precision(self):
        col = _col("X", "timestamp", precision=3)
        assert render_column_type(col, "mssql") == "DATETIME2(3)"

    def test_timestamp_default(self):
        col = _col("X", "timestamp")
        assert render_column_type(col, "mssql") == "DATETIME2"

    def test_timestamptz_with_precision(self):
        col = _col("X", "timestamptz", precision=7)
        assert render_column_type(col, "mssql") == "DATETIMEOFFSET(7)"

    def test_timestamptz_default(self):
        col = _col("X", "timestamptz")
        assert render_column_type(col, "mssql") == "DATETIMEOFFSET"


class TestPostgresTypeMapping:
    def test_integer(self):
        assert render_column_type(_col("X", "integer"), "postgres") == "INTEGER"

    def test_float64(self):
        assert render_column_type(_col("X", "float64"), "postgres") == "DOUBLE PRECISION"

    def test_text(self):
        assert render_column_type(_col("X", "text"), "postgres") == "TEXT"

    def test_boolean(self):
        assert render_column_type(_col("X", "boolean"), "postgres") == "BOOLEAN"

    def test_string_with_length(self):
        col = _col("X", "string", max_length=100)
        assert render_column_type(col, "postgres") == "VARCHAR(100)"

    def test_binary_large(self):
        assert render_column_type(_col("X", "binary_large"), "postgres") == "BYTEA"

    def test_timestamptz_with_precision(self):
        col = _col("X", "timestamptz", precision=7)
        assert render_column_type(col, "postgres") == "TIMESTAMPTZ(6)"

    def test_timestamptz_default(self):
        col = _col("X", "timestamptz")
        assert render_column_type(col, "postgres") == "TIMESTAMPTZ"


# ---------------------------------------------------------------------------
# Column definition tests
# ---------------------------------------------------------------------------

class TestRenderColumnDef:
    def test_simple_not_null(self):
        col = {"name": "ID", "logical_type": "integer", "nullable": False}
        result = render_column_def(col, "mssql")
        assert result == "[ID] INT NOT NULL"

    def test_nullable(self):
        col = {"name": "Val", "logical_type": "float64", "nullable": True}
        result = render_column_def(col, "mssql")
        assert "NOT NULL" not in result

    def test_identity_mssql(self):
        col = {"name": "ID", "logical_type": "integer", "nullable": False, "identity": True}
        result = render_column_def(col, "mssql")
        assert "IDENTITY(1,1)" in result

    def test_identity_postgres_uses_serial(self):
        col = {"name": "ID", "logical_type": "integer", "nullable": False, "identity": True}
        result = render_column_def(col, "postgres")
        assert "SERIAL" in result

    def test_default_value(self):
        col = {"name": "Cnt", "logical_type": "integer", "nullable": True, "default": 0}
        result = render_column_def(col, "mssql")
        assert "DEFAULT 0" in result

    def test_default_current_timestamp(self):
        col = {"name": "CreatedAt", "logical_type": "timestamp", "nullable": False, "default": "CURRENT_TIMESTAMP"}
        result = render_column_def(col, "mssql")
        assert "DEFAULT CURRENT_TIMESTAMP" in result

    def test_default_current_timestamp_timestamptz_mssql(self):
        col = {"name": "CreatedAt", "logical_type": "timestamptz", "precision": 7, "nullable": False, "default": "CURRENT_TIMESTAMP"}
        result = render_column_def(col, "mssql")
        assert "SYSDATETIMEOFFSET()" in result
        assert "DATETIMEOFFSET(7)" in result

    def test_default_current_timestamp_timestamptz_postgres(self):
        col = {"name": "CreatedAt", "logical_type": "timestamptz", "precision": 7, "nullable": False, "default": "CURRENT_TIMESTAMP"}
        result = render_column_def(col, "postgres")
        assert "DEFAULT CURRENT_TIMESTAMP" in result
        assert "TIMESTAMPTZ(6)" in result

    def test_postgres_quoting(self):
        col = {"name": "MyCol", "logical_type": "integer", "nullable": True}
        result = render_column_def(col, "postgres")
        assert result.startswith('"MyCol"')


# ---------------------------------------------------------------------------
# CREATE TABLE test
# ---------------------------------------------------------------------------

class TestRenderCreateTable:
    def test_create_table_contains_table_name(self):
        schema = {
            "Unit": _table("Unit", [
                {"name": "UnitID", "logical_type": "integer", "nullable": False, "identity": True},
                {"name": "Unit", "logical_type": "string", "max_length": 100, "nullable": False},
            ])
        }
        diff = diff_schemas({}, schema)
        migration_sql, _ = render_migration(diff, schema, "0.0.0", "1.0.0", "mssql")
        assert "CREATE TABLE" in migration_sql
        assert "[Unit]" in migration_sql

    def test_create_table_has_primary_key(self):
        schema = {
            "T": _table("T", [_col("ID", "integer", nullable=False)])
        }
        diff = diff_schemas({}, schema)
        migration_sql, _ = render_migration(diff, schema, "0.0.0", "1.0.0", "mssql")
        assert "PRIMARY KEY" in migration_sql


# ---------------------------------------------------------------------------
# ADD COLUMN test
# ---------------------------------------------------------------------------

class TestRenderAddColumn:
    def test_add_column_statement(self):
        old = {"T": _table("T", [_col("ID")])}
        new = {"T": _table("T", [_col("ID"), _col("NewCol", "text")])}
        diff = diff_schemas(old, new)
        migration_sql, rollback_sql = render_migration(diff, new, "1.0.0", "1.0.1", "mssql")
        assert "ADD" in migration_sql
        assert "NewCol" in migration_sql

    def test_rollback_drops_added_column(self):
        old = {"T": _table("T", [_col("ID")])}
        new = {"T": _table("T", [_col("ID"), _col("NewCol", "text")])}
        diff = diff_schemas(old, new)
        _, rollback_sql = render_migration(diff, new, "1.0.0", "1.0.1", "mssql")
        assert "DROP COLUMN" in rollback_sql
        assert "NewCol" in rollback_sql


# ---------------------------------------------------------------------------
# Header comment test
# ---------------------------------------------------------------------------

class TestMigrationHeader:
    def test_header_contains_versions(self):
        schema = {"T": _table("T", [_col("ID")])}
        diff = diff_schemas({}, schema)
        migration_sql, _ = render_migration(diff, schema, "1.0.0", "1.0.1", "mssql")
        assert "1.0.0" in migration_sql
        assert "1.0.1" in migration_sql

    def test_header_contains_platform(self):
        schema = {"T": _table("T", [_col("ID")])}
        diff = diff_schemas({}, schema)
        migration_sql, _ = render_migration(diff, schema, "1.0.0", "1.0.1", "postgres")
        assert "postgres" in migration_sql

    def test_rollback_header_present(self):
        schema = {"T": _table("T", [_col("ID")])}
        diff = diff_schemas({}, schema)
        _, rollback_sql = render_migration(diff, schema, "1.0.0", "1.0.1", "mssql")
        assert "ROLLBACK" in rollback_sql.upper() or "rollback" in rollback_sql


class TestRenderCreateIndexFilter:
    """Filtered/partial unique indexes (BUG-2: temporal active-row indexes)."""

    _tbl = _table("EquipmentLocationHistory", [_col("Equipment_ID"), _col("ValidTo")])

    def test_no_filter_has_no_where_clause(self):
        idx = {"name": "IX_X", "columns": ["Equipment_ID"], "unique": True}
        sql = _render_create_index("EquipmentLocationHistory", idx, self._tbl, "mssql")
        assert "WHERE" not in sql
        assert sql.endswith("([Equipment_ID]);")

    def test_filter_renders_where_clause_mssql(self):
        idx = {
            "name": "UQ_ELH_Active",
            "columns": ["Equipment_ID"],
            "unique": True,
            "filter": "[ValidTo] IS NULL",
        }
        sql = _render_create_index("EquipmentLocationHistory", idx, self._tbl, "mssql")
        assert sql == (
            "CREATE UNIQUE INDEX [UQ_ELH_Active] "
            "ON [dbo].[EquipmentLocationHistory] ([Equipment_ID]) "
            "WHERE [ValidTo] IS NULL;"
        )

    def test_filter_renders_where_clause_postgres(self):
        idx = {
            "name": "UQ_ELH_Active",
            "columns": ["Equipment_ID"],
            "unique": True,
            "filter": "ValidTo IS NULL",
        }
        sql = _render_create_index(
            "EquipmentLocationHistory", idx, self._tbl, "postgres"
        )
        assert sql.endswith('("Equipment_ID") WHERE ValidTo IS NULL;')


# ---------------------------------------------------------------------------
# Dropped-table + FK-before-drop ordering tests
# ---------------------------------------------------------------------------

class TestDropColumnWithCheckConstraint:
    """A CHECK constraint referencing a dropped column must be dropped first —
    real failure hit against a live server: 'CK_Annotation_Source is
    dependent on column Channel_ID'."""

    old = {
        "T": _table(
            "T", [_col("ID"), _col("A"), _col("B")],
            check_constraints=[{"name": "CK_T", "expression": "[A] IS NOT NULL OR [B] IS NOT NULL"}],
        )
    }
    new = {"T": _table("T", [_col("ID"), _col("B")])}

    def test_check_constraint_dropped_before_column(self):
        diff = diff_schemas(self.old, self.new)
        fwd, _ = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql")
        assert fwd.index("DROP CONSTRAINT [CK_T]") < fwd.index("DROP COLUMN [A]")

    def test_rollback_restores_column_before_readding_check_constraint(self):
        """Mirror bug caught against a live server: rollback re-added
        CK_Annotation_Source before Annotation.Channel_ID existed again."""
        diff = diff_schemas(self.old, self.new)
        _, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert rbk.index("ADD [A]") < rbk.index("ADD CONSTRAINT [CK_T]")


class TestDropColumnWithDefault:
    """Dropping a column with a DEFAULT requires dropping the (MSSQL
    auto-named) default constraint first — real failure hit against a live
    server: 'DF__AnalysisS__Proce__6B24EA82 is dependent on column'."""

    old = {"T": _table("T", [_col("ID"), _col("WithDefault", default=1)])}
    new = {"T": _table("T", [_col("ID")])}

    def test_forward_drops_default_constraint_before_column(self):
        diff = diff_schemas(self.old, self.new)
        fwd, _ = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert "sys.default_constraints" in fwd
        assert fwd.index("sys.default_constraints") < fwd.index("DROP COLUMN [WithDefault]")

    def test_rollback_of_added_defaulted_column_also_guards(self):
        diff = diff_schemas(self.new, self.old)  # WithDefault is now the "new" column
        # forward ADD needs no guard; but its own rollback (drop-added-column) does
        _, rbk = render_migration(diff, self.old, "1.0.0", "1.1.0", "mssql")
        assert "sys.default_constraints" in rbk


class TestDroppedTableMigration:
    """A table that's referenced by another dropped column/FK must actually
    drop (and restore), and the FK must go before the column/table it's on."""

    old = {
        "Parent": _table("Parent", [_col("Parent_ID", nullable=False)]),
        "Child": _table("Child", [
            _col("Child_ID", nullable=False),
            _col("Parent_ID", foreign_key={"table": "Parent", "column": "Parent_ID"}),
        ]),
    }
    new = {"Child": _table("Child", [_col("Child_ID", nullable=False)])}

    def test_drop_fk_precedes_drop_column_and_drop_table(self):
        diff = diff_schemas(self.old, self.new)
        fwd, _ = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        fk_pos = fwd.index("DROP CONSTRAINT")
        col_pos = fwd.index("DROP COLUMN")
        table_pos = fwd.index("DROP TABLE")
        assert fk_pos < col_pos < table_pos

    def test_table_is_actually_dropped(self):
        diff = diff_schemas(self.old, self.new)
        fwd, _ = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert "DROP TABLE [dbo].[Parent];" in fwd
        assert "-- DROP TABLE" not in fwd

    def test_rollback_restores_dropped_table(self):
        diff = diff_schemas(self.old, self.new)
        _, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert "CREATE TABLE" in rbk
        assert "[Parent]" in rbk
        assert "TODO: restore dropped table" not in rbk

    def test_without_old_schema_falls_back_to_comment(self):
        diff = diff_schemas(self.old, self.new)
        fwd, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql")
        assert "-- DROP TABLE Parent" in fwd
        assert "TODO: restore dropped table" in rbk


class TestDroppedColumnWithFkRollback:
    """Real failure hit against a live server: rollback re-added
    FK_AnalysisSeries_ProcessingKind_ID before ProcessingKind_ID existed
    again on AnalysisSeries — the FK-referencing column must be restored
    first."""

    old = {
        "Ref": _table("Ref", [_col("Ref_ID", nullable=False)]),
        "T": _table("T", [
            _col("ID", nullable=False),
            _col("Ref_ID", foreign_key={"table": "Ref", "column": "Ref_ID"}),
        ]),
    }
    new = {
        "Ref": _table("Ref", [_col("Ref_ID", nullable=False)]),
        "T": _table("T", [_col("ID", nullable=False)]),
    }

    def test_rollback_restores_column_before_readding_fk(self):
        diff = diff_schemas(self.old, self.new)
        _, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert rbk.index("ADD [Ref_ID]") < rbk.index("ADD CONSTRAINT")


class TestDroppedColumnWithIndexRollback:
    """Real failure hit against a live server: rollback re-created
    IX_Annotation_Channel_Time before Channel_ID existed again — an index
    covering a dropped column must wait for the column to be restored."""

    old = {
        "T": _table(
            "T", [_col("ID", nullable=False), _col("A")],
            indexes=[{"name": "IX_T_A", "columns": ["A"], "unique": False}],
        )
    }
    new = {"T": _table("T", [_col("ID", nullable=False)])}

    def test_rollback_restores_column_before_readding_index(self):
        diff = diff_schemas(self.old, self.new)
        _, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert rbk.index("ADD [A]") < rbk.index("CREATE INDEX [IX_T_A]")


class TestDroppedTableWithFkRollback:
    """Real failure hit against a live server: rollback re-added
    FK_AnalysisSeries_ProcessingKind_ID before the fully-dropped ProcessingKind
    table itself had been recreated — an FK to a dropped table must wait for
    the table restore, not just for column restoration."""

    old = {
        "Ref": _table("Ref", [_col("Ref_ID", nullable=False)]),
        "T": _table("T", [
            _col("ID", nullable=False),
            _col("Ref_ID", foreign_key={"table": "Ref", "column": "Ref_ID"}),
        ]),
    }
    new = {"T": _table("T", [_col("ID", nullable=False), _col("Ref_ID")])}

    def test_rollback_restores_table_before_readding_fk(self):
        diff = diff_schemas(self.old, self.new)
        _, rbk = render_migration(diff, self.new, "1.0.0", "1.1.0", "mssql", old_schema=self.old)
        assert rbk.index("CREATE TABLE") < rbk.index("ADD CONSTRAINT [FK_T_Ref_ID]")


# ---------------------------------------------------------------------------
# View migration tests
# ---------------------------------------------------------------------------

def _view(name: str, definition: str) -> dict:
    return {
        "_format_version": "1.0",
        "view": {"name": name, "schema": "dbo", "view_definition": definition},
    }


class TestViewMigration:
    old_views = {"vw_Old": _view("vw_Old", "SELECT 1 AS X")}
    new_views = {
        "vw_Old": _view("vw_Old", "SELECT 2 AS X"),
        "vw_New": _view("vw_New", "SELECT 1 AS Y"),
    }

    def _diff(self):
        diff = SchemaDiff()
        diff.new_views, diff.dropped_views, diff.altered_views = diff_views(
            self.old_views, self.new_views
        )
        return diff

    def test_forward_creates_new_and_altered_views(self):
        diff = self._diff()
        fwd, _ = render_migration(
            diff, {}, "1.0.0", "1.1.0", "mssql",
            old_views=self.old_views, new_views=self.new_views,
        )
        assert "CREATE OR ALTER VIEW [dbo].[vw_New]" in fwd
        assert "SELECT 2 AS X" in fwd  # altered definition, not the old one

    def test_rollback_restores_old_view_definition_and_drops_new(self):
        diff = self._diff()
        _, rbk = render_migration(
            diff, {}, "1.0.0", "1.1.0", "mssql",
            old_views=self.old_views, new_views=self.new_views,
        )
        assert "DROP VIEW [dbo].[vw_New];" in rbk
        assert "SELECT 1 AS X" in rbk  # restored old vw_Old definition


def _ruled_view(name: str, checked_on: list[dict]) -> dict:
    view = _view(name, "SELECT 1 AS K")
    view["view"]["must_stay_empty"] = {"message": "No 'bad' rows.", "checked_on": checked_on}
    return view


class TestViewRules:
    rule = _ruled_view(
        "vw_Bad",
        [
            {"table": "T", "events": ["insert", "update"], "match": ["K"]},
            {"table": "U", "events": ["delete"], "match": ["K"]},
        ],
    )

    def test_sql_server_rejects_writes_that_put_rows_in_the_view(self):
        t, u = render_view_triggers("vw_Bad", self.rule, "mssql")
        assert "CREATE OR ALTER TRIGGER [dbo].[TR_T_Bad] ON [dbo].[T]\nAFTER INSERT, UPDATE" in t
        assert (
            "EXISTS (SELECT 1 FROM inserted AS c WHERE EXISTS"
            " (SELECT 1 FROM [dbo].[vw_Bad] AS v WITH (REPEATABLEREAD) WHERE c.[K] = v.[K]))"
        ) in t
        assert f"THROW {RULE_ERROR}, N'The rule \"vw_Bad\" was broken: No ''bad'' rows.'" in t
        assert "AFTER DELETE" in u
        assert "inserted" not in u and "FROM deleted AS c" in u

    def test_postgres_checks_each_event_at_statement_level_with_transition_tables(self):
        stmts = render_view_triggers("vw_Bad", self.rule, "postgres")
        assert stmts[0].startswith('CREATE OR REPLACE FUNCTION "dbo"."fn_TR_T_Bad"() RETURNS trigger')
        assert "ERRCODE = 'check_violation', CONSTRAINT = 'vw_Bad'" in stmts[0]
        assert stmts[1:3] == [
            'CREATE TRIGGER "TR_T_Bad_insert" AFTER INSERT ON "dbo"."T"\n'
            "    REFERENCING NEW TABLE AS inserted\n"
            '    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_T_Bad"();',
            'CREATE TRIGGER "TR_T_Bad_update" AFTER UPDATE ON "dbo"."T"\n'
            "    REFERENCING OLD TABLE AS deleted NEW TABLE AS inserted\n"
            '    FOR EACH STATEMENT EXECUTE FUNCTION "dbo"."fn_TR_T_Bad"();',
        ]
        assert "REFERENCING OLD TABLE AS deleted\n" in stmts[4]

    def test_postgres_takes_a_guards_locks_before_reading_the_view(self):
        rule = _ruled_view(
            "vw_Bad",
            [{"table": "T", "events": ["insert"], "match": ["K"], "lock": {"postgres": "PERFORM 1 FROM a FOR SHARE;\nPERFORM 2;"}}],
        )
        fn = render_view_triggers("vw_Bad", rule, "postgres")[0]
        assert "    IF TG_OP <> 'DELETE' THEN\n        PERFORM 1 FROM a FOR SHARE;\n        PERFORM 2;\n        IF EXISTS" in fn

    def test_a_postgres_lock_leaves_sql_server_alone(self):
        locked = _ruled_view(
            "vw_Bad", [{"table": "T", "events": ["insert"], "match": ["K"], "lock": {"postgres": "PERFORM 1;"}}]
        )
        plain = _ruled_view("vw_Bad", [{"table": "T", "events": ["insert"], "match": ["K"]}])
        assert render_view_triggers("vw_Bad", locked, "mssql") == render_view_triggers("vw_Bad", plain, "mssql")

    def test_a_view_without_a_rule_has_no_triggers(self):
        assert render_view_triggers("vw_Old", _view("vw_Old", "SELECT 1"), "mssql") == []

    def test_create_script_adds_the_triggers_after_the_views(self):
        sql = render_create_script_with_views({}, {"vw_Bad": self.rule}, "1.0.0", "mssql")
        assert sql.index("CREATE OR ALTER VIEW [dbo].[vw_Bad]") < sql.index("TRIGGER [dbo].[TR_T_Bad]")

    def test_the_view_before_the_triggers_keeps_only_its_own_text(self):
        sql = render_create_script_with_views({}, {"vw_Bad": self.rule}, "1.0.0", "mssql")
        last_view_batch = sql.split("CREATE OR ALTER VIEW [dbo].[vw_Bad]")[1].split("\nGO\n")[0]
        assert "--" not in last_view_batch

    def test_a_changed_rule_alters_the_view_and_replaces_its_triggers(self):
        old = {"vw_Bad": _ruled_view("vw_Bad", [{"table": "T", "events": ["insert"], "match": ["K"]}])}
        new = {"vw_Bad": self.rule}
        diff = SchemaDiff()
        diff.new_views, diff.dropped_views, diff.altered_views = diff_views(old, new)
        assert diff.altered_views == ["vw_Bad"]
        fwd, rbk = render_migration(diff, {}, "1.0.0", "1.1.0", "mssql", old_views=old, new_views=new)
        assert fwd.index("DROP TRIGGER IF EXISTS [dbo].[TR_T_Bad];") < fwd.index("AFTER INSERT, UPDATE")
        assert "TR_U_Bad" in fwd
        assert "DROP TRIGGER IF EXISTS [dbo].[TR_U_Bad];" in rbk
        assert rbk.index("DROP TRIGGER IF EXISTS [dbo].[TR_T_Bad];") < rbk.index("ON [dbo].[T]\nAFTER INSERT\n")

    def test_a_dropped_view_takes_its_triggers_with_it(self):
        diff = SchemaDiff()
        diff.new_views, diff.dropped_views, diff.altered_views = diff_views({"vw_Bad": self.rule}, {})
        fwd, rbk = render_migration(diff, {}, "1.0.0", "1.1.0", "postgres", old_views={"vw_Bad": self.rule}, new_views={})
        assert 'DROP TRIGGER IF EXISTS "TR_U_Bad_delete" ON "dbo"."U";' in fwd
        assert 'DROP FUNCTION IF EXISTS "dbo"."fn_TR_T_Bad"();' in fwd
        assert 'CREATE TRIGGER "TR_U_Bad_delete"' in rbk


_NO_OVERLAP = {
    "name": "EX_H_NoOverlap",
    "partition_by": ["S"],
    "period": ["F", "U"],
    "message": "A subject's periods don't overlap.",
}


def _history(*rules: dict, logical_type: str = "timestamp") -> dict:
    doc = _table(
        "H",
        [
            _col("H_ID", nullable=False),
            _col("S", nullable=False),
            _col("F", logical_type, nullable=False),
            _col("U", logical_type),
        ],
    )
    doc["table"]["no_overlap"] = list(rules)
    return doc


class TestNoOverlap:
    def test_postgres_excludes_overlapping_periods_of_one_subject(self):
        assert render_no_overlap("H", _NO_OVERLAP, _history(), "postgres") == (
            'ALTER TABLE "dbo"."H" ADD CONSTRAINT "EX_H_NoOverlap" '
            'EXCLUDE USING gist ("S" WITH =, tsrange("F", "U") WITH &&);'
        )

    def test_postgres_uses_a_zoned_range_for_zoned_periods(self):
        sql = render_no_overlap("H", _NO_OVERLAP, _history(logical_type="timestamptz"), "postgres")
        assert 'tstzrange("F", "U") WITH &&' in sql

    def test_sql_server_rejects_a_write_whose_period_meets_another_of_its_subject(self):
        sql = render_no_overlap("H", _NO_OVERLAP, _history(), "mssql")
        assert sql.startswith("CREATE OR ALTER TRIGGER [dbo].[EX_H_NoOverlap] ON [dbo].[H]\nAFTER INSERT, UPDATE\n")
        assert "FROM inserted AS i JOIN [dbo].[H] AS t WITH (UPDLOCK, HOLDLOCK)" in sql
        assert "ON t.[S] = i.[S] AND NOT (t.[H_ID] = i.[H_ID])" in sql
        assert "(i.[U] IS NULL OR t.[F] < i.[U]) AND (t.[U] IS NULL OR i.[F] < t.[U])" in sql
        assert f"THROW {RULE_ERROR}, N'The rule \"EX_H_NoOverlap\" was broken: A subject''s periods don''t overlap.', 1;" in sql

    def test_drops(self):
        assert render_drop_no_overlap("H", _NO_OVERLAP, _history(), "mssql") == (
            "DROP TRIGGER IF EXISTS [dbo].[EX_H_NoOverlap];"
        )
        assert render_drop_no_overlap("H", _NO_OVERLAP, _history(), "postgres") == (
            'ALTER TABLE "dbo"."H" DROP CONSTRAINT IF EXISTS "EX_H_NoOverlap";'
        )

    def test_create_script_adds_the_rule_after_the_foreign_keys(self):
        schema = {"H": _history(_NO_OVERLAP)}
        pg = render_create_script(schema, "1.0.0", "postgres")
        assert "CREATE EXTENSION IF NOT EXISTS btree_gist;" in pg
        assert pg.index("CREATE EXTENSION IF NOT EXISTS btree_gist;") < pg.index('CREATE TABLE "dbo"."H"')
        assert pg.index('CREATE TABLE "dbo"."H"') < pg.index('ADD CONSTRAINT "EX_H_NoOverlap" EXCLUDE')
        ms = render_create_script(schema, "1.0.0", "mssql")
        assert "GO\nCREATE OR ALTER TRIGGER [dbo].[EX_H_NoOverlap]" in ms
        assert ms.rstrip().endswith("GO")

    def test_a_schema_without_rules_needs_no_extension(self):
        assert "btree_gist" not in render_create_script({"H": _history()}, "1.0.0", "postgres")

    def test_migration_adds_a_new_rule_and_rollback_drops_it(self):
        diff = diff_schemas({"H": _history()}, {"H": _history(_NO_OVERLAP)})
        new = {"H": _history(_NO_OVERLAP)}
        fwd, rbk = render_migration(diff, new, "1.0.0", "1.1.0", "postgres", old_schema={"H": _history()})
        assert fwd.index("CREATE EXTENSION IF NOT EXISTS btree_gist;") < fwd.index('ADD CONSTRAINT "EX_H_NoOverlap"')
        assert 'DROP CONSTRAINT IF EXISTS "EX_H_NoOverlap";' in rbk
        fwd, rbk = render_migration(diff, new, "1.0.0", "1.1.0", "mssql", old_schema={"H": _history()})
        assert "GO\n\nCREATE OR ALTER TRIGGER [dbo].[EX_H_NoOverlap]" in fwd
        assert "DROP TRIGGER IF EXISTS [dbo].[EX_H_NoOverlap];" in rbk

    def test_migration_drops_a_removed_rule_and_rollback_restores_it(self):
        old, new = {"H": _history(_NO_OVERLAP)}, {"H": _history()}
        fwd, rbk = render_migration(diff_schemas(old, new), new, "1.0.0", "1.1.0", "mssql", old_schema=old)
        assert "DROP TRIGGER IF EXISTS [dbo].[EX_H_NoOverlap];" in fwd
        assert "CREATE OR ALTER TRIGGER [dbo].[EX_H_NoOverlap]" in rbk

    def test_rollback_restores_a_removed_rule_on_its_columns_as_they_were(self):
        old, new = {"H": _history(_NO_OVERLAP, logical_type="timestamptz")}, {"H": _history()}
        _, rbk = render_migration(diff_schemas(old, new), new, "1.0.0", "1.1.0", "postgres", old_schema=old)
        assert 'tstzrange("F", "U") WITH &&' in rbk
        assert rbk.index('ALTER COLUMN "F" TYPE') < rbk.index('ADD CONSTRAINT "EX_H_NoOverlap"')

    def test_a_new_table_gets_its_rules_and_a_dropped_one_gets_them_back(self):
        schema = {"H": _history(_NO_OVERLAP)}
        fwd, rbk = render_migration(diff_schemas({}, schema), schema, "1.0.0", "1.1.0", "postgres")
        assert fwd.index('CREATE TABLE "dbo"."H"') < fwd.index('ADD CONSTRAINT "EX_H_NoOverlap"')
        _, rbk = render_migration(diff_schemas(schema, {}), {}, "1.0.0", "1.1.0", "postgres", old_schema=schema)
        assert rbk.index('CREATE TABLE "dbo"."H"') < rbk.index('ADD CONSTRAINT "EX_H_NoOverlap"')


# ---------------------------------------------------------------------------
# Seed data + SchemaVersion footer tests
# ---------------------------------------------------------------------------

class TestSeedDataMigration:
    schema = {
        "Kind": _table("Kind", [_col("Kind_ID", nullable=False), _col("Name", "string")])
    }

    def test_forward_inserts_new_rows(self):
        diff = SchemaDiff(new_seed_rows={"Kind": [{"Kind_ID": 3, "Name": "New"}]})
        fwd, _ = render_migration(diff, self.schema, "1.0.0", "1.1.0", "mssql")
        assert "INSERT INTO [dbo].[Kind]" in fwd
        assert "N'New'" in fwd

    def test_rollback_deletes_inserted_rows(self):
        diff = SchemaDiff(new_seed_rows={"Kind": [{"Kind_ID": 3, "Name": "New"}]})
        _, rbk = render_migration(diff, self.schema, "1.0.0", "1.1.0", "mssql")
        assert "DELETE FROM [dbo].[Kind]" in rbk
        assert "[Kind_ID] IN (3)" in rbk


class TestSchemaVersionFooter:
    def test_forward_stamps_new_version(self):
        diff = SchemaDiff(new_tables=["T"])
        schema = {"T": _table("T", [_col("ID")])}
        fwd, _ = render_migration(diff, schema, "1.0.0", "1.1.0", "mssql", description="test bump")
        assert "INSERT INTO [dbo].[SchemaVersion]" in fwd
        assert "N'1.1.0'" in fwd
        assert "test bump" in fwd

    def test_rollback_removes_version_row(self):
        diff = SchemaDiff(new_tables=["T"])
        schema = {"T": _table("T", [_col("ID")])}
        _, rbk = render_migration(diff, schema, "1.0.0", "1.1.0", "mssql")
        assert "DELETE FROM [dbo].[SchemaVersion] WHERE [Version] = N'1.1.0';" in rbk


# ---------------------------------------------------------------------------
# Computed columns and multi-column foreign keys
# ---------------------------------------------------------------------------

def test_persisted_computed_column_renders_as_expression():
    col = {
        "name": "Hash",
        "logical_type": "binary",
        "max_length": 32,
        "nullable": True,
        "computed": "HASHBYTES('SHA2_256', [Body])",
        "persisted": True,
    }
    assert render_column_def(col, "mssql") == "[Hash] AS (CAST(HASHBYTES('SHA2_256', [Body]) AS VARBINARY(32))) PERSISTED"


def test_computed_column_not_null():
    col = {"name": "Flag", "logical_type": "boolean", "nullable": False, "computed": "CAST(1 AS bit)", "persisted": True}
    assert render_column_def(col, "mssql").endswith("PERSISTED NOT NULL")


def test_composite_foreign_key_is_one_constraint_and_diffed():
    from tools.schema_migrate.diff import composite_fks
    from tools.schema_migrate.render import _render_add_fk, _table_fks

    child = _table("Child", [{"name": "A", "logical_type": "integer"}, {"name": "B", "logical_type": "integer"}])
    child["table"]["foreign_keys"] = [
        {"name": "FK_Child_Parent", "columns": ["A", "B"], "ref_table": "Parent", "ref_columns": ["A", "B"]}
    ]
    assert len(composite_fks(child)) == 1
    sql = _render_add_fk("Child", _table_fks(child)[0], child, "mssql")
    assert sql == (
        "ALTER TABLE [dbo].[Child] ADD CONSTRAINT [FK_Child_Parent] "
        "FOREIGN KEY ([A], [B]) REFERENCES [dbo].[Parent] ([A], [B]);"
    )
    old = {"Child": _table("Child", child["table"]["columns"])}
    diff = diff_schemas(old, {"Child": child})
    assert [fk["constraint_name"] for fk in diff.new_fks["Child"]] == ["FK_Child_Parent"]


def test_added_computed_column_with_composite_fk_separates_batch_with_go_and_drops_fk_before_column():
    old = {
        "Parent": _table("Parent", [_col("A", nullable=False), _col("B", nullable=False)]),
        "Child": _table("Child", [_col("ID", nullable=False), _col("A"), _col("B")]),
    }
    new = {
        "Parent": old["Parent"],
        "Child": _table(
            "Child",
            [
                _col("ID", nullable=False),
                _col("A"),
                _col("B"),
                _col("CompA", computed="CASE WHEN [A] IS NULL THEN NULL ELSE [A] END", persisted=True),
            ],
        ),
    }
    new["Child"]["table"]["foreign_keys"] = [
        {"name": "FK_Child_Parent", "columns": ["CompA", "B"], "ref_table": "Parent", "ref_columns": ["A", "B"]}
    ]
    diff = diff_schemas(old, new)
    fwd, rbk = render_migration(diff, new, "1.0.0", "1.1.0", "mssql", old_schema=old)

    add_col_pos = fwd.index("ALTER TABLE [dbo].[Child] ADD [CompA]")
    add_fk_pos = fwd.index("ADD CONSTRAINT [FK_Child_Parent]")
    between = fwd[add_col_pos:add_fk_pos]
    assert "\nGO\n" in between

    drop_fk_pos = rbk.index("DROP CONSTRAINT [FK_Child_Parent]")
    drop_col_pos = rbk.index("DROP COLUMN [CompA]")
    assert drop_fk_pos < drop_col_pos


def _org_table(name: str, *columns: dict, org_nullable: bool = False, **extra) -> dict:
    return {
        "table": {
            "name": name,
            "columns": [
                {"name": f"{name}_ID", "logical_type": "integer", "nullable": False},
                {"name": "OrgId", "logical_type": "integer", "nullable": org_nullable},
                *columns,
            ],
            "primary_key": [f"{name}_ID"],
            **extra,
        }
    }


def _ref(column: str, table: str, **fk) -> dict:
    return {"name": column, "logical_type": "integer", "foreign_key": {"table": table, "column": f"{table}_ID", **fk}}


class TestTenantKeys:
    def test_reference_between_organization_rows_stays_in_one_organization(self):
        from tools.schema_migrate.render import render_create_script

        schema = {"Site": _org_table("Site"), "Sample": _org_table("Sample", _ref("Site_ID", "Site"))}
        sql = render_create_script(schema, "0.0.0", "mssql")
        assert "CONSTRAINT [UQ_Site_Org] UNIQUE ([OrgId], [Site_ID])" in sql
        assert (
            "ALTER TABLE [dbo].[Sample] ADD CONSTRAINT [FK_Sample_Site_ID] "
            "FOREIGN KEY ([OrgId], [Site_ID]) REFERENCES [dbo].[Site] ([OrgId], [Site_ID]);"
        ) in sql

    def test_declared_organization_key_is_reused_in_its_column_order(self):
        from tools.schema_migrate.render import tenant_keys

        person = _org_table("Person", unique_constraints=[{"name": "UQ_Person_Person_Org", "columns": ["Person_ID", "OrgId"]}])
        out = tenant_keys({"Person": person, "Event": _org_table("Event", _ref("By_ID", "Person"))})
        assert [u["name"] for u in out["Person"]["table"]["unique_constraints"]] == ["UQ_Person_Person_Org"]
        assert out["Event"]["table"]["foreign_keys"] == [
            {"name": "FK_Event_By_ID", "columns": ["By_ID", "OrgId"], "ref_table": "Person", "ref_columns": ["Person_ID", "OrgId"]}
        ]

    def test_global_and_shared_tables_keep_plain_keys(self):
        from tools.schema_migrate.render import tenant_keys

        unit = {"table": {"name": "Unit", "columns": [{"name": "Unit_ID", "logical_type": "integer"}], "primary_key": ["Unit_ID"]}}
        method = _org_table("Method", org_nullable=True, row_level_security={"shared_when_unowned": True})
        schema = {"Unit": unit, "Method": method, "Run": _org_table("Run", _ref("Unit_ID", "Unit"), _ref("Method_ID", "Method"))}
        assert tenant_keys(schema) == schema

    def test_tenant_keys_is_idempotent_and_keeps_the_input(self):
        from tools.schema_migrate.render import tenant_keys

        schema = {"Site": _org_table("Site"), "Sample": _org_table("Sample", _ref("Site_ID", "Site", constraint_name="FK_x"))}
        once = tenant_keys(schema)
        assert once["Sample"]["table"]["foreign_keys"][0]["name"] == "FK_x"
        assert tenant_keys(once) == once
        assert "foreign_key" in schema["Sample"]["table"]["columns"][2]

    def test_table_with_optional_organization_cannot_reference_owned_rows(self):
        from tools.schema_migrate.render import tenant_keys

        schema = {"Site": _org_table("Site"), "Link": _org_table("Link", _ref("Site_ID", "Site"), org_nullable=True)}
        with pytest.raises(ValueError, match="Link.Site_ID"):
            tenant_keys(schema)

    def test_migration_differ_sees_the_composite_key(self):
        from tools.schema_migrate.render import tenant_keys

        old = {"Site": _org_table("Site"), "Sample": _org_table("Sample", {"name": "Site_ID", "logical_type": "integer"})}
        new = {"Site": _org_table("Site"), "Sample": _org_table("Sample", _ref("Site_ID", "Site"))}
        diff = diff_schemas(tenant_keys(old), tenant_keys(new))
        assert [fk["constraint_name"] for fk in diff.new_fks["Sample"]] == ["FK_Sample_Site_ID"]
        assert [u["name"] for u in diff.new_unique_constraints["Site"]] == ["UQ_Site_Org"]

    def test_an_older_database_was_created_without_the_composite_key(self):
        from tools.schema_migrate.render import derives_tenant_keys, tenant_keys

        assert not derives_tenant_keys("2.10.0") and derives_tenant_keys("2.11.0") and derives_tenant_keys("3.0.0")
        schema = {"Site": _org_table("Site"), "Sample": _org_table("Sample", _ref("Site_ID", "Site"))}
        diff = diff_schemas(schema, tenant_keys(schema))
        assert [fk["columns"] for fk in diff.new_fks["Sample"]] == [["OrgId", "Site_ID"]]
