"""Insert Lab Data page — compact header + one bottle list per sampling point.

Each sampling point of the session has one grid: sample-description columns on
the left, one value column per assigned (non-image) AnalysisSeries on the right.
A grid row is a bottle: rows sharing a label are replicates of one sample, and
a row makes its sample when it holds a value or a picture. Pictures are
uploaded per image series and each file is assigned to a bottle of its
sampling point, or to a sample already on record.

Everything on screen is sent in one request (LabIngestRequest, pictures
included): one session, one sample per bottle, all results and pictures, or
nothing.
"""

from __future__ import annotations

import sys
import zoneinfo
from datetime import datetime, time, timezone
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.auth import current_person_id
from app.components.ingest_common import (
    VALUE_KIND_LABELS,
    auto_series_name as _auto_series_name,
    build_grid_samples_and_measurements,
    build_previous_values_frame,
    build_session_history_frame,
    bottle_of_row,
    build_lab_ingest_payload,
    coerce_grid_df as _coerce,
    format_session_metadata_summary,
    grid_bottles,
    grid_column_labels,
    grid_dtypes as _grid_dtypes,
    grid_groups as _grid_groups,
    grid_value_columns as _grid_value_columns,
    has_lab_form_content,
    image_series as _image_series,
    laboratory_label,
    lookup_series_parts,
    proposed_session_defaults,
    resolve_quick_series_name,
    row_ids,
    series_short_label,
    unique_labels,
)
from app.components.kind_select import select_or_none
from app.components.labels import NONE_LABEL
from app.components.moments import moment
from app.components.param_unit import unit_select
from app.components.problems import explain
from app.components.schema_registry import describe, describe_table, max_length
from app.components.timezone_select import local_now, timezone_selector
from app.navigation import page
from app.api_client import (
    APIError,
    create_analysis_series,
    create_lab_panel,
    get_lab_experiment_series,
    get_lab_panel,
    ingest_lab_session,
    list_analysis_series_lookup,
    list_campaigns_lookup,
    list_equipment_lookup,
    list_laboratories_lookup,
    list_lab_experiments_lookup,
    list_lab_panel_sessions,
    list_lab_panels,
    list_parameters_lookup,
    list_persons,
    list_procedures_lookup,
    list_quality_codes,
    list_sample_collection_kinds,
    list_sample_kind_lookup,
    list_sample_material_kind_lookup,
    list_sampler_equipment_lookup,
    list_samples_lookup,
    list_sampling_points_lookup,
    list_units_lookup,
)

# ---------------------------------------------------------------------------
# Lookups — loaded once per page load
# ---------------------------------------------------------------------------

try:
    with st.spinner("Loading reference data..."):
        _samples = list_samples_lookup()
        _sp = list_sampling_points_lookup()
        _campaigns = list_campaigns_lookup()
        _parameters = list_parameters_lookup()
        _units = list_units_lookup()
        _persons_full = list_persons()
        _persons = [
            {
                "person_id": p["person_id"],
                "label": f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip()
                         or f"Person {p['person_id']}",
            }
            for p in _persons_full
        ]
        _collection_kinds = list_sample_collection_kinds()
        _sample_kinds = list_sample_kind_lookup()
        _material_kinds = list_sample_material_kind_lookup()
        _equipment = list_sampler_equipment_lookup()
        _all_equipment = list_equipment_lookup()
        _procedures = list_procedures_lookup()
        # Panels are scoped to the selected campaign's sampling locations
        # (derived — panels have no Campaign_ID). Read the persisted campaign
        # here at fetch time; the campaign selectbox triggers a rerun, so the
        # next run reflects a fresh selection. A "show all" toggle bypasses it.
        _panel_campaign_id = None if st.session_state.get("lab_panels_show_all") else (
            (st.session_state.get("lab_session") or {}).get("campaign_id")
        )
        _templates = list_lab_panels(campaign_id=_panel_campaign_id)
        _all_series = list_analysis_series_lookup()
        _laboratories = list_laboratories_lookup()
        _experiments = list_lab_experiments_lookup()
        _quality_codes = list_quality_codes()
        _qc_label_to_id = {
            f"{qc['name']} — {qc.get('description') or ''}".strip(" —"): qc["quality_code_id"]
            for qc in _quality_codes
            if qc.get("is_usable", True)
        }
        _qc_labels = list(_qc_label_to_id.keys())
        # Reverse-lookup dicts
        _param_name_to_id = {
            p["parameter_name"]: p["parameter_id"] for p in _parameters
        }
        _sp_label_to_id = {s["label"]: s["sampling_point_id"] for s in _sp}
        _ck_label_to_id = {
            c.get("name", ""): (c.get("sample_collection_kind_id") or c.get("id"))
            for c in _collection_kinds
        }
        _sk_name_to_id = {
            k.get("name", ""): k.get("sample_kind_id") for k in _sample_kinds
        }
        _mk_name_to_id = {
            m.get("name", ""): m.get("sample_material_kind_id") for m in _material_kinds
        }
        _eq_label_to_id = {
            e.get("identifier", ""): (e.get("equipment_id") or e.get("id"))
            for e in _equipment
        }
        _all_eq_id_to_label = {
            (e.get("equipment_id") or e.get("id")): e.get("identifier", "")
            for e in _all_equipment
            if e.get("identifier") and (e.get("equipment_id") or e.get("id")) is not None
        }
        _all_eq_label_to_id = {label: eid for eid, label in _all_eq_id_to_label.items()}
        _lab_name_to_id = {lab["name"]: lab["laboratory_id"] for lab in _laboratories}
        _lab_id_to_name = {lab["laboratory_id"]: lab["name"] for lab in _laboratories}
        _proc_id_to_name = unique_labels(
            {p["procedure_id"]: p["procedure_name"] for p in _procedures},
            lambda pid: f"({pid})",
        )
        _proc_name_to_id = {label: pid for pid, label in _proc_id_to_name.items()}
        _person_id_to_label = unique_labels(
            {p["person_id"]: p["label"] for p in _persons},
            lambda pid: f"({pid})",
        )
        _person_label_to_id = {label: pid for pid, label in _person_id_to_label.items()}
        _default_person_id = current_person_id(_persons_full)
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

_HISTORY_PAGE_SIZE = 10


def _new_session() -> dict:
    """A blank session; its series list is its own, never shared with an earlier one."""
    return {
        "mode": "new",
        "_prev_mode": "new",
        "template_id": None,
        "selected_panel_id": None,
        "saved_panel_name": None,
        "panel_last_entered_at": None,
        "experiment_id": None,
        "name": "",
        "campaign_id": None,
        "datetime": local_now(),
        "description": "",
        "created_by_person_id": _default_person_id,
        "laboratory_id": None,
        "procedure_id": None,
        "analyst_person_id": None,
        "equipment_id": None,
        "analysis_datetime": None,
        "analysis_edited": False,
        "series": [],
    }


