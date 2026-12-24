"""Parameters CRUD page with form-based editing."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from app.api_client import (
    create_parameter,
    delete_parameter,
    list_parameters_full,
    update_parameter,
)
from app.components.form_specs import get_form_fields
from app.components.generic_crud import render_crud_page


def _list_parameters() -> list[dict]:
    """Align ParameterOut's ``parameter_name`` with ParameterIn's ``parameter``."""
    rows = list_parameters_full()
    normalized = []
    for raw in rows:
        row = dict(raw)
        if "parameter" not in row:
            if "parameter_name" in row:
                row["parameter"] = row.pop("parameter_name")
            elif "name" in row:
                row["parameter"] = row.pop("name")
        normalized.append(row)
    return normalized


# Schema-derived; field names guarded by test_form_coverage against ParameterIn.
# (Units are managed via the ParameterHasUnit junction, not this form.)
render_crud_page(
    title="Parameters",
    pk_field="parameter_id",
    form_fields=get_form_fields("parameter"),
    list_fn=_list_parameters,
    create_fn=create_parameter,
    update_fn=update_parameter,
    delete_fn=delete_parameter,
    label_field="parameter",
    shared=True,
    table="Parameter",
)
