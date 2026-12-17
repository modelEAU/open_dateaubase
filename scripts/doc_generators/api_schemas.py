"""Generate API Pydantic base schemas (``api/v1/schemas/_generated.py``) from YAML."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_LOGICAL_TO_PYTHON: dict[str, str] = {
    "integer": "int",
    "biginteger": "int",
    "smallinteger": "int",
    "float": "float",
    "float32": "float",
    "float64": "float",
    "decimal": "Decimal",
    "boolean": "bool",
    "string": "str",
    "text": "str",
    "timestamp": "datetime",
    "timestamptz": "datetime",
    "date": "date",
    "binary": "bytes",
    "binary_large": "bytes",
}

_EXCLUDED_COLUMNS = frozenset({"OrgId", "OwnerAccount_ID"})


def to_snake(name: str) -> str:
    """Convert PascalCase/CamelCase SQL column name to snake_case API field name."""
    s = re.sub(r"([a-z\d])([A-Z])", r"\1_\2", name)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return s.lower()


def _parse_python_default(col: dict[str, Any]) -> Any:
    """Return a Python literal default if the YAML column has a static literal default."""
    raw = col.get("default")
    if raw is None:
        return None
    ltype = col.get("logical_type", "string")
    if ltype == "boolean" and isinstance(raw, bool):
        return raw
    if ltype in ("integer", "biginteger", "smallinteger") and isinstance(raw, int):
        return raw
    if ltype in ("float", "float32", "float64") and isinstance(raw, (int, float)):
        return float(raw)
    if ltype in ("string", "text") and isinstance(raw, str):
        # YAML SQL string literals are quoted like "'FileSystem'"
        if len(raw) >= 2 and raw.startswith("'") and raw.endswith("'"):
            return raw[1:-1]
    return None


def _editable_columns(table: dict[str, Any]) -> list[dict[str, Any]]:
    primary_keys = set(table.get("primary_key", []))
    return [
        col
        for col in table.get("columns", [])
        if not (col["name"] in primary_keys and col.get("identity", False))
        and "computed" not in col
        and col["name"] not in _EXCLUDED_COLUMNS
    ]


def render_api_schemas_source(schema: dict[str, dict[str, Any]]) -> str:
    """Render Python source code for ``api/v1/schemas/_generated.py``."""
    used_types: set[str] = set()
    for table_doc in schema.values():
        for col in _editable_columns(table_doc["table"]):
            py_type = _LOGICAL_TO_PYTHON.get(col.get("logical_type", "string"), "str")
            used_types.add(py_type)

    lines: list[str] = [
        '"""AUTO-GENERATED from schema_dictionary/tables/*.yaml — DO NOT EDIT BY HAND.',
        "",
        "Regenerate via: python scripts/generate_from_yaml.py ...",
        '"""',
        "",
        "from __future__ import annotations",
        "",
    ]

    datetime_imports: list[str] = []
    if "date" in used_types:
        datetime_imports.append("date")
    if "datetime" in used_types:
        datetime_imports.append("datetime")
    if datetime_imports:
        lines.append(f"from datetime import {', '.join(sorted(datetime_imports))}")
    if "Decimal" in used_types:
        lines.append("from decimal import Decimal")
    if datetime_imports or "Decimal" in used_types:
        lines.append("")

    lines.append("from pydantic import BaseModel, Field")
    lines.append("")

    for table_name, table_doc in sorted(schema.items()):
        table = table_doc["table"]
        cols = _editable_columns(table)

        lines.append("")
        lines.append(f"class {table_name}Base(BaseModel):")
        table_desc = " ".join((table.get("description") or "").split())
        if table_desc:
            lines.append(f'    """{table_desc}"""')
            lines.append("")

        if not cols:
            lines.append("    pass")
            lines.append("")
            continue

        for col in cols:
            field_name = to_snake(col["name"])
            ltype = col.get("logical_type", "string")
            py_type = _LOGICAL_TO_PYTHON.get(ltype, "str")
            nullable = col.get("nullable", True)
            max_len = col.get("max_length")
            desc = " ".join((col.get("description") or "").split())

            field_args: list[str] = []
            if nullable:
                annotation = f"{py_type} | None"
                field_args.append("default=None")
            else:
                annotation = py_type
                py_default = _parse_python_default(col)
                if py_default is not None:
                    field_args.append(f"default={py_default!r}")

            if ltype == "string" and isinstance(max_len, int):
                field_args.append(f"max_length={max_len}")

            if desc:
                field_args.append(f"description={desc!r}")

            field_call = f"Field({', '.join(field_args)})"
            lines.append(f"    {field_name}: {annotation} = {field_call}")

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_api_schemas(schema: dict[str, dict[str, Any]], output_path: Path) -> Path:
    """Write ``_generated.py`` from canonical table YAML dicts."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = render_api_schemas_source(schema)
    output_path.write_text(content, encoding="utf-8")
    return output_path
