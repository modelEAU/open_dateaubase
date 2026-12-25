"""A new install opens on the setup wizard and nothing else until it is set up."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app import api_client
from app.api_client import APIError

HOME = str(Path(__file__).resolve().parents[2] / "app" / "Home.py")
ME = {"user_id": 3, "email": "root@example.com", "full_name": "Root", "org_id": 9, "role": "admin", "is_platform_admin": True}


def _signed_out() -> AppTest:
    at = AppTest.from_file(HOME)
    at.session_state["authenticated"] = False
    at.session_state["user"] = None
    at.session_state["access_token"] = None
    at.session_state["_dev_auto_login_disabled"] = True
    return at


def _fill(at: AppTest, code: str, *, demo: bool = False) -> None:
    at.text_input(key="setup_code").input(code)
    at.text_input(key="setup_first_name").input("Root")
    at.text_input(key="setup_last_name").input("Admin")
    at.text_input(key="setup_email").input("root@example.com")
    at.text_input(key="setup_password").input("password123")
    at.text_input(key="setup_org_name").input("Acme Water")
    if demo:
        at.checkbox(key="setup_load_demo").check()


def test_uninitialized_install_shows_only_the_wizard():
    with patch("app.auth.setup_needed", return_value=True):
        at = _signed_out().run()
    assert not at.exception
    assert any(t.key == "setup_code" for t in at.text_input)
    assert not any(t.key == "login_email" for t in at.text_input)


def test_set_up_install_shows_the_login():
    with patch("app.auth.setup_needed", return_value=False):
        at = _signed_out().run()
    assert any(t.key == "login_email" for t in at.text_input)
    assert not any(t.key == "setup_code" for t in at.text_input)


def test_wrong_code_keeps_the_wizard_with_the_error():
    with (
        patch("app.auth.setup_needed", return_value=True),
        patch("app.auth.complete_setup", side_effect=APIError(403, "Wrong setup code.")),
    ):
        at = _signed_out().run()
        _fill(at, "nope")
        at.button[0].click().run()
    assert [e.value for e in at.error] == ["Wrong setup code."]
    assert not at.session_state["authenticated"]


def test_completed_setup_signs_the_admin_in():
    auth = {"access_token": "tok", "token_type": "bearer", "user": ME, "org_id": 9}
    with (
        patch("app.auth.setup_needed", return_value=True),
        patch("app.auth.complete_setup", return_value=auth) as complete,
        patch("app.auth.get_me", return_value=ME),
        patch("app.auth.list_my_orgs", return_value=[]),
        patch("app.api_client.get_health", return_value={"api_version": "x"}),
        patch("app.api_client.list_campaigns", return_value=[]),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": [], "unclassified_count": 0},
        ),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
    ):
        at = _signed_out()
        at.session_state["onboarding_dismissed"] = True  # Home's data panel would query the API
        at.run()
        _fill(at, " code ")
        at.button[0].click().run()
    complete.assert_called_once_with(
        code="code",
        email="root@example.com",
        first_name="Root",
        last_name="Admin",
        password="password123",
        org_name="Acme Water",
    )
    assert at.session_state["authenticated"]
    assert at.session_state["access_token"] == "tok"


def test_setup_loads_the_demo_into_the_new_organization_only_when_asked():
    auth = {"access_token": "tok", "token_type": "bearer", "user": ME, "org_id": 9}
    for asked in (False, True):
        with (
            patch("app.auth.setup_needed", return_value=True),
            patch("app.auth.complete_setup", return_value=auth),
            patch("app.auth.load_demo_data", return_value=True) as load,
            patch("app.auth.get_me", return_value=ME),
            patch("app.auth.list_my_orgs", return_value=[]),
            patch("app.api_client.get_health", return_value={"api_version": "x"}),
            patch("app.api_client.list_campaigns", return_value=[]),
            patch(
                "app.api_client.list_sensors_by_last_calibration",
                return_value={"sensors": [], "unclassified_count": 0},
            ),
            patch("app.api_client.get_unclassified_equipment", return_value=[]),
            patch("app.api_client.get_unlinked_channels", return_value=[]),
            patch("app.api_client.get_inactive_parent_references", return_value=[]),
        ):
            at = _signed_out()
            at.session_state["onboarding_dismissed"] = True
            at.run()
            _fill(at, "code", demo=asked)
            at.button[0].click().run()
        assert not at.exception
        if asked:
            load.assert_called_once_with("tok")
        else:
            load.assert_not_called()


def test_setup_needed_is_false_once_the_api_has_no_setup():
    with patch.object(api_client, "_request", side_effect=APIError(404, "This install is already set up.")):
        assert api_client.setup_needed() is False
    with patch.object(api_client, "_request", return_value={"needed": True}):
        assert api_client.setup_needed() is True
