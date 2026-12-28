"""The SQL text written in the application's source, found by parsing it.

A literal counts as SQL when it opens with a statement keyword. Docstrings
never count. A literal is *complete* when it is a whole statement: a plain
string, not a piece joined with ``+`` and not an f-string.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ("api", "src")
DATABASE_LAYER = ("api/dialect.py", "api/database.py")
OTHER_DATABASES = ("src/open_dateaubase/demo/source_files.py",)  # writes a SQLite file

_STATEMENT = re.compile(
    r"^\s*(SELECT\s|INSERT\s+INTO\s|UPDATE\s+\S+\s+SET\s|DELETE\s+FROM\s|MERGE\s|EXEC\s|DECLARE\s"
    r"|WITH\s+(RECURSIVE\s+)?\S+\s*(\([^)]*\))?\s*AS\s*\()",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SqlLiteral:
    where: str
    text: str
    complete: bool


def _docstrings(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def sql_literals() -> Iterator[SqlLiteral]:
    """Every SQL literal the application sends to its database, outside the database layer."""
    for top in SOURCE_DIRS:
        for path in sorted((ROOT / top).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in DATABASE_LAYER + OTHER_DATABASES:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            skip = _docstrings(tree)
            pieces = {
                id(side) for node in ast.walk(tree) if isinstance(node, ast.BinOp) for side in (node.left, node.right)
            }
            f_parts = {id(v) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for v in node.values}
            for node in ast.walk(tree):
                if id(node) in skip or id(node) in f_parts:
                    continue
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text, complete = node.value, id(node) not in pieces
                elif isinstance(node, ast.JoinedStr):
                    text = "".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in node.values)
                    complete = False
                else:
                    continue
                if _STATEMENT.match(text):
                    yield SqlLiteral(f"{rel}:{node.lineno}", text, complete)
