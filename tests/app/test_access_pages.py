"""Organization, Datasets and Campaign Access pages against a mocked api_client."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from streamlit.testing.v1 import AppTest

from app.components.labels import NONE_LABEL

PAGES = Path(__file__).resolve().parents[2] / "app" / "pages"
ADMIN = {"user_id": 1, "full_name": "Ada", "email": "ada@x", "org_id": 1, "role": "admin", "is_platform_admin": False}
MEMBERS = [
    {"user_id": 1, "email": "ada@x", "full_name": "Ada", "role": "admin"},
    {"user_id": 2, "email": "bo@x", "full_name": "Bo", "role": "member"},
]
INVITE = {"invite_id": 9, "org_id": 1, "role": "member", "token": "tok-abc", "expires_at": "2026-10-21T00:00:00"}


def _page(name: str, user: dict = ADMIN, **mocks) -> tuple[AppTest, dict]:
    patches = {k: patch(f"app.api_client.{k}", v if isinstance(v, MagicMock) else MagicMock(return_value=v)) for k, v in mocks.items()}
    started = {k: p.start() for k, p in patches.items()}
    at = AppTest.from_file(str(PAGES / name))
    at.session_state["user"] = user
    return at, started


@pytest.fixture(autouse=True)
def _stop_patches():
    yield
    patch.stopall()


# --- Organization -------------------------------------------------------------


def _org(user: dict = ADMIN, **extra):
    base = dict(
        list_org_members=MEMBERS,
        list_service_tokens=[],
        create_invite=INVITE,
        set_member_role=MEMBERS[1],
        create_org={"org_id": 3, "name": "New Lab", "invite": {**INVITE, "role": "admin"}},
    )
    return _page("organization.py", user, **{**base, **extra})


def test_org_admin_sees_members_and_changes_a_role():
    at, mocks = _org()
    at.run()
    assert not at.exception
    assert len(at.dataframe) == 1
    at.selectbox(key="org_member_pick").select("Bo <bo@x> (member)").run()
    at.selectbox(key="org_member_role").select("admin").run()
    at.button(key="org_member_set").click().run()
    mocks["set_member_role"].assert_called_once_with(2, "admin")


def test_last_admin_refusal_is_shown():
    from app.api_client import APIError

    at, mocks = _org(set_member_role=MagicMock(side_effect=APIError(409, "This is the organization's last admin")))
    at.run()
    at.selectbox(key="org_member_pick").select("Ada <ada@x> (admin)").run()
    at.selectbox(key="org_member_role").select("member").run()
    at.button(key="org_member_set").click().run()
    assert any("last admin" in e.value for e in at.error)


def test_invite_shows_a_copyable_link():
    at, mocks = _org()
    at.run()
    at.button(key="org_invite_create").click().run()
    mocks["create_invite"].assert_called_once_with("member")
    assert any("?invite=tok-abc" in c.value for c in at.code)


def test_new_service_token_is_shown_once():
    at, mocks = _org(create_service_token={"service_token_id": 4, "label": "importer", "created_at": "x", "token": "sekret"})
    at.run()
    at.text_input(key="org_token_label").input("importer").run()
    at.button(key="org_token_create").click().run()
    mocks["create_service_token"].assert_called_once_with("importer")
    assert any(c.value == "sekret" for c in at.code)


def test_member_sees_no_admin_tabs():
    at, mocks = _org({**ADMIN, "role": "member"})
    at.run()
    assert not at.exception
    mocks["list_org_members"].assert_not_called()
    assert any("Only an organization admin" in i.value for i in at.info)


def test_platform_admin_creates_an_org_and_gets_its_admin_invite():
    at, mocks = _org({**ADMIN, "role": None, "is_platform_admin": True})
    at.run()
    at.text_input(key="org_new_name").input("New Lab").run()
    at.button(key="org_new_create").click().run()
    mocks["create_org"].assert_called_once_with("New Lab")
    assert any("?invite=tok-abc" in c.value for c in at.code)


# --- Datasets -----------------------------------------------------------------

OWN = {
    "dataset_id": 5, "name": "Influent Q1", "description": None, "purpose": None,
    "start_datetime": "2026-01-01T00:00:00", "end_datetime": "2026-03-31T00:00:00",
    "owner_user_id": 1, "channel_ids": [3], "shared_by": None, "shared_with": [2],
}
RECEIVED = {**OWN, "dataset_id": 6, "name": "Their data", "shared_by": "Other Lab", "shared_with": []}


def _datasets(**extra):
    return _page("datasets.py", list_datasets=[OWN, RECEIVED], list_channel_lookup=[], **extra)


def test_datasets_warn_that_exports_cannot_be_recalled():
    at, _ = _datasets()
    at.run()
    assert not at.exception
    assert any("can't be recalled" in w.value for w in at.warning)


def test_only_own_datasets_can_be_shared_and_revoked():
    at, mocks = _datasets(share_dataset=OWN, unshare_dataset=None)
    at.run()
    assert at.selectbox(key="ds_share_pick").options == [NONE_LABEL, "Influent Q1"]
    at.selectbox(key="ds_share_pick").select("Influent Q1").run()
    at.number_input(key="ds_share_org").set_value(2).run()
    at.button(key="ds_share").click().run()
    mocks["share_dataset"].assert_not_called()
    at.button(key="ds_share_confirm").click().run()
    mocks["share_dataset"].assert_called_once_with(5, 2)
    at.selectbox(key="ds_revoke_pick").select("Organization 2").run()
    at.button(key="ds_revoke").click().run()
    mocks["unshare_dataset"].assert_not_called()
    next(b for b in at.button if b.label == "Delete").click().run()
    mocks["unshare_dataset"].assert_called_once_with(5, 2)


# --- Campaign Access ----------------------------------------------------------

CAMPAIGN = {"campaign_id": 8, "name": "Spring", "start_date": "2026-04-01T00:00:00", "end_date": None}


def _campaign(user: dict = ADMIN, **extra):
    base = dict(
        list_campaigns=[CAMPAIGN],
        list_campaign_sampling_points=[{"sampling_point_id": 1, "name": "Inlet", "site_id": 1, "site_name": "WWTP"}],
        list_campaign_channels=[],
        list_campaign_lab_series=[],
        list_analysis_series_lookup=[{"analysis_series_id": 6, "name": "COD at Inlet"}],
        add_campaign_lab_series=None,
        remove_campaign_lab_series=None,
        list_campaign_members=[{"user_id": 1, "email": "ada@x", "full_name": "Ada", "role": "admin"}],
        list_org_members=MEMBERS,
        list_org_members_lookup=[{"user_id": m["user_id"], "full_name": m["full_name"], "role": m["role"]} for m in MEMBERS],
        list_channel_lookup=[{"channel_id": 3, "name": "COD-1"}],
        invite_campaign_guest={**INVITE, "role": "guest", "campaign_id": 8, "campaign_role": "viewer"},
        set_campaign_member=None,
        add_campaign_channel=None,
        get_campaign_overview={"freshness": []},
    )
    base.update(extra)
    return _page("campaign_access.py", user, **base)


def test_campaign_admin_invites_a_guest():
    at, mocks = _campaign()
    at.run()
    assert not at.exception
    at.button(key="ca_invite").click().run()
    mocks["invite_campaign_guest"].assert_called_once_with(8, "viewer")
    assert any("?invite=tok-abc" in c.value for c in at.code)


def test_campaign_admin_gives_a_role_and_adds_a_channel():
    at, mocks = _campaign()
    at.run()
    at.selectbox(key="ca_person").select("Bo <bo@x> (member)").run()
    at.selectbox(key="ca_role").select("editor").run()
    at.button(key="ca_set").click().run()
    mocks["set_campaign_member"].assert_called_once_with(8, 2, "editor")
    at.selectbox(key="ca_add_channel").select("COD-1").run()
    at.button(key="ca_add").click().run()
    mocks["add_campaign_channel"].assert_called_once_with(8, 3)


def test_campaign_admin_links_and_unlinks_a_lab_series():
    at, mocks = _campaign()
    at.run()
    at.selectbox(key="ca_add_series").select("COD at Inlet").run()
    at.button(key="ca_link").click().run()
    mocks["add_campaign_lab_series"].assert_called_once_with(8, 6)

    at, mocks = _campaign(list_campaign_lab_series=[{"analysis_series_id": 6, "linked": True}])
    at.run()
    at.selectbox(key="ca_drop_series").select("COD at Inlet").run()
    at.button(key="ca_unlink").click().run()
    mocks["remove_campaign_lab_series"].assert_called_once_with(8, 6)


def test_channels_guests_cannot_read_yet_are_pointed_out_and_added():
    freshness = [{"stream_id": 3, "kind": "sensor"}, {"stream_id": 4, "kind": "sensor"}, {"stream_id": 9, "kind": "lab"}]
    at, mocks = _campaign(
        get_campaign_overview={"freshness": freshness},
        list_campaign_channels=[{"channel_id": 4, "display_name": "pH-1"}],
    )
    at.run()
    assert [w.value for w in at.warning if "COD-1" in w.value]
    at.button(key="ca_add_unlisted").click().run()
    mocks["add_campaign_channel"].assert_called_once_with(8, 3)


def test_guest_sees_the_campaign_but_not_its_access_controls():
    from app.api_client import APIError

    at, mocks = _campaign(
        {**ADMIN, "role": "guest"},
        list_campaign_members=MagicMock(side_effect=APIError(403, "campaign admins only")),
    )
    at.run()
    assert not at.exception
    assert len(at.dataframe) == 3  # sampling points, channels and lab series
    assert not [b for b in at.button if b.key == "ca_invite"]
    mocks["list_org_members"].assert_not_called()
    mocks["list_org_members_lookup"].assert_not_called()


def test_non_org_admin_campaign_admin_uses_member_name_picker():
    member_user = {**ADMIN, "user_id": 2, "full_name": "Bo", "email": "bo@x", "role": "member"}
    at, mocks = _campaign(member_user)
    at.run()
    assert not at.exception
    mocks["list_org_members"].assert_not_called()
    mocks["list_org_members_lookup"].assert_called_once()
    assert len(at.number_input) == 0
    picker = at.selectbox(key="ca_person")
    assert "Ada (admin)" in picker.options
    assert "Bo (member)" in picker.options
    assert "read-only access in the web app" in at.selectbox(key="ca_role").help
    picker.select("Ada (admin)").run()
    at.selectbox(key="ca_role").select("editor").run()
    at.button(key="ca_set").click().run()
    mocks["set_campaign_member"].assert_called_once_with(8, 1, "editor")


def test_campaign_access_explains_api_errors_in_plain_language():
    from app.api_client import APIError

    at, _ = _campaign(
        invite_campaign_guest=MagicMock(side_effect=APIError(409, "Set the campaign's start date before inviting guests"))
    )
    at.run()
    at.button(key="ca_invite").click().run()
    assert any("Nothing was saved" in e.value and "start date" in e.value for e in at.error)
