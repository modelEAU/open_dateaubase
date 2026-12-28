"""AppTest coverage for the upgraded Campaigns hub and single-screen creation flow."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "campaigns.py")
MOD = "app.api_client"

_SITES = [
    {"site_id": 1, "name": "North WRRF"},
    {"site_id": 2, "name": "South Pilot"},
]
_CAMPAIGN_KINDS = [
    {"campaign_kind_id": 10, "name": "Experiment", "description": "Controlled study"},
    {"campaign_kind_id": 11, "name": "Monitoring", "description": "Routine monitoring"},
]
_PERSONS = [
    {"person_id": 31, "label": "Ada Lovelace", "is_active": True},
    {"person_id": 32, "label": "Grace Hopper", "is_active": True},
]
_SAMPLING_POINTS = [
    {"sampling_point_id": 101, "label": "Influent"},
    {"sampling_point_id": 102, "label": "Effluent"},
]
_ALL_SAMPLING_LOCATIONS = [
    {"id": 101, "name": "Influent", "site_id": 1, "site_name": "North WRRF"},
    {"id": 102, "name": "Effluent", "site_id": 2, "site_name": "South Pilot"},
]
_CAMPAIGNS = [
    {
        "campaign_id": 50,
        "campaign_kind_id": 10,
        "campaign_kind_name": "Experiment",
        "site_ids": [1, 2],
        "site_names": ["North WRRF", "South Pilot"],
        "name": "Winter Nitrogen Study",
        "description": "Compare aeration zones across both plants.",
        "start_date": "2026-01-05T00:00:00Z",
        "end_date": None,
        "responsible_person_id": 31,
        "responsible_person_name": "Ada Lovelace",
    }
]
_OVERVIEW = {
    "campaign": _CAMPAIGNS[0],
    "watershed": None,
    "sampling_points": [
        {"id": 101, "name": "Influent", "role": "Primary"},
        {"id": 102, "name": "Effluent", "role": None},
    ],
    "data_acquisition_systems": [{"id": 1, "name": "PLC-North"}],
    "equipment": [{"equipment_id": 1, "identifier": "NH4-Probe-1"}],
    "lab_series": [
        {"stream_id": 301, "name": "COD Influent", "parameter_name": "COD", "unit_name": "mg/L"}
    ],
    "lab_panels": [],
    "annotations": [
        {
            "id": 1,
            "kind": "Note",
            "title": "Blower set-point lowered",
            "comment": "Adjusted to 1.8 mg/L DO",
            "start_time": "2026-02-01T10:00:00Z",
            "end_time": None,
            "anchor": "NH4_RAW",
        }
    ],
    "freshness": [
        {
            "stream_id": 201,
            "kind": "sensor",
            "label": "NH4_RAW",
            "first_point": "2026-01-06T00:00:00Z",
            "last_point": "2026-02-10T12:00:00Z",
        }
    ],
}
_TRACES = [
    {
        "channel_id": 201,
        "equipment_id": 1,
        "equipment_identifier": "NH4-Probe-1",
        "tag_name": "NH4_RAW",
        "sampling_point_id": 101,
        "sampling_point_label": "Influent",
        "parameter_id": 1,
        "parameter_name": "Ammonium",
        "value_kind_id": 1,
    },
    {
        "channel_id": 202,
        "equipment_id": 2,
        "equipment_identifier": "DO-Probe-2",
        "tag_name": "DO_EFF",
        "sampling_point_id": 102,
        "sampling_point_label": "Effluent",
        "parameter_id": 2,
        "parameter_name": "Dissolved Oxygen",
        "value_kind_id": 1,
    },
]
_LAB_SERIES = [
    {
        "analysis_series_id": 301,
        "name": "COD Influent",
        "parameter_name": "COD",
        "unit_name": "mg/L",
        "sampling_point_id": 101,
        "sampling_point_label": "Influent",
    },
    {
        "analysis_series_id": 302,
        "name": "TSS Effluent",
        "parameter_name": "TSS",
        "unit_name": "mg/L",
        "sampling_point_id": 102,
        "sampling_point_label": "Effluent",
    },
]


def _patch_hub(
    stack: ExitStack,
    *,
    sites=_SITES,
    overview=_OVERVIEW,
    bound_channels=None,
    create_side_effect=None,
    members_side_effect=None,
    add_channel_side_effect=None,
) -> dict[str, MagicMock]:
    mocks: dict[str, MagicMock] = {}
    stack.enter_context(patch(f"{MOD}.list_sites_lookup", return_value=sites))
    mocks["list_campaigns"] = stack.enter_context(
        patch(f"{MOD}.list_campaigns", return_value=_CAMPAIGNS)
    )
    stack.enter_context(patch(f"{MOD}.list_campaign_kinds", return_value=_CAMPAIGN_KINDS))
    stack.enter_context(patch(f"{MOD}.list_equipment_lookup", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_persons_lookup", return_value=_PERSONS))
    stack.enter_context(patch(f"{MOD}.list_sampling_points_lookup", return_value=_SAMPLING_POINTS))
    stack.enter_context(
        patch(f"{MOD}.list_all_sampling_locations", return_value=_ALL_SAMPLING_LOCATIONS)
    )
    stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=_TRACES))
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=_LAB_SERIES))
    mocks["get_campaign_overview"] = stack.enter_context(
        patch(f"{MOD}.get_campaign_overview", return_value=overview)
    )
    stack.enter_context(
        patch(
            f"{MOD}.list_events",
            return_value=[
                {
                    "event_id": 77,
                    "event_kind_name": "Sampling",
                    "start_datetime": "2026-02-02T08:30:00Z",
                    "notes": "Grab campaign kick-off",
                }
            ],
        )
    )
    stack.enter_context(
        patch(
            f"{MOD}.list_campaign_members",
            side_effect=members_side_effect,
            return_value=[
                {"user_id": 1, "full_name": "Ada Lovelace", "email": "ada@example.com", "role": "admin"},
                {"user_id": 2, "full_name": "Guest User", "email": "guest@example.com", "role": "viewer"},
            ],
        )
    )
    channels_ret = (
        bound_channels
        if bound_channels is not None
        else [{"channel_id": 201, "display_name": "NH4_RAW"}]
    )
    stack.enter_context(
        patch(f"{MOD}.list_campaign_channels", return_value=channels_ret)
    )
    stack.enter_context(
        patch(f"{MOD}.list_campaign_lab_series", return_value=[{"analysis_series_id": 301, "linked": True}])
    )
    stack.enter_context(patch(f"{MOD}.list_campaign_deployments", return_value=[]))
    mocks["create_campaign"] = stack.enter_context(
        patch(
            f"{MOD}.create_campaign",
            side_effect=create_side_effect,
            return_value={"campaign_id": 99, "name": "Summer Tracer"},
        )
    )
    mocks["set_campaign_sampling_point"] = stack.enter_context(
        patch(f"{MOD}.set_campaign_sampling_point", return_value=None)
    )
    mocks["add_campaign_channel"] = stack.enter_context(
        patch(
            f"{MOD}.add_campaign_channel",
            side_effect=add_channel_side_effect,
            return_value=None,
        )
    )
    mocks["add_campaign_lab_series"] = stack.enter_context(
        patch(f"{MOD}.add_campaign_lab_series", return_value=None)
    )
    return mocks


def test_start_campaign_requires_explicit_opt_in_for_stream_binding() -> None:
    with ExitStack() as stack:
        mocks = _patch_hub(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 1, "person_id": 32, "role": "member"}
        at.session_state["authenticated"] = True
        at.run()

        assert not at.exception
        assert at.title[0].value == "Campaigns"
        # Logged-in person is pre-selected by default
        assert at.selectbox(key="camp_new_person").value == 32

        at.text_input(key="camp_new_name").input("Summer Tracer").run()
        at.multiselect(key="camp_new_places").select(101).select(102).run()

        # Every suggested stream checkbox starts UNCHECKED (no silent exposure!)
        assert at.checkbox(key="camp_new_bind_ch_201").value is False
        assert at.checkbox(key="camp_new_bind_ch_202").value is False
        assert at.checkbox(key="camp_new_bind_lab_301").value is False
        assert at.checkbox(key="camp_new_bind_lab_302").value is False

        # Explicitly opt in to only channel 201 and lab series 301
        at.checkbox(key="camp_new_bind_ch_201").check().run()
        at.checkbox(key="camp_new_bind_lab_301").check().run()
        at.button(key="camp_new_submit").click().run()

        assert not at.exception
        mocks["create_campaign"].assert_called_once()
        created_payload = mocks["create_campaign"].call_args.args[0]
        assert created_payload["name"] == "Summer Tracer"
        assert created_payload["campaign_kind_id"] == 10
        assert created_payload["responsible_person_id"] == 32

        # Both selected sampling points are linked
        sp_calls = [c.args for c in mocks["set_campaign_sampling_point"].call_args_list]
        assert sp_calls == [(99, 101), (99, 102)]

        # ONLY explicitly checked streams were bound
        mocks["add_campaign_channel"].assert_called_once_with(99, 201)
        mocks["add_campaign_lab_series"].assert_called_once_with(99, 301)
        assert any("Summer Tracer" in s.value for s in at.success)

        # Form state and stream checkboxes were cleared on rerun (no checkbox persistence!)
        assert at.text_input(key="camp_new_name").value == ""
        assert "camp_new_bind_ch_201" not in at.session_state
        assert "camp_new_bind_lab_301" not in at.session_state
        at.multiselect(key="camp_new_places").select(101).run()
        assert at.checkbox(key="camp_new_bind_ch_201").value is False
        assert at.checkbox(key="camp_new_bind_lab_301").value is False


def test_start_campaign_without_checking_streams_binds_zero_streams() -> None:
    with ExitStack() as stack:
        mocks = _patch_hub(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

        at.text_input(key="camp_new_name").input("Quiet Study").run()
        at.multiselect(key="camp_new_places").select(101).run()
        at.button(key="camp_new_submit").click().run()

        assert not at.exception
        mocks["create_campaign"].assert_called_once()
        mocks["set_campaign_sampling_point"].assert_called_once_with(99, 101)
        mocks["add_campaign_channel"].assert_not_called()
        mocks["add_campaign_lab_series"].assert_not_called()


def test_start_campaign_validates_date_order_and_surfaces_api_errors() -> None:
    with ExitStack() as stack:
        mocks = _patch_hub(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.text_input(key="camp_new_name").input("Bad Dates").run()
        at.date_input(key="camp_new_start").set_value(date(2026, 6, 15)).run()
        at.date_input(key="camp_new_end").set_value(date(2026, 6, 1)).run()
        at.button(key="camp_new_submit").click().run()

        assert any("before the start date" in e.value for e in at.error)
        mocks["create_campaign"].assert_not_called()

    with ExitStack() as stack:
        _patch_hub(stack, create_side_effect=APIError(409, "Campaign name already exists."))
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.text_input(key="camp_new_name").input("Duplicate").run()
        at.button(key="camp_new_submit").click().run()
        assert any("already exists" in e.value for e in at.error)
        assert at.text_input(key="camp_new_name").value == "Duplicate"


def test_campaign_workspace_summary_shows_overview_access_and_links() -> None:
    with ExitStack() as stack:
        mocks = _patch_hub(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="camp_inspect_pick").select(50).run()

        assert not at.exception
        mocks["get_campaign_overview"].assert_called_once_with(50)

        all_md = "\n".join(m.value for m in at.markdown)
        assert "Winter Nitrogen Study" in all_md
        assert "North WRRF, South Pilot" in all_md
        assert "Influent" in all_md
        assert "NH4_RAW" in all_md
        assert "Blower set-point lowered" in all_md
        assert "Grab campaign kick-off" in all_md
        assert "2 collaborators" in all_md
        assert "Ada Lovelace (admin)" in all_md
        assert "1 sensor channel" in all_md

        # Direct links to Campaign Access, Campaign Report, and Data
        all_captions_and_links = " ".join(c.value for c in at.caption) + " " + " ".join(
            link.proto.label for link in at.get("page_link")
        )
        assert "Campaign Access" in all_captions_and_links
        assert "Campaign Report" in all_captions_and_links
        assert "Data" in all_captions_and_links


def test_clean_table_plain_copy_ordinal_site_filter_and_multi_site_places() -> None:
    dup_sites = [
        {"site_id": 1, "name": "Iqaluit"},
        {"site_id": 7, "name": "Iqaluit"},
    ]
    with ExitStack() as stack:
        _patch_hub(stack, sites=dup_sites)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

        assert not at.exception
        # Plain-language subtitle without schema jargon
        captions = " ".join(c.value for c in at.caption)
        assert "CampaignSamplingLocation" not in captions
        assert "defunct table" not in captions

        # Site filter uses ordinal disambiguation, never raw DB IDs
        filter_opts = at.selectbox[0].options
        assert "Iqaluit (1)" in filter_opts
        assert "Iqaluit (2)" in filter_opts
        assert "Iqaluit (#1)" not in filter_opts
        assert "Iqaluit (#7)" not in filter_opts

        # Active & Past Campaigns table has no raw Site ids / Campaign ID / kind (id) suffixes
        df = at.dataframe[0].value
        assert "Site ids" not in df.columns
        assert "Campaign ID" not in df.columns
        row = df.to_dict("records")[0]
        assert row["Campaign kind"] == "Experiment"
        assert row["Sites"] == "North WRRF, South Pilot"
        assert row["Lead"] == "Ada Lovelace"

        # Multi-site places picker displays "Site · Sampling Point" via list_all_sampling_locations
        places_widget = at.multiselect(key="camp_new_places")
        assert places_widget.format_func(101) == "North WRRF · Influent"
        assert places_widget.format_func(102) == "South Pilot · Effluent"


def test_kpi_counts_explicitly_bound_sensor_channels_without_freshness_rows() -> None:
    empty_freshness_overview = {
        **_OVERVIEW,
        "freshness": [],
    }
    with ExitStack() as stack:
        _patch_hub(
            stack,
            overview=empty_freshness_overview,
            bound_channels=[{"channel_id": 201, "display_name": "NH4_RAW"}],
        )
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="camp_inspect_pick").select(50).run()

        assert not at.exception
        sensor_kpis = [m for m in at.metric if m.label == "Sensor streams"]
        assert len(sensor_kpis) == 1
        assert sensor_kpis[0].value == "1"


def test_binding_403_with_service_token_explains_dev_token_and_guest_rbac_guard() -> None:
    # Dev service token (user_id is None) hitting 403 on channel bind gets clear explanation
    with ExitStack() as stack:
        _patch_hub(
            stack,
            add_channel_side_effect=APIError(403, "Campaign admin access required."),
        )
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": None, "role": "admin"}
        at.run()
        at.text_input(key="camp_new_name").input("Service Token Study").run()
        at.multiselect(key="camp_new_places").select(101).run()
        at.checkbox(key="camp_new_bind_ch_201").check().run()
        at.button(key="camp_new_submit").click().run()

        assert not at.exception
        assert any("development service token" in i.value for i in at.info)
        assert any("Channel binding:" in e.value for e in at.error)

    # Guest user is stopped by RBAC guard without loading campaigns
    with ExitStack() as stack:
        mocks = _patch_hub(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 9, "role": "guest"}
        at.run()
        assert not at.exception
        assert any("organization members and admins" in i.value for i in at.info)
        mocks["list_campaigns"].assert_not_called()
