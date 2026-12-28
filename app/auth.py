"""Authentication helpers for the Streamlit app."""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

from app.api_client import (
    APIError,
    accept_invite,
    clear_lookup_caches,
    complete_setup,
    get_me,
    list_my_orgs,
    load_demo_data,
    login,
    setup_needed,
)
from app.api_client import logout as api_logout
from app.api_client import switch_org as api_switch_org
from app.components.moments import moment
from app.components.schema_registry import max_length

# Session keys that outlive an organization switch; everything else belongs to
# the organization being left.
_SESSION_KEYS = ("authenticated", "access_token", "user", "_dev_auto_login_attempted", "_dev_auto_login_disabled")

def service_token() -> str | None:
    """The service token from ``API_SERVICE_TOKEN``, else from the file ``API_SERVICE_TOKEN_FILE`` names."""
    token = os.getenv("API_SERVICE_TOKEN")
    if token:
        return token
    path = os.getenv("API_SERVICE_TOKEN_FILE")
    if path and Path(path).is_file():
        return Path(path).read_text(encoding="utf-8").strip() or None
    return None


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
        dev_token = service_token()
        try:
            if not dev_token:
                raise APIError(401, "No service token configured.")
            st.session_state["access_token"] = dev_token
            st.session_state["user"] = get_me()
            st.session_state["authenticated"] = True
        except APIError:
            st.session_state["access_token"] = None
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


def is_platform_admin() -> bool:
    return bool((get_current_user() or {}).get("is_platform_admin"))


def org_role() -> str | None:
    """The signed-in account's role in the active organization: admin, member or guest."""
    return (get_current_user() or {}).get("role")


def current_person_id(persons: list[dict]) -> int | None:
    """The signed-in account's person in the active organization, when ``persons`` offers it.

    Forms use it as the default author, still editable for entry on someone else's behalf.
    """
    person_id = (get_current_user() or {}).get("person_id")
    return person_id if any(p["person_id"] == person_id for p in persons) else None


def switch_org(org_id: int) -> None:
    """Re-enter the app in another organization, leaving nothing of the old one behind."""
    token = api_switch_org(org_id)["access_token"]
    for key in [k for k in st.session_state if k not in _SESSION_KEYS]:
        del st.session_state[key]
    clear_lookup_caches()
    st.session_state["access_token"] = token
    st.session_state["user"] = get_me()
    st.rerun()


def show_invite(invite: dict) -> None:
    """Show a freshly created invite's link; its code is never shown again."""
    from app.config import settings

    st.success("Invite created. Copy the link now; it is shown only once.")
    st.code(f"{settings.APP_PUBLIC_URL}/?invite={invite['token']}", language=None)
    st.caption(f"Works once, until {moment(invite['expires_at'])}.")


def render_org_sidebar() -> None:
    """Badge naming the active organization and role, with a switcher when there is a choice."""
    user = get_current_user() or {}
    if "_my_orgs" not in st.session_state:
        try:
            st.session_state["_my_orgs"] = list_my_orgs()
        except APIError:
            st.session_state["_my_orgs"] = []
    orgs = st.session_state["_my_orgs"]
    names = {o["org_id"]: o["name"] for o in orgs}
    active = user.get("org_id")
    role = "platform admin" if user.get("is_platform_admin") else user.get("role") or "no role"
    st.markdown(f"**{names.get(active, 'No organization')}** · {role}")
    if len(orgs) < 2:
        return
    labels = {o["org_id"]: o["name"] if o["role"] else f"{o['name']} (enter as platform admin)" for o in orgs}
    ids = list(labels)
    choice = st.selectbox(
        "Switch organization",
        ids,
        index=ids.index(active) if active in ids else None,
        format_func=lambda oid: labels.get(oid, str(oid)),
        key="_org_switch",
        help="Each organization's data is separate; switching reloads the app in the one you pick.",
    )
    if choice is not None and choice != active:
        try:
            switch_org(choice)
        except APIError as e:
            st.error(e.message)


def logout() -> None:
    try:
        api_logout()
    except Exception:
        pass
    st.session_state["authenticated"] = False
    st.session_state["access_token"] = None
    st.session_state["user"] = None
    # Prevent dev auto-login from immediately re-authenticating the user after
    # they explicitly sign out.
    st.session_state["_dev_auto_login_disabled"] = True
    st.rerun()


def _complete_auth(auth_response: dict) -> None:
    st.session_state["access_token"] = auth_response["access_token"]
    # /auth/me carries the active organization and role the token grants.
    st.session_state["user"] = get_me()
    st.session_state["authenticated"] = True
    # Manual login should be able to start a fresh session even if a previous
    # dev auto-login attempt failed or was disabled.
    st.session_state["_dev_auto_login_disabled"] = False
    # Don't fall back to dev auto-login later in the same session after a real
    # login; the user has chosen an explicit authentication path.
    st.session_state["_dev_auto_login_attempted"] = True


