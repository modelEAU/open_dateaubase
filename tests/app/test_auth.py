"""Tests for app.auth."""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock

from app import auth

ME = {"user_id": 0, "email": "service@open-dateaubase", "full_name": "dev", "org_id": 1, "role": "member", "is_platform_admin": False}


@pytest.fixture
def fake_st(monkeypatch):
    """Provide a mocked streamlit module with a plain dict session_state."""
    state: dict = {}
    mock_st = MagicMock()
    mock_st.session_state = state
    mock_st.rerun.side_effect = RuntimeError("st.rerun")
    mock_st.stop.side_effect = RuntimeError("st.stop")
    monkeypatch.setattr(auth, "st", mock_st)
    yield mock_st


class TestEnsureAuthState:
    def test_dev_auto_login_with_service_token(self, fake_st, monkeypatch):
        monkeypatch.setenv("APP_DEV_AUTO_LOGIN", "1")
        monkeypatch.setenv("API_SERVICE_TOKEN", "test-service-token")
        monkeypatch.setattr(auth, "get_me", MagicMock(return_value=ME))

        auth._ensure_auth_state()

        assert fake_st.session_state["authenticated"] is True
        assert fake_st.session_state["access_token"] == "test-service-token"
        assert fake_st.session_state["user"] == ME
        assert fake_st.session_state["_dev_auto_login_attempted"] is True
        assert fake_st.session_state["_dev_auto_login_disabled"] is False

    def test_dev_auto_login_with_a_refused_token_is_disabled(self, fake_st, monkeypatch):
        monkeypatch.setenv("APP_DEV_AUTO_LOGIN", "1")
        monkeypatch.setenv("API_SERVICE_TOKEN", "revoked")
        monkeypatch.setattr(auth, "get_me", MagicMock(side_effect=auth.APIError(401, "nope")))

        auth._ensure_auth_state()

        assert fake_st.session_state["authenticated"] is False
        assert fake_st.session_state["access_token"] is None
        assert fake_st.session_state["_dev_auto_login_disabled"] is True

    def test_dev_auto_login_without_service_token_is_disabled(self, fake_st, monkeypatch):
        monkeypatch.setenv("APP_DEV_AUTO_LOGIN", "1")
        monkeypatch.delenv("API_SERVICE_TOKEN", raising=False)

        auth._ensure_auth_state()

        assert fake_st.session_state["authenticated"] is False
        assert fake_st.session_state["access_token"] is None
        assert fake_st.session_state["user"] is None
        assert fake_st.session_state["_dev_auto_login_attempted"] is True
        assert fake_st.session_state["_dev_auto_login_disabled"] is True

    def test_dev_auto_login_does_not_re_login_after_logout(self, fake_st, monkeypatch):
        monkeypatch.setenv("APP_DEV_AUTO_LOGIN", "1")
        monkeypatch.setenv("API_SERVICE_TOKEN", "test-service-token")
        monkeypatch.setattr(auth, "get_me", MagicMock(return_value=ME))
        api_logout = MagicMock()
        monkeypatch.setattr(auth, "api_logout", api_logout)

        auth._ensure_auth_state()
        assert fake_st.session_state["authenticated"] is True

        with pytest.raises(RuntimeError, match="st.rerun"):
            auth.logout()

        api_logout.assert_called_once()
        assert fake_st.session_state["authenticated"] is False
        assert fake_st.session_state["access_token"] is None
        assert fake_st.session_state["user"] is None
        assert fake_st.session_state["_dev_auto_login_disabled"] is True

        # A fresh auth check must not re-enable the dev session automatically.
        auth._ensure_auth_state()
        assert fake_st.session_state["authenticated"] is False


class TestSwitchOrg:
    def test_reissues_the_token_and_drops_the_old_orgs_state(self, fake_st, monkeypatch):
        fake_st.session_state.update(
            {"authenticated": True, "access_token": "old", "user": ME, "selected_site_id": 4, "_dev_auto_login_disabled": True}
        )
        monkeypatch.setattr(auth, "api_switch_org", MagicMock(return_value={"access_token": "new", "org_id": 2}))
        monkeypatch.setattr(auth, "get_me", MagicMock(return_value={**ME, "org_id": 2}))
        clear = MagicMock()
        monkeypatch.setattr(auth, "clear_lookup_caches", clear)

        with pytest.raises(RuntimeError, match="st.rerun"):
            auth.switch_org(2)

        state = fake_st.session_state
        assert state["access_token"] == "new"
        assert state["user"]["org_id"] == 2
        assert "selected_site_id" not in state
        assert state["_dev_auto_login_disabled"] is True
        clear.assert_called_once()


