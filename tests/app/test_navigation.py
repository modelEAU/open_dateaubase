"""Every page is reachable, every link leads to a registered page, and nobody is sent
to a page the API will refuse them."""

from __future__ import annotations

import ast
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app import navigation
from app.api_client import APIError
from app.components.recording import ALL_DONE, STAGE_ACTIONS
from app.components.schema_registry import describe_table

APP_DIR = Path(__file__).resolve().parents[2] / "app"
HOME = str(APP_DIR / "Home.py")

CAMPAIGNS = [
    {"campaign_id": 1, "name": "A first campaign", "start_date": "2023-01-01", "end_date": "2023-06-01"},
    {"campaign_id": 2, "name": "Z latest campaign", "start_date": "2026-01-01", "end_date": None},
]
OVERVIEW = {
    "campaign": {"name": "Z latest campaign", "site_names": [], "start_date": "2026-01-01"},
    "sampling_points": [], "equipment": [], "data_acquisition_systems": [],
    "freshness": [], "lab_series": [], "lab_panels": [], "annotations": [],
}
EMPTY_CAL_LISTING = {"sensors": [], "unclassified_count": 0}


def _files(sections: dict) -> set[str]:
    return {p.file for pages in sections.values() for p in pages}


def _home(
    role: str | None,
    *,
    campaigns=CAMPAIGNS,
    overview=None,
    cal_listing=EMPTY_CAL_LISTING,
) -> tuple[AppTest, list[int]]:
    """Run Home signed in as ``role``; returns the page and the campaigns it asked about."""
    asked: list[int] = []

    def get_overview(campaign_id):
        asked.append(campaign_id)
        if isinstance(overview, Exception):
            raise overview
        return OVERVIEW

    with (
        patch("app.api_client.get_health", return_value={"api_version": "x", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=campaigns),
        patch("app.api_client.get_campaign_overview", side_effect=get_overview),
        patch("app.api_client.list_sensors_by_last_calibration", return_value=cal_listing),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        user = {"user_id": 1, "full_name": "T", "email": "t@example.com"}
        if role is not None:
            user["role"] = role
        at.session_state["user"] = user
        at.run()
    assert not at.exception
    return at, asked


def _links(at: AppTest) -> set[str]:
    return {link.proto.label for link in at.get("page_link")}


def test_every_page_file_is_registered():
    on_disk = {f.name for f in (APP_DIR / "pages").glob("*.py") if f.name != "__init__.py"}
    assert {p.file for p in navigation.all_pages()} == on_disk


def test_every_page_is_listed_once():
    listed = [
        p.file
        for g in (navigation.SIDEBAR, navigation.SETTINGS_GROUPS, navigation.CATALOGUE_GROUPS)
        for ps in g.values()
        for p in ps
    ] + [navigation.AUDIT_LOG.file, navigation.BROWSE_TABLES.file]
    assert len(listed) == len(set(listed))


def _titles(file: str) -> set[str]:
    """The literal titles a page file prints: ``st.title``, a CRUD page's ``title``, a runhead's ``h1``."""
    found: set[str] = set()
    for node in ast.walk(ast.parse((APP_DIR / "pages" / file).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.update(re.findall(r"<h1>(.*?)</h1>", node.value))
        elif isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            args = node.args[:1] if name == "title" else []
            if name == "render_crud_page":
                args = [k.value for k in node.keywords if k.arg == "title"]
            found.update(a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return found


@pytest.mark.parametrize("entry", navigation.all_pages(), ids=lambda p: p.file)
def test_a_page_is_titled_as_the_sidebar_names_it(entry):
    assert entry.title in _titles(entry.file)


def test_every_catalogue_entry_has_a_dictionary_definition():
    undefined = [
        p.title
        for pages in navigation.CATALOGUE_GROUPS.values()
        for p in pages
        if not (p.table and describe_table(p.table))
    ]
    assert undefined == []


def test_admin_pages_are_offered_only_to_the_accounts_that_may_use_them():
    member_sidebar = _files(navigation.sidebar_for("member", False))
    member_hidden = {p.file for p in navigation.hidden_for("member", False)}
    admin_hidden = {p.file for p in navigation.hidden_for("admin", False)}
    platform_hidden = {p.file for p in navigation.hidden_for("member", True)}
    both_hidden = {p.file for p in navigation.hidden_for("admin", True)}

    assert not member_sidebar & {"Audit_Log.py", "browse_tables.py"}
    assert not member_hidden & {"Audit_Log.py", "browse_tables.py"}
    assert "Audit_Log.py" in admin_hidden and "browse_tables.py" not in admin_hidden
    assert "browse_tables.py" in platform_hidden and "Audit_Log.py" not in platform_hidden
    assert {"Audit_Log.py", "browse_tables.py"} <= both_hidden


def test_a_guest_is_offered_only_their_campaigns_pages():
    guest_nav = navigation.sidebar_for("guest", False)
    assert _files(guest_nav) == {
        "campaign_story.py",
        "equipment_story.py",
        "campaign_data.py",
        "campaign_access.py",
    }
    assert [p.title for p in guest_nav["Campaigns"]] == [
        "Campaign Report",
        "Equipment Report",
        "Campaign Data",
        "Campaign Access",
    ]
    assert navigation.hidden_for("guest") == ()


def test_navigation_fails_closed_for_none_or_unknown_role():
    assert navigation.sidebar_for(None, False) == {}
    assert navigation.sidebar_for("unknown", True) == {}
    assert navigation.hidden_for(None, False) == ()
    assert navigation.hidden_for("unknown", False) == ()
    assert [p.file for p in navigation.hidden_for(None, True)] == ["browse_tables.py"]
    assert [p.file for p in navigation.hidden_for("unknown", True)] == ["browse_tables.py"]


def test_story_pages_are_named_reports_and_key_pages_are_registered():
    assert navigation.page("campaign_story.py").title == "Campaign Report"
    assert navigation.page("equipment_story.py").title == "Equipment Report"
    assert navigation.page("sampling_locations.py").title == "Sampling Locations"
    assert navigation.page("Audit_Log.py").title == "Audit Log"


@pytest.mark.parametrize("action", [*STAGE_ACTIONS.values(), ALL_DONE])
def test_every_next_action_leads_to_a_registered_page(action):
    assert navigation.page(action[3])


def test_home_links_to_the_pages_it_names():
    at, _ = _home("member")
    assert {
        "Add Results",
        "Open Plant",
        "Explore Data",
        "Plant",
        "Data",
        "Calibration & Fouling",
        "Campaigns",
        "Settings",
    } <= _links(at)
    assert "Add results" not in _links(at)


def test_home_opens_on_the_latest_campaign_and_loads_it_once():
    _, asked = _home("member")
    assert asked == [2]


def test_home_prefers_active_campaign_over_newer_ended_campaign():
    campaigns = [
        {"campaign_id": 1, "name": "Newer Ended", "start_date": "2025-06-01", "end_date": "2025-07-01"},
        {"campaign_id": 2, "name": "Older Active", "start_date": "2024-01-01", "end_date": None},
    ]
    _, asked = _home("member", campaigns=campaigns)
    assert asked == [2]


def test_home_fails_closed_when_user_has_no_active_role():
    at, asked = _home(None)
    assert asked == []
    assert any("active role" in i.value for i in at.info)
    assert _links(at) == set()


def test_the_next_action_opens_its_page():
    at, _ = _home("member")
    button = at.button(key="home_next_action")
    assert button.label == "Open Plant"
    with (
        patch("app.api_client.get_health", return_value={}),
        patch("app.api_client.list_campaigns", return_value=CAMPAIGNS),
        patch("app.api_client.get_campaign_overview", return_value=OVERVIEW),
        patch("app.api_client.list_sensors_by_last_calibration", return_value=EMPTY_CAL_LISTING),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
        patch("streamlit.switch_page") as switch,
    ):
        button.click().run()
    switch.assert_called_once_with("pages/plant.py")


def test_a_guest_sees_their_campaigns_and_no_refused_request():
    at, asked = _home("guest")
    assert asked == []
    shown = " ".join(m.value for m in at.markdown)
    assert "A first campaign" in shown and "Z latest campaign" in shown
    assert _links(at) == {
        "Campaign Report",
        "Equipment Report",
        "Read their measurements",
        "See their sampling points and channels",
    }


def test_a_campaign_that_fails_to_load_is_reported_beside_the_links():
    at, _ = _home("member", overview=APIError(503, "down"))
    assert any("Nothing was loaded" in e.value for e in at.error)
    assert "Add Results" in _links(at)


def test_every_page_carries_the_stylesheet_exactly_once():
    at, _ = _home("member")
    assert sum("--canvas:" in m.value for m in at.markdown) == 1
    calls = [f.name for f in (APP_DIR / "pages").glob("*.py") if "inject_css" in f.read_text(encoding="utf-8")]
    assert calls == []


def test_the_catalogue_links_to_every_entry():
    with (
        patch("app.api_client.get_health", return_value={}),
        patch("app.api_client.list_campaigns", return_value=[]),
        patch("app.api_client.list_sensors_by_last_calibration", return_value=EMPTY_CAL_LISTING),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {"user_id": 1, "full_name": "T", "email": "t@example.com", "role": "member"}
        at.run()
        at.switch_page("pages/catalogue.py").run()
    assert not at.exception
    expected = {p.title for pages in navigation.CATALOGUE_GROUPS.values() for p in pages}
    assert _links(at) == expected
