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
from app.components.kind_select import pick_id
from app.components.wording import in_words

ROLES = ["admin", "member", "guest"]

st.title("Organization")
user = get_current_user() or {}
st.caption(f"Organization ID {user.get('org_id')}: give it to another organization that wants to share a dataset with yours.")


def _members() -> None:
    try:
        members = list_org_members()
    except APIError as e:
        st.error(f"Cannot load members: {e.message}")
        return
    st.dataframe(in_words(pd.DataFrame(members)), use_container_width=True, hide_index=True)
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
    try:
        if col_role.button("Change role", key="org_member_set"):
            set_member_role(picked, role)
            st.rerun()
        if col_remove.button("Remove from organization", key="org_member_remove", type="secondary"):
            remove_member(picked)
            st.rerun()
    except APIError as e:
        st.error(e.message)


def _invites() -> None:
    role = st.selectbox(
        "Invite as",
        ["member", "admin"],
        key="org_invite_role",
        help="Invite campaign guests from the Campaign Access page instead.",
    )
    if st.button("Create invite", key="org_invite_create", type="primary"):
        try:
            show_invite(create_invite(role))
        except APIError as e:
            st.error(e.message)


def _service_tokens() -> None:
    try:
        tokens = list_service_tokens()
    except APIError as e:
        st.error(f"Cannot load service tokens: {e.message}")
        return
    if tokens:
        st.dataframe(in_words(pd.DataFrame(tokens)), use_container_width=True, hide_index=True)
    label = st.text_input(
        "Label", key="org_token_label", help="What the token is for, e.g. the importer on the plant's server."
    )
    if st.button("Create token", key="org_token_create", type="primary", disabled=not label.strip()):
        try:
            created = create_service_token(label.strip())
            st.success("Token created. Copy it now; it is shown only once.")
            st.code(created["token"], language=None)
        except APIError as e:
            st.error(e.message)
    live = {t["service_token_id"]: t["label"] for t in tokens if not t.get("revoked_at")}
    revoke = pick_id(
        "Revoke a token",
        live,
        key="org_token_revoke_pick",
        help="A revoked token is refused from its next request on.",
    )
    if revoke is not None and st.button("Revoke", key="org_token_revoke", type="secondary"):
        try:
            revoke_service_token(revoke)
            st.rerun()
        except APIError as e:
            st.error(e.message)


def _new_organization() -> None:
    name = st.text_input("Name", key="org_new_name", help="Organization names are unique.")
    if st.button("Create organization", key="org_new_create", type="primary", disabled=not name.strip()):
        try:
            created = create_org(name.strip())
            st.session_state.pop("_my_orgs", None)
            st.write(f"Created **{created['name']}**. Send this invite to its first admin:")
            show_invite(created["invite"])
        except APIError as e:
            st.error(e.message)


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
