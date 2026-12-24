"""Organization — members, invites and service tokens; platform admins create organizations."""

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
    create_invite,
    create_org,
    create_service_token,
    list_org_members,
    list_service_tokens,
    remove_member,
    revoke_service_token,
    set_member_role,
)
from app.auth import get_current_user, is_platform_admin, org_role, show_invite
from app.components.generic_crud import confirm_delete_dialog
from app.components.kind_select import pick_id
from app.components.problems import explain
from app.components.schema_registry import max_length
from app.components.wording import in_words

ROLES = ["admin", "member", "guest"]
_PENDING_SECRET_KEY = "_org_pending_secret"
_PENDING_DELETE_KEY = "_org_pending_delete"


def _clear_pending_secret() -> None:
    st.session_state.pop(_PENDING_SECRET_KEY, None)


def _clear_pending_delete() -> None:
    st.session_state.pop(_PENDING_DELETE_KEY, None)


@st.dialog(
    "Copy this now — it will not be shown again",
    dismissible=True,
    on_dismiss=_clear_pending_secret,
)
def _one_time_secret_dialog(secret: dict) -> None:
    """Keep newly created tokens and invite links visible across reruns until dismissed."""
    if secret["kind"] == "token":
        st.success(
            f"Service token **{secret['label']}** created. Copy it now; it will not be shown again."
        )
        st.code(secret["token"], language=None)
    else:
        if secret.get("heading"):
            st.markdown(secret["heading"])
        show_invite(secret["invite"])
    if st.button("Done", key="org_secret_dialog_done"):
        _clear_pending_secret()
        st.rerun()


def _do_remove_member(user_id: int) -> bool:
    try:
        remove_member(user_id)
        st.toast("Member removed from organization.")
        return True
    except APIError as e:
        st.error(explain(e, action="removed"))
        return False


def _do_revoke_token(token_id: int) -> bool:
    try:
        revoke_service_token(token_id)
        st.toast("Service token revoked.")
        return True
    except APIError as e:
        st.error(explain(e, action="revoked"))
        return False


st.title("Organization")
user = get_current_user() or {}
st.caption(
    f"Organization ID {user.get('org_id')}: give it to another organization that wants to share a dataset with yours."
)


def _members() -> None:
    try:
        members = list_org_members()
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return
    st.dataframe(in_words(pd.DataFrame(members)), width="stretch", hide_index=True)
    labels = {m["user_id"]: f"{m['full_name']} <{m['email']}> ({m['role']})" for m in members}
    picked = pick_id(
        "Member",
        labels,
        key="org_member_pick",
        help="Guests reach only the campaigns they were given a role in.",
    )
    if picked is None:
        return
    role = st.selectbox(
        "Role",
        ROLES,
        index=ROLES.index(next(m["role"] for m in members if m["user_id"] == picked)),
        key="org_member_role",
        help="Admins manage members, invites and tokens; members read and add the organization's data.",
    )
    col_role, col_remove = st.columns(2)
    if col_role.button("Change role", key="org_member_set"):
        try:
            set_member_role(picked, role)
            st.rerun()
        except APIError as e:
            st.error(explain(e, action="updated"))
    if col_remove.button("Remove from organization", key="org_member_remove", type="secondary"):
        st.session_state[_PENDING_DELETE_KEY] = {
            "kind": "member",
            "id": int(picked),
            "label": labels[picked],
        }


def _invites() -> None:
    role = st.selectbox(
        "Invite as",
        ["member", "admin"],
        key="org_invite_role",
        help="Invite campaign guests from the Campaign Access page instead.",
    )
    if st.button("Create invite", key="org_invite_create", type="primary"):
        try:
            invite = create_invite(role)
            st.session_state[_PENDING_SECRET_KEY] = {"kind": "invite", "invite": invite}
        except APIError as e:
            st.error(explain(e, action="created"))


def _service_tokens() -> None:
    try:
        tokens = list_service_tokens()
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return
    if tokens:
        st.dataframe(in_words(pd.DataFrame(tokens)), width="stretch", hide_index=True)
    label = st.text_input(
        "Label",
        key="org_token_label",
        max_chars=max_length("ServiceToken", "label"),
        help="What the token is for, e.g. the importer on the plant's server.",
    )
    if st.button("Create token", key="org_token_create", type="primary", disabled=not label.strip()):
        try:
            created = create_service_token(label.strip())
            st.session_state[_PENDING_SECRET_KEY] = {
                "kind": "token",
                "label": label.strip(),
                "token": created["token"],
            }
        except APIError as e:
            st.error(explain(e, action="created"))
    live = {t["service_token_id"]: t["label"] for t in tokens if not t.get("revoked_at")}
    revoke = pick_id(
        "Revoke a token",
        live,
        key="org_token_revoke_pick",
        help="A revoked token is refused from its next request on.",
    )
    if revoke is not None and st.button("Revoke", key="org_token_revoke", type="secondary"):
        st.session_state[_PENDING_DELETE_KEY] = {
            "kind": "token",
            "id": int(revoke),
            "label": live[revoke],
        }


def _new_organization() -> None:
    name = st.text_input(
        "Name",
        key="org_new_name",
        max_chars=max_length("Organization", "name"),
        help="Organization names are unique.",
    )
    if st.button("Create organization", key="org_new_create", type="primary", disabled=not name.strip()):
        try:
            created = create_org(name.strip())
            st.session_state.pop("_my_orgs", None)
            st.session_state[_PENDING_SECRET_KEY] = {
                "kind": "invite",
                "heading": f"Created **{created['name']}**. Send this invite to its first admin:",
                "invite": created["invite"],
            }
        except APIError as e:
            st.error(explain(e, action="created"))


if org_role() == "admin":
    tab_members, tab_invites, tab_tokens = st.tabs(["Members", "Invites", "Service tokens"])
    with tab_members:
        _members()
    with tab_invites:
        _invites()
    with tab_tokens:
        _service_tokens()
else:
    st.info("Only an organization admin manages members, invites and service tokens.")

if is_platform_admin():
    st.subheader("New organization")
    _new_organization()

if pending_secret := st.session_state.get(_PENDING_SECRET_KEY):
    _one_time_secret_dialog(pending_secret)
elif pending_delete := st.session_state.get(_PENDING_DELETE_KEY):
    target_id = int(pending_delete["id"])
    if pending_delete["kind"] == "member":
        confirm_delete_dialog(
            title="organization member",
            item_label=pending_delete["label"],
            on_confirm=lambda: _do_remove_member(target_id),
            singular="organization member",
            note="They will immediately lose access to this organization's data.",
            on_dismiss=_clear_pending_delete,
        )
    else:
        confirm_delete_dialog(
            title="service token",
            item_label=pending_delete["label"],
            on_confirm=lambda: _do_revoke_token(target_id),
            singular="service token",
            note="Any importer or script using this token will stop working immediately.",
            on_dismiss=_clear_pending_delete,
        )
