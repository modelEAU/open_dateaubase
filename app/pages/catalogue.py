"""Catalogue — the reference tables behind the records, each with its definition."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parents[2])
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.components import theme
from app.components.schema_registry import describe_table
from app.navigation import CATALOGUE_GROUPS

theme.inject_css()
st.title("Catalogue")
st.caption("What records are described with: the places, equipment and vocabulary they refer to.")

for group, pages in CATALOGUE_GROUPS.items():
    st.subheader(group)
    for entry in pages:
        link, definition = st.columns([1, 2.4], gap="medium")
        link.page_link(entry.path, label=entry.title)
        if entry.table:
            definition.caption(describe_table(entry.table))
