"""Campaign Wizard — select existing site/equipment and create a campaign."""

from __future__ import annotations

import streamlit as st

from app.api_client import (
    APIError,
    create_campaign,
    create_campaign_deployment,
    set_campaign_sampling_point,
    create_person,
    list_campaign_kinds,
    list_equipment_lookup,
    list_person_role_lookup,
    list_persons_lookup,
    list_site_sampling_locations,
    list_sites_lookup,
)
from app.components.kind_select import kind_caption, kind_options
from app.components.labels import NONE_LABEL
from app.components.problems import explain
from app.components.schema_registry import describe, describe_table, max_length
from app.components.wizard_helpers import (
    clear_wizard,
    nav,
    render_page_link,
    render_wizard_header,
    render_wizard_result,
    resolve_id,
    restore_snapshot,
    snapshot_get,
)
from app.components import theme
from app.navigation import page

_WIZ = "cmp_wiz"

STEPS = [
    "Campaign Details",
    "Site & Sampling Locations",
    "Equipment Deployments",
    "Review & Create",
    "Summary",
]

_STEP_PREFIXES: dict[int, list[str]] = {
    0: [f"{_WIZ}_s0_"],
    1: [f"{_WIZ}_s1_"],
    2: [f"{_WIZ}_s2_"],
    3: [],
    4: [],
}


def _init() -> None:
    defaults: dict = {f"{_WIZ}_step": 0}
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _cancel() -> None:
    clear_wizard(_WIZ)


def _load_lookups() -> dict | None:
    try:
        try:
            person_roles = list_person_role_lookup()
        except APIError:
            person_roles = []
        return {
            "campaign_kinds": list_campaign_kinds(),
            "sites": list_sites_lookup(),
            "persons": list_persons_lookup(),
            "person_roles": person_roles,
            "equipment": list_equipment_lookup(),
        }
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return None


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def _render_prerequisites(lookups: dict) -> None:
    has_sites = bool(lookups.get("sites"))
    has_equipment = bool(lookups.get("equipment"))

    site_mark = theme.mark(*(("done", "ready") if has_sites else ("todo", "missing")))
    eq_mark = theme.mark(*(("done", "ready") if has_equipment else ("todo", "missing")))

    st.markdown("#### Before you start")
    st.markdown(
        f"{site_mark} · **New Site Wizard** — at least one site with sampling locations\n\n"
        f"{eq_mark} · **New Field System Wizard** — at least one equipment item registered",
        unsafe_allow_html=True,
    )
    if not has_sites or not has_equipment:
        st.warning("Complete the missing setup prerequisites before continuing:")
        if not has_sites:
            render_page_link(page("site_wizard.py").path, label="Open New Site Wizard")
        if not has_equipment:
            render_page_link(
                page("field_system_wizard.py").path,
                label="Open New Field System Wizard",
            )
    st.divider()


