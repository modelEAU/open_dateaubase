"""Campaigns — manage active and past campaigns, inspect workspace details, and start new campaigns."""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app import api_client
from app.api_client import APIError
from app.auth import current_person_id, get_current_user, org_role
from app.components import entity_story as story
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.kind_select import kind_caption, kind_options
from app.components.labels import ALL_LABEL, NONE_LABEL
from app.components.moments import day, moment, span
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.wizard_helpers import render_page_link, resolve_id


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_date(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _period_badge(campaign: dict) -> tuple[str, str]:
    start = _parse_date(campaign.get("start_date"))
    end = _parse_date(campaign.get("end_date"))
    today = date.today()
    if start and start > today:
        return "Upcoming", "grey"
    if end and end < today:
        return "Ended", "grey"
    return "Ongoing", "ok"


def _unique_labels(items: list[dict], id_key: str, label_fn) -> dict[int, str]:
    """Map entity id -> readable label without exposing raw database IDs."""
    pairs: list[tuple[int, str]] = []
    for item in items:
        raw_id = item.get(id_key)
        if raw_id is None:
            continue
        pairs.append((int(raw_id), str(label_fn(item))))

    counts = Counter(lbl for _, lbl in pairs)
    seen: Counter[str] = Counter()
    out: dict[int, str] = {}
    for entity_id, base in pairs:
        if counts[base] == 1:
            out[entity_id] = base
        else:
            seen[base] += 1
            out[entity_id] = f"{base} ({seen[base]})"
    return out


def _date_order_problem(data: dict) -> str | None:
    start, end = data.get("start_date"), data.get("end_date")
    if start and end and day(end) < day(start):
        return (
            f"The end date ({day(end)}) is before the start date ({day(start)}). "
            "Choose an end date on or after the start date."
        )
    return None


def handle_create_campaign(data: dict) -> bool:
    if problem := _date_order_problem(data):
        st.error(problem)
        return False
    try:
        api_client.create_campaign(data)
    except APIError as exc:
        st.error(explain(exc, action="created"))
        return False
    st.toast("Campaign created.")
    return True


def handle_patch_campaign(campaign_id: int, data: dict) -> bool:
    if problem := _date_order_problem(data):
        st.error(problem)
        return False
    try:
        api_client.patch_campaign(campaign_id, data)
    except APIError as exc:
        st.error(explain(exc, action="updated"))
        return False
    st.toast("Campaign updated.")
    return True


def handle_delete_campaign(campaign_id: int) -> bool:
    try:
        api_client.delete_campaign(campaign_id)
    except APIError as exc:
        st.error(explain(exc, action="deleted"))
        return False
    st.toast("Campaign deleted.")
    return True


def handle_remove_deployment(campaign_id: int, installation_id: int) -> bool:
    try:
        api_client.delete_campaign_deployment(campaign_id, installation_id)
    except APIError as exc:
        st.error(explain(exc, action="deleted"))
        return False
    st.toast("Deployment removed.")
    return True


@st.dialog("Add Deployment")
def add_deployment_dialog(
    campaign_id: int,
    equipment_opts: list[dict],
    sp_opts: list[dict],
    deployed_equipment_ids: set[int],
) -> None:
    """Dialog for pairing equipment with a sampling point for a campaign."""
    st.write("Pair equipment with a sampling point for this campaign.")

    available_equipment = [
        e for e in equipment_opts if e["equipment_id"] not in deployed_equipment_ids
    ]
    if not available_equipment:
        st.warning("All available equipment is already deployed for this campaign.")
        if st.button("Close"):
            st.rerun()
        return

    equipment_options = [
        {"id": e["equipment_id"], "label": e["identifier"]} for e in available_equipment
    ]
    sp_options = [
        {"id": sp["sampling_point_id"], "label": sp["label"]} for sp in sp_opts
    ]

    selected_equipment = st.selectbox(
        "Equipment *",
        options=[opt["label"] for opt in equipment_options],
        index=0 if equipment_options else None,
        help="Equipment deployed during the campaign",
    )
    equipment_id = next(
        (opt["id"] for opt in equipment_options if opt["label"] == selected_equipment),
        None,
    )

    selected_sp = st.selectbox(
        "Sampling Point *",
        options=[opt["label"] for opt in sp_options],
        index=0 if sp_options else None,
        help="Sampling location where this equipment is deployed",
    )
    sampling_point_id = next(
        (opt["id"] for opt in sp_options if opt["label"] == selected_sp),
        None,
    )

    role = st.text_input(
        "Role",
        max_chars=max_length("CampaignEquipment", "role"),
        help="Role of this equipment in the campaign (e.g., 'Primary sensor', 'Auto-sampler')",
    )
    notes = st.text_area("Notes", help="Free-text notes about this deployment")

    if st.button("Add Deployment", type="primary"):
        if equipment_id is None or sampling_point_id is None:
            st.error("Please select both equipment and sampling point.")
            return
        try:
            api_client.create_campaign_deployment(
                campaign_id,
                {
                    "equipment_id": equipment_id,
                    "sampling_point_id": sampling_point_id,
                    "role": role if role else None,
                    "notes": notes if notes else None,
                },
            )
            st.toast("Deployment added.")
            st.rerun()
        except APIError as exc:
            if exc.status_code == 400:
                if "already deployed" in exc.message.lower():
                    st.error("This equipment is already deployed in this campaign.")
                else:
                    st.error("Campaign must have a start date before creating deployments")
            else:
                st.error(explain(exc, action="added"))


# ---------------------------------------------------------------------------
# Workspace summary panel (Tab 1)
# ---------------------------------------------------------------------------


def _render_campaign_workspace(
    selected_campaign: dict,
    equipment_lookup: list[dict],
    sampling_points_lookup: list[dict],
) -> None:
    campaign_id = int(selected_campaign["campaign_id"])
    st.divider()

    try:
        overview = api_client.get_campaign_overview(campaign_id)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        overview = None

    camp = (overview or {}).get("campaign") or selected_campaign
    sites_text = ", ".join(camp.get("site_names") or []) or "—"
    period_text = span(camp.get("start_date"), camp.get("end_date"), fmt=day)
    lead_text = camp.get("responsible_person_name") or "—"
    kind_tag = camp.get("campaign_kind_name") or "Campaign"

    with st.container(border=True):
        story.header(
            str(camp.get("name") or "Campaign"),
            tags=[kind_tag],
            badges=[_period_badge(camp)],
            meta=[
                ("Period", period_text),
                ("Sites", sites_text),
                ("Lead", lead_text),
            ],
        )
        if camp.get("description"):
            st.write(camp["description"])

        bound_channels: list[dict] = []
        bound_lab: list[dict] = []
        bound_streams_loaded = False
        try:
            bound_channels = api_client.list_campaign_channels(campaign_id)
            bound_lab = api_client.list_campaign_lab_series(campaign_id)
            bound_streams_loaded = True
        except APIError:
            pass

        if overview is not None:
            freshness = overview.get("freshness") or []
            sampling_points = overview.get("sampling_points") or []
            equipment = overview.get("equipment") or []
            lab_series = overview.get("lab_series") or []
            annotations = overview.get("annotations") or []

            freshness_sensor_ids = {
                int(f["stream_id"])
                for f in freshness
                if f.get("kind") == "sensor" and f.get("stream_id") is not None
            }
            freshness_sensor_unkeyed = sum(
                1 for f in freshness if f.get("kind") == "sensor" and f.get("stream_id") is None
            )
            bound_channel_ids = {
                int(c["channel_id"])
                for c in bound_channels
                if c.get("channel_id") is not None
            }
            n_sensor_streams = (
                len(freshness_sensor_ids | bound_channel_ids) + freshness_sensor_unkeyed
            )

            overview_lab_ids = {
                int(s["stream_id"])
                for s in lab_series
                if s.get("stream_id") is not None
            }
            overview_lab_unkeyed = sum(1 for s in lab_series if s.get("stream_id") is None)
            bound_lab_ids = {
                int(s["analysis_series_id"])
                for s in bound_lab
                if s.get("linked", True) and s.get("analysis_series_id") is not None
            }
            n_lab_series = len(overview_lab_ids | bound_lab_ids) + overview_lab_unkeyed

            story.kpis(
                [
                    ("Sampling points", len(sampling_points)),
                    ("Equipment", len(equipment)),
                    ("Sensor streams", n_sensor_streams),
                    ("Lab series", n_lab_series),
                ]
            )

            st.divider()
            col_places, col_streams = st.columns(2, gap="large")
            with col_places:
                st.markdown("#### Sites & sampling points")
                if sampling_points:
                    for sp in sampling_points:
                        sp_name = sp.get("name") or "Unnamed point"
                        sp_role = f" · {sp['role']}" if sp.get("role") else ""
                        st.markdown(f"- **{sp_name}**{sp_role}")
                else:
                    st.caption("No sampling points linked to this campaign yet.")

            with col_streams:
                st.markdown("#### Bound streams & freshness")
                if freshness:
                    story.freshness_table(freshness)
                else:
                    st.caption("No sensor or lab streams bound to this campaign yet.")

            st.divider()
            st.markdown("#### Recent events & annotations")
            try:
                recent_events = api_client.list_events(campaign_id=campaign_id)
            except APIError:
                recent_events = []

            if recent_events:
                for ev in recent_events[:5]:
                    ev_kind = ev.get("event_kind_name") or "Event"
                    ev_when = moment(ev.get("start_datetime"))
                    ev_notes = f" — {ev['notes']}" if ev.get("notes") else ""
                    st.markdown(f"- **{ev_kind}** ({ev_when}){ev_notes}")
            if annotations:
                story.annotation_feed(annotations[:5])
            if not recent_events and not annotations:
                st.caption("No campaign events or annotations recorded yet.")

        # Access summary ("Who can see this")
        st.markdown("#### Who can see this")
        access_bits: list[str] = []
        try:
            collaborators = api_client.list_campaign_members(campaign_id)
            if collaborators:
                summary = ", ".join(
                    f"{m.get('full_name') or m.get('email') or 'Collaborator'} ({m.get('role') or 'member'})"
                    for m in collaborators[:6]
                )
                extra = f" (+{len(collaborators) - 6} more)" if len(collaborators) > 6 else ""
                access_bits.append(f"**{len(collaborators)} collaborator{'s' if len(collaborators) != 1 else ''}:** {summary}{extra}")
            else:
                access_bits.append("Organization members only — no external collaborators assigned yet.")
        except APIError:
            access_bits.append("Organization members; collaborator details are visible to campaign admins.")

        if bound_streams_loaded:
            n_linked_lab = sum(1 for s in bound_lab if s.get("linked", True))
            access_bits.append(
                f"Explicitly shared streams: **{len(bound_channels)} sensor channel{'s' if len(bound_channels) != 1 else ''}** "
                f"and **{n_linked_lab} lab series**."
            )

        for line in access_bits:
            st.markdown(f"- {line}")

        st.divider()
        nav_row = st.container(horizontal=True, vertical_alignment="center", gap="medium")
        with nav_row:
            render_page_link("pages/campaign_access.py", label="Campaign Access", icon=":material/key:")
            render_page_link("pages/campaign_story.py", label="Campaign Report", icon=":material/menu_book:")
            render_page_link("pages/explore.py", label="Data", icon=":material/query_stats:")

    # Preserve existing Deployments management panel.
    with st.expander("Deployments", expanded=False):
        st.subheader(f"Deployments for: {selected_campaign.get('name', '')}")
        try:
            deployments = api_client.list_campaign_deployments(campaign_id)
        except APIError as exc:
            st.error(explain(exc, action="loaded"))
            deployments = []

        selected_deploy = None
        if deployments:
            deploy_selection = st.dataframe(
                record_frame(pd.DataFrame(deployments)),
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key=f"deploy_table_{campaign_id}_{len(deployments)}",
            )
            deploy_rows = (deploy_selection or {}).get("selection", {}).get("rows", [])
            if deploy_rows and deploy_rows[0] < len(deployments):
                selected_deploy = deployments[deploy_rows[0]]
        else:
            st.info("No deployments yet.")

        with st.container(horizontal=True):
            if st.button("Add Deployment", type="primary"):
                deployed_ids = {d["equipment_id"] for d in deployments}
                add_deployment_dialog(
                    campaign_id,
                    equipment_lookup,
                    sampling_points_lookup,
                    deployed_ids,
                )

            if st.button(
                "Remove Deployment",
                disabled=selected_deploy is None,
                type="secondary",
                help="Detaches the equipment from the campaign; it does not delete the equipment.",
            ):
                if selected_deploy is not None:
                    installation_id = selected_deploy.get("installation_id")
                    if installation_id is None:
                        st.warning("Cannot remove deployment: missing installation ID")
                    else:
                        confirm_delete_dialog(
                            title="Deployments",
                            item_label=(
                                f"{selected_deploy.get('equipment_identifier') or 'Unknown'} at "
                                f"{selected_deploy.get('sampling_point_name') or 'Unknown'}"
                            ),
                            on_confirm=lambda: handle_remove_deployment(
                                campaign_id, installation_id
                            ),
                            singular="deployment of",
                        )


# ---------------------------------------------------------------------------
# Tab 2: Start a campaign (single-screen creation with explicit stream opt-in)
# ---------------------------------------------------------------------------


def _load_all_places(sampling_points_lookup: list[dict]) -> dict[int, str]:
    """Return sampling_point_id -> readable place labels across all sites."""
    rows: list[dict] = []
    try:
        rows = api_client.list_all_sampling_locations() or []
    except APIError:
        rows = []

    if rows:
        normalized = [
            {
                "sampling_point_id": (
                    sp.get("id") if sp.get("id") is not None else sp.get("sampling_point_id")
                ),
                "label": sp.get("name") or sp.get("label") or "Sampling point",
                "site_name": sp.get("site_name"),
            }
            for sp in rows
        ]
    else:
        normalized = sampling_points_lookup

    return _unique_labels(
        normalized,
        "sampling_point_id",
        lambda sp: (
            f"{sp['site_name']} · {sp.get('label') or sp.get('name') or 'Sampling point'}"
            if sp.get("site_name")
            else sp.get("label") or sp.get("name") or "Sampling point"
        ),
    )


def _suggest_streams_for_places(
    selected_sp_ids: set[int],
    place_labels: dict[int, str],
) -> tuple[list[dict], list[dict]]:
    """Return ``(suggested_channels, suggested_lab_series)`` located at ``selected_sp_ids``."""
    if not selected_sp_ids:
        return [], []

    suggested_channels: list[dict] = []
    seen_ch: set[int] = set()
    try:
        traces = api_client.list_deployment_traces_lookup()
    except APIError:
        traces = []

    for trace in traces:
        sp_id = trace.get("sampling_point_id")
        ch_id = trace.get("channel_id")
        if sp_id is None or ch_id is None or int(sp_id) not in selected_sp_ids:
            continue
        ch_id_int = int(ch_id)
        if ch_id_int in seen_ch:
            continue
        seen_ch.add(ch_id_int)
        sensor = trace.get("equipment_identifier") or "Sensor"
        param = trace.get("parameter_name") or "Parameter"
        tag = trace.get("tag_name")
        place = place_labels.get(int(sp_id)) or trace.get("sampling_point_label") or "Sampling point"
        label = f"{sensor} · {param}" + (f" ({tag})" if tag else "") + f" — {place}"
        suggested_channels.append({"channel_id": ch_id_int, "label": label})

    suggested_lab: list[dict] = []
    seen_lab: set[int] = set()
    try:
        lab_series = api_client.list_analysis_series_lookup()
    except APIError:
        lab_series = []

    for series in lab_series:
        sp_id = series.get("sampling_point_id")
        sid = series.get("analysis_series_id")
        if sp_id is None or sid is None or int(sp_id) not in selected_sp_ids:
            continue
        sid_int = int(sid)
        if sid_int in seen_lab:
            continue
        seen_lab.add(sid_int)
        name = series.get("name") or series.get("parameter_name") or "Lab series"
        unit = series.get("unit_name")
        place = place_labels.get(int(sp_id)) or series.get("sampling_point_label") or "Sampling point"
        label = f"{name}" + (f" ({unit})" if unit else "") + f" — {place}"
        suggested_lab.append({"analysis_series_id": sid_int, "label": label})

    return suggested_channels, suggested_lab


def _render_start_campaign_tab(
    campaign_types: list[dict],
    persons: list[dict],
    sampling_points_lookup: list[dict],
) -> None:
    st.markdown("### Start a campaign")
    st.caption(
        "Create a campaign, choose the sampling points it covers, and explicitly opt in "
        "to any existing sensor or lab streams you want bound to it."
    )

    name = st.text_input(
        "Campaign name *",
        max_chars=max_length("Campaign", "name"),
        key="camp_new_name",
        help=describe("Campaign", "name"),
    )

    kind_opts = kind_options(campaign_types, "campaign_kind_id")
    kind_labels = [o["label"] for o in kind_opts]
    selected_kind_id: int | None = None
    if kind_labels:
        chosen_kind = st.selectbox(
            "Campaign kind *",
            options=kind_labels,
            index=0,
            key="camp_new_kind",
            help=describe("Campaign", "campaign_kind_id"),
        )
        kind_caption(kind_opts, chosen_kind)
        selected_kind_id = resolve_id(chosen_kind, kind_opts)
    else:
        st.warning("No campaign kinds are configured yet.")

    c_start, c_end = st.columns(2)
    with c_start:
        start_date = st.date_input(
            "Start date",
            value=date.today(),
            key="camp_new_start",
            help=describe("Campaign", "campaign_start_date_time"),
        )
    with c_end:
        end_date = st.date_input(
            "End date (optional)",
            value=None,
            key="camp_new_end",
            help=describe("Campaign", "campaign_end_date_time"),
        )

    person_labels = _unique_labels(persons, "person_id", lambda p: p.get("label") or "Person")
    person_choices: list[int | None] = [None, *person_labels]
    matched_person = current_person_id(persons)
    default_person_idx = (
        person_choices.index(matched_person) if matched_person in person_choices else 0
    )
    responsible_person_id = st.selectbox(
        "Responsible person",
        options=person_choices,
        index=default_person_idx,
        format_func=lambda pid: NONE_LABEL if pid is None else person_labels[pid],
        key="camp_new_person",
        help=describe("Campaign", "responsible_person_id"),
    )

    description = st.text_area(
        "Description (optional)",
        max_chars=max_length("Campaign", "description"),
        key="camp_new_description",
        help=describe("Campaign", "description"),
    )

    place_labels = _load_all_places(sampling_points_lookup)
    selected_place_ids: list[int] = st.multiselect(
        "Places (sampling points across sites)",
        options=list(place_labels),
        format_func=lambda sp_id: place_labels[sp_id],
        key="camp_new_places",
        help="Choose the sampling points this campaign monitors. Streams at those places are suggested below.",
    )

    checked_channel_ids: list[int] = []
    checked_lab_series_ids: list[int] = []
    if selected_place_ids:
        suggested_channels, suggested_lab = _suggest_streams_for_places(
            set(selected_place_ids), place_labels
        )
        with st.container(border=True):
            st.markdown("#### Bind selected streams to this campaign")
            st.caption(
                "Streams are never exposed to campaign collaborators automatically. "
                "Check only the sensor channels and lab series you explicitly want to bind."
            )
            if suggested_channels:
                st.markdown("**Sensor channels at selected places**")
                for ch in suggested_channels:
                    ch_id = ch["channel_id"]
                    if st.checkbox(
                        ch["label"],
                        value=False,
                        key=f"camp_new_bind_ch_{ch_id}",
                        help="Explicitly bind this sensor channel to the new campaign.",
                    ):
                        checked_channel_ids.append(ch_id)
            if suggested_lab:
                st.markdown("**Lab series at selected places**")
                for ser in suggested_lab:
                    sid = ser["analysis_series_id"]
                    if st.checkbox(
                        ser["label"],
                        value=False,
                        key=f"camp_new_bind_lab_{sid}",
                        help="Explicitly link this lab series to the new campaign.",
                    ):
                        checked_lab_series_ids.append(sid)
            if not suggested_channels and not suggested_lab:
                st.caption("No existing sensor channels or lab series were found at the selected places.")

    if st.button("Create campaign", type="primary", key="camp_new_submit"):
        trimmed_name = name.strip()
        if not trimmed_name:
            st.error("Campaign name is required.")
            return
        if selected_kind_id is None:
            st.error("Campaign kind is required.")
            return
        if start_date and end_date and end_date < start_date:
            st.error(
                f"The end date ({day(end_date)}) is before the start date ({day(start_date)}). "
                "Choose an end date on or after the start date."
            )
            return

        payload: dict[str, Any] = {
            "name": trimmed_name,
            "campaign_kind_id": int(selected_kind_id),
            "description": description.strip() or None,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "responsible_person_id": responsible_person_id,
        }
        try:
            created = api_client.create_campaign(payload)
            new_campaign_id = int(created["campaign_id"])
        except APIError as exc:
            st.error(explain(exc, action="created"))
            return

        binding_errors: list[str] = []
        had_forbidden = False
        linked_places = 0
        for sp_id in selected_place_ids:
            try:
                api_client.set_campaign_sampling_point(new_campaign_id, int(sp_id))
                linked_places += 1
            except APIError as exc:
                if exc.status_code == 403:
                    had_forbidden = True
                binding_errors.append(
                    f"Sampling point '{place_labels.get(sp_id, 'point')}': {explain(exc, action='linked')}"
                )

        bound_channels = 0
        for ch_id in checked_channel_ids:
            try:
                api_client.add_campaign_channel(new_campaign_id, int(ch_id))
                bound_channels += 1
            except APIError as exc:
                if exc.status_code == 403:
                    had_forbidden = True
                binding_errors.append(f"Channel binding: {explain(exc, action='saved')}")

        bound_lab = 0
        for sid in checked_lab_series_ids:
            try:
                api_client.add_campaign_lab_series(new_campaign_id, int(sid))
                bound_lab += 1
            except APIError as exc:
                if exc.status_code == 403:
                    had_forbidden = True
                binding_errors.append(f"Lab series binding: {explain(exc, action='saved')}")

        if binding_errors:
            st.warning(
                f"Campaign '{trimmed_name}' was created, with some binding issues below."
            )
            if had_forbidden and (get_current_user() or {}).get("user_id") is None:
                st.info(
                    "You are signed in with a development service token without a personal user "
                    "account, so you were not auto-enrolled as a campaign admin. Sign in as a "
                    "user account or organization admin to bind places and streams."
                )
            elif had_forbidden:
                st.info(
                    "Binding places or streams requires campaign admin or organization admin "
                    "access. You can update stream bindings from Campaign Access."
                )
            for err in binding_errors:
                st.error(err)
            return

        for key in [k for k in st.session_state if k.startswith("camp_new_")]:
            del st.session_state[key]
        try:
            api_client.clear_lookup_caches()
        except Exception:
            pass
        st.session_state["_camp_flash"] = (
            f"Campaign '{trimmed_name}' created with {linked_places} place(s), "
            f"{bound_channels} bound sensor channel(s), and {bound_lab} bound lab series."
        )
        st.rerun()


# ---------------------------------------------------------------------------
# Main page
# ---------------------------------------------------------------------------

if get_current_user() is not None and org_role() not in ("admin", "member"):
    st.info("Campaign management is available to organization members and admins.")
    st.stop()

st.title("Campaigns")
st.caption(
    "Organize monitoring campaigns across sites, link sampling places, and choose "
    "exactly which sensor and lab streams collaborators can see."
)

if _camp_flash := st.session_state.pop("_camp_flash", None):
    st.success(_camp_flash)
    st.toast("Campaign created.")

try:
    with st.spinner("Loading..."):
        campaigns = api_client.list_campaigns()
        sites = api_client.list_sites_lookup()
        campaign_types = api_client.list_campaign_kinds()
        equipment_lookup = api_client.list_equipment_lookup()
        sampling_points_lookup = api_client.list_sampling_points_lookup()
except APIError as exc:
    st.error(explain(exc, action="loaded"))
    st.stop()

_site_label_map = _unique_labels(
    sites, "site_id", lambda s: s.get("name") or "Unnamed site"
)
site_options = [
    {"id": site_id, "label": label}
    for site_id, label in _site_label_map.items()
]
type_options = [
    {"id": t["campaign_kind_id"], "label": t["name"]} for t in campaign_types
]
try:
    _persons = api_client.list_persons_lookup()
except APIError:
    _persons = []
person_options = [{"id": p["person_id"], "label": p["label"]} for p in _persons]

_CAMPAIGN_OVERLAYS = {
    "name": {"label": "Name", "help": "Human-readable name for the campaign"},
    "campaign_kind_id": {
        "options": type_options,
        "label": "Campaign Kind",
        "help": "Kind of campaign (Experiment, Operations, Commissioning)",
    },
    "description": {"label": "Description", "help": "Objectives and scope"},
    "start_date": {"label": "Start Date", "help": "Date the campaign began"},
    "end_date": {"label": "End Date", "help": "Date the campaign ended; blank if ongoing"},
    "responsible_person_id": {
        "options": person_options,
        "label": "Responsible Person",
        "help": "Person accountable for the campaign",
    },
}


def _campaign_fields() -> list[dict]:
    return [
        {**f, **_CAMPAIGN_OVERLAYS.get(f["name"], {})}
        for f in get_form_fields("campaign")
    ]


tab_list, tab_create = st.tabs(["Active & Past Campaigns", "Start a campaign"])

with tab_list:
    site_filter_col, toolbar_col = st.columns([2.6, 7.4], gap="medium", vertical_alignment="bottom")
    with site_filter_col:
        filter_options = [{"id": None, "label": ALL_LABEL}] + site_options
        selected_site_filter = st.selectbox(
            "Filter by site",
            options=[opt["label"] for opt in filter_options],
            index=0,
            help="Show only campaigns belonging to this site",
        )
        site_id_filter = next(
            (opt["id"] for opt in filter_options if opt["label"] == selected_site_filter),
            None,
        )

    if site_id_filter is not None:
        filtered_campaigns = [
            c for c in campaigns if site_id_filter in (c.get("site_ids") or [])
        ]
    else:
        filtered_campaigns = campaigns

    with toolbar_col:
        actions = st.container(horizontal=True, vertical_alignment="center", gap="small")
        with actions:
            if st.button("New", type="primary"):
                create_form_dialog(
                    fields=_campaign_fields(),
                    on_submit=lambda data: handle_create_campaign(data),
                    title="Create New Campaign",
                )

    if "selected_campaign_id" not in st.session_state:
        st.session_state.selected_campaign_id = None

    selected_campaign = None
    if filtered_campaigns:
        ordered_campaigns = display_order(filtered_campaigns, "campaign_id")
        table_rows = [
            {
                "Name": c.get("name") or "—",
                "Campaign kind": c.get("campaign_kind_name") or "—",
                "Status": _period_badge(c)[0],
                "Sites": ", ".join(c.get("site_names") or []) or "—",
                "Period": span(c.get("start_date"), c.get("end_date"), fmt=day),
                "Lead": c.get("responsible_person_name") or "—",
                "Description": c.get("description") or "",
            }
            for c in ordered_campaigns
        ]
        selection = st.dataframe(
            pd.DataFrame(table_rows),
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            column_config={
                "Name": st.column_config.TextColumn(
                    "Name", width=292, help="Monitoring campaign name."
                ),
                "Campaign kind": st.column_config.TextColumn(
                    "Campaign kind", width=120, help="Classification of this campaign."
                ),
                "Status": st.column_config.TextColumn(
                    "Status", width=74, help="Whether the campaign is upcoming, ongoing, or ended."
                ),
                "Sites": st.column_config.TextColumn(
                    "Sites", width=155, help="Sites covered by this campaign."
                ),
                "Period": st.column_config.TextColumn(
                    "Period", width=192, help="Start and end dates of this campaign."
                ),
                "Lead": st.column_config.TextColumn(
                    "Lead", width=132, help="Responsible person for this campaign."
                ),
                "Description": st.column_config.TextColumn(
                    "Description", width=220, help="Campaign objectives and scope."
                ),
            },
        )
        rows = (selection or {}).get("selection", {}).get("rows", [])
        selected_campaign = selected_row(filtered_campaigns, "campaign_id", rows)

        # Keyboard-friendly workspace selector mirrors table selection.
        camp_labels = _unique_labels(
            filtered_campaigns, "campaign_id", lambda c: c.get("name") or "Campaign"
        )
        camp_ids = list(camp_labels)
        if selected_campaign is None:
            pick_col, _ = st.columns([4, 6])
            with pick_col:
                picked_id = st.selectbox(
                    "Inspect campaign workspace",
                    options=[None, *camp_ids],
                    index=0,
                    format_func=lambda cid: NONE_LABEL if cid is None else camp_labels[cid],
                    key="camp_inspect_pick",
                    help="Open a campaign's summary, streams, freshness, recent events, access, and deployments.",
                )
            if picked_id is not None:
                selected_campaign = next(
                    (c for c in filtered_campaigns if int(c["campaign_id"]) == int(picked_id)),
                    None,
                )

        st.session_state.selected_campaign_id = (
            selected_campaign["campaign_id"] if selected_campaign else None
        )
    else:
        st.info("No campaigns found. Click 'New' or switch to 'Start a campaign' to create one.")

    with actions:
        if st.button("Edit", disabled=selected_campaign is None):
            if selected_campaign:
                edit_form_dialog(
                    item_data=selected_campaign,
                    fields=_campaign_fields(),
                    on_submit=lambda data: handle_patch_campaign(
                        selected_campaign["campaign_id"], data
                    ),
                    title=f"Edit Campaign: {selected_campaign.get('name', '')}",
                )

    with actions:
        if st.button("Delete", disabled=selected_campaign is None, type="secondary"):
            if selected_campaign:
                confirm_delete_dialog(
                    title="Campaigns",
                    item_label=selected_campaign.get("name") or "this campaign",
                    on_confirm=lambda: handle_delete_campaign(selected_campaign["campaign_id"]),
                )

    if selected_campaign is not None:
        _render_campaign_workspace(
            selected_campaign,
            equipment_lookup,
            sampling_points_lookup,
        )

with tab_create:
    _render_start_campaign_tab(
        campaign_types=campaign_types,
        persons=_persons,
        sampling_points_lookup=sampling_points_lookup,
    )
