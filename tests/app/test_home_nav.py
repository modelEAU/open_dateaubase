"""A signed-out visitor gets the login screen and nothing that implies a session."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

HOME = str(Path(__file__).resolve().parents[2] / "app" / "Home.py")


def _run_signed_out() -> AppTest:
    at = AppTest.from_file(HOME)
    at.session_state["authenticated"] = False
    at.session_state["user"] = None
    at.session_state["access_token"] = None
    # Dev auto-login would hand the run a session it is not meant to have.
    at.session_state["_dev_auto_login_disabled"] = True
    with patch("app.auth.setup_needed", return_value=False):
        return at.run()


def test_signed_out_shows_login_and_no_sign_out():
    at = _run_signed_out()
    assert not at.exception
    assert any(t.key == "login_email" for t in at.text_input)
    assert not [b for b in at.button if b.label == "Sign out"]


def test_signed_in_keeps_the_sidebar_session_controls():
    user = {"user_id": 1, "full_name": "Test User", "email": "t@example.com"}
    with (
        patch("app.api_client.get_health", return_value={"api_version": "x"}),
        patch("app.api_client.list_campaigns_lookup", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME)
        at.session_state["authenticated"] = True
        at.session_state["user"] = user
        at.session_state["access_token"] = "tok"
        at.session_state["onboarding_dismissed"] = True  # its data panel would query the API
        at.run()
    assert not at.exception
    assert [b for b in at.button if b.label == "Sign out"]