if "lab_session" not in st.session_state:
    st.session_state.lab_session = _new_session()


def _reset_form() -> None:
    st.session_state.lab_session = _new_session()
    # Every other widget on this page keys into session_state under "lab_" —
    # once a key holds state, Streamlit ignores the widget's `value=` on later
    # reruns, so resetting `lab_session` alone leaves the header fields and the
    # results grid showing stale input. Purge them so each widget re-inits.
    for k in list(st.session_state.keys()):
        if str(k).startswith("lab_") and k != "lab_session":
            del st.session_state[k]


@st.dialog("Clear lab form?")
def _confirm_clear_form_dialog() -> None:
    """Confirm before discarding unsaved experiment metadata and grid rows."""
    st.warning(
        "This will discard the current experiment details, assigned lab series, "
        "and all unsaved measurements in the results grid."
    )
    actions = st.container(horizontal=True)
    with actions:
        if st.button("Confirm clear", type="secondary", key="lab_confirm_clear_btn"):
            _reset_form()
            st.session_state["_lab_submit_feedback"] = {
                "toast": "Form cleared.",
                "messages": [],
                "captions": [],
            }
            st.rerun()
        if st.button("Cancel", type="secondary", key="lab_cancel_clear_btn"):
            st.rerun()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _series_short_label(s: dict) -> str:
    """Short label for a series tab."""
    return series_short_label(s, _parameters, _sp, _units)




# ---------------------------------------------------------------------------
# Step 1: Experiment
# ---------------------------------------------------------------------------


def _default_analysis_time(sess: dict, tz: zoneinfo.ZoneInfo) -> datetime:
    """The wall-clock time, in ``tz``, that analyses start from: the experiment's."""
    raw = None
    if sess["mode"] == "existing":
        meta = next(
            (e for e in _experiments if e["lab_experiment_id"] == sess.get("experiment_id")),
            None,
        )
        raw = meta.get("experiment_datetime") if meta else None
    if raw:
        parsed = (
            raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        )
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = sess["datetime"]
    return parsed.astimezone(tz).replace(second=0, microsecond=0)


def _mark_analysis_time_edited() -> None:
    """From now on the analysis date and time are what the user typed."""
    st.session_state.lab_session["analysis_edited"] = True


def _seed_session_defaults(sess: dict, proposed: dict[str, int | None]) -> None:
    """Seed laboratory, procedure, analyst, and instrument selectors from a previous entry."""
    lab_id = proposed.get("laboratory_id")
    lab_label = _lab_id_to_name.get(lab_id) if lab_id is not None else None
    sess["laboratory_id"] = lab_id if lab_label else None
    st.session_state["lab_session_laboratory"] = lab_label or NONE_LABEL

    proc_id = proposed.get("procedure_id")
    proc_label = _proc_id_to_name.get(proc_id) if proc_id is not None else None
    sess["procedure_id"] = proc_id if proc_label else None
    st.session_state["lab_session_procedure"] = proc_label or NONE_LABEL

    analyst_id = proposed.get("analyst_person_id")
    analyst_label = _person_id_to_label.get(analyst_id) if analyst_id is not None else None
    sess["analyst_person_id"] = analyst_id if analyst_label else None
    st.session_state["lab_session_analyst"] = analyst_label or NONE_LABEL

    eq_id = proposed.get("equipment_id")
    eq_label = _all_eq_id_to_label.get(eq_id) if eq_id is not None else None
    sess["equipment_id"] = eq_id if eq_label else None
    st.session_state["lab_session_equipment"] = eq_label or NONE_LABEL


def _clear_panel_history_state() -> None:
    for key in (
        "lab_panel_history",
        "lab_panel_history_panel_id",
        "lab_panel_history_offset",
        "lab_panel_latest_session",
    ):
        st.session_state.pop(key, None)


def _fetch_panel_history_page(panel_id: int, offset: int) -> dict | None:
    try:
        return list_lab_panel_sessions(
            panel_id, limit=_HISTORY_PAGE_SIZE, offset=offset
        )
    except APIError as e:
        st.warning(explain(e, action="loaded"))
        return None


def _render_session_fields(sess: dict) -> None:
    """Analytical metadata and analysis time stored with every result of this session.

    When a panel is selected, laboratory, procedure, analyst, and instrument are
    proposed from its most recent entry and stay editable. The analysis date and
    time follow the experiment's until the user edits either; what was typed is
    kept after that, as typed on the user's clock.
    """
    tz = zoneinfo.ZoneInfo(st.session_state.get("lab_exp_tz") or "UTC")
    col_lab, col_proc, col_analyst, col_inst = st.columns(4)
    all_series_pinned = bool(sess.get("series")) and all(
        s.get("laboratory_id") is not None for s in sess["series"]
    )
    with col_lab:
        picked_lab = select_or_none(
            "Laboratory",
            list(_lab_name_to_id),
            key="lab_session_laboratory",
            help="The laboratory that ran the analyses. A series that already names "
            "a laboratory keeps its own.",
        )
        sess["laboratory_id"] = _lab_name_to_id.get(picked_lab or "")
        if all_series_pinned:
            st.caption("All assigned series already specify their own laboratory.")
    with col_proc:
        picked_proc = select_or_none(
            "Procedure",
            list(_proc_name_to_id),
            key="lab_session_procedure",
            help=describe("LabAnalysis", "procedure_id"),
        )
        sess["procedure_id"] = _proc_name_to_id.get(picked_proc or "")
    with col_analyst:
        picked_analyst = select_or_none(
            "Analyst",
            list(_person_label_to_id),
            key="lab_session_analyst",
            help=describe("LabAnalysis", "analyst_person_id"),
        )
        sess["analyst_person_id"] = _person_label_to_id.get(picked_analyst or "")
    with col_inst:
        picked_inst = select_or_none(
            "Instrument",
            list(_all_eq_label_to_id),
            key="lab_session_equipment",
            help=describe("LabAnalysis", "equipment_id"),
        )
        sess["equipment_id"] = _all_eq_label_to_id.get(picked_inst or "")

    if not sess.get("analysis_edited"):
        default = _default_analysis_time(sess, tz)
        st.session_state["lab_an_date"] = default.date()
        st.session_state["lab_an_time"] = default.time()
    help_text = describe("LabAnalysis", "analysis_date_time")
    col_date, col_time, _spacer = st.columns([1, 1, 2])
    with col_date:
        analysis_date = st.date_input(
            "Analysis date *",
            key="lab_an_date",
            help=help_text,
            on_change=_mark_analysis_time_edited,
        )
    with col_time:
        analysis_time = st.time_input(
            "Analysis time *",
            key="lab_an_time",
            help=help_text,
            on_change=_mark_analysis_time_edited,
        )
    sess["analysis_datetime"] = (
        datetime.combine(analysis_date, analysis_time).replace(tzinfo=tz).astimezone(timezone.utc)
    )