def _show_auth_page() -> None:
    _ensure_auth_state()
    with st.container(horizontal_alignment="center"), st.container(width=480):
        _auth_forms()


def _auth_forms() -> None:

    if not st.session_state.get("_set_up"):
        if setup_needed():
            _show_setup_wizard()
            return
        st.session_state["_set_up"] = True

    st.title("open_datEAUbase")
    st.caption("Water quality data management")

    invite_token = st.query_params.get("invite") or ""
    if invite_token:
        st.info("You have an invite. Complete the form below to accept it.")
    tab_login, tab_invite = st.tabs(
        ["Sign in", "Join with an invite"],
        default="Join with an invite" if invite_token else "Sign in",
    )

    with tab_login:
        with st.form("login_form"):
            email = st.text_input(
                "Email",
                key="login_email",
                max_chars=max_length("UserAccount", "email"),
                help="The email address your account was created with.",
            )
            password = st.text_input(
                "Password",
                type="password",
                key="login_password",
                max_chars=128,
                help="Signing in stores an access token for this browser session.",
            )
            submitted = st.form_submit_button("Sign in", type="primary")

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

    with tab_invite:
        with st.form("invite_form"):
            token = st.text_input(
                "Invite code",
                value=st.query_params.get("invite", ""),
                key="invite_token",
                max_chars=128,
                help="The one-time code from the invite link an organization admin sent you.",
            )
            first_name = st.text_input(
                "First name",
                key="invite_first_name",
                max_chars=max_length("UserAccount", "first_name"),
                help="Leave first and last name empty if you already have an account; then give its email and password.",
            )
            last_name = st.text_input(
                "Last name",
                key="invite_last_name",
                max_chars=max_length("UserAccount", "last_name"),
                help="Needed only for a new account.",
            )
            email = st.text_input(
                "Email",
                key="invite_email",
                max_chars=max_length("UserAccount", "email"),
                help="Identifies your account; you sign in with it.",
            )
            password = st.text_input(
                "Password",
                type="password",
                key="invite_password",
                max_chars=128,
                help="For a new account: at least 8 characters. Otherwise your current password.",
            )
            submitted = st.form_submit_button("Join", type="primary")

        if submitted:
            if not token or not email or not password:
                st.error("Please enter the invite code, your email and a password.")
            elif len(password) < 8:
                st.error("Password must be at least 8 characters long.")
            else:
                try:
                    auth_response = accept_invite(
                        token=token.strip(),
                        email=email,
                        password=password,
                        first_name=first_name,
                        last_name=last_name,
                    )
                    _complete_auth(auth_response)
                    st.rerun()
                except APIError as e:
                    st.error(e.message)


def _show_setup_wizard() -> None:
    """First run of a new install: the platform admin account and the first organization."""
    st.title("Set up open_datEAUbase")
    st.caption("This install has no organization yet. Setting it up makes you its platform admin.")

    with st.form("setup_form"):
        st.subheader("1. Setup code")
        code = st.text_input(
            "Setup code",
            key="setup_code",
            max_chars=128,
            help="Written to the server's .setup_code file (path logged by the API) while the install has no organization; it works once.",
        )
        st.subheader("2. Your platform admin account")
        first_name = st.text_input(
            "First name",
            key="setup_first_name",
            max_chars=max_length("UserAccount", "first_name"),
            help="Shown on the records you author.",
        )
        last_name = st.text_input(
            "Last name",
            key="setup_last_name",
            max_chars=max_length("UserAccount", "last_name"),
            help="Shown on the records you author.",
        )
        email = st.text_input(
            "Email",
            key="setup_email",
            max_chars=max_length("UserAccount", "email"),
            help="You sign in with it.",
        )
        password = st.text_input(
            "Password",
            type="password",
            key="setup_password",
            max_chars=128,
            help="At least 8 characters.",
        )
        st.subheader("3. First organization")
        org_name = st.text_input(
            "Organization name",
            key="setup_org_name",
            max_chars=max_length("Organization", "name"),
            help="You become its admin. Further organizations can be created later.",
        )
        st.subheader("4. Demo data")
        load_demo = st.checkbox(
            "Load demo data",
            key="setup_load_demo",
            help="Three fictional studies entered in the new organization: a town's treatment plant, a wastewater surveillance "
            "campaign and a pilot plant. Takes a few minutes.",
        )
        submitted = st.form_submit_button("Finish setup", type="primary")

    if submitted:
        if not all([code.strip(), first_name.strip(), last_name.strip(), email, password, org_name]):
            st.error("Please fill in every field.")
        elif len(password) < 8:
            st.error("Password must be at least 8 characters long.")
        else:
            try:
                auth_response = complete_setup(
                    code=code.strip(),
                    email=email,
                    first_name=first_name.strip(),
                    last_name=last_name.strip(),
                    password=password,
                    org_name=org_name,
                )
                st.session_state["_set_up"] = True
                _complete_auth(auth_response)
                if load_demo:
                    with st.spinner("Loading the demo data…"):
                        load_demo_data(auth_response["access_token"])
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
