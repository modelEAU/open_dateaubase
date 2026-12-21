"""Unit tests for tools.schema_migrate.validate."""

import pytest

from tools.schema_migrate.validate import validate_schema


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _table(name: str, columns: list[dict], primary_key: list[str] | None = None, indexes: list | None = None) -> dict:
    return {
        "_format_version": "1.0",
        "table": {
            "name": name,
            "schema": "dbo",
            "description": f"Test {name}",
            "columns": columns,
            "primary_key": primary_key if primary_key is not None else ([columns[0]["name"]] if columns else []),
            "indexes": indexes or [],
        },
    }


def _col(name: str, logical_type: str = "integer", **kwargs) -> dict:
    base = {"name": name, "logical_type": logical_type, "nullable": True}
    base.update(kwargs)
    return base


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestValidSchema:
    def test_empty_schema_is_valid(self):
        errors = validate_schema({})
        assert errors == []

    def test_simple_schema_no_fk(self):
        schema = {
            "Unit": _table("Unit", [
                _col("UnitID", "integer", nullable=False, identity=True),
                _col("Name", "string", max_length=100, nullable=False),
            ], primary_key=["UnitID"]),
        }
        errors = validate_schema(schema)
        assert errors == []

    def test_schema_with_valid_fk(self):
        schema = {
            "Parent": _table("Parent", [_col("ParentID")], primary_key=["ParentID"]),
            "Child": _table("Child", [
                _col("ChildID"),
                {
                    "name": "ParentID",
                    "logical_type": "integer",
                    "nullable": True,
                    "foreign_key": {"table": "Parent", "column": "ParentID"},
                },
            ], primary_key=["ChildID"]),
        }
        errors = validate_schema(schema)
        assert errors == []


class TestMissingFKTable:
    def test_fk_to_nonexistent_table(self):
        schema = {
            "Child": _table("Child", [
                _col("ChildID"),
                {
                    "name": "ParentID",
                    "logical_type": "integer",
                    "nullable": True,
                    "foreign_key": {"table": "Ghost", "column": "GhostID"},
                },
            ], primary_key=["ChildID"]),
        }
        errors = validate_schema(schema)
        assert any("Ghost" in e and "does not exist" in e for e in errors)


class TestMissingFKColumn:
    def test_fk_to_nonexistent_column(self):
        schema = {
            "Parent": _table("Parent", [_col("ParentID")], primary_key=["ParentID"]),
            "Child": _table("Child", [
                _col("ChildID"),
                {
                    "name": "ForeignCol",
                    "logical_type": "integer",
                    "nullable": True,
                    "foreign_key": {"table": "Parent", "column": "NoSuchColumn"},
                },
            ], primary_key=["ChildID"]),
        }
        errors = validate_schema(schema)
        assert any("NoSuchColumn" in e for e in errors)


class TestPrimaryKeyColumnNotInColumns:
    def test_pk_column_missing(self):
        schema = {
            "T": _table("T", [_col("ID")], primary_key=["NonExistentCol"]),
        }
        errors = validate_schema(schema)
        assert any("NonExistentCol" in e for e in errors)


class TestIdentityOnNonInteger:
    def test_identity_on_text_is_invalid(self):
        schema = {
            "T": _table("T", [_col("ID", "text", identity=True)]),
        }
        errors = validate_schema(schema)
        assert any("identity" in e.lower() for e in errors)

    def test_identity_on_integer_is_valid(self):
        schema = {
            "T": _table("T", [_col("ID", "integer", identity=True)]),
        }
        errors = validate_schema(schema)
        # Only check that there's no identity error
        assert not any("identity" in e.lower() for e in errors)

    def test_identity_on_biginteger_is_valid(self):
        schema = {
            "T": _table("T", [_col("ID", "biginteger", identity=True)]),
        }
        errors = validate_schema(schema)
        assert not any("identity" in e.lower() for e in errors)


class TestStringRequiresMaxLength:
    def test_string_without_max_length(self):
        schema = {
            "T": _table("T", [_col("Name", "string")]),  # no max_length
        }
        errors = validate_schema(schema)
        assert any("max_length" in e for e in errors)

    def test_string_with_max_length_is_valid(self):
        schema = {
            "T": _table("T", [_col("Name", "string", max_length=100)]),
        }
        errors = validate_schema(schema)
        assert not any("max_length" in e for e in errors)


class TestTimestampDefaults:
    @pytest.mark.parametrize("bad_default", ["CURRENT_TIMESTAMP", "GETDATE()", "GETUTCDATE()"])
    def test_non_utc_timestamp_default_is_rejected(self, bad_default):
        schema = {
            "T": _table(
                "T",
                [
                    _col("ID"),
                    _col("CreatedAt", "timestamp", default=bad_default),
                ],
                primary_key=["ID"],
            ),
        }
        errors = validate_schema(schema)
        assert any("SYSUTCDATETIME()" in e for e in errors)

    def test_sysutcdatetime_default_is_valid(self):
        schema = {
            "T": _table(
                "T",
                [
                    _col("ID"),
                    _col("CreatedAt", "timestamp", default="SYSUTCDATETIME()"),
                ],
                primary_key=["ID"],
            ),
        }
        errors = validate_schema(schema)
        assert errors == []