def _render_header() -> None:
    """Compact header: mode, campaign, panel/experiment picker, experiment
    identity fields, and series assignment.

    Replaces the old "1. Experiment" expander (Phase 1 of the wide-table
    redesign, .tasks/lab_wide_table_plan.md) — same widget keys and logic,
    laid out in columns instead of a full-width accordion section.
    """
    sess = st.session_state.lab_session

    col1, col_camp, col2 = st.columns([1, 1, 2])
    with col1:
        mode = st.radio(
            "Mode",
            options=["New", "From panel", "Add to existing"],
            horizontal=False,
            index=["new", "panel", "existing"].index(sess.get("mode", "new")),
            key="lab_mode",
            help="Where this session's series and identity come from: 'New' starts "
            "with an empty series list, 'From panel' pre-fills it from a saved "
            "panel, and 'Add to existing' hides the identity fields and appends "
            "the measurements to an experiment that already exists.",
        )
    _mode_map = {
        "New": "new",
        "From panel": "panel",
        "Add to existing": "existing",
    }
    prev_mode = sess.get("_prev_mode", sess.get("mode", "new"))
    sess["mode"] = _mode_map.get(mode, "new")
    sess["_prev_mode"] = sess["mode"]

    with col_camp:
        if sess["mode"] != "existing":
            _camp_opts = [{"id": None, "label": NONE_LABEL}] + [
                {"id": c["campaign_id"], "label": c["name"]} for c in _campaigns
            ]
            _sel_camp = st.selectbox(
                "Campaign",
                options=[o["label"] for o in _camp_opts],
                index=next(
                    (i for i, o in enumerate(_camp_opts) if o["id"] == sess.get("campaign_id")), 0
                ),
                key="lab_top_campaign",
                help=describe("LabExperiment", "campaign_id"),
            )
            sess["campaign_id"] = next(
                (o["id"] for o in _camp_opts if o["label"] == _sel_camp), None
            )

    with col2:
        if sess["mode"] == "panel":
            opts = [{"id": None, "label": NONE_LABEL}] + [
                {
                    "id": t["lab_panel_id"],
                    "label": f"{t['name']} ({t['series_count']} series)",
                }
                for t in _templates
            ]
            sel = st.selectbox(
                "Panel",
                options=[o["label"] for o in opts],
                index=0,
                key="lab_template_sel",
                help=describe("LabExperiment", "lab_panel_id"),
            )
            if sess.get("campaign_id"):
                st.checkbox(
                    "Show panels from all campaigns",
                    key="lab_panels_show_all",
                    help="Panels are reusable across campaigns. By default only "
                    "panels with a series at this campaign's sampling locations "
                    "are listed; tick to browse every panel.",
                )

            if not _templates:
                st.caption("No saved lab panels match the current filter.")
                st.page_link(page("lab_panels.py").path, label="Manage Lab Panels")

            t_id = next((o["id"] for o in opts if o["label"] == sel), None)
            panel_meta = next(
                (t for t in _templates if t["lab_panel_id"] == t_id), None
            ) if t_id else None
            panel_name = panel_meta["name"] if panel_meta else ""
            selected_panel = sess.get("selected_panel_id", sess.get("template_id"))
            if t_id and t_id != selected_panel:
                sess["selected_panel_id"] = t_id
                sess["template_id"] = t_id
                sess["saved_panel_name"] = None
                # Load template series, defaults, and latest entry timestamp
                try:
                    detail = get_lab_panel(t_id)
                    sess["series"] = list(detail.get("series", []))
                    sess["default_sample_collection_kind_id"] = detail.get("default_sample_collection_kind_id")
                    sess["default_sample_equipment_id"] = detail.get("default_sample_equipment_id")
                    sess["default_sample_kind_id"] = detail.get("default_sample_kind_id")
                    sess["default_sample_material_kind_id"] = detail.get("default_sample_material_kind_id")
                    sess["panel_last_entered_at"] = detail.get("last_entered_at") or (
                        panel_meta.get("last_entered_at") if panel_meta else None
                    )
                except APIError as e:
                    st.warning(explain(e, action="loaded"))
                    sess["panel_last_entered_at"] = (
                        panel_meta.get("last_entered_at") if panel_meta else None
                    )
                # Load page 1 of the panel's history and propose metadata from the last entry
                history = _fetch_panel_history_page(t_id, 0)
                st.session_state["lab_panel_history"] = history
                st.session_state["lab_panel_history_panel_id"] = t_id
                st.session_state["lab_panel_history_offset"] = 0
                latest = (
                    history["sessions"][0]
                    if history and history.get("sessions")
                    else None
                )
                st.session_state["lab_panel_latest_session"] = latest
                if sess.get("panel_last_entered_at") is None and latest is not None:
                    sess["panel_last_entered_at"] = latest.get("experiment_datetime")
                _seed_session_defaults(
                    sess, proposed_session_defaults(latest, sess.get("series"))
                )
                # Auto-populate name from panel + today's date
                sess["name"] = f"{panel_name} — {local_now().strftime('%Y-%m-%d')}"
                st.session_state["lab_exp_name"] = sess["name"]
            elif t_id is None and selected_panel is not None:
                sess["selected_panel_id"] = None
                sess["template_id"] = None
                sess["saved_panel_name"] = None
                sess["panel_last_entered_at"] = None
                _clear_panel_history_state()
                _seed_session_defaults(sess, proposed_session_defaults(None))

            if sess.get("template_id") is not None:
                active_panel_id = sess["template_id"]
                if st.session_state.get("lab_panel_history_panel_id") != active_panel_id:
                    offset = int(st.session_state.get("lab_panel_history_offset") or 0)
                    history = _fetch_panel_history_page(active_panel_id, offset)
                    st.session_state["lab_panel_history"] = history
                    st.session_state["lab_panel_history_panel_id"] = active_panel_id
                    if offset == 0:
                        st.session_state["lab_panel_latest_session"] = (
                            history["sessions"][0]
                            if history and history.get("sessions")
                            else None
                        )
                if sess.get("saved_panel_name"):
                    st.caption(f"Linked to saved panel: **{sess['saved_panel_name']}**")
                else:
                    latest_sess = st.session_state.get("lab_panel_latest_session")
                    last_entered = (
                        sess.get("panel_last_entered_at")
                        or (panel_meta.get("last_entered_at") if panel_meta else None)
                        or (latest_sess.get("experiment_datetime") if latest_sess else None)
                    )
                    if last_entered:
                        campaign_note = (
                            f" · Campaign: {latest_sess['campaign_name']}"
                            if latest_sess and latest_sess.get("campaign_name")
                            else ""
                        )
                        st.caption(f"Last entered: **{moment(last_entered)}**{campaign_note}")
                    else:
                        st.caption("Never entered yet.")
            sess["experiment_id"] = None

        elif sess["mode"] == "existing":
            if prev_mode == "panel" and (
                sess.get("template_id") is not None
                or sess.get("selected_panel_id") is not None
            ):
                _seed_session_defaults(sess, proposed_session_defaults(None))
            _clear_panel_history_state()
            opts = [{"id": None, "label": NONE_LABEL}] + [
                {
                    "id": e["lab_experiment_id"],
                    "label": f"{e['name']} ({e.get('experiment_datetime', '')[:10]})",
                }
                for e in _experiments
            ]
            sel = st.selectbox(
                "Experiment",
                options=[o["label"] for o in opts],
                index=0,
                key="lab_existing_exp_sel",
                help="The already-recorded lab experiment these measurements are "
                "appended to. Its series list is loaded below and no new experiment "
                "is created on submit.",
            )
            e_id = next((o["id"] for o in opts if o["label"] == sel), None)
            if e_id and e_id != sess.get("experiment_id"):
                sess["experiment_id"] = e_id
                try:
                    series_list = get_lab_experiment_series(e_id)
                    sess["series"] = list(series_list)
                except APIError as e:
                    st.warning(explain(e, action="loaded"))
            elif not e_id:
                sess["experiment_id"] = None
            sess["template_id"] = None
            sess["selected_panel_id"] = None
            sess["saved_panel_name"] = None
            sess["panel_last_entered_at"] = None

            # Show a read-only summary of the selected experiment
            if sess.get("experiment_id"):
                exp_meta = next(
                    (e for e in _experiments if e["lab_experiment_id"] == sess["experiment_id"]),
                    None,
                )
                if exp_meta:
                    dt_str = moment(exp_meta.get("experiment_datetime"))
                    st.info(
                        f"Appending to **{exp_meta['name']}** "
                        f"(ID {exp_meta['lab_experiment_id']}, {dt_str})"
                    )

            timezone_selector(
                key="lab_exp_tz",
                label="Sample timestamp timezone",
                help="Timezone of sample timestamps entered below. Converted to UTC on submit.",
            )

        else:  # "new"
            if prev_mode != "new":
                had_panel = (
                    sess.get("template_id") is not None
                    or sess.get("selected_panel_id") is not None
                )
                sess["template_id"] = None
                sess["selected_panel_id"] = None
                sess["saved_panel_name"] = None
                sess["panel_last_entered_at"] = None
                _clear_panel_history_state()
                if prev_mode == "panel" and had_panel:
                    _seed_session_defaults(sess, proposed_session_defaults(None))
            sess["experiment_id"] = None
            if sess.get("template_id") is not None:
                linked_name = sess.get("saved_panel_name") or f"Panel {sess['template_id']}"
                st.caption(f"Linked to panel: **{linked_name}**")

    if sess["mode"] in ("new", "panel"):
        if "lab_exp_name" not in st.session_state:
            st.session_state["lab_exp_name"] = sess.get("name", "")
        sess["name"] = st.text_input(
            "Experiment name *",
            key="lab_exp_name",
            max_chars=max_length("LabExperiment", "name"),
            help=describe("LabExperiment", "name"),
        )

        _exp_dt_help = describe("LabExperiment", "experiment_date_time")
        typed_time: time = sess.get("typed_time", time(12, 0))
        col_c, col_d, col_tz = st.columns([3, 3, 4])
        with col_c:
            d = st.date_input(
                "Date *",
                value=sess.get("typed_date", local_now()),
                key="lab_exp_date",
                help=_exp_dt_help,
            )
        with col_d:
            t = st.time_input(
                "Time *",
                value=typed_time,
                key="lab_exp_time",
                help=_exp_dt_help,
            )
        with col_tz:
            lab_source_tz = timezone_selector(
                key="lab_exp_tz",
                label="Timezone",
                help="Timezone for the experiment and sample timestamps. Converted to UTC on submit.",
            )
        # These fields are not drawn in "Add to existing" mode and lose their state
        # there; what was typed is kept as typed, on the user's clock.
        sess["typed_date"], sess["typed_time"] = d, t
        sess["datetime"] = datetime.combine(d, t).replace(tzinfo=lab_source_tz).astimezone(timezone.utc)
        st.caption(f"UTC preview: {moment(sess['datetime'])}")

        sess["description"] = st.text_area(
            "Description",
            value=sess.get("description", ""),
            max_chars=max_length("LabExperiment", "description") or 500,
            key="lab_exp_desc",
            help=describe("LabExperiment", "description"),
        )

        person_opts = [{"id": None, "label": NONE_LABEL}] + [
            {"id": p["person_id"], "label": p.get("label", str(p["person_id"]))}
            for p in _persons
        ]
        default_person_idx = next(
            (i for i, o in enumerate(person_opts) if o["id"] == sess.get("created_by_person_id")), 0
        )
        sel_person = st.selectbox(
            "Created by *",
            options=[o["label"] for o in person_opts],
            index=default_person_idx,
            key="lab_exp_person",
            help=describe("LabExperiment", "created_by_person_id"),
        )
        sess["created_by_person_id"] = next(
            (o["id"] for o in person_opts if o["label"] == sel_person), None
        )

    _render_session_fields(sess)

    # -- Series manager --
    st.markdown("**Assigned lab series**")
    if sess["series"]:
        _render_series_table(sess)
    else:
        st.caption("No lab series assigned yet. Add at least one below.")

    _render_add_series_row(sess)

    if sess.get("series"):
        with st.popover("Save as panel", width="content"):
            st.caption("Save the current lab series list as a reusable panel.")
            panel_name = st.text_input(
                "Panel name *",
                value=sess.get("name", ""),
                key="lab_save_panel_name",
                max_chars=max_length("LabPanel", "name"),
                help=describe("LabPanel", "name"),
            )
            panel_desc = st.text_area(
                "Description (optional)",
                key="lab_save_panel_desc",
                max_chars=max_length("LabPanel", "description") or 2000,
                help=describe("LabPanel", "description"),
            )
            if st.button("Save", type="primary", key="lab_save_panel_btn"):
                _panel_name = (panel_name or "").strip()
                _panel_desc = (panel_desc or "").strip() or None
                if not _panel_name:
                    st.error("Panel name is required.")
                else:
                    series_ids = [
                        s["analysis_series_id"]
                        for s in sess["series"]
                        if s.get("analysis_series_id")
                    ]
                    try:
                        result = create_lab_panel(
                            {
                                "name": _panel_name,
                                "description": _panel_desc,
                                "series_ids": series_ids,
                            }
                        )
                        new_panel_id = result["lab_panel_id"]
                        if sess["mode"] == "existing":
                            st.success(f"Panel saved (ID {new_panel_id}).")
                        else:
                            sess["template_id"] = new_panel_id
                            sess["saved_panel_name"] = _panel_name
                            if sess["mode"] == "panel":
                                st.session_state["lab_panel_history_panel_id"] = new_panel_id
                                st.session_state["lab_panel_history_offset"] = 0
                                st.session_state["lab_panel_history"] = {
                                    "lab_panel_id": new_panel_id,
                                    "total": 0,
                                    "limit": _HISTORY_PAGE_SIZE,
                                    "offset": 0,
                                    "sessions": [],
                                }
                            st.success(
                                f"Panel saved (ID {new_panel_id}). "
                                "Submitting this session will link it to the new panel."
                            )
                        st.page_link(page("lab_panels.py").path, label="Manage Lab Panels")
                    except APIError as e:
                        st.error(explain(e, action="saved"))

    with st.popover("Add Lab Series", width="content"):
        st.caption("Create a new lab series and add it immediately.")
        col_p, col_sp = st.columns(2)
        with col_p:
            param_names = [p["parameter_name"] for p in _parameters]
            sel_param = select_or_none(
                "Parameter *",
                param_names,
                key="lab_quick_param",
                help=describe("AnalysisSeries", "parameter_id"),
            )
        with col_sp:
            sp_labels = [s["label"] for s in _sp]
            sel_sp = select_or_none(
                "Sampling point *",
                sp_labels,
                key="lab_quick_sp",
                help=describe("AnalysisSeries", "sampling_point_id"),
            )
        selected_param_obj = next(
            (p for p in _parameters if p["parameter_name"] == sel_param),
            None,
        )
        vk_id = (
            selected_param_obj.get("value_kind_id", 1)
            if selected_param_obj is not None
            else None
        )
        sel_lab = select_or_none(
            "Laboratory",
            list(_lab_name_to_id),
            key="lab_quick_laboratory",
            help=describe("AnalysisSeries", "laboratory_id"),
        )
        col_u, col_vk = st.columns(2)
        with col_u:
            unit_id = unit_select(
                "Unit *",
                parameter_id=_param_name_to_id.get(sel_param or ""),
                all_units=_units,
                key="lab_quick_unit",
                help=describe("AnalysisSeries", "unit_id"),
            )
        with col_vk:
            st.markdown("**Value kind**")
            if vk_id is not None:
                st.caption(
                    f"{VALUE_KIND_LABELS.get(vk_id, '—')} (derived from parameter)"
                )
            else:
                st.caption("Select a parameter to determine value kind.")

        auto_name = _auto_series_name(sel_param, sel_sp)
        next_name, next_auto = resolve_quick_series_name(
            st.session_state.get("lab_quick_series_name", ""),
            st.session_state.get("lab_quick_series_name_auto", ""),
            auto_name,
        )
        st.session_state["lab_quick_series_name"] = next_name
        st.session_state["lab_quick_series_name_auto"] = next_auto
        series_name = st.text_input(
            "Series name *",
            key="lab_quick_series_name",
            max_chars=max_length("AnalysisSeries", "name"),
            help=describe("AnalysisSeries", "name"),
        )

        if st.button("Create & Add", type="primary", key="lab_quick_create"):
            param_id = _param_name_to_id.get(sel_param or "")
            sp_id = _sp_label_to_id.get(sel_sp or "")
            clean_name = (series_name or "").strip()
            if not (param_id and sp_id and unit_id and vk_id and clean_name):
                st.error("Parameter, sampling point, unit, and name are required.")
            else:
                try:
                    result = create_analysis_series(
                        {
                            "name": clean_name,
                            "parameter_id": param_id,
                            "sampling_point_id": sp_id,
                            "unit_id": unit_id,
                            "value_kind_id": vk_id,
                            "laboratory_id": _lab_name_to_id.get(sel_lab or ""),
                        }
                    )
                    new_id = result["analysis_series_id"]
                    sess["series"].append(
                        {
                            "analysis_series_id": new_id,
                            "name": clean_name,
                            "parameter_id": param_id,
                            "sampling_point_id": sp_id,
                            "unit_id": unit_id,
                            "value_kind_id": vk_id,
                            "laboratory_id": _lab_name_to_id.get(sel_lab or ""),
                            "laboratory_name": sel_lab,
                        }
                    )
                    st.session_state.pop("lab_quick_series_name", None)
                    st.session_state.pop("lab_quick_series_name_auto", None)
                    st.toast(f"Lab series {new_id} added.")
                    st.rerun()
                except APIError as e:
                    st.error(explain(e, action="created"))


