"""The sidebar names the active organization; switching reloads the app in the other one."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

HOME = str(Path(__file__).resolve().parents[2] / "app" / "Home.py")
ORGS = [
    {"org_id": 1, "name": "modelEAU", "role": "admin"},
    {"org_id": 2, "name": "Other Lab", "role": "member"},
]
ME = {"user_id": 7, "email": "a@b.c", "full_name": "Alice", "org_id": 1, "role": "admin", "is_platform_admin": False}


@pytest.fixture(autouse=True)
def _no_backend():
    """Home's onboarding lookups answer empty instead of reaching a server."""
    with patch("app.api_client._request", return_value=[]), patch("app.api_client.get_health", return_value={}):
        yield


def _signed_in(user: dict = ME) -> AppTest:
    at = AppTest.from_file(HOME)
    at.session_state["authenticated"] = True
    at.session_state["access_token"] = "tok-1"
    at.session_state["user"] = user
    at.session_state["_dev_auto_login_disabled"] = True
    return at


def _badge(at: AppTest) -> str:
    return next(m.value for m in at.sidebar.markdown if m.value.startswith("🏢"))


def test_badge_names_the_active_org_and_role():
    with patch("app.auth.list_my_orgs", return_value=ORGS):
        at = _signed_in().run()
    assert not at.exception
    assert _badge(at) == "🏢 **modelEAU** · admin"


def test_switching_clears_the_old_orgs_state_and_updates_the_badge():
    with (
        patch("app.auth.list_my_orgs", return_value=ORGS),
        patch("app.auth.api_switch_org", return_value={"access_token": "tok-2", "org_id": 2}) as switch,
        patch("app.auth.get_me", return_value={**ME, "org_id": 2, "role": "member"}),
        patch("app.auth.clear_lookup_caches") as clear,
    ):
        at = _signed_in()
        at.session_state["selected_site_id"] = 4
        at.run()
        at.sidebar.selectbox(key="_org_switch").select(2).run()

    assert not at.exception
    switch.assert_called_once_with(2)
    clear.assert_called_once()
    assert "selected_site_id" not in at.session_state
    assert at.session_state["access_token"] == "tok-2"
    assert _badge(at) == "🏢 **Other Lab** · member"


def test_single_org_shows_no_switcher():
    with patch("app.auth.list_my_orgs", return_value=ORGS[:1]):
        at = _signed_in().run()
    assert not [s for s in at.sidebar.selectbox if s.key == "_org_switch"]