class TestSharedWhenUnowned:
    def _owned(self, org_nullable: bool, rls: dict | None) -> dict:
        table = _table("Method", [
            _col("Method_ID", nullable=False),
            _col("OrgId", nullable=org_nullable),
        ])
        if rls is not None:
            table["table"]["row_level_security"] = rls
        return {"Method": table}

    def test_nullable_org_with_the_marker_is_valid(self):
        assert validate_schema(self._owned(True, {"shared_when_unowned": True})) == []

    def test_nullable_org_needs_the_marker(self):
        errors = validate_schema(self._owned(True, None))
        assert any("shared_when_unowned" in e for e in errors)

    def test_marker_needs_a_nullable_org(self):
        errors = validate_schema(self._owned(False, {"shared_when_unowned": True}))
        assert any("shared_when_unowned" in e for e in errors)

    def test_marker_cannot_combine_with_shared_read(self):
        rls = {"shared_when_unowned": True, "shared_read": {"columns": ["Method_ID"], "exists": "SELECT 1"}}
        errors = validate_schema(self._owned(True, rls))
        assert any("cannot combine" in e for e in errors)


class TestViewRule:
    @staticmethod
    def _errors(rule: dict) -> list[str]:
        from tools.schema_migrate.validate import validate_views

        view = {
            "name": "vw_Bad",
            "view_definition": "SELECT 1 AS K",
            "columns": [{"name": "K", "sql_data_type": "INT"}],
            "must_stay_empty": rule,
        }
        return validate_views({"vw_Bad": {"view": view}})

    def test_a_complete_rule_is_valid(self):
        rule = {"message": "m", "checked_on": [{"table": "T", "events": ["insert", "delete"], "match": ["K"]}]}
        assert self._errors(rule) == []

    @pytest.mark.parametrize(
        "rule, fragment",
        [
            ({"checked_on": [{"table": "T", "events": ["insert"], "match": ["K"]}]}, "message is required"),
            ({"message": "m", "checked_on": []}, "at least one table"),
            ({"message": "m", "checked_on": [{"table": "T", "events": ["truncate"], "match": ["K"]}]}, "'events' must list"),
            ({"message": "m", "checked_on": [{"table": "T", "events": ["update", "insert"], "match": ["K"]}]}, "in the order"),
            ({"message": "m", "checked_on": [{"table": "T", "events": ["insert"], "match": []}]}, "'match' must name"),
            ({"message": "m", "checked_on": [{"table": "T", "events": ["insert"], "match": ["X"]}]}, "'X' is not a column"),
            (
                {"message": "m", "checked_on": [{"table": "T", "events": ["insert"], "match": ["K"], "lock": "PERFORM 1;"}]},
                "'lock' must map postgres",
            ),
            (
                {"message": "m", "checked_on": [{"table": "T", "events": ["insert"], "match": ["K"], "lock": {"mssql": "x"}}]},
                "'lock' must map postgres",
            ),
            (
                {"message": "m", "checked_on": [{"table": "T", "events": ["delete"], "match": ["K"], "lock": {"postgres": "PERFORM 1;"}}]},
                "needs an insert or update event",
            ),
        ],
    )
    def test_an_incomplete_rule_is_rejected(self, rule, fragment):
        assert any(fragment in e for e in self._errors(rule))

    def test_a_guard_may_lock_on_postgres(self):
        guard = {"table": "T", "events": ["insert"], "match": ["K"], "lock": {"postgres": "PERFORM 1;"}}
        assert self._errors({"message": "m", "checked_on": [guard]}) == []


class TestNoOverlap:
    @staticmethod
    def _errors(rule: dict, primary_key: list[str] | None = None) -> list[str]:
        doc = _table(
            "History",
            [
                _col("History_ID", nullable=False),
                _col("Subject_ID", nullable=False),
                _col("Label", "string", max_length=10),
                _col("ValidFrom", "timestamp", nullable=False),
                _col("ValidTo", "timestamp"),
                _col("Note", "string", max_length=10, nullable=False),
            ],
            primary_key=primary_key,
        )
        doc["table"]["no_overlap"] = [rule]
        return validate_schema({"History": doc})

    rule = {
        "name": "EX_History_NoOverlap",
        "partition_by": ["Subject_ID"],
        "period": ["ValidFrom", "ValidTo"],
        "message": "A subject has one period at a time.",
    }

    def test_a_complete_rule_is_valid(self):
        assert self._errors(self.rule) == []

    @pytest.mark.parametrize(
        "change, fragment",
        [
            ({"name": ""}, "name is required"),
            ({"message": " "}, "message is required"),
            ({"partition_by": []}, "'partition_by' must name"),
            ({"partition_by": ["Nope"]}, "'Nope' is not a column"),
            ({"partition_by": ["Label"]}, "'Label' must be NOT NULL"),
            ({"period": ["ValidFrom"]}, "'period' must name a start and an end column"),
            ({"period": ["ValidTo", "ValidFrom"]}, "'ValidTo' must be NOT NULL"),
            ({"period": ["Note", "ValidTo"]}, "'Note' must be a timestamp"),
            ({"period": ["ValidFrom", "Nope"]}, "'Nope' is not a column"),
        ],
    )
    def test_an_incomplete_rule_is_rejected(self, change, fragment):
        errors = self._errors({**self.rule, **change})
        assert any(fragment in e for e in errors), errors

    def test_the_table_needs_a_primary_key(self):
        assert any("needs a primary key" in e for e in self._errors(self.rule, primary_key=[]))