def _render_series_table(sess: dict) -> None:
    """Display the currently assigned series with remove buttons."""
    for i, s in enumerate(sess["series"]):
        pk, sp_label, unit, vk = lookup_series_parts(s, _parameters, _sp, _units)
        col_a, col_b, col_c = st.columns([4, 1, 1])
        with col_a:
            lab_name = s.get("laboratory_name") or "no laboratory"
            st.caption(
                f"**{s.get('name', '')}** — {pk} @ {sp_label} ({unit}, {vk}) · {lab_name}"
            )
        with col_b:
            st.caption(f"ID: {s.get('analysis_series_id', '')}")
        with col_c:
            if st.button(
                "Remove",
                key=f"lab_remove_series_{i}",
                help="Remove series from this session",
            ):
                sess["series"].pop(i)
                st.rerun()


def _render_add_series_row(sess: dict) -> None:
    """Inline add-series control."""
    already_ids = {
        s["analysis_series_id"] for s in sess["series"] if s.get("analysis_series_id")
    }
    available = [o for o in _all_series if o["analysis_series_id"] not in already_ids]
    if not available:
        return
    labels = unique_labels(
        {
            a["analysis_series_id"]: (
                f"{a.get('name', '')} — {a.get('parameter_name', '')} @ "
                f"{a.get('sampling_point_label') or 'no location'} · {laboratory_label(a)}"
            )
            for a in available
        },
        lambda series_id: f"[series {series_id}]",
    )
    if st.session_state.get("lab_add_series_sel") not in (None, *labels):
        st.session_state.pop("lab_add_series_sel", None)
    s_id = st.selectbox(
        "Add existing series",
        options=[None, *labels],
        format_func=lambda series_id: NONE_LABEL if series_id is None else labels[series_id],
        key="lab_add_series_sel",
        help=describe_table("AnalysisSeries"),
    )
    if s_id is not None:
        found = next((a for a in _all_series if a["analysis_series_id"] == s_id), None)
        if found and s_id not in already_ids:
            sess["series"].append(dict(found))
            st.rerun()


