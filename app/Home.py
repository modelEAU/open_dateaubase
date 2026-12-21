"""Home — the recording sheet.

This is the reference surface for the "Reference Edition" world: a folio whose
first job is to say where the current campaign stands, what to record next, and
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
    list_campaigns_lookup,
)
from app.auth import get_current_user, is_platform_admin, logout, render_org_sidebar
from app.auth import _show_auth_page as _login
from app.components import entity_story as story
from app.components import theme
from app.components.problems import explain
from app.components.recording import age_state, next_action, stages
from app.config import settings

st.set_page_config(page_title=settings.APP_TITLE, layout="wide")


def _esc(v) -> str:
    return html.escape(str(v)) if v is not None else ""


def _first_present(d: dict, *keys: str):
    for k in keys:
        if d.get(k) not in (None, "", []):
            return d[k]
    return None


def _streams_panel(ov: dict) -> None:
    rows = ov.get("freshness") or []
    st.markdown('<div class="deau-apparatus">Streams bound to this campaign</div>',
                unsafe_allow_html=True)
    if not rows:
        st.markdown(
            '<div class="deau-card"><div class="deau-cb">'
            '<div class="deau-apparatus">No streams bound yet</div>'
            "<p style='margin-top:6px'>Bind a channel to this campaign and its readings appear here, "
            "with how fresh each one is.</p></div></div>",
            unsafe_allow_html=True,
        )
        return
    body = []
    for r in rows:
        kind, label = age_state(r.get("last_point"))
        name = _esc(r.get("label") or r.get("stream_id") or "—")
        kind_name = _esc(r.get("kind") or "stream")
        body.append(
            f"<tr><td>{name}</td><td class='deau-stale'>{kind_name}</td>"
            f"<td class='deau-stale'>{_esc(r.get('last_point') or '—')}</td>"
            f"<td>{theme.mark(kind, label)}</td></tr>"
        )
    st.markdown(
        "<table class='deau-card' style='width:100%;border-collapse:collapse'>"
        "<thead><tr><th>Stream</th><th>Kind</th><th>Last point</th><th>Freshness</th></tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table>",
        unsafe_allow_html=True,
    )


def _where_to_go() -> None:
    items = [
        ("Record more data", "sensor · lab · sheet import"),
        ("Change the acquisition setup", "channels · signal interfaces"),
        ("Change the experiment", "parameters · units · bins"),
        ("Record context", "logbook · events · annotations"),
        ("Review data quality", "freshness · quality codes"),
    ]
    rows = "".join(
        f'<li><a href="#">{_esc(t)}</a><span class="deau-apparatus">{_esc(s)}</span></li>'
        for t, s in items
    )
    st.markdown(
        '<div class="deau-apparatus" style="margin-bottom:8px">Where to go</div>'
        f'<ul class="deau-where">{rows}</ul>',
        unsafe_allow_html=True,
    )


def _folio(camp: dict | None, ov: dict | None) -> None:
    if camp is None or ov is None:
        _folio_empty()
        return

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
        + "".join(theme.detent(s, l, n) for s, l, n in stage_rows)
        + "</div>",
        unsafe_allow_html=True,
    )

    heading, body, cta = next_action(stage_rows)
    st.markdown(theme.next_action(heading, body, cta + " →"), unsafe_allow_html=True)

    _streams_panel(ov)


def _folio_empty() -> None:
    st.markdown(
        '<div class="deau-hd"><h1>Nothing recorded yet</h1>'
        '<span class="deau-stage-note">start here</span></div>',
        unsafe_allow_html=True,
    )
    st.markdown(
        theme.next_action(
            "Create your first site.",
            "A site is the place your data comes from. Everything else — equipment, channels, "
            "campaigns and readings — belongs to one.",
            "Open the site wizard →",
        ),
        unsafe_allow_html=True,
    )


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
    theme.inject_css()
    st.markdown(
        '<div class="deau-runhead">'
        '<span class="deau-apparatus">open_datEAUbase</span>'
        f'<span class="deau-sp"></span><span class="deau-apparatus">{_esc(getattr(settings, "APP_TITLE", ""))}</span>'
        "</div>",
        unsafe_allow_html=True,
    )

    left, right = st.columns([2.35, 1], gap="large")
    with left:
        try:
            campaigns = list_campaigns_lookup()
        except Exception as exc:  # noqa: BLE001 — a load failure must never read as "no data"
            st.error(explain(exc, action="loaded"))
            _infrastructure_footer()
            return

        if not campaigns:
            _folio_empty()
        else:
            labels = {c["campaign_id"]: c["name"] for c in campaigns}
            # Default to the most recent campaign — the one being recorded into.
            default = list(labels)[0]
            cid = st.session_state.get("home_campaign", default)
            if cid not in labels:
                cid = default
            pick = st.selectbox(
                "Campaign in view",
                options=list(labels),
                index=list(labels).index(cid),
                format_func=lambda i: labels[i],
                help="Which campaign's recording sheet to show. Data from every campaign is kept; this only changes what the sheet is about.",
                key="home_campaign",
            )
            try:
                ov = get_campaign_overview(pick)
            except Exception as exc:  # noqa: BLE001
                st.error(explain(exc, action="loaded"))
                ov = None
                camp = None
            else:
                camp = ov.get("campaign") or {}
            _folio(camp, ov)

        _infrastructure_footer()

    with right:
        _where_to_go()
        if campaigns:
            try:
                ov2 = get_campaign_overview(pick) if pick else None
            except Exception:  # noqa: BLE001
                ov2 = None
            if ov2:
                anns = ov2.get("annotations") or []
                st.markdown(
                    '<div class="deau-apparatus" style="margin:22px 0 8px">Recent context</div>',
                    unsafe_allow_html=True,
                )
                story.annotation_feed(anns[:6])
                camp2 = ov2.get("campaign") or {}
                period = f"{camp2.get('start_date') or '—'} → {camp2.get('end_date') or 'ongoing'}"
                facts = [
                    ("campaign", str(camp2.get("name") or "—")),
                    ("period", period),
                    ("sites", ", ".join(camp2.get("site_names") or []) or "—"),
                    ("lead", str(camp2.get("responsible_person_name") or "—")),
                ]
                st.markdown(
                    '<div class="deau-apparatus" style="margin:22px 0 8px">This sheet</div>'
                    + "".join(
                        f'<div class="deau-fact"><span>{_esc(k)}</span>'
                        f'<b>{_esc(v)}</b></div>'
                        for k, v in facts
                    ),
                    unsafe_allow_html=True,
                )


def _campaigns_entry() -> Path:
    return Path(__file__).resolve().parent / "pages" / "campaign_story.py"


# ---------------------------------------------------------------------------
# Navigation — five areas, no emoji, Browse Tables held back for admins
# ---------------------------------------------------------------------------

_pages = Path(__file__).resolve().parent / "pages"
_user = get_current_user()


def _navigation() -> dict:
    admin: list = []
    if is_platform_admin():
        # Browse Tables exposes the raw schema, so it is held back for platform
        # admins only — it is not part of a researcher's way of working.
        admin.append(st.Page(str(_pages / "browse_tables.py"), title="Browse Tables",
                             icon=":material/table_view:"))
    admin += [
        st.Page(str(_pages / "site_kinds.py"), title="Site Kinds"),
        st.Page(str(_pages / "campaign_kinds.py"), title="Campaign Kinds"),
        st.Page(str(_pages / "process_unit_kinds.py"), title="Process Unit Kinds"),
        st.Page(str(_pages / "equipment_event_kinds.py"), title="Equipment Event Kinds"),
        st.Page(str(_pages / "annotation_kinds.py"), title="Annotation Kinds"),
        st.Page(str(_pages / "sample_kinds.py"), title="Sample Kinds"),
        st.Page(str(_pages / "sample_material_kinds.py"), title="Sample Materials"),
        st.Page(str(_pages / "sample_collection_kinds.py"), title="Sample Collection Kinds"),
        st.Page(str(_pages / "quality_codes.py"), title="Quality Codes"),
        st.Page(str(_pages / "units.py"), title="Units"),
        st.Page(str(_pages / "bin_kinds.py"), title="Bin Kinds"),
        st.Page(str(_pages / "operation_kinds.py"), title="Operation Kinds"),
        st.Page(str(_pages / "equipment_model_associations.py"), title="Equipment Model Associations"),
        st.Page(str(_pages / "parameter_units.py"), title="Parameter – Unit Associations"),
    ]
    return {
        "": [st.Page(_home, title="Home", icon=":material/home:")],
        "Record": [
            st.Page(str(_pages / "sensor_ingest.py"), title="Insert Sensor Data", icon=":material/sensors:"),
            st.Page(str(_pages / "lab_ingest.py"), title="Insert Lab Data", icon=":material/science:"),
            st.Page(str(_pages / "lab_panels.py"), title="Lab Panels", icon=":material/grid_on:"),
            st.Page(str(_pages / "sheet_import.py"), title="Import Data (Sheet)", icon=":material/upload_file:"),
            st.Page(str(_pages / "mapper.py"), title="Import Data (Mapper)", icon=":material/alt_route:"),
            st.Page(str(_pages / "equipment_move.py"), title="Move a Sensor", icon=":material/move_up:"),
            st.Page(str(_pages / "calibration_fouling.py"), title="Calibration & Fouling", icon=":material/trending_down:"),
        ],
        "Explore": [
            st.Page(str(_pages / "explore.py"), title="Visualize Data", icon=":material/query_stats:"),
            st.Page(str(_pages / "campaign_story.py"), title="Campaign Story", icon=":material/menu_book:"),
            st.Page(str(_pages / "equipment_story.py"), title="Equipment Story", icon=":material/precision_manufacturing:"),
            st.Page(str(_pages / "data_health.py"), title="Data Health", icon=":material/monitor_heart:"),
        ],
        "Campaigns": [
            st.Page(str(_pages / "campaigns.py"), title="Campaigns", icon=":material/campaign:"),
            st.Page(str(_pages / "campaign_access.py"), title="Campaign Access", icon=":material/key:"),
            st.Page(str(_pages / "organization.py"), title="Organization", icon=":material/corporate_fare:"),
            st.Page(str(_pages / "datasets.py"), title="Datasets", icon=":material/folder_copy:"),
        ],
        "Entities": [
            st.Page(str(_pages / "watersheds.py"), title="Watersheds", icon=":material/water:"),
            st.Page(str(_pages / "sites.py"), title="Sites", icon=":material/location_on:"),
            st.Page(str(_pages / "process_units.py"), title="Process Units", icon=":material/widgets:"),
            st.Page(str(_pages / "equipment.py"), title="Equipment", icon=":material/precision_manufacturing:"),
            st.Page(str(_pages / "equipment_models.py"), title="Equipment Models", icon=":material/inventory_2:"),
            st.Page(str(_pages / "data_acquisition_systems.py"), title="Data Acquisition Systems", icon=":material/settings_input_antenna:"),
            st.Page(str(_pages / "signal_interfaces.py"), title="Signal Interfaces", icon=":material/cable:"),
            st.Page(str(_pages / "control_loops.py"), title="Control Loops", icon=":material/loop:"),
            st.Page(str(_pages / "channels.py"), title="Channels", icon=":material/stacked_line_chart:"),
            st.Page(str(_pages / "parameters.py"), title="Parameters", icon=":material/tune:"),
            st.Page(str(_pages / "binning_axes.py"), title="Binning Axes", icon=":material/view_column:"),
            st.Page(str(_pages / "annotations.py"), title="Annotations", icon=":material/label:"),
            st.Page(str(_pages / "laboratories.py"), title="Laboratories", icon=":material/biotech:"),
            st.Page(str(_pages / "persons.py"), title="Persons", icon=":material/person:"),
            st.Page(str(_pages / "procedures.py"), title="Procedures", icon=":material/checklist:"),
            st.Page(str(_pages / "events.py"), title="Events", icon=":material/bolt:"),
            st.Page(str(_pages / "event_kinds.py"), title="Event Kinds"),
            st.Page(str(_pages / "site_wizard.py"), title="New Site Wizard", icon=":material/assistant:"),
            st.Page(str(_pages / "field_system_wizard.py"), title="New Field System Wizard", icon=":material/assistant:"),
            st.Page(str(_pages / "campaign_wizard_page.py"), title="New Campaign Wizard", icon=":material/assistant:"),
        ],
        "Admin": admin,
    }


if _user and _user.get("role") == "guest":
    # Guests reach the campaigns they were given a role in — and nothing else.
    pg = st.navigation(
        {
            "": [st.Page(_home, title="Home", icon=":material/home:")],
            "Campaigns": [
                st.Page(_campaigns_entry(), title="My campaigns", icon=":material/menu_book:"),
                st.Page(str(_pages / "campaign_access.py"), title="Campaign Access", icon=":material/key:"),
            ],
        }
    )
elif _user:
    pg = st.navigation(_navigation())
else:
    pg = st.navigation(
        {
            section: [
                st.Page(_login, title=p.title, icon=p.icon or None, url_path=p.url_path or None)
                for p in pages
            ]
            for section, pages in _navigation().items()
        },
        position="hidden",
    )

if _user:
    with st.sidebar:
        render_org_sidebar()
        st.markdown(
            f'<div class="deau-apparatus" style="margin-top:10px">signed in · {_esc(_user.get("full_name", ""))}</div>',
            unsafe_allow_html=True,
        )
        if st.button("Sign out"):
            logout()

pg.run()
