"""Static AST guard banning arbitrary sleep/wait_for_timeout calls in Playwright E2E tests (#137)."""

from __future__ import annotations

import ast

from tests.paths import REPO_ROOT

E2E_DIR = REPO_ROOT / "tests" / "e2e"


def test_no_wait_for_timeout_in_e2e_tests() -> None:
    """Playwright tests must wait on DOM/JS conditions rather than fixed sleeps (#137, TST-08)."""
    offenders: list[str] = []
    for path in sorted(E2E_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            if name == "wait_for_timeout":
                rel = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"{rel}:{node.lineno}")
    assert offenders == [], f"Found forbidden Playwright wait_for_timeout calls: {offenders}"