# ---------------------------------------------------------------------------
# Bottle lists — one grid per sampling point of the session, one row per
# bottle, one column per (non-image) assigned series. Samples are created at
# submit time from the rows that hold a value or a picture.
# ---------------------------------------------------------------------------


def _render_wide_grid() -> dict[int, pd.DataFrame]:
    """Render one grid per sampling point of the session.

    Returns ``{sp_id: edited_df}`` collected from each ``st.data_editor`` return
    value in this same render — the state flows forward to submit rather than
    being written back into ``lab_session``.
    """
    sess = st.session_state.lab_session
    groups = _grid_groups(sess)
    grid_state: dict[int, pd.DataFrame] = {}
    if not groups:
        st.caption("Assign at least one lab series above to enter results.")
        return grid_state

    st.subheader("Results")
    active_tz = st.session_state.get("lab_exp_tz") or "UTC"
    st.caption(
        "One row per bottle: describe the sample on the left, type its "
        "measured values on the right. Give the sample a **label** you'd recognise "
        "from your bench notes — two rows sharing a label are treated as replicates "
        "of the same physical sample, and only one sample is recorded. Leave the "
        "label blank and the row stands alone as its own sample, as long as its "
        "start time differs from the other unlabelled rows. A row with only a "
        "description is a bottle you can attach pictures to. Sample timestamps "
        f"use **{active_tz}** and are converted to UTC on submit."
    )

    latest_session = (
        st.session_state.get("lab_panel_latest_session")
        if sess["mode"] == "panel" and sess.get("template_id")
        else None
    )

    for sp_id, series_list in groups.items():
        sp_label = next(
            (sp["label"] for sp in _sp if sp["sampling_point_id"] == sp_id), f"SP {sp_id}"
        )
        st.markdown(f"##### {sp_label}")
        if latest_session is not None:
            col_entry, col_prev = st.columns([3, 2])
            with col_entry:
                grid_state[sp_id] = _render_sp_grid(sess, sp_id, series_list)
            with col_prev:
                _render_previous_values_panel(latest_session, sp_id, series_list)
        else:
            grid_state[sp_id] = _render_sp_grid(sess, sp_id, series_list)
    return grid_state


