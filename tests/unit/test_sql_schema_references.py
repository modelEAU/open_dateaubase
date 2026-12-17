"""Static AST guard checking SQL dbo.* and alias.column references against the schema dictionary."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from tools.schema_migrate.loader import load_schema, load_views

ROOT = Path(__file__).resolve().parents[2]

KNOWN_DRIFTED_FILES = {
    "api/v1/services/timeseries_service.py",
    "api/v1/repositories/campaign_repository.py",
    "api/v1/repositories/sensor_status_repository.py",
    "api/v1/repositories/metadata_repository.py",
}

_SQL_KEYWORDS = {
    "AND",
    "APPLY",
    "AS",
    "CROSS",
    "DELETE",
    "DELETED",
    "DISTINCT",
    "ELSE",
    "END",
    "FOR",
    "FROM",
    "FULL",
    "GROUP",
    "HAVING",
    "IN",
    "INNER",
    "INSERT",
    "INSERTED",
    "INTO",
    "IS",
    "JOIN",
    "LEFT",
    "MERGE",
    "NOLOCK",
    "NOT",
    "NULL",
    "ON",
    "OPTION",
    "OR",
    "ORDER",
    "OUTER",
    "OUTPUT",
    "RIGHT",
    "ROWLOCK",
    "SELECT",
    "SET",
    "THEN",
    "TOP",
    "UNION",
    "UPDATE",
    "USING",
    "VALUES",
    "WHEN",
    "WHERE",
    "WITH",
}

_DBO_OBJECT_RE = re.compile(r"(?:\[dbo\]|dbo)\.\[?([A-Za-z_][A-Za-z0-9_]*)\]?")
_ALIAS_BINDING_RE = re.compile(
    r"\b(?:FROM|JOIN|UPDATE)\s+(?:\[dbo\]|dbo)\.\[?([A-Za-z_][A-Za-z0-9_]*)\]?"
    r"(?:\s+AS)?\s+([A-Za-z_][A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)
_ALIAS_COLUMN_RE = re.compile(
    r"(?<!\.)\b([A-Za-z_][A-Za-z0-9_]*)\.\[?([A-Za-z_][A-Za-z0-9_]*)\]?"
)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def _load_schema_dictionary() -> tuple[set[str], dict[str, set[str]]]:
    tables = load_schema(ROOT / "schema_dictionary" / "tables")
    views = load_views(ROOT / "schema_dictionary" / "views")

    valid_objects = set(tables) | set(views)
    columns_by_object: dict[str, set[str]] = {}
    for name, table_data in tables.items():
        columns_by_object[name] = {
            col["name"] for col in table_data["table"].get("columns", [])
        }
    for name, view_data in views.items():
        columns_by_object[name] = {
            col["name"] for col in view_data["view"].get("columns", [])
        }
    return valid_objects, columns_by_object


_VALID_OBJECTS, _COLUMNS_BY_OBJECT = _load_schema_dictionary()


def _extract_sql_candidates(tree: ast.AST) -> list[tuple[int, str]]:
    """Extract string constants and f-string templates from AST, skipping docstrings."""
    candidates: list[tuple[int, str]] = []

    class _Visitor(ast.NodeVisitor):
        def visit_Expr(self, node: ast.Expr) -> None:
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                return
            self.generic_visit(node)

        def visit_Constant(self, node: ast.Constant) -> None:
            if isinstance(node.value, str):
                candidates.append((node.lineno, node.value))

        def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
            parts: list[str] = []
            for part in node.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    parts.append(part.value)
                else:
                    parts.append("__EXPR__")
                    if isinstance(part, ast.FormattedValue):
                        self.visit(part.value)
            candidates.append((node.lineno, "".join(parts)))

    _Visitor().visit(tree)
    return candidates


def _check_file_sql_references(py_file: Path) -> list[str]:
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    rel = py_file.relative_to(ROOT).as_posix()
    errors: list[str] = []

    for lineno, text in _extract_sql_candidates(tree):
        cleaned = _BLOCK_COMMENT_RE.sub("", _LINE_COMMENT_RE.sub("", text))

        for match in _DBO_OBJECT_RE.finditer(cleaned):
            obj = match.group(1)
            if "__EXPR__" in obj:
                continue
            if obj not in _VALID_OBJECTS:
                errors.append(f"{rel}:{lineno}: unknown SQL object dbo.{obj}")

        aliases: dict[str, str] = {}
        for match in _ALIAS_BINDING_RE.finditer(cleaned):
            obj, alias = match.group(1), match.group(2)
            if "__EXPR__" in obj or "__EXPR__" in alias:
                continue
            if alias.upper() in _SQL_KEYWORDS:
                continue
            if obj in _COLUMNS_BY_OBJECT:
                aliases[alias] = obj

        if not aliases:
            continue

        for match in _ALIAS_COLUMN_RE.finditer(cleaned):
            alias, col = match.group(1), match.group(2)
            if "__EXPR__" in col:
                continue
            obj = aliases.get(alias)
            if obj is not None and col not in _COLUMNS_BY_OBJECT[obj]:
                errors.append(
                    f"{rel}:{lineno}: unknown column {alias}.{col} on dbo.{obj}"
                )

    return errors


def _iter_source_files() -> list:
    files = sorted(
        [
            *(ROOT / "api").rglob("*.py"),
            *(ROOT / "src").rglob("*.py"),
        ]
    )
    params = []
    for path in files:
        rel = path.relative_to(ROOT).as_posix()
        marks = (
            [
                pytest.mark.xfail(
                    reason="Known v2.8.0 schema drift tracked in #103",
                    strict=True,
                )
            ]
            if rel in KNOWN_DRIFTED_FILES
            else []
        )
        params.append(pytest.param(path, id=rel, marks=marks))
    return params


@pytest.mark.parametrize("py_file", _iter_source_files())
def test_sql_schema_references_match_dictionary(py_file: Path) -> None:
    """Every dbo.<Object> and <alias>.<Column> in api/ and src/ must exist in v2.8.0 schema YAML."""
    errors = _check_file_sql_references(py_file)
    assert not errors, "\n".join(errors)
