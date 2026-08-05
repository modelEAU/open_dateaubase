"""Authentication helpers for the Streamlit app."""

from __future__ import annotations

import os

import streamlit as st

from app.api_client import APIError, get_me, login, signup

def _ensure_auth_state() -> None:
    st.session_state.setdefault("authenticated", False)
    st.session_state.setdefault("access_token", None)
    st.session_state.setdefault("user", None)
    st.session_state.setdefault("_dev_auto_login_attempted", False)
    st.session_state.setdefault("_dev_auto_login_disabled", False)

    if (
        os.getenv("APP_DEV_AUTO_LOGIN") == "1"
        and not st.session_state["authenticated"]
        and not st.session_state["_dev_auto_login_attempted"]
        and not st.session_state["_dev_auto_login_disabled"]
    ):
        st.session_state["_dev_auto_login_attempted"] = True
        dev_token = os.getenv("API_SERVICE_TOKEN")
        if dev_token:
            st.session_state["authenticated"] = True
            st.session_state["access_token"] = dev_token
            st.session_state["user"] = {
                "user_id": 0,
                "email": os.getenv("APP_DEV_EMAIL", "dev@localhost"),
                "full_name": os.getenv("APP_DEV_NAME", "Dev User"),
                "is_active": True,
                "is_verified": True,
                "created_at": None,
                "updated_at": None,
            }
        else:
            st.session_state["_dev_auto_login_disabled"] = True


def is_authenticated() -> bool:
    _ensure_auth_state()
    return bool(st.session_state.get("authenticated") and st.session_state.get("user"))


def require_auth(show_login: bool = False) -> None:
    """Guard pages that require authentication."""
    _ensure_auth_state()

    if is_authenticated():
        return

    if show_login:
        _show_auth_page()
    else:
        st.title("Authentication required")
        st.info("Please sign in from the Home page to access the application.")
    st.stop()


def get_current_user() -> dict | None:
    _ensure_auth_state()
    return st.session_state.get("user")


def current_person_id(persons: list[dict]) -> int | None:
    """The Person in ``persons`` belonging to the signed-in account.

    Matched on e-mail; signup and login guarantee the row exists. Forms use it
    as the default author, still editable for entry on someone else's behalf.
    """
    email = ((get_current_user() or {}).get("email") or "").strip().lower()
    if not email:
        return None
    return next(
        (
            p["person_id"]
            for p in persons
            if (p.get("email") or "").strip().lower() == email
        ),
        None,
    )


def logout() -> None:
    st.session_state["authenticated"] = False
    st.session_state["access_token"] = None
    st.session_state["user"] = None
    # Prevent dev auto-login from immediately re-authenticating the user after
    # they explicitly sign out.
    st.session_state["_dev_auto_login_disabled"] = True
    st.rerun()


def _complete_auth(auth_response: dict) -> None:
    st.session_state["access_token"] = auth_response["access_token"]
    st.session_state["authenticated"] = True
    st.session_state["user"] = auth_response["user"]
    # Manual login should be able to start a fresh session even if a previous
    # dev auto-login attempt failed or was disabled.
    st.session_state["_dev_auto_login_disabled"] = False
    # Don't fall back to dev auto-login later in the same session after a real
    # login; the user has chosen an explicit authentication path.
    st.session_state["_dev_auto_login_attempted"] = True


def _show_auth_page() -> None:
    _ensure_auth_state()

    st.title("open_datEAUbase")
    st.caption("Water quality data management")

    tab_login, tab_signup = st.tabs(["Sign in", "Sign up"])

    with tab_login:
        with st.form("login_form"):
            email = st.text_input(
                "Email",
                key="login_email",
                help="The email address your account was created with.",
            )
            password = st.text_input(
                "Password",
                type="password",
                key="login_password",
                help="Signing in stores an access token for this browser session.",
            )
            submitted = st.form_submit_button("Sign in")

        if submitted:
            if not email or not password:
                st.error("Please enter your email and password.")
            else:
                try:
                    auth_response = login(email=email, password=password)
                    _complete_auth(auth_response)
                    st.rerun()
                except APIError as e:
                    st.error(e.message)

    with tab_signup:
        with st.form("signup_form"):
            full_name = st.text_input(
                "Full name",
                key="signup_full_name",
                help="Shown next to the records you create and in the audit log.",
            )
            email = st.text_input(
                "Email",
                key="signup_email",
                help="Identifies your account; you sign in with it.",
            )
            password = st.text_input(
                "Password",
                type="password",
                key="signup_password",
                help="Must be at least 8 characters.",
            )
            confirm_password = st.text_input(
                "Confirm password",
                type="password",
                key="signup_confirm_password",
                help="Must match the password above, or the account is not created.",
            )
            submitted = st.form_submit_button("Create account")

        if submitted:
            if not full_name or not email or not password or not confirm_password:
                st.error("Please fill in all fields.")
            elif password != confirm_password:
                st.error("Passwords do not match.")
            elif len(password) < 8:
                st.error("Password must be at least 8 characters long.")
            else:
                try:
                    auth_response = signup(
                        email=email,
                        full_name=full_name,
                        password=password,
                    )
                    _complete_auth(auth_response)
                    st.rerun()
                except APIError as e:
                    st.error(e.message)


def refresh_current_user() -> None:
    _ensure_auth_state()
    token = st.session_state.get("access_token")
    if not token:
        return

    try:
        user = get_me()
        st.session_state["user"] = user
        st.session_state["authenticated"] = True
    except APIError:
        logout()