def _render_previous_values_panel(
    latest_session: dict, sp_id: int, series_list: list[dict]
) -> None:
    """Show the previous session's values beside the active typing grid."""
    with st.container(border=True):
        st.markdown(
            f"**Last entry** — {moment(latest_session.get('experiment_datetime'))}"
        )
        meta_parts = [latest_session.get("name") or ""]
        summary = format_session_metadata_summary(latest_session)
        if summary:
            meta_parts.append(summary)
        caption = " · ".join(p for p in meta_parts if p)
        if caption:
            st.caption(caption)
        prev_df = build_previous_values_frame(
            latest_session, sp_id, series_list, _parameters, _sp, _units
        )
        if not prev_df.empty:
            st.dataframe(prev_df, width="stretch", hide_index=True)
        else:
            st.caption("No values recorded for this sampling point in the last entry.")


def _render_panel_history(sess: dict) -> None:
    """Render a paginated read-only history of sessions recorded for the selected panel."""
    if sess.get("mode") != "panel" or not sess.get("template_id"):
        return
    panel_id = int(sess["template_id"])
    history = st.session_state.get("lab_panel_history")
    if history is None:
        return

    total = int(history.get("total", 0))
    offset = int(history.get("offset", 0))
    sessions = history.get("sessions") or []
    noun = "session" if total == 1 else "sessions"
    with st.expander(f"Sheet history ({total} {noun})", expanded=False):
        if total == 0:
            st.caption("No sessions have been recorded for this panel yet.")
            return

        start_n = offset + 1 if sessions else 0
        end_n = offset + len(sessions) if sessions else 0
        col_info, col_prev, col_next = st.columns([4, 1, 1])
        with col_info:
            st.caption(f"Showing {start_n}–{end_n} of {total} sessions (newest first)")
        with col_prev:
            prev_clicked = st.button(
                "Previous",
                key="lab_history_prev_btn",
                disabled=offset <= 0,
                width="stretch",
            )
        with col_next:
            next_clicked = st.button(
                "Next",
                key="lab_history_next_btn",
                disabled=offset + len(sessions) >= total,
                width="stretch",
            )

        if prev_clicked:
            new_offset = max(0, offset - _HISTORY_PAGE_SIZE)
            loaded = _fetch_panel_history_page(panel_id, new_offset)
            if loaded is not None:
                st.session_state["lab_panel_history"] = loaded
                st.session_state["lab_panel_history_offset"] = new_offset
                st.rerun()
        if next_clicked:
            new_offset = offset + _HISTORY_PAGE_SIZE
            loaded = _fetch_panel_history_page(panel_id, new_offset)
            if loaded is not None:
                st.session_state["lab_panel_history"] = loaded
                st.session_state["lab_panel_history_offset"] = new_offset
                st.rerun()

        for s in sessions:
            st.markdown(f"**{s['name']}** — {moment(s.get('experiment_datetime'))}")
            details = [format_session_metadata_summary(s)]
            if s.get("created_by_name"):
                details.append(f"Recorded by: {s['created_by_name']}")
            if s.get("description"):
                details.append(str(s["description"]))
            detail_line = " · ".join(p for p in details if p)
            if detail_line:
                st.caption(detail_line)
            hist_df = build_session_history_frame(s)
            if not hist_df.empty:
                st.dataframe(hist_df, width="stretch", hide_index=True)
            else:
                st.caption("No analytical results recorded in this session.")


