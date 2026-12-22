"""Each shipped package declares what it imports, and nothing it does not use.

Every image installs one package with its own extra, so a dependency declared only
for another one is missing there even though the development environment has it.
"""

import ast
import re
import sys
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
OWN_PACKAGES = {"api", "app", "table_import"}

DEMO = "src/open_dateaubase/demo"  # run from the app image, so it counts as the app's

# package -> (source folders, manifest, extras it is installed with)
PACKAGES = {
    "core": (["src/open_dateaubase"], "pyproject.toml", []),
    "api": (["api"], "pyproject.toml", ["api"]),
    "app": (["app", DEMO], "pyproject.toml", ["app"]),
    "importer": (["importer/src"], "importer/pyproject.toml", []),
}

# Declared, but loaded by another library or run as a command.
USED_WITHOUT_IMPORT = {
    "api": {
        "psycopg",  # SQLAlchemy's PostgreSQL driver
        "python-multipart",  # FastAPI's form and file parser
        "uvicorn",  # the command that serves the API
    },
    "app": {"openpyxl"},  # pandas' .xlsx reader
    "importer": {
        "pyodbc",  # SQLAlchemy's SQL Server driver
        "tzdata",  # time zones on Windows, which has none of its own
    },
}


def _name(requirement: str) -> str:
    return re.split(r"[^A-Za-z0-9._-]", requirement, maxsplit=1)[0].lower().replace("_", "-")


def _declared(manifest: str, extras: list[str]) -> tuple[set[str], set[str]]:
    """(the base dependencies, those of the extras)."""
    project = tomllib.loads((ROOT / manifest).read_text(encoding="utf-8"))["project"]
    optional = project.get("optional-dependencies", {})
    return (
        {_name(r) for r in project["dependencies"]},
        {_name(r) for extra in extras for r in optional[extra]},
    )


def _imported(package: str) -> set[str]:
    """The distributions a package's code imports."""
    folders, manifest, _ = PACKAGES[package]
    modules = set()
    for path in (path for folder in folders for path in (ROOT / folder).rglob("*.py")):
        if package == "core" and path.is_relative_to(ROOT / DEMO):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                modules.add(node.module.split(".")[0])
    installed = packages_distributions()
    third_party = modules - set(sys.stdlib_module_names) - OWN_PACKAGES
    if manifest == "pyproject.toml":
        third_party.discard("open_dateaubase")
    return {_name(installed.get(module, [module])[0]) for module in third_party}


@pytest.mark.parametrize("package", PACKAGES)
def test_every_import_is_declared(package):
    base, extra = _declared(*PACKAGES[package][1:])
    assert _imported(package) - base - extra == set()


@pytest.mark.parametrize("package", PACKAGES)
def test_every_declared_dependency_is_used(package):
    base, extra = _declared(*PACKAGES[package][1:])
    own = extra or base
    assert own - _imported(package) - USED_WITHOUT_IMPORT.get(package, set()) == set()
