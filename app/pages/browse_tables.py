"""Browse Tables — read-only introspection of raw database contents.

Held back for platform admins (see Home's navigation): the raw schema is not part
of a researcher's way of working. Where it is used, it explains itself — every
column is listed with the schema dictionary's meaning — so it reads as a map of
the model rather than a wall of stored rows. Foreign-key columns are humanized
the same way the entity tables humanize them.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import APIError, list_db_tables, read_db_table
from app.components.id_format import humanize_id_columns
from app.components.problems import explain
from app.components.schema_registry import load_table


st.markdown(
    '<div class="deau-hd"><h1>Browse Tables</h1>'
    '<span class="deau-stage-note">platform admin · read-only</span></div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<p style="color:var(--ink2);max-width:70ch;margin:10px 0 14px">'
    "Raw database contents, including the columns the edit pages deliberately hide. "
    "Nothing here can be changed; use the entity pages to correct data.</p>",
    unsafe_allow_html=True,
)

try:
    tables = list_db_tables()
except APIError as exc:
    st.error(explain(exc, action="loaded"))
    st.stop()

names = [t["name"] for t in tables]
if not names:
    st.info("No browsable tables found.")
    st.stop()

selected = st.selectbox("Table", names, help="Which table of the data model to inspect.")
if selected is None:
    st.stop()

# --- What this table is, in the schema's own words -------------------------
meta = None
try:
    meta = load_table(selected)
except Exception:  # noqa: BLE001 — a missing dictionary entry is not an error
    meta = None

if meta is not None:
    desc = getattr(meta, "description", None) or getattr(meta, "comment", None)
    if desc:
        st.markdown(f'<p style="max-width:70ch">{desc}</p>', unsafe_allow_html=True)
    with st.expander("Columns — what each one means"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "column": c.name,
                        "type": c.logical_type,
                        "required": "no" if c.nullable else "yes",
                        "primary key": "yes" if c.is_pk else "",
                        "refers to": c.fk_table or "",
                        "meaning": c.description,
                    }
                    for c in meta.columns
                ]
            ),
            width="stretch",
            hide_index=True,
        )
else:
    st.caption("No schema entry for this table in the data dictionary; showing rows only.")

limit = st.slider(
    "Rows to show",
    min_value=50,
    max_value=1000,
    value=200,
    step=50,
    help="How many rows to fetch. Raise it to see more of a large table.",
)

try:
    data = read_db_table(selected, limit=limit)
except APIError as exc:
    st.error(explain(exc, action="loaded"))
    st.stop()

suffix = "  (truncated)" if data["truncated"] else ""
st.markdown(
    f'<div class="deau-apparatus" style="margin:6px 0">{data["row_count"]} rows{suffix}</div>',
    unsafe_allow_html=True,
)

frame = pd.DataFrame(data["rows"], columns=data["columns"])
pk = getattr(meta, "primary_key", None) if meta is not None else None
if isinstance(pk, (list, tuple)):
    pk = pk[0] if pk else None
try:
    frame = humanize_id_columns(frame, pk_field=pk)
except (APIError, LookupError, TypeError, ValueError) as exc:
    logging.getLogger(__name__).debug("Skipping ID humanization for %s: %s", selected, exc)

st.dataframe(frame, width="stretch", hide_index=True)