def _render_sp_grid(sess: dict, sp_id: int, series_list: list[dict]) -> pd.DataFrame:
    """One sampling point's bottle list; returns the rows on screen, indexed by row id."""
    value_cols = _grid_value_columns(series_list)

    seed_key = f"lab_grid_seed_{sp_id}"
    editor_key = f"lab_grid_editor_{sp_id}"
    sig_key = f"lab_grid_sig_{sp_id}"
    rows_key = f"lab_grid_rows_{sp_id}"
    ids_key = f"lab_grid_ids_{sp_id}"
    next_key = f"lab_grid_next_{sp_id}"
    dtypes = _grid_dtypes(value_cols)
    col_sig = tuple(dtypes)
    if st.session_state.get(sig_key) != col_sig:
        # The columns changed: what is on screen carries over, whichever series
        # came or went.
        typed = st.session_state.get(rows_key)
        if typed is None:
            typed = st.session_state.get(seed_key, pd.DataFrame())
        st.session_state[seed_key] = _coerce(typed, dtypes)
        st.session_state[sig_key] = col_sig
        st.session_state.pop(editor_key, None)
        st.session_state[ids_key] = []
    seed: pd.DataFrame = st.session_state[seed_key]
    st.session_state[next_key] = max(
        st.session_state.get(next_key, 0), *(int(label) + 1 for label in seed.index), 0
    )

    default_ck_label = next(
        (
            c.get("name")
            for c in _collection_kinds
            if (c.get("sample_collection_kind_id") or c.get("id"))
            == sess.get("default_sample_collection_kind_id")
        ),
        None,
    )
    default_eq_label = next(
        (
            e.get("identifier")
            for e in _equipment
            if (e.get("equipment_id") or e.get("id")) == sess.get("default_sample_equipment_id")
        ),
        None,
    )
    if sess.get("default_sample_equipment_id") and default_eq_label is None:
        st.warning(
            "The panel's default equipment is not classified as a Sampler, so it "
            "can't be offered here."
        )
        st.page_link(
            page("data_health.py").path,
            label="Classify its model on Data Health",
        )
    default_sk_label = next(
        (
            k.get("name")
            for k in _sample_kinds
            if k.get("sample_kind_id") == sess.get("default_sample_kind_id")
        ),
        None,
    )
    default_material_label = next(
        (
            m.get("name")
            for m in _material_kinds
            if m.get("sample_material_kind_id") == sess.get("default_sample_material_kind_id")
        ),
        None,
    )

    replicate_slot = st.container()

    grid_config = {
        "sample_label": st.column_config.TextColumn(
            "Sample label",
            max_chars=max_length("Sample", "identifier"),
            help="Your name for this sample (the bottle or tube ID from your notes). "
            "Reuse the same name on another row to record a replicate of it.",
        ),
        "sample_kind": st.column_config.SelectboxColumn(
            "Sample kind",
            options=[k.get("name", "") for k in _sample_kinds],
            default=default_sk_label,
            help=describe("Sample", "sample_kind_id"),
        ),
        "sample_material": st.column_config.SelectboxColumn(
            "Sample material",
            options=[m.get("name", "") for m in _material_kinds],
            default=default_material_label,
            help=describe("Sample", "sample_material_kind_id"),
        ),
        "start": st.column_config.DatetimeColumn(
            "Start *", help=describe("Sample", "sample_date_time_start")
        ),
        "end": st.column_config.DatetimeColumn(
            "End", help=describe("Sample", "sample_date_time_end")
        ),
        "collection_kind": st.column_config.SelectboxColumn(
            "Collection kind",
            options=[c.get("name", "") for c in _collection_kinds],
            default=default_ck_label,
            help=describe("Sample", "sample_collection_kind_id"),
        ),
        "equipment": st.column_config.SelectboxColumn(
            "Equipment",
            options=[e.get("identifier", "") for e in _equipment],
            default=default_eq_label,
            help=describe("Sample", "sample_equipment_id"),
        ),
    }
    headings = grid_column_labels(value_cols, _parameters, _sp, _units)
    for col_key, s in value_cols.items():
        pk, _, unit, _ = lookup_series_parts(s, _parameters, _sp, _units)
        label = headings[col_key]
        col_help = f"{describe('Value', 'value')} for {pk}, in {unit}."
        grid_config[col_key] = (
            st.column_config.NumberColumn(label, help=col_help)
            if s.get("value_kind_id", 1) == 1
            else st.column_config.TextColumn(label, help=col_help)
        )
    if value_cols:
        grid_config["quality_code"] = st.column_config.SelectboxColumn(
            "Quality Code",
            options=_qc_labels,
            default=None,
            help=describe("Value", "quality_code"),
        )
        grid_config["notes"] = st.column_config.TextColumn(
            "Notes", help="Free-text remarks about this result (e.g. dilution, re-run)."
        )

    edited = st.data_editor(
        seed,
        column_config=grid_config,
        width="stretch",
        num_rows="dynamic",
        hide_index=True,
        key=editor_key,
    )
    deleted = (st.session_state.get(editor_key) or {}).get("deleted_rows", [])
    ids, added_ids, next_id = row_ids(
        seed.index,
        edited.index,
        deleted,
        st.session_state.get(ids_key, []),
        st.session_state[next_key],
    )
    grid = edited.copy()
    grid.index = pd.Index(ids, dtype="int64")
    st.session_state[rows_key] = grid
    st.session_state[ids_key] = added_ids
    st.session_state[next_key] = next_id

    # Sits above the grid but runs after it: only the editor's return value holds
    # the rows as they stand on screen.
    if replicate_slot.button(
        "Add replicate of last row",
        key=f"lab_grid_dup_{sp_id}",
        help="Copy the last row's sample description forward with empty values — "
        "the quick way to record a second run of the same sample.",
        disabled=grid.empty or not value_cols,
    ):
        last = grid.iloc[[-1]].copy()
        last[[*value_cols, "quality_code", "notes"]] = None
        last.index = pd.Index([st.session_state[next_key]], dtype="int64")
        st.session_state[next_key] += 1
        st.session_state[seed_key] = _coerce(pd.concat([grid, last]), dtypes)
        # The new seed already holds the typed edits; replaying them would double them.
        st.session_state.pop(editor_key, None)
        st.session_state[ids_key] = []
        st.rerun()

    return grid


# ---------------------------------------------------------------------------
# Pictures — one upload per image series; each file goes to a bottle of its
# sampling point's grid, or to a sample already on record.
# ---------------------------------------------------------------------------


