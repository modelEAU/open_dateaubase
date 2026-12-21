"""AST-based guards on the layer boundaries of the API.

Verifies:
- Services and repositories do not import FastAPI.
- ``api/v1/dependencies.py`` does not import ``api/v1/endpoints``.
- ``api/v1/repositories`` do not import ``api/v1/services``.
- ``api/v1/endpoints``, ``api/v1/services``, and ``api/v1/dependencies.py``
  never call ``.cursor()`` directly.
- Importing ``api.main`` has no startup side effects (no auth secret check or
  directory creation at import time).
- Only the database layer (``api/database.py``, ``api/dialect.py``) commits or rolls back: the request (``get_db``) or a
  ``transaction`` block is the unit of work, never a repository call.
- Every ``get_db`` dependency ends before the response is sent, so a failed
  commit reaches the client as an error.
- Only the database layer imports a database driver.
- Only the database layer sets the organization and user a connection acts for:
  PostgreSQL lets any session change ``app.org_id``, so nothing else may name it.
"""

from __future__ import annotations

import ast
from typing import TypeGuard
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
API_V1 = REPO_ROOT / "api" / "v1"
DATABASE_LAYER = {REPO_ROOT / "api" / "database.py", REPO_ROOT / "api" / "dialect.py"}


def _iter_py_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.py") if p.is_file())


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imported_targets(tree: ast.Module) -> list[str]:
    targets: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            targets.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            module = node.module or ""
            targets.append(f"{prefix}{module}")
            for alias in node.names:
                if module:
                    targets.append(f"{prefix}{module}.{alias.name}")
                else:
                    targets.append(f"{prefix}{alias.name}")
    return targets


def _cursor_call_lines(tree: ast.Module) -> list[int]:
    lines: list[int] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "cursor"
        ):
            lines.append(node.lineno)
    return lines


def test_services_do_not_import_fastapi() -> None:
    offenders: list[str] = []
    for path in _iter_py_files(API_V1 / "services"):
        for target in _imported_targets(_parse(path)):
            if target == "fastapi" or target.startswith("fastapi."):
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {target}")
    assert not offenders, f"Services must not import fastapi: {offenders}"


def test_repositories_do_not_import_fastapi() -> None:
    offenders: list[str] = []
    for path in _iter_py_files(API_V1 / "repositories"):
        for target in _imported_targets(_parse(path)):
            if target == "fastapi" or target.startswith("fastapi."):
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {target}")
    assert not offenders, f"Repositories must not import fastapi: {offenders}"


def test_dependencies_do_not_import_endpoints() -> None:
    dep_file = API_V1 / "dependencies.py"
    offenders = [
        target
        for target in _imported_targets(_parse(dep_file))
        if target.startswith("api.v1.endpoints")
        or target.startswith(".endpoints")
    ]
    assert not offenders, f"dependencies.py must not import endpoints: {offenders}"


def test_repositories_do_not_import_services() -> None:
    offenders: list[str] = []
    for path in _iter_py_files(API_V1 / "repositories"):
        for target in _imported_targets(_parse(path)):
            if (
                target.startswith("api.v1.services")
                or target.startswith("..services")
            ):
                offenders.append(f"{path.relative_to(REPO_ROOT)}: {target}")
    assert not offenders, f"Repositories must not import services: {offenders}"


def test_no_direct_cursor_calls_outside_repositories() -> None:
    files = [
        *_iter_py_files(API_V1 / "endpoints"),
        *_iter_py_files(API_V1 / "services"),
        API_V1 / "dependencies.py",
    ]
    offenders: list[str] = []
    for path in files:
        lines = _cursor_call_lines(_parse(path))
        if lines:
            offenders.append(f"{path.relative_to(REPO_ROOT)}:{lines}")
    assert not offenders, (
        "Direct .cursor() calls belong in repositories only, found in: "
        f"{offenders}"
    )


def _iter_api_py_files() -> list[Path]:
    return sorted(p for p in (REPO_ROOT / "api").rglob("*.py") if p.is_file())


def test_only_the_database_module_ends_transactions() -> None:
    offenders: list[str] = []
    for path in _iter_api_py_files():
        if path in DATABASE_LAYER:
            continue
        for node in ast.walk(_parse(path)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"commit", "rollback"}
            ):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno} .{node.func.attr}()")
    assert not offenders, (
        "The request or a `transaction` block owns commit and rollback; found: "
        f"{offenders}"
    )


def _is_get_db_dependency(node: ast.AST) -> TypeGuard[ast.Call]:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "Depends"
        and bool(node.args)
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "get_db"
    )


def test_every_get_db_dependency_ends_before_the_response() -> None:
    offenders: list[str] = []
    for path in _iter_api_py_files():
        for node in ast.walk(_parse(path)):
            if not _is_get_db_dependency(node):
                continue
            scope = next((kw.value for kw in node.keywords if kw.arg == "scope"), None)
            if not (isinstance(scope, ast.Constant) and scope.value == "function"):
                offenders.append(f"{path.relative_to(REPO_ROOT)}:{node.lineno}")
    assert not offenders, (
        'Depends(get_db) needs scope="function" so the commit runs before the response: '
        f"{offenders}"
    )


_DRIVERS = ("pyodbc", "psycopg", "psycopg2")


def test_only_the_database_layer_imports_a_driver() -> None:
    offenders: list[str] = []
    for root in ("api", "src", "app"):
        for path in sorted((REPO_ROOT / root).rglob("*.py")):
            if path in DATABASE_LAYER:
                continue
            offenders.extend(
                f"{path.relative_to(REPO_ROOT)} imports {target}"
                for target in _imported_targets(_parse(path))
                if target.split(".")[0] in _DRIVERS
            )
    assert not offenders, f"Only api/database.py and api/dialect.py may import a database driver; found: {offenders}"


_SESSION_STAMP_MARKERS = ("app.org_id", "app.user_id", "set_config", "sp_set_session_context")


def test_only_the_database_layer_stamps_the_session() -> None:
    offenders: list[str] = []
    for root in ("api", "src", "app"):
        for path in sorted((REPO_ROOT / root).rglob("*.py")):
            if path in DATABASE_LAYER:
                continue
            for node in ast.walk(_parse(path)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    lowered = node.value.lower()
                    offenders.extend(
                        f"{path.relative_to(REPO_ROOT)}:{node.lineno} {marker}"
                        for marker in _SESSION_STAMP_MARKERS
                        if marker in lowered
                    )
    assert not offenders, f"Only api/database.py may stamp a connection's organization or user; found: {offenders}"


def test_importing_api_main_has_no_startup_side_effects() -> None:
    """`api/main.py` must keep startup side effects inside `lifespan`, not module scope."""
    import api.main

    main_path = REPO_ROOT / "api" / "main.py"
    tree = _parse(main_path)

    top_level_calls: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    top_level_calls.append(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    top_level_calls.append(node.func.attr)

    for forbidden in ("configure_logging", "require_auth_secret", "mkdir"):
        assert forbidden not in top_level_calls, (
            f"{forbidden}() must run in lifespan, not at api/main.py module scope"
        )
    assert api.main.app.router.lifespan_context is not None
