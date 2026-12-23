"""Datasets — a date range over channels, shareable read-only with other organizations."""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.api_client import (
    APIError,
    create_dataset,
    list_datasets,
    share_dataset,
    unshare_dataset,
    update_dataset,
)
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, render_crud_page
from app.components.kind_select import pick_id
from app.components.moments import span
from app.components.problems import explain

_PENDING_SHARE_KEY = "_ds_pending_share"
_PENDING_REVOKE_KEY = "_ds_pending_revoke"


def _clear_pending_share() -> None:
    st.session_state.pop(_PENDING_SHARE_KEY, None)


def _clear_pending_revoke() -> None:
    st.session_state.pop(_PENDING_REVOKE_KEY, None)


def _org_display(org_id: int) -> str:
    """Format a receiving organization ID, adding its name if known in session state."""
    known = st.session_state.get("_my_orgs") or []
    name = next((o.get("name") for o in known if o.get("org_id") == org_id), None)
    return f"Organization {org_id} ({name})" if name else f"Organization {org_id}"


def _dataset_span(dataset: dict) -> str:
    start = dataset.get("start_datetime")
    end = dataset.get("end_datetime")
    if not start and not end:
        return "Not set"
    return span(start, end)


@st.dialog("Confirm read-only share", on_dismiss=_clear_pending_share)
def _confirm_share_dialog(dataset: dict, target_org_id: int) -> None:
    """Confirm sharing a dataset before granting read-only access to another org."""
    n_channels = len(dataset.get("channel_ids") or [])
    channel_text = f"{n_channels} channel" if n_channels == 1 else f"{n_channels} channels"
    date_span = _dataset_span(dataset)
    recipient = _org_display(target_org_id)

    st.warning(
        "Sharing grants read-only access to every channel in this dataset within its date range. "
        "Revoking stops further reads, but exports the receiving organization already made cannot be recalled."
    )
    rows = [
        ("Dataset", str(dataset.get("name") or dataset["dataset_id"])),
        ("Date span", date_span),
        ("Channels", channel_text),
        ("Receiving organization", recipient),
    ]
    body = "".join(
        f"<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>" for k, v in rows
    )
    st.markdown(
        f"<table class='deau-table'><tbody>{body}</tbody></table>",
        unsafe_allow_html=True,
    )

    feedback = st.container()
    col_yes, col_no, _ = st.columns([1.4, 1, 2.6])
    with col_yes:
        confirmed = st.button(
            "Confirm share", key="ds_share_confirm", type="secondary", width="stretch"
        )
    with col_no:
        cancelled = st.button("Cancel", key="ds_share_cancel", width="stretch")

    if cancelled:
        _clear_pending_share()
        st.rerun()
    if confirmed:
        with feedback:
            try:
                share_dataset(int(dataset["dataset_id"]), target_org_id)
                st.toast(f"Shared {dataset['name']} with {recipient}.")
            except APIError as e:
                st.error(explain(e, action="shared"))
                return
        _clear_pending_share()
        st.rerun()


def _do_revoke(dataset_id: int, target_org_id: int) -> bool:
    try:
        unshare_dataset(dataset_id, target_org_id)
        st.toast(f"Revoked sharing with {_org_display(target_org_id)}.")
        return True
    except APIError as e:
        st.error(explain(e, action="revoked"))
        return False


render_crud_page(
    title="Datasets",
    pk_field="dataset_id",
    form_fields=get_form_fields("dataset"),
    list_fn=list_datasets,
    create_fn=create_dataset,
    update_fn=update_dataset,
    caption="Datasets shared with your organization show who shared them; they are read-only here.",
    table="Dataset",
    row_read_only_fn=lambda r: bool(r.get("shared_by")),
)

try:
    own = [d for d in list_datasets() if not d.get("shared_by")]
except APIError as e:
    st.error(explain(e, action="loaded"))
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
    if st.button("Share read-only", key="ds_share", type="secondary"):
        st.session_state[_PENDING_SHARE_KEY] = {"dataset": dataset, "org_id": int(org_id)}
    if dataset["shared_with"]:
        revoke = pick_id(
            "Shared with",
            {o: _org_display(o) for o in dataset["shared_with"]},
            key="ds_revoke_pick",
            help="Pick an organization to stop sharing with.",
        )
        if revoke is not None and st.button("Revoke", key="ds_revoke", type="secondary"):
            st.session_state[_PENDING_REVOKE_KEY] = {
                "dataset_id": int(picked),
                "dataset_name": str(dataset["name"]),
                "org_id": int(revoke),
            }

if pending_share := st.session_state.get(_PENDING_SHARE_KEY):
    _confirm_share_dialog(pending_share["dataset"], int(pending_share["org_id"]))
elif pending_revoke := st.session_state.get(_PENDING_REVOKE_KEY):
    ds_id = int(pending_revoke["dataset_id"])
    target_org = int(pending_revoke["org_id"])
    confirm_delete_dialog(
        title="dataset share",
        item_label=f"{pending_revoke['dataset_name']} ({_org_display(target_org)})",
        on_confirm=lambda: _do_revoke(ds_id, target_org),
        singular="read-only share of",
        note="Further reads stop immediately, though exports already made cannot be recalled.",
        on_dismiss=_clear_pending_revoke,
    )