def _step_details(lookups: dict) -> None:
    restore_snapshot(_WIZ, 0)

    _render_prerequisites(lookups)

    kind_opts = kind_options(lookups["campaign_kinds"], "campaign_kind_id")
    kind_labels = [o["label"] for o in kind_opts]
    person_opts: list[dict] = lookups.get("persons", [])
    person_labels = [p["label"] for p in person_opts]

    st.text_input(
        "Campaign name *",
        key=f"{_WIZ}_s0_name",
        max_chars=max_length("Campaign", "name"),
        help=describe("Campaign", "name"),
    )
    if kind_labels:
        st.selectbox(
            "Campaign type *",
            kind_labels,
            key=f"{_WIZ}_s0_kind",
            help=describe("Campaign", "campaign_kind_id"),
        )
        kind_caption(kind_opts, st.session_state.get(f"{_WIZ}_s0_kind"))
    else:
        st.warning("No campaign types found. Add a campaign kind before continuing:")
        render_page_link(page("campaign_kinds.py").path, label="Open Campaign Kinds")
    col_start, col_end = st.columns(2)
    with col_start:
        st.date_input(
            "Start date",
            key=f"{_WIZ}_s0_start_date",
            value=None,
            help=describe("Campaign", "campaign_start_date_time"),
        )
    with col_end:
        st.date_input(
            "End date",
            key=f"{_WIZ}_s0_end_date",
            value=None,
            help=describe("Campaign", "campaign_end_date_time"),
        )
    st.text_area(
        "Description",
        key=f"{_WIZ}_s0_description",
        max_chars=max_length("Campaign", "description"),
        help=describe("Campaign", "description"),
    )

    person_mode = st.radio(
        "Responsible person *",
        ["Select existing", "Create new"],
        key=f"{_WIZ}_s0_person_mode",
        horizontal=True,
        help=describe("Campaign", "responsible_person_id"),
    )
    if person_mode == "Select existing":
        if person_labels:
            st.selectbox(
                "Person *",
                person_labels,
                key=f"{_WIZ}_s0_person_label",
                help=describe("Campaign", "responsible_person_id"),
            )
        else:
            st.info("No persons found. Switch to **Create new**.")
    else:
        col_fn, col_ln = st.columns(2)
        with col_fn:
            st.text_input(
                "First name",
                key=f"{_WIZ}_s0_person_first_name",
                max_chars=max_length("Person", "first_name"),
                help=describe("Person", "first_name"),
            )
        with col_ln:
            st.text_input(
                "Last name",
                key=f"{_WIZ}_s0_person_last_name",
                max_chars=max_length("Person", "last_name"),
                help=describe("Person", "last_name"),
            )
        st.text_input(
            "Email",
            key=f"{_WIZ}_s0_person_email",
            max_chars=max_length("Person", "email"),
            help=describe("Person", "email"),
        )
        col_role, col_org = st.columns(2)
        role_opts = kind_options(lookups.get("person_roles", []), "person_role_id")
        role_labels = [NONE_LABEL, *(o["label"] for o in role_opts)]
        with col_role:
            st.selectbox(
                "Role",
                role_labels,
                key=f"{_WIZ}_s0_person_role",
                help=describe("Person", "person_role_id"),
            )
        with col_org:
            st.text_input(
                "Organization",
                key=f"{_WIZ}_s0_person_org",
                max_chars=max_length("Person", "company") or 200,
                help=describe("Person", "company"),
            )
        st.text_input(
            "Phone",
            key=f"{_WIZ}_s0_person_phone",
            max_chars=max_length("Person", "phone"),
            help=describe("Person", "phone"),
        )

    def on_next() -> list[str]:
        errors: list[str] = []
        if not (st.session_state.get(f"{_WIZ}_s0_name") or "").strip():
            errors.append("Campaign name is required.")
        if not kind_labels:
            errors.append("No campaign types available — cannot proceed.")
        start_d = st.session_state.get(f"{_WIZ}_s0_start_date")
        end_d = st.session_state.get(f"{_WIZ}_s0_end_date")
        if start_d and end_d and end_d < start_d:
            errors.append(
                f"End date ({end_d.isoformat()}) cannot be before start date ({start_d.isoformat()})."
            )
        person_mode_ = st.session_state.get(f"{_WIZ}_s0_person_mode", "Select existing")
        if person_mode_ == "Select existing":
            if not person_labels:
                errors.append("No persons available — switch to Create new.")
            elif not st.session_state.get(f"{_WIZ}_s0_person_label"):
                errors.append("Responsible person is required.")
        else:
            fn = (st.session_state.get(f"{_WIZ}_s0_person_first_name") or "").strip()
            ln = (st.session_state.get(f"{_WIZ}_s0_person_last_name") or "").strip()
            if not fn and not ln:
                errors.append("Person: at least first name or last name is required.")
        return errors

    is_dirty = bool(
        (st.session_state.get(f"{_WIZ}_s0_name") or "").strip()
        or (st.session_state.get(f"{_WIZ}_s0_description") or "").strip()
        or st.session_state.get(f"{_WIZ}_s0_start_date") is not None
        or st.session_state.get(f"{_WIZ}_s0_end_date") is not None
        or st.session_state.get(f"{_WIZ}_s0_person_mode", "Select existing") != "Select existing"
    )

    nav(
        wiz_id=_WIZ,
        step=0,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
        is_dirty=is_dirty,
    )


