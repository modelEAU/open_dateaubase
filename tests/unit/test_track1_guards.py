"""Whole-app static AST regression guards for Wave 4 Track 1.

Locks in three app-wide UI invariants so they cannot regress in future PRs:
1. No deprecated ``use_container_width`` on native Streamlit widgets (#154).
2. No direct ``delete_*`` / ``handle_delete_*`` inside a button click without
   going through ``confirm_delete_dialog`` (#130, UX-05).
3. No unallowlisted ``st.number_input`` asking researchers for raw numeric IDs
   (#133, UX-08).
"""

from __future__ import annotations

import ast
import re

from tests.paths import REPO_ROOT

APP_DIR = REPO_ROOT / "app"
PAGES_DIR = APP_DIR / "pages"

# Third-party streamlit_folium.st_folium accepts ``use_container_width: bool``
# rather than Streamlit's ``width="stretch"`` parameter.
_USE_CONTAINER_WIDTH_ALLOWED_CALLS = frozenset({"st_folium"})

# Remaining raw-ID number inputs explicitly tracked for later tracks or tenant
# privacy (cross-org IDs cannot be enumerated).
_RAW_ID_NUMBER_INPUT_ALLOWLIST: dict[str, set[str]] = {
    "app/components/event_create_form.py": {"Target ID *"},  # Wave 4 Track 2 (F12)
    "app/pages/campaign_access.py": {"User ID"},  # Wave 4 Track 4 (F21)
    "app/pages/datasets.py": {"Organization ID"},  # cross-tenant share (confirmed via dialog)
}


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return ""


def _contains_button_call(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and _call_name(sub) in {"button", "form_submit_button"}:
            return True
    return False


def _assigned_button_vars(tree: ast.AST) -> set[str]:
    """Variable names bound to st.button(...) / st.form_submit_button(...) results."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and _contains_button_call(node.value):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def _tests_button(test: ast.AST, button_vars: set[str]) -> bool:
    if _contains_button_call(test):
        return True
    return any(isinstance(sub, ast.Name) and sub.id in button_vars for sub in ast.walk(test))


def _find_direct_deletes(stmts: list[ast.stmt]) -> list[tuple[int, str]]:
    """Find delete_* / _delete / handle_delete_* calls NOT inside confirm_delete_dialog."""
    found: list[tuple[int, str]] = []

    def walk(node: ast.AST) -> None:
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name == "confirm_delete_dialog":
                return  # delete callback passed into confirmation dialog is safe
            if name == "_delete" or name.startswith(("delete_", "handle_delete_", "_handle_delete")):
                found.append((node.lineno, name))
        for child in ast.iter_child_nodes(node):
            walk(child)

    for stmt in stmts:
        walk(stmt)
    return found


def test_no_native_use_container_width_in_app() -> None:
    """Issue #154: native Streamlit widgets must use width='stretch'/'content'."""
    offenders: list[str] = []
    for path in sorted(APP_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _call_name(node) in _USE_CONTAINER_WIDTH_ALLOWED_CALLS:
                continue
            if any(kw.arg == "use_container_width" for kw in node.keywords):
                rel = path.relative_to(REPO_ROOT).as_posix()
                offenders.append(f"{rel}:{node.lineno} ({_call_name(node)})")
    assert offenders == [], f"Deprecated use_container_width found: {offenders}"


def test_no_unconfirmed_delete_in_page_button_handler() -> None:
    """Issue #130 (UX-05): destructive deletes must route through confirm_delete_dialog."""
    offenders: list[str] = []
    for path in sorted(PAGES_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        button_vars = _assigned_button_vars(tree)
        dialog_funcs = {
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and any("dialog" in ast.dump(dec) for dec in node.decorator_list)
        }

        rel = path.relative_to(REPO_ROOT).as_posix()
        stack: list[ast.AST] = [tree]
        while stack:
            node = stack.pop()
            if node in dialog_funcs:
                continue
            if isinstance(node, ast.If) and _tests_button(node.test, button_vars):
                for lineno, name in _find_direct_deletes(node.body):
                    offenders.append(f"{rel}:{lineno} calls {name}() directly inside button branch")
            stack.extend(ast.iter_child_nodes(node))
    assert offenders == [], f"Unconfirmed delete_* calls found: {offenders}"


def test_no_unallowlisted_raw_id_number_input() -> None:
    """Issue #133 (UX-08): forms must use named pickers, not raw numeric ID boxes."""
    offenders: list[str] = []
    for path in sorted(APP_DIR.rglob("*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        allowed = _RAW_ID_NUMBER_INPUT_ALLOWLIST.get(rel, set())
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_name(node) != "number_input":
                continue
            if not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                label = first.value
                if re.search(r"\bID\b", label, re.IGNORECASE) and label not in allowed:
                    offenders.append(f"{rel}:{node.lineno} ({label!r})")
    assert offenders == [], f"Unallowlisted raw-ID st.number_input found: {offenders}"
