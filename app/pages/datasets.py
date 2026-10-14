"""Datasets — a date range over channels, shareable read-only with other organizations."""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.api_client import APIError, create_dataset, list_datasets, share_dataset, unshare_dataset, update_dataset
from app.components.form_specs import get_form_fields
from app.components.generic_crud import render_crud_page
from app.components.kind_select import pick_id

render_crud_page(
    title="Datasets",
    pk_field="dataset_id",
    form_fields=get_form_fields("dataset"),
    list_fn=list_datasets,
    create_fn=create_dataset,
    update_fn=update_dataset,
    caption="Datasets shared with your organization show who shared them; they are read-only here.",
)

try:
    own = [d for d in list_datasets() if not d.get("shared_by")]
except APIError as e:
    st.error(e.message)
    st.stop()

st.subheader("Share")
st.warning(
    "Sharing lets the other organization read the dataset's channels within its dates. "
    "Revoking stops further reads, but exports they already made can't be recalled."
)
labels = {d["dataset_id"]: d["name"] for d in own}
picked = pick_id(
    "Dataset",
    labels,
    key="ds_share_pick",
    help="Only your organization's own datasets, with both dates set, can be shared.",
)
if picked is not None:
    dataset = next(d for d in own if d["dataset_id"] == picked)
    org_id = st.number_input(
        "Organization ID",
        min_value=1,
        step=1,
        key="ds_share_org",
        help="The receiving organization's ID, shown on its Organization page.",
    )
    if st.button("Share read-only", key="ds_share", type="primary"):
        try:
            share_dataset(picked, int(org_id))
            st.rerun()
        except APIError as e:
            st.error(e.message)
    if dataset["shared_with"]:
        revoke = pick_id(
            "Shared with",
            {o: f"Organization {o}" for o in dataset["shared_with"]},
            key="ds_revoke_pick",
            help="Pick an organization to stop sharing with.",
        )
        if revoke is not None and st.button("Revoke", key="ds_revoke", type="secondary"):
            try:
                unshare_dataset(picked, revoke)
                st.rerun()
            except APIError as e:
                st.error(e.message)