def _render_pictures(grid_state: dict[int, pd.DataFrame]) -> list[dict]:
    """Render one uploader per image series and return the files on screen now.

    Each returned dict names its series, the file, and where it goes (a
    ``row_uid`` of the grid or a ``sample_id``); like the grids, the state
    flows forward to submit rather than being kept in ``lab_session``. The
    bottle of a file is remembered by the id of its row, so it follows the row
    through relabelling and deleting other rows; when the row is gone nothing is
    chosen until the user picks another.
    """
    sess = st.session_state.lab_session
    image_series = _image_series(sess)
    if not image_series:
        return []

    st.subheader("Pictures")
    remembered: dict[tuple, tuple] = st.session_state.setdefault("lab_img_targets", {})
    chosen: list[dict] = []
    for series_item in image_series:
        series_id = series_item["analysis_series_id"]
        sp_id = series_item.get("sampling_point_id")
        pk, sp_label, unit, _ = lookup_series_parts(series_item, _parameters, _sp, _units)
        st.markdown(
            f"**{series_item.get('name', '')}** — {pk} @ {sp_label} ({unit}) "
            f"· {laboratory_label(series_item)}"
        )
        if sp_id is None:
            st.error("This series has no sampling point, so its pictures have no sample to join.")
            continue

        uploaded = st.file_uploader(
            "Select image file(s)",
            type=["jpg", "jpeg", "png", "tif", "tiff", "bmp"],
            accept_multiple_files=True,
            key=f"lab_img_upload_{series_id}",
            help="Each picture is assigned to a bottle of this sampling point's grid "
            "above, or to a sample already recorded there.",
        )
        if not uploaded:
            continue

        grid = grid_state.get(sp_id, pd.DataFrame())
        labels = {("row", uid): f"Bottle: {label}" for uid, label in grid_bottles(grid)}
        for s in _samples:
            if s.get("sampling_point_id") == sp_id:
                labels[("sample", s["sample_id"])] = (
                    f"On record: {s['label']} (sample {s['sample_id']})"
                )
        if not labels:
            st.warning(
                f"Add a row for the bottle to the **{sp_label}** grid above, "
                "then assign the pictures to it."
            )
            continue
        labels = unique_labels(labels, lambda target: f"[{target[0]} {target[1]}]")
        for f_ in uploaded:
            slot = (series_id, f_.file_id)
            target = _bottle_now(remembered.get(slot), grid, labels)
            if target is None and len(labels) == 1 and slot not in remembered:
                target = next(iter(labels))
            widget_key = f"lab_img_target_{series_id}_{f_.file_id}"
            if st.session_state.get(widget_key) not in (None, *labels):
                st.session_state.pop(widget_key, None)
            col_img, col_target = st.columns([1, 3])
            with col_img:
                st.image(f_, caption=f_.name, width=120)
            with col_target:
                picked = st.selectbox(
                    f"Bottle for {f_.name}",
                    options=list(labels),
                    index=list(labels).index(target) if target is not None else None,
                    format_func=labels.__getitem__,
                    placeholder="Choose a bottle",
                    key=widget_key,
                    help="The sample this picture shows.",
                )
                if picked is None:
                    st.caption("Choose the bottle this picture shows before submitting.")
            if picked is None:
                remembered.pop(slot, None)
            else:
                remembered[slot] = picked
            chosen.append(
                {
                    "analysis_series_id": series_id,
                    "sampling_point_id": sp_id,
                    "file_name": f_.name,
                    "content": f_.getvalue(),
                    "row_uid": picked[1] if picked and picked[0] == "row" else None,
                    "sample_id": picked[1] if picked and picked[0] == "sample" else None,
                }
            )
    return chosen


def _bottle_now(
    remembered: tuple | None, grid: pd.DataFrame, offered: dict[tuple, str]
) -> tuple | None:
    """What a file was assigned to, as it is offered now; None when that is gone.

    A bottle is remembered by any row of it: it is offered by its first row.
    """
    if remembered is None:
        return None
    if remembered[0] == "row":
        first = bottle_of_row(grid, remembered[1])
        remembered = ("row", first) if first is not None else None
    return remembered if remembered in offered else None


# ---------------------------------------------------------------------------
# Submit
# ---------------------------------------------------------------------------


def _render_submit(grid_state: dict[int, pd.DataFrame], pictures: list[dict]) -> None:
    sess = st.session_state.lab_session
    is_submitting = bool(st.session_state.get("lab_submitting", False))
    has_content = has_lab_form_content(sess, grid_state)
    ready_to_submit = bool(sess.get("series"))

    col_submit, _spacer, col_clear = st.columns([2, 3, 1])
    with col_submit:
        if not ready_to_submit:
            submitted = st.button(
                "Submit",
                type="primary",
                width="stretch",
                disabled=True,
                help="Assign at least one lab series first.",
            )
        else:
            submitted = st.button(
                "Submit Experiment",
                type="primary",
                width="stretch",
                disabled=is_submitting,
                key="lab_submit_btn",
            )
    with col_clear:
        clear_clicked = st.button(
            "Clear form",
            type="secondary",
            width="stretch",
            disabled=not has_content or is_submitting,
            key="lab_clear_form_btn",
        )

    if clear_clicked:
        _confirm_clear_form_dialog()

    if submitted and ready_to_submit:
        _do_submit(sess, grid_state, pictures)


def _do_submit(
    sess: dict, grid_state: dict[int, pd.DataFrame], pictures: list[dict]
) -> None:
    """Send everything on screen as one request: stored whole, or not at all."""
    if st.session_state.get("lab_submitting"):
        return

    if sess["mode"] in ("new", "panel") and not (sess.get("name") or "").strip():
        st.error("Experiment name is required.")
        return

    if sess["mode"] == "existing" and not sess.get("experiment_id"):
        st.error("Select an experiment to append to.")
        return

    samples, measurements, picture_items, grid_errors = build_grid_samples_and_measurements(
        sess,
        grid_state,
        tz_name=st.session_state.get("lab_exp_tz") or "UTC",
        ck_label_to_id=_ck_label_to_id,
        sk_name_to_id=_sk_name_to_id,
        mk_name_to_id=_mk_name_to_id,
        eq_label_to_id=_eq_label_to_id,
        qc_label_to_id=_qc_label_to_id,
        pictures=pictures,
    )
    if grid_errors:
        for err in grid_errors:
            st.error(err)
        return

    if not measurements and not picture_items:
        st.error("Nothing to submit: enter a result or add a picture.")
        return

    payload = build_lab_ingest_payload(
        sess, measurements, samples=samples, pictures=picture_items
    )
    image_files = [(p["file_name"], p["content"]) for p in pictures]

    st.session_state["lab_submitting"] = True
    try:
        with st.spinner("Submitting lab data..."):
            result = ingest_lab_session(payload, image_files)
    except APIError as e:
        st.error(explain(e, action="recorded"))
        return
    finally:
        st.session_state["lab_submitting"] = False

    action_word = "updated" if sess["mode"] == "existing" else "created"
    message = (
        f"Experiment **{result['lab_experiment_id']}** {action_word} — "
        f"{result['rows_written']} observation(s) stored."
    )
    captions = [f"Stored at: {path}" for path in result.get("storage_paths", [])]
    _reset_form()
    st.session_state["_lab_submit_feedback"] = {
        "toast": message.replace("**", ""),
        "messages": [message],
        "captions": captions,
    }
    st.rerun()


# ---------------------------------------------------------------------------
# Main layout
# ---------------------------------------------------------------------------

st.title("Insert Lab Data")
st.markdown("Record laboratory analysis results, then submit.")

if _feedback := st.session_state.pop("_lab_submit_feedback", None):
    if _feedback.get("toast"):
        st.toast(_feedback["toast"])
    for _msg in _feedback.get("messages", []):
        st.success(_msg)
    for _cap in _feedback.get("captions", []):
        st.caption(_cap)

_render_header()
st.divider()

_grid_state = _render_wide_grid()
_pictures = _render_pictures(_grid_state)
_render_panel_history(st.session_state.lab_session)

st.divider()
_render_submit(_grid_state, _pictures)
