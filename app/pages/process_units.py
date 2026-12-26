"""Process Units CRUD page — browse and manage the functional location hierarchy."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_process_unit,
    delete_process_unit,
    list_process_unit_types,
    list_treatment_stages,
    list_process_units,
    list_process_units_lookup,
    list_sites,
    update_process_unit,
)
from app.components.form_specs import get_form_fields
from app.components.generic_crud import render_crud_page
from app.components.labels import ALL_LABEL
from app.components.problems import explain
from app.components.wording import in_words


# ---------------------------------------------------------------------------
# Site filter
# ---------------------------------------------------------------------------

try:
    sites = list_sites()
    sites_list: list[dict] = sites.get("items", sites) if isinstance(sites, dict) else sites
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

site_options = {s["name"]: s["id"] for s in sites_list}

selected_site_name = st.selectbox(
    "Filter by site",
    options=[ALL_LABEL] + list(site_options.keys()),
    key="pu_site_filter",
    help="Show only process units belonging to this site",
)
selected_site_id: int | None = site_options.get(selected_site_name)  # type: ignore[arg-type]

# ---------------------------------------------------------------------------
# Resolve FK option lists (site-scoped where applicable)
# ---------------------------------------------------------------------------

try:
    # The API returns kinds already clustered by category. Prefixing the label
    # keeps that clustering visible in a flat selectbox — Streamlit has no
    # option groups — while substring search still finds a term by its own name.
    unit_types = list_process_unit_types()
    type_options = [
        {
            "id": t["process_unit_kind_id"],
            "label": f"{t['category']} · {t['name']}" if t.get("category") else t["name"],
            "description": t.get("description"),
        }
        for t in unit_types
    ]
except APIError:
    unit_types = []
    type_options = []

try:
    stage_options = [
        {"id": s["treatment_stage_id"], "label": s["name"], "description": s.get("description")}
        for s in list_treatment_stages()
    ]
except APIError:
    stage_options = []

try:
    parent_options = [
        {"id": u["id"], "label": f"{u['tag']} — {u['name']}", "site_id": u["site_id"]}
        for u in list_process_units_lookup()
    ]
except APIError:
    parent_options = []

# ---------------------------------------------------------------------------
# CRUD page
# ---------------------------------------------------------------------------

# Schema-derived fields (names guarded by test_form_coverage against
# ProcessUnitIn), with the FK selects wired to site-scoped option lists.
_site_scoped_options = {
    "site_id": [{"id": s["id"], "label": s["name"]} for s in sites_list],
    "process_unit_kind_id": type_options,
    "treatment_stage_id": stage_options,
    "parent_id": parent_options,
}
form_fields = []
for _f in get_form_fields("process_unit"):
    _f = dict(_f)
    if _f["name"] in _site_scoped_options:
        _f.pop("options_fn", None)
        _f["type"] = "select"
        _f["options"] = _site_scoped_options[_f["name"]]
    if _f["name"] == "parent_id":
        _f["within"] = "site_id"
    form_fields.append(_f)

render_crud_page(
    title="Process Units",
    pk_field="id",
    form_fields=form_fields,
    list_fn=lambda: list_process_units(site_id=selected_site_id),
    create_fn=lambda data: create_process_unit(data),
    update_fn=lambda pk, data: update_process_unit(pk, data),
    delete_fn=delete_process_unit,
    label_field="name",
    table="ProcessUnit",
)

# ---------------------------------------------------------------------------
# Read-only tree view
# ---------------------------------------------------------------------------

st.divider()
st.subheader("Hierarchy tree")

if selected_site_id is None:
    st.info("Select a site above to display the hierarchy tree.")
else:
    try:
        flat_units = list_process_units(site_id=selected_site_id)
    except APIError as e:
        st.error(explain(e, action="loaded"))
        flat_units = []

    if flat_units:
        # Build indented display by counting ancestors; a chain that loops stops where it repeats.
        nodes = {u["id"]: u for u in flat_units}

        def _depth(uid: int) -> int:
            seen = {uid}
            parent: int | None = nodes[uid].get("parent_id")
            depth = 0
            while parent is not None and parent in nodes and parent not in seen:
                seen.add(parent)
                depth += 1
                parent = nodes[parent].get("parent_id")
            return depth

        rows = []
        for u in flat_units:
            indent = "\u00a0\u00a0\u00a0\u00a0" * _depth(u["id"])
            rows.append(
                {
                    "P&ID Tag": f"{indent}{u['tag']}",
                    "Name": u["name"],
                    "Type": u.get("process_unit_kind_name") or "",
                    "Parent": u.get("parent_name") or "",
                    "Description": u.get("description") or "",
                }
            )
        st.dataframe(in_words(pd.DataFrame(rows)), width="stretch", hide_index=True)
    else:
        st.info("No process units defined for this site yet.")
