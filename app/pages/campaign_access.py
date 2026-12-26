"""Campaign Access — a campaign's sampling points and streams; its admins manage collaborators."""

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
    add_campaign_channel,
    add_campaign_lab_series,
    get_campaign_overview,
    invite_campaign_guest,
    list_campaign_channels,
    list_campaign_lab_series,
    list_campaign_members,
    list_campaign_sampling_points,
    list_analysis_series_lookup,
    list_campaigns,
    list_channel_lookup,
    list_org_members,
    list_org_members_lookup,
    remove_campaign_channel,
    remove_campaign_lab_series,
    remove_campaign_member,
    set_campaign_member,
)
from app.auth import org_role, show_invite
from app.components.kind_select import pick_id
from app.components.problems import explain
from app.components.wording import in_words

CAMPAIGN_ROLES = ["viewer", "editor", "admin"]

st.title("Campaign Access")

try:
    campaigns = list_campaigns()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

if not campaigns:
    st.info("No campaigns to show.")
    st.stop()

names = {c["campaign_id"]: c["name"] for c in campaigns}
campaign_id = st.selectbox(
    "Campaign",
    list(names),
    format_func=lambda cid: names.get(cid, str(cid)),
    key="ca_campaign",
    help="Guests see only the campaigns they were given a role in.",
)
if campaign_id is None:
    st.stop()
campaign = next(c for c in campaigns if c["campaign_id"] == campaign_id)
st.caption(f"From {campaign.get('start_date') or 'no start date'} to {campaign.get('end_date') or 'ongoing'}")

try:
    sampling_points = list_campaign_sampling_points(campaign_id)
    channels = list_campaign_channels(campaign_id)
    lab_series = list_campaign_lab_series(campaign_id)
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

st.subheader("Sampling points")
st.dataframe(in_words(pd.DataFrame(sampling_points)), width="stretch", hide_index=True)
st.subheader("Channels")
st.caption(
    "The campaign's collaborators read these channels on Campaign Report, Equipment Report, "
    "and Campaign Data, inside the campaign's dates."
)
st.dataframe(in_words(pd.DataFrame(channels)), width="stretch", hide_index=True)
st.subheader("Lab series")
st.caption(
    "Collaborators read the lab results made for the campaign, whenever their samples were taken. "
    "A linked series also shows its other results inside the campaign's dates."
)
st.dataframe(in_words(pd.DataFrame(lab_series)), width="stretch", hide_index=True)

# Collaborators are listed to campaign admins only; anyone else gets a refusal.
try:
    collaborators = list_campaign_members(campaign_id)
except APIError:
    st.stop()

st.subheader("Collaborators")
st.dataframe(in_words(pd.DataFrame(collaborators)), width="stretch", hide_index=True)

try:
    if org_role() == "admin":
        people = {m["user_id"]: f"{m['full_name']} <{m['email']}> ({m['role']})" for m in list_org_members()}
    else:
        people = {m["user_id"]: f"{m['full_name']} ({m['role']})" for m in list_org_members_lookup()}
except APIError as e:
    st.error(explain(e, action="loaded"))
    people = {}

person = pick_id(
    "Person",
    people,
    key="ca_person",
    help="Only people already in the organization; invite a new guest below.",
)
role = st.selectbox(
    "Campaign role",
    CAMPAIGN_ROLES,
    key="ca_role",
    help=(
        "Viewers and editors have read-only access in the web app (Campaign Report, Equipment Report, "
        "Campaign Data, Campaign Access); editors can also submit campaign observations and samples "
        "via the API. Admins manage collaborators and channels."
    ),
)
col_set, col_remove = st.columns(2)
try:
    if col_set.button("Give role", key="ca_set", disabled=person is None) and person is not None:
        set_campaign_member(campaign_id, int(person), role)
        st.toast("Campaign role updated.")
        st.rerun()
    if col_remove.button("Remove from campaign", key="ca_remove", type="secondary", disabled=person is None) and person is not None:
        remove_campaign_member(campaign_id, int(person))
        st.toast("Collaborator removed from campaign.")
        st.rerun()
    if st.button("Invite a guest with this role", key="ca_invite"):
        show_invite(invite_campaign_guest(campaign_id, role))
except APIError as e:
    st.error(explain(e, action="saved"))

st.subheader("Channel list")
in_campaign = {c["channel_id"] for c in channels}
try:
    options = {c["channel_id"]: c["name"] for c in list_channel_lookup()}
except APIError as e:
    st.error(explain(e, action="loaded"))
    options = {}
add = pick_id(
    "Add a channel",
    {i: name for i, name in options.items() if i not in in_campaign},
    key="ca_add_channel",
    help="Only your organization's own channels.",
)
drop = pick_id(
    "Remove a channel",
    {i: options.get(i, f"#{i}") for i in sorted(in_campaign)},
    key="ca_drop_channel",
    help="Collaborators stop seeing its data in this campaign.",
)
try:
    measured = {f["stream_id"] for f in get_campaign_overview(campaign_id)["freshness"] if f["kind"] == "sensor"}
    unlisted = sorted(measured - in_campaign)
    if unlisted:
        st.warning(
            f"{len(unlisted)} channels of the campaign's equipment are not listed, so guests cannot read them: "
            + ", ".join(options.get(i, f"#{i}") for i in unlisted)
        )
        if st.button("Add them all", key="ca_add_unlisted"):
            for channel_id in unlisted:
                add_campaign_channel(campaign_id, channel_id)
            st.toast(f"Added {len(unlisted)} channels to the campaign.")
            st.rerun()
    if add is not None and st.button("Add", key="ca_add"):
        add_campaign_channel(campaign_id, add)
        st.toast("Channel added to the campaign.")
        st.rerun()
    if drop is not None and st.button("Remove", key="ca_drop", type="secondary"):
        remove_campaign_channel(campaign_id, drop)
        st.toast("Channel removed from the campaign.")
        st.rerun()
except APIError as e:
    st.error(explain(e, action="saved"))
    st.error(explain(e, action="saved"))

st.subheader("Lab series links")
linked = {s["analysis_series_id"] for s in lab_series if s["linked"]}
try:
    series_names = {s["analysis_series_id"]: s["name"] for s in list_analysis_series_lookup()}
    link = pick_id(
        "Link a lab series",
        {i: name for i, name in series_names.items() if i not in linked},
        key="ca_add_series",
        help="Only your organization's own lab series.",
    )
    unlink = pick_id(
        "Unlink a lab series",
        {i: series_names.get(i, f"#{i}") for i in sorted(linked)},
        key="ca_drop_series",
        help="Results made for the campaign stay visible to it.",
    )
    if link is not None and st.button("Link", key="ca_link"):
        add_campaign_lab_series(campaign_id, link)
        st.toast("Lab series linked to the campaign.")
        st.rerun()
    if unlink is not None and st.button("Unlink", key="ca_unlink", type="secondary"):
        remove_campaign_lab_series(campaign_id, unlink)
        st.toast("Lab series unlinked from the campaign.")
        st.rerun()
except APIError as e:
    st.error(explain(e, action="saved"))