def _step_site_and_sls(lookups: dict) -> None:
    restore_snapshot(_WIZ, 1)

    sites = lookups.get("sites", [])
    site_labels = list(dict.fromkeys(s["name"] for s in sites))

    if not sites:
        st.warning("No sites configured yet. Create a site first:")
        render_page_link(page("site_wizard.py").path, label="Open New Site Wizard")
        nav(
            wiz_id=_WIZ,
            step=1,
            steps=STEPS,
            step_prefixes=_STEP_PREFIXES,
            on_next=lambda: ["No site available — configure a site first."],
            on_cancel=_cancel,
        )
        return

    # Campaigns are multi-site: one repeatable block per site, each with its own
    # sampling-location multiselect. Each site can only appear once.
    block_ids: list[int] = st.session_state.get(f"{_WIZ}_s1_block_ids") or []
    if not block_ids:
        block_ids = [0]
        st.session_state[f"{_WIZ}_s1_block_ids"] = block_ids
        st.session_state[f"{_WIZ}_s1_next_block"] = 1

    # Ensure no block defaults to a site already claimed by an earlier block
    assigned_so_far: set[str] = set()
    for b in block_ids:
        key = f"{_WIZ}_s1_site_{b}"
        val = st.session_state.get(key)
        if not val or val not in site_labels or val in assigned_so_far:
            unused = next((s for s in site_labels if s not in assigned_so_far), None)
            if unused is not None:
                st.session_state[key] = unused
                assigned_so_far.add(unused)
        else:
            assigned_so_far.add(val)

    st.caption(
        "Add each site this campaign covers and pick its sampling locations. "
        "The campaign's sites are derived from everything selected here."
    )

    for b in block_ids:
        taken_by_others = {
            st.session_state.get(f"{_WIZ}_s1_site_{other}")
            for other in block_ids
            if other != b
        }
        current_val = st.session_state.get(f"{_WIZ}_s1_site_{b}")
        options_for_block = [
            s for s in site_labels if s not in taken_by_others or s == current_val
        ]

        with st.container(border=True):
            head, rm = st.columns([6, 1])
            with head:
                selected_site = st.selectbox(
                    "Site *",
                    options_for_block,
                    key=f"{_WIZ}_s1_site_{b}",
                    help=describe_table("Site"),
                )
            with rm:
                st.write("")
                if len(block_ids) > 1 and st.button(
                    "Remove", key=f"{_WIZ}_s1_site_{b}_remove", help="Remove this site"
                ):
                    st.session_state[f"{_WIZ}_s1_block_ids"] = [
                        i for i in block_ids if i != b
                    ]
                    st.session_state.pop(f"{_WIZ}_s1_site_{b}", None)
                    st.session_state.pop(f"{_WIZ}_s1_sls_{b}", None)
                    st.rerun()

            site_record = next((s for s in sites if s["name"] == selected_site), None)
            site_id = site_record["site_id"] if site_record else None
            sls: list[dict] = []
            if site_id is not None:
                try:
                    sls = list_site_sampling_locations(site_id)
                except APIError as e:
                    st.error(explain(e, action="loaded"))

            if not sls:
                st.info("This site has no sampling locations yet.")
            else:
                st.multiselect(
                    "Sampling locations in scope",
                    [sl["name"] for sl in sls],
                    key=f"{_WIZ}_s1_sls_{b}",
                    help="The sampling locations at this site that the campaign covers.",
                )

    used_sites = {st.session_state.get(f"{_WIZ}_s1_site_{b}") for b in block_ids}
    remaining_sites = [s for s in site_labels if s not in used_sites]
    if remaining_sites:
        if st.button("Add another site", key=f"{_WIZ}_s1_add_site"):
            nxt = st.session_state.get(f"{_WIZ}_s1_next_block", len(block_ids))
            st.session_state[f"{_WIZ}_s1_block_ids"] = block_ids + [nxt]
            st.session_state[f"{_WIZ}_s1_next_block"] = nxt + 1
            st.session_state[f"{_WIZ}_s1_site_{nxt}"] = remaining_sites[0]
            st.rerun()
    elif len(site_labels) > 1:
        st.caption("All configured sites have been added.")

    def on_next() -> list[str]:
        chosen = [st.session_state.get(f"{_WIZ}_s1_site_{b}") for b in block_ids]
        if len(chosen) != len(set(chosen)):
            return ["Each site can only be added once. Remove duplicate site blocks."]
        return []

    nav(
        wiz_id=_WIZ,
        step=1,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _selected_sls(lookups: dict) -> list[dict]:
    """Union of sampling locations selected across all site blocks, each
    annotated with ``site_name``.

    Reads from the step-1 snapshot so it survives later-step reruns. SL ids are
    unique across sites; SL names may collide between sites, so resolution is
    per block (within a single site, names are unique)."""
    sites = lookups.get("sites", [])
    block_ids = snapshot_get(_WIZ, 1, f"{_WIZ}_s1_block_ids") or [0]
    out: list[dict] = []
    seen: set[int] = set()
    for b in block_ids:
        site_name = snapshot_get(_WIZ, 1, f"{_WIZ}_s1_site_{b}")
        site_record = next((s for s in sites if s["name"] == site_name), None)
        if not site_record:
            continue
        try:
            sls = list_site_sampling_locations(site_record["site_id"])
        except APIError:
            sls = []
        chosen = snapshot_get(_WIZ, 1, f"{_WIZ}_s1_sls_{b}") or []
        for sl in sls:
            if sl["name"] in chosen and sl["id"] not in seen:
                seen.add(sl["id"])
                out.append({**sl, "site_name": site_record["name"]})
    return out


def _sl_equipment_selection(sl_id: int) -> list[str]:
    """Read the equipment identifiers assigned to ``sl_id`` (supports list or legacy string)."""
    raw = snapshot_get(_WIZ, 2, f"{_WIZ}_s2_sl_{sl_id}_eq")
    if isinstance(raw, list):
        return [x for x in raw if x and x != NONE_LABEL]
    if isinstance(raw, str) and raw and raw != NONE_LABEL:
        return [raw]
    return []


def _step_equipment_deployments(lookups: dict) -> None:
    restore_snapshot(_WIZ, 2)

    # Sampling locations come from the step-1 snapshot (its widgets aren't
    # rendered here, so Streamlit drops their live keys on the rerun an
    # equipment multiselect triggers, which otherwise blanks this step).
    selected_sls = _selected_sls(lookups)

    equipment = lookups.get("equipment", [])
    eq_labels = [e["identifier"] for e in equipment]

    if not selected_sls:
        st.info(
            "No sampling locations selected. "
            "The campaign will be created without equipment deployments."
        )
    else:
        if not equipment:
            st.warning("No equipment configured yet. Add equipment first:")
            render_page_link(
                page("field_system_wizard.py").path,
                label="Open New Field System Wizard",
            )
        else:
            st.info(
                "Select one or more pieces of equipment to deploy at each sampling location. "
                "Equipment already assigned to another location is hidden from other pickers."
            )
            for sl in selected_sls:
                current = _sl_equipment_selection(sl["id"])
                taken_elsewhere = {
                    eq
                    for other in selected_sls
                    if other["id"] != sl["id"]
                    for eq in _sl_equipment_selection(other["id"])
                }
                available = [
                    lbl for lbl in eq_labels if lbl not in taken_elsewhere or lbl in current
                ]
                st.multiselect(
                    f"Equipment at **{sl['name']}** ({sl['site_name']})",
                    available,
                    key=f"{_WIZ}_s2_sl_{sl['id']}_eq",
                    help=describe_table("CampaignDeployment"),
                )

    def on_next() -> list[str]:
        errors: list[str] = []
        seen_eq: dict[str, str] = {}
        for sl in selected_sls:
            for eq_label in _sl_equipment_selection(sl["id"]):
                if eq_label in seen_eq:
                    errors.append(
                        f"Equipment '{eq_label}' is assigned to both {seen_eq[eq_label]} and {sl['name']}. "
                        "Each piece of equipment can only be deployed at one sampling location."
                    )
                else:
                    seen_eq[eq_label] = sl["name"]
        return errors

    nav(
        wiz_id=_WIZ,
        step=2,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _step_review(lookups: dict) -> None:
    # Re-inject earlier steps' snapshots: their widgets aren't rendered here, so
    # the live keys were dropped on the way to this step.
    for s in range(3):
        restore_snapshot(_WIZ, s)

    name = st.session_state.get(f"{_WIZ}_s0_name", "")
    kind_label = st.session_state.get(f"{_WIZ}_s0_kind", "")
    start = st.session_state.get(f"{_WIZ}_s0_start_date")
    end = st.session_state.get(f"{_WIZ}_s0_end_date")
    description = st.session_state.get(f"{_WIZ}_s0_description", "")

    st.markdown("### Campaign")
    st.write(f"**Name:** {name}")
    st.write(f"**Type:** {kind_label}")
    if start:
        st.write(f"**Dates:** {start} → {end or '(open)'}")
    if description:
        st.write(f"**Description:** {description}")

    person_mode = st.session_state.get(f"{_WIZ}_s0_person_mode", "Select existing")
    if person_mode == "Select existing":
        st.write(f"**Responsible person:** {st.session_state.get(f'{_WIZ}_s0_person_label', '')}")
    else:
        fn = st.session_state.get(f"{_WIZ}_s0_person_first_name", "")
        ln = st.session_state.get(f"{_WIZ}_s0_person_last_name", "")
        st.write(f"**Responsible person (new):** {fn} {ln}".strip())

    selected_sls = _selected_sls(lookups)
    site_names = sorted({sl["site_name"] for sl in selected_sls})

    st.markdown("### Sites & Sampling Locations")
    if site_names:
        st.write(f"**Sites:** {', '.join(site_names)}")
    for sl in selected_sls:
        st.write(f"- {sl['name']} ({sl['site_name']})")

    # Show deployments
    equipment = lookups.get("equipment", [])
    deployments = []
    for sl in selected_sls:
        for eq_label in _sl_equipment_selection(sl["id"]):
            eq_record = next((e for e in equipment if e["identifier"] == eq_label), None)
            if eq_record:
                deployments.append((sl, eq_record))

    if deployments:
        st.markdown("### Equipment Deployments")
        for sl, eq in deployments:
            st.write(f"- **{eq['identifier']}** at {sl['name']} ({sl['site_name']})")

    def on_next() -> list[str]:
        created, errors = _execute_creates(lookups)
        st.session_state[f"_{_WIZ}_created"] = created
        st.session_state[f"_{_WIZ}_errors"] = errors
        return []

    nav(
        wiz_id=_WIZ,
        step=3,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
        next_label="Confirm & Create",
        show_spinner=True,
        spinner_text="Creating campaign and deployments…",
    )


def _step_summary(lookups: dict) -> None:
    render_wizard_result(
        wiz_id=_WIZ,
        title="Campaign",
        created=st.session_state.get(f"_{_WIZ}_created", []),
        errors=st.session_state.get(f"_{_WIZ}_errors", []),
        on_restart=lambda: clear_wizard(_WIZ),
        next_links=[
            (page("campaigns.py").path, "View Campaigns"),
            (page("campaign_story.py").path, "Open Campaign Story"),
            (page("lab_ingest.py").path, "Insert Lab Data"),
            (page("sensor_ingest.py").path, "Insert Sensor Data"),
        ],
    )


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _execute_creates(lookups: dict) -> tuple[list[dict], list[str]]:
    for s in range(3):
        restore_snapshot(_WIZ, s)

    created: list[dict] = []
    errors: list[str] = []

    kind_opts = [
        {"id": k["campaign_kind_id"], "label": k["name"]}
        for k in lookups["campaign_kinds"]
    ]
    person_opts: list[dict] = lookups.get("persons", [])
    equipment = lookups.get("equipment", [])
    eq_opts = [{"id": e["equipment_id"], "label": e["identifier"]} for e in equipment]

    # 1. Create person if new
    responsible_person_id: int | None = None
    person_mode = st.session_state.get(f"{_WIZ}_s0_person_mode", "Select existing")
    if person_mode == "Create new":
        fn = st.session_state.get(f"{_WIZ}_s0_person_first_name") or None
        ln = st.session_state.get(f"{_WIZ}_s0_person_last_name") or None
        if fn or ln:
            role_opts = kind_options(lookups.get("person_roles", []), "person_role_id")
            role_label = st.session_state.get(f"{_WIZ}_s0_person_role")
            person_role_id = (
                resolve_id(role_label, role_opts)
                if role_label and role_label != NONE_LABEL
                else None
            )
            try:
                new_person = create_person(
                    {
                        "first_name": fn,
                        "last_name": ln,
                        "email": st.session_state.get(f"{_WIZ}_s0_person_email") or None,
                        "person_role_id": person_role_id,
                        "organization": st.session_state.get(f"{_WIZ}_s0_person_org") or None,
                        "phone": st.session_state.get(f"{_WIZ}_s0_person_phone") or None,
                    }
                )
                responsible_person_id = new_person["person_id"]
                created.append({"label": f"Person: {(fn or '')} {(ln or '')}".strip(), "detail": f"id={responsible_person_id}"})
            except APIError as e:
                errors.append(f"Person: {explain(e, action='created')}")
                return created, errors
    else:
        person_label = st.session_state.get(f"{_WIZ}_s0_person_label")
        if person_label:
            match = next((p for p in person_opts if p.get("label") == person_label), None)
            if match:
                responsible_person_id = match.get("person_id") or match.get("id")

    # 2. Create campaign
    kind_label = st.session_state.get(f"{_WIZ}_s0_kind") or None
    campaign_kind_id = resolve_id(kind_label, kind_opts) if kind_label else None
    start_date = st.session_state.get(f"{_WIZ}_s0_start_date")
    end_date = st.session_state.get(f"{_WIZ}_s0_end_date")
    try:
        campaign = create_campaign(
            {
                "name": (st.session_state.get(f"{_WIZ}_s0_name") or "").strip(),
                "campaign_kind_id": campaign_kind_id,
                "description": st.session_state.get(f"{_WIZ}_s0_description") or None,
                "start_date": start_date.isoformat() if start_date else None,
                "end_date": end_date.isoformat() if end_date else None,
                "responsible_person_id": responsible_person_id,
            }
        )
        campaign_id: int = campaign["campaign_id"]
        created.append({"label": f"Campaign: {campaign.get('name', '')}", "detail": f"id={campaign_id}"})
    except APIError as e:
        errors.append(f"Campaign: {explain(e, action='created')}")
        return created, errors

    # 3. Make each selected location part of the campaign, equipment there or not
    selected = _selected_sls(lookups)
    for sl in selected:
        try:
            set_campaign_sampling_point(campaign_id, sl["id"])
            created.append({"label": f"Sampling location {sl['name']}", "detail": sl["site_name"]})
        except APIError as e:
            errors.append(f"Sampling location '{sl['name']}': {explain(e, action='created')}")

    # 4. Create deployments
    for sl in selected:
        for eq_label in _sl_equipment_selection(sl["id"]):
            eq_id = resolve_id(eq_label, eq_opts)
            if eq_id is not None:
                try:
                    create_campaign_deployment(
                        campaign_id,
                        {
                            "equipment_id": eq_id,
                            "sampling_point_id": sl["id"],
                        },
                    )
                    created.append(
                        {"label": f"Deployment at {sl['name']} ({sl['site_name']})", "detail": eq_label}
                    )
                except APIError as e:
                    errors.append(f"Deployment '{eq_label}' at '{sl['name']}': {explain(e, action='created')}")

    return created, errors


# ---------------------------------------------------------------------------
# Page entry point
# ---------------------------------------------------------------------------


def main() -> None:
    st.title("New Campaign Wizard")
    _init()

    with st.spinner("Loading lookup data…"):
        lookups = _load_lookups()
    if lookups is None:
        return

    step = st.session_state[f"{_WIZ}_step"]
    render_wizard_header(step, STEPS)

    {
        0: _step_details,
        1: _step_site_and_sls,
        2: _step_equipment_deployments,
        3: _step_review,
        4: _step_summary,
    }[step](lookups)


main()