class TestIsAuthenticated:
    def test_requires_user_record(self, fake_st):
        fake_st.session_state.update({"authenticated": True, "user": None})
        assert auth.is_authenticated() is False

    def test_true_when_authenticated_and_user_present(self, fake_st):
        fake_st.session_state.update(
            {"authenticated": True, "user": {"user_id": 1}}
        )
        assert auth.is_authenticated() is True


class TestCompleteAuth:
    def test_clears_disabled_flag(self, fake_st, monkeypatch):
        fake_st.session_state.update({"_dev_auto_login_disabled": True})
        monkeypatch.setattr(auth, "get_me", MagicMock(return_value={"user_id": 1, "email": "a@b.com", "role": "admin"}))

        auth._complete_auth(
            {
                "access_token": "user-jwt",
                "user": {"user_id": 1, "email": "a@b.com"},
            }
        )

        assert fake_st.session_state["authenticated"] is True
        assert fake_st.session_state["access_token"] == "user-jwt"
        assert fake_st.session_state["user"]["role"] == "admin"
        assert fake_st.session_state["_dev_auto_login_disabled"] is False
        assert fake_st.session_state["_dev_auto_login_attempted"] is True


class TestRequireAuth:
    def test_stops_when_not_authenticated(self, fake_st):
        fake_st.session_state.update({"authenticated": False, "user": None})
        with pytest.raises(RuntimeError, match="st.stop"):
            auth.require_auth()

    def test_returns_when_authenticated(self, fake_st):
        fake_st.session_state.update(
            {"authenticated": True, "user": {"user_id": 1}}
        )
        # st.stop should not be called; require_auth returns normally.
        auth.require_auth()
        fake_st.stop.assert_not_called()


class TestRefreshCurrentUser:
    def test_logs_out_on_api_error(self, fake_st, monkeypatch):
        fake_st.session_state.update(
            {
                "authenticated": True,
                "access_token": "tok",
                "user": {"user_id": 1},
            }
        )
        monkeypatch.setattr(
            auth, "get_me", MagicMock(side_effect=auth.APIError(401, "nope"))
        )
        monkeypatch.setattr(auth, "api_logout", MagicMock())

        with pytest.raises(RuntimeError, match="st.rerun"):
            auth.refresh_current_user()

        assert fake_st.session_state["authenticated"] is False
        assert fake_st.session_state["access_token"] is None
        assert fake_st.session_state["user"] is None
        assert fake_st.session_state["_dev_auto_login_disabled"] is True


class TestInviteTabAutoFocus:
    @staticmethod
    def _find_tab_container(node):
        if getattr(node, "type", None) == "tab_container":
            return node
        for child in getattr(node, "children", {}).values():
            found = TestInviteTabAutoFocus._find_tab_container(child)
            if found is not None:
                return found
        return None

    def test_invite_query_param_focuses_join_tab_and_prefills_token(self):
        from pathlib import Path
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest

        home = str(Path(__file__).resolve().parents[2] / "app" / "Home.py")
        at = AppTest.from_file(home)
        at.session_state["authenticated"] = False
        at.session_state["user"] = None
        at.session_state["access_token"] = None
        at.session_state["_dev_auto_login_disabled"] = True
        at.query_params["invite"] = "tok123"
        with patch("app.auth.setup_needed", return_value=False):
            at.run()

        assert not at.exception
        tab_box = self._find_tab_container(at._tree[0])
        assert tab_box is not None
        assert tab_box.proto.tab_container.default_tab_index == 1
        assert at.text_input(key="invite_token").value == "tok123"
        assert any("invite" in i.value.lower() for i in at.info)

    def test_without_invite_query_param_focuses_sign_in_tab(self):
        from pathlib import Path
        from unittest.mock import patch
        from streamlit.testing.v1 import AppTest

        home = str(Path(__file__).resolve().parents[2] / "app" / "Home.py")
        at = AppTest.from_file(home)
        at.session_state["authenticated"] = False
        at.session_state["user"] = None
        at.session_state["access_token"] = None
        at.session_state["_dev_auto_login_disabled"] = True
        with patch("app.auth.setup_needed", return_value=False):
            at.run()

        assert not at.exception
        tab_box = self._find_tab_container(at._tree[0])
        assert tab_box is not None
        assert tab_box.proto.tab_container.default_tab_index == 0
        assert at.text_input(key="invite_token").value == ""
