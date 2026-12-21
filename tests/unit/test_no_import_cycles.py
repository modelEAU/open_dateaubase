"""CI guard: fail if any circular import cycle exists across the codebase.

Uses Python's ``ast`` module and Tarjan's strongly connected components (SCC)
algorithm across ``api/``, ``app/``, ``src/open_dateaubase/``, and
``importer/src/table_import/``, inspecting both top-level and function-body
(lazy) imports.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

SCAN_ROOTS: list[tuple[Path, Path]] = [
    (REPO_ROOT / "api", REPO_ROOT),
    (REPO_ROOT / "app", REPO_ROOT),
    (REPO_ROOT / "src" / "open_dateaubase", REPO_ROOT / "src"),
    (REPO_ROOT / "importer" / "src" / "table_import", REPO_ROOT / "importer" / "src"),
]


def discover_modules(scan_roots: list[tuple[Path, Path]] = SCAN_ROOTS) -> dict[str, Path]:
    """Map dotted module names to file paths across all scanned package trees."""
    modules: dict[str, Path] = {}
    for scan_dir, pkg_root in scan_roots:
        if not scan_dir.exists():
            continue
        for py_file in sorted(scan_dir.rglob("*.py")):
            rel = py_file.relative_to(pkg_root)
            parts = list(rel.with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            if parts:
                modules[".".join(parts)] = py_file
    return modules


def _resolve_import_targets(
    mod_name: str,
    mod_path: Path,
    node: ast.Import | ast.ImportFrom,
) -> list[str]:
    """Return candidate dotted module names referenced by an AST import node."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    if node.level == 0:
        base = node.module or ""
    else:
        pkg_parts = mod_name.split(".")
        base_parts = pkg_parts if mod_path.name == "__init__.py" else pkg_parts[:-1]
        up = node.level - 1
        if up > 0:
            base_parts = base_parts[:-up] if up <= len(base_parts) else []
        if node.module:
            base_parts = [*base_parts, *node.module.split(".")]
        base = ".".join(base_parts)

    candidates: list[str] = [base] if base else []
    for alias in node.names:
        if alias.name != "*":
            candidates.append(f"{base}.{alias.name}" if base else alias.name)
    return candidates


def build_import_graph(modules: dict[str, Path]) -> dict[str, set[str]]:
    """Build directed module import graph (top-level and lazy imports)."""
    adj: dict[str, set[str]] = {m: set() for m in modules}
    for mod_name, mod_path in modules.items():
        source = mod_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(mod_path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for target in _resolve_import_targets(mod_name, mod_path, node):
                    if target in modules and target != mod_name:
                        adj[mod_name].add(target)
    return adj


def tarjan_scc(graph: dict[str, set[str]]) -> list[list[str]]:
    """Return all strongly connected components of size >= 2 using Tarjan's algorithm."""
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)

        for w in sorted(graph.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            scc: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == v:
                    break
            if len(scc) >= 2:
                cycles.append(sorted(scc))

    for node in sorted(graph):
        if node not in indices:
            strongconnect(node)

    return cycles


def test_tarjan_detects_lazy_and_direct_cycles() -> None:
    """Self-test: Tarjan SCC catches cycles and passes strict DAGs."""
    dag = {"a": {"b"}, "b": {"c"}, "c": set()}
    assert tarjan_scc(dag) == []

    cyclic = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}
    assert tarjan_scc(cyclic) == [["a", "b", "c"]]


def test_no_circular_imports_in_repo() -> None:
    """No strongly connected component of size >= 2 may exist across the repo."""
    modules = discover_modules()
    assert len(modules) > 50, f"Expected >50 modules, found {len(modules)}"
    graph = build_import_graph(modules)
    cycles = tarjan_scc(graph)

    if cycles:
        details = []
        for scc in cycles:
            scc_set = set(scc)
            edges = [f"  {u} -> {v}" for u in scc for v in sorted(graph[u] & scc_set)]
            details.append("Cycle: " + " <-> ".join(scc) + "\n" + "\n".join(edges))
        raise AssertionError("Circular imports detected:\n" + "\n".join(details))
