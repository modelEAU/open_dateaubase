"""Home — the recording sheet.

This is the reference page for the app's look (see DESIGN.md). Its first job is to
say where the current campaign stands, what to record next, and
how fresh and trustworthy its data is — never to lead with server plumbing.

Run with: uv run streamlit run app/Home.py
"""

from __future__ import annotations

import html
import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.api_client import (
    APIError,
    get_campaign_overview,
    get_health,
    list_campaigns,
)
from app.auth import get_current_user, is_platform_admin, logout, org_role, render_org_sidebar
from app.auth import _show_auth_page as _login
from app.components import entity_story as story
from app.components import theme
from app.components.moments import day, moment, span
from app.components.problems import explain
from app.components.recording import STAGE_ACTIONS, age_state, next_action, stages
from app.config import settings
from app.navigation import (
    CAMPAIGN_ACCESS,
    CAMPAIGN_DATA,
    CAMPAIGN_REPORT,
    EQUIPMENT_REPORT,
    PageDef,
    hidden_for,
    page,
    sidebar_for,
)

st.set_page_config(page_title=settings.APP_TITLE, layout="wide")
theme.inject_css()  # this script runs before every page, so each one inherits the stylesheet


def _esc(v) -> str:
    return html.escape(str(v)) if v is not None else ""


def _first_present(d: dict, *keys: str):
    for k in keys:
        if d.get(k) not in (None, "", []):
            return d[k]
    return None


def _streams_panel(ov: dict) -> None:
    rows = ov.get("freshness") or []
    st.markdown("### Streams bound to this campaign")
    if not rows:
        st.markdown(
            "None yet. Bind a channel to this campaign and its readings appear here, "
            "with how fresh each one is."
        )
        return
    body = []
    for r in rows:
        kind, label = age_state(r.get("last_point"))
        name = _esc(r.get("label") or r.get("stream_id") or "—")
        kind_name = _esc(r.get("kind") or "stream")
        body.append(
            f"<tr><td>{name}</td><td class='deau-stale'>{kind_name}</td>"
            f"<td class='deau-num'>{_esc(moment(r.get('last_point')))}</td>"
            f"<td>{theme.mark(kind, label)}</td></tr>"
        )
    st.markdown(
        "<table class='deau-table'>"
        "<thead><tr><th>Stream</th><th>Kind</th><th>Last point</th><th>Freshness</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table>",
        unsafe_allow_html=True,
    )


# What people come to Home to do, and the pages that do it.
_WHERE_TO_GO = {
    "Record more data": ("sensor_ingest.py", "lab_ingest.py", "sheet_import.py"),
    "Change the setup": ("campaigns.py", "sampling_locations.py", "channels.py", "catalogue.py"),
    "Record context": ("events.py", "calibration_fouling.py"),
    "Review the data": ("explore.py", "campaign_story.py", "data_health.py"),
}


def _where_to_go() -> None:
    for purpose, files in _WHERE_TO_GO.items():
        st.markdown(f'<div class="deau-apparatus">{_esc(purpose)}</div>', unsafe_allow_html=True)
        with st.container(gap=None):
            for file in files:
                entry = page(file)
                st.page_link(entry.path, label=entry.title)


def _next_action(heading: str, body: str, cta: str, file: str) -> None:
    st.markdown(theme.next_action(heading, body), unsafe_allow_html=True)
    if st.button(cta, type="primary", key="home_next_action"):
        st.switch_page(page(file).path)


def _sheet(camp: dict, ov: dict) -> None:
    stage_rows = stages(camp, ov)
    done = sum(1 for s, _l, _n in stage_rows if s == "done")
    ongoing = camp.get("end_date") is None

    st.markdown(
        '<div class="deau-hd"><h1>' + _esc(camp.get("name") or "Campaign") + "</h1>"
        f'<span class="deau-stage-note">{done} of {len(stage_rows)} stages complete · '
        f'{"ongoing" if ongoing else "ended"}</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="deau-stages">'
        + "".join(theme.detent(state, label, note) for state, label, note in stage_rows)
        + "</div>",
        unsafe_allow_html=True,
    )

    _next_action(*next_action(stage_rows))

    _streams_panel(ov)


def _sheet_empty() -> None:
    st.markdown(
        '<div class="deau-hd"><h1>Nothing recorded yet</h1>'
        '<span class="deau-stage-note">start here</span></div>',
        unsafe_allow_html=True,
    )
    _next_action(*STAGE_ACTIONS["Site registered"])


def _infrastructure_footer() -> None:
    """Server plumbing, stated once, at the bottom, in the smallest voice."""
    try:
        health = get_health()
    except APIError as exc:
        st.markdown(
            f'<div class="deau-foot">{_esc(explain(exc, action="loaded"))}</div>',
            unsafe_allow_html=True,
        )
        return
    parts = [
        f"API {_esc(health.get('api_version', '—'))}",
        f"schema {_esc(_first_present(health, 'schema_version', 'db_schema_version') or '—')}",
        f"database {_esc(health.get('db', health.get('db_status', '—')))}",
    ]
    st.markdown('<div class="deau-foot">' + " · ".join(parts) + "</div>", unsafe_allow_html=True)


def _home() -> None:
    st.markdown(
        f'<div class="deau-apparatus">{_esc(settings.APP_TITLE)}</div>',
        unsafe_allow_html=True,
    )

    try:
        campaigns = list_campaigns()
    except APIError as exc:
        # A load failure must never read as "no data".
        st.error(explain(exc, action="loaded"))
        _infrastructure_footer()
        return

    if org_role() == "guest":
        _guest_sheet(campaigns)
        _infrastructure_footer()
        return

    left, right = st.columns([2.35, 1], gap="large")
    overview: dict | None = None
    with left:
        if not campaigns:
            _sheet_empty()
        else:
            overview = _campaign_in_view(campaigns)
            if overview is not None:
                _sheet(overview.get("campaign") or {}, overview)
        _infrastructure_footer()

    with right:
        _where_to_go()
        if overview is not None:
            _margin(overview)


def _guest_sheet(campaigns: list[dict]) -> None:
    """What a guest may open: the campaigns they hold a role in."""
    st.markdown('<div class="deau-hd"><h1>Your campaigns</h1></div>', unsafe_allow_html=True)
    if not campaigns:
        st.markdown("You have no role in a campaign yet. Ask the person who invited you to add you to one.")
        return
    for c in campaigns:
        st.markdown(
            f'<div class="deau-fact"><b>{_esc(c["name"])}</b>'
            f"<span>{_esc(_period(c))}</span></div>",
            unsafe_allow_html=True,
        )
    st.page_link(CAMPAIGN_REPORT.path, label=CAMPAIGN_REPORT.title)
    st.page_link(EQUIPMENT_REPORT.path, label=EQUIPMENT_REPORT.title)
    st.page_link(CAMPAIGN_DATA.path, label="Read their measurements")
    st.page_link(CAMPAIGN_ACCESS.path, label="See their sampling points and channels")


def _campaign_in_view(campaigns: list[dict]) -> dict | None:
    """Let the reader pick a campaign, the latest to start by default; returns its overview."""
    ordered = sorted(campaigns, key=lambda c: str(c.get("start_date") or ""), reverse=True)
    names = {c["campaign_id"]: c["name"] for c in ordered}
    if st.session_state.get("home_campaign") not in names:
        st.session_state["home_campaign"] = ordered[0]["campaign_id"]
    st.selectbox(
        "Campaign in view",
        options=list(names),
        format_func=lambda i: names[i],
        help="Which campaign's recording sheet to show. Data from every campaign is kept; "
        "this only changes what the sheet is about.",
        key="home_campaign",
    )
    try:
        return get_campaign_overview(st.session_state["home_campaign"])
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return None


def _period(campaign: dict) -> str:
    """A campaign's dates, day to day."""
    return span(campaign.get("start_date"), campaign.get("end_date"), fmt=day)


def _margin(overview: dict) -> None:
    """The campaign's latest annotations and its identifying facts."""
    st.markdown(
        '<div class="deau-apparatus">Recent context</div>',
        unsafe_allow_html=True,
    )
    story.annotation_feed((overview.get("annotations") or [])[:6])
    campaign = overview.get("campaign") or {}
    facts = [
        ("Campaign", str(campaign.get("name") or "—")),
        ("Period", _period(campaign)),
        ("Sites", ", ".join(campaign.get("site_names") or []) or "—"),
        ("Lead", str(campaign.get("responsible_person_name") or "—")),
    ]
    st.markdown(
        '<div class="deau-apparatus">This sheet</div>'
        + "".join(f'<div class="deau-fact"><span>{_esc(k)}</span><b>{_esc(v)}</b></div>' for k, v in facts),
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Navigation
# ---------------------------------------------------------------------------

_pages = Path(__file__).resolve().parent / "pages"
_user = get_current_user()


def _st_page(entry: PageDef, visible: bool = True):
    return st.Page(
        str(_pages / entry.file),
        title=entry.title,
        icon=entry.icon,
        visibility="visible" if visible else "hidden",
    )


def _navigation(role: str | None, platform_admin: bool) -> dict:
    return {
        "": [
            st.Page(_home, title="Home", icon=":material/home:"),
            *(_st_page(p, visible=False) for p in hidden_for(role)),
        ],
        **{
            section: [_st_page(p) for p in pages]
            for section, pages in sidebar_for(role, platform_admin).items()
        },
    }


if _user:
    pg = st.navigation(_navigation(org_role(), is_platform_admin()), expanded=True)
else:
    # Signed out, every address leads to the login form, admin pages included.
    pg = st.navigation(
        {
            section: [
                st.Page(_login, title=p.title, icon=p.icon or None, url_path=p.url_path or None)
                for p in pages
            ]
            for section, pages in _navigation("admin", True).items()
        },
        position="hidden",
    )

if _user:
    with st.sidebar:
        render_org_sidebar()
        st.markdown(
            f'<div class="deau-stage-note">Signed in as {_esc(_user.get("full_name", ""))}</div>',
            unsafe_allow_html=True,
        )
        if st.button("Sign out"):
            logout()

pg.run()
