"""Add Results — unified three-gear data entry surface.

Gear 1: Lab sheet & pictures — streamlined routine lab entry with proposed
metadata from the last session, previous values side-by-side, and atomic
picture upload.
Gear 2: Import spreadsheet (Excel / CSV) — opens the spreadsheet mapper and
drop-to-sync workflow.
Gear 3: Spectra, matrices & sensor files — opens the sensor and spectral ingest
workflow.
"""

from __future__ import annotations

import sys
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_analysis_series,
    get_lab_panel,
    ingest_lab_session,
    list_analysis_series_lookup,
    list_campaigns_lookup,
    list_equipment_lookup,
    list_lab_panel_sessions,
    list_lab_panels,
    list_laboratories_lookup,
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
from app.auth import current_person_id, get_current_user, org_role
from app.components.ingest_common import (
    auto_series_name,
    bottle_of_row,
    build_grid_samples_and_measurements,
    build_lab_ingest_payload,
    build_previous_values_frame,
    coerce_grid_df,
    format_session_metadata_summary,
    grid_bottles,
    grid_column_labels,
    grid_dtypes,
    grid_groups,
    grid_value_columns,
    image_series,
    laboratory_label,
    lookup_series_parts,
    proposed_session_defaults,
    resolve_quick_series_name,
    row_ids,
    unique_labels,
)
from app.components.kind_select import select_or_none
from app.components.labels import NONE_LABEL
from app.components.param_unit import unit_select
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.timezone_select import local_now, local_timezone_name, timezone_selector
from app.navigation import page


def _ordinal_labels(items: list[tuple[int, str]]) -> dict[int, str]:
    """Map IDs to unique display labels using (1), (2), ... only when names collide."""
    counts: dict[str, int] = {}
    for _, label in items:
        counts[label] = counts.get(label, 0) + 1
    seen: dict[str, int] = {}
    labels: dict[int, str] = {}
    for item_id, label in items:
        if counts[label] == 1:
            labels[item_id] = label
        else:
            seen[label] = seen.get(label, 0) + 1
            labels[item_id] = f"{label} ({seen[label]})"
    return labels


def _active_timezone_name() -> str:
    return str(st.session_state.get("ar_tz") or local_timezone_name())


def _format_local_timestamp(value: object, tz_name: str) -> str:
    """Format an ISO timestamp or datetime in ``tz_name`` with explicit zone label."""
    if value in (None, ""):
        return "—"
    try:
        ts = (
            value
            if isinstance(value, datetime)
            else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        )
    except ValueError:
        return str(value)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    local_ts = ts.astimezone(ZoneInfo(tz_name))
    return f"{local_ts:%Y-%m-%d %H:%M %Z}"


def _default_sample_time(tz_name: str) -> datetime:
    """Current wall-clock time in ``tz_name`` truncated to minute precision."""
    return (
        datetime.now(timezone.utc)
        .astimezone(ZoneInfo(tz_name))
        .replace(tzinfo=None, second=0, microsecond=0)
    )


def _ordered_grid_dtypes(value_cols: dict[str, dict]) -> dict[str, str]:
    """Place Sample label, Sample time, and measurement columns ahead of optional metadata."""
    base = grid_dtypes(value_cols)
    priority = [
        "sample_label",
        "start",
        *value_cols.keys(),
        "sample_kind",
        "sample_material",
        "end",
        "collection_kind",
        "equipment",
        "quality_code",
        "notes",
    ]
    ordered: dict[str, str] = {}
    for col in priority:
        if col in base:
            ordered[col] = base[col]
    for col, dt in base.items():
        if col not in ordered:
            ordered[col] = dt
    return ordered


def _proposed_defaults_with_series_fallback(
    latest_session: dict | None, series: list[dict] | None
) -> dict[str, int | None]:
    """Propose session metadata, also extracting laboratory from pinned/image-only panel series."""
    proposed = proposed_session_defaults(latest_session, series)
    if proposed.get("laboratory_id") is None and series:
        unpinned = [s for s in series if s.get("laboratory_id") is None]
        if not unpinned or all(s.get("value_kind_id") == 4 for s in series):
            counts: dict[int, int] = {}
            for s in series:
                lid = s.get("laboratory_id")
                if lid is not None:
                    counts[int(lid)] = counts.get(int(lid), 0) + 1
            if counts:
                proposed["laboratory_id"] = max(counts, key=counts.__getitem__)
    return proposed


def _clear_grid_and_image_state() -> None:
    """Drop all unsaved grid rows and uploaded picture widget state."""
    for key in list(st.session_state.keys()):
        key_str = str(key)
        if key_str.startswith(("ar_grid_", "ar_img_")):
            del st.session_state[key]
    st.session_state["ar_upload_gen"] = int(st.session_state.get("ar_upload_gen", 0)) + 1


def _load_lookups() -> dict:
    samples = list_samples_lookup()
    sampling_points = list_sampling_points_lookup()
    campaigns = list_campaigns_lookup()
    parameters = list_parameters_lookup()
    units = list_units_lookup()
    persons_full = list_persons()
    persons = [
        {
            "person_id": p["person_id"],
            "label": f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip() or "Unnamed person",
        }
        for p in persons_full
    ]
    collection_kinds = list_sample_collection_kinds()
    sample_kinds = list_sample_kind_lookup()
    material_kinds = list_sample_material_kind_lookup()
    samplers = list_sampler_equipment_lookup()
    all_equipment = list_equipment_lookup()
    procedures = list_procedures_lookup()
    campaign_id = (st.session_state.get("ar_session") or {}).get("campaign_id")
    show_all = bool(st.session_state.get("ar_panels_show_all"))
    panels = list_lab_panels(campaign_id=None if show_all else campaign_id)
    all_series = list_analysis_series_lookup()
    laboratories = list_laboratories_lookup()
    quality_codes = list_quality_codes()

    qc_label_to_id = {
        f"{qc['name']} — {qc.get('description') or ''}".strip(" —"): qc["quality_code_id"]
        for qc in quality_codes
        if qc.get("is_usable", True)
    }
    param_name_to_id = {p["parameter_name"]: p["parameter_id"] for p in parameters}
    sp_label_to_id = {s["label"]: s["sampling_point_id"] for s in sampling_points}
    ck_label_to_id = {
        c.get("name", ""): (c.get("sample_collection_kind_id") or c.get("id"))
        for c in collection_kinds
    }
    sk_name_to_id = {k.get("name", ""): k.get("sample_kind_id") for k in sample_kinds}
    mk_name_to_id = {m.get("name", ""): m.get("sample_material_kind_id") for m in material_kinds}
    sampler_label_to_id = {
        e.get("identifier", ""): (e.get("equipment_id") or e.get("id"))
        for e in samplers
    }
    all_eq_id_to_label = {
        (e.get("equipment_id") or e.get("id")): e.get("identifier", "")
        for e in all_equipment
        if e.get("identifier") and (e.get("equipment_id") or e.get("id")) is not None
    }
    all_eq_label_to_id = {label: eid for eid, label in all_eq_id_to_label.items()}
    lab_name_to_id = {lab["name"]: lab["laboratory_id"] for lab in laboratories}
    lab_id_to_name = {lab["laboratory_id"]: lab["name"] for lab in laboratories}
    proc_id_to_name = _ordinal_labels(
        [(p["procedure_id"], p["procedure_name"]) for p in procedures]
    )
    proc_name_to_id = {label: pid for pid, label in proc_id_to_name.items()}
    person_id_to_label = _ordinal_labels(
        [(p["person_id"], p["label"]) for p in persons]
    )
    person_label_to_id = {label: pid for pid, label in person_id_to_label.items()}

    return {
        "samples": samples,
        "sampling_points": sampling_points,
        "campaigns": campaigns,
        "parameters": parameters,
        "units": units,
        "persons": persons,
        "collection_kinds": collection_kinds,
        "sample_kinds": sample_kinds,
        "material_kinds": material_kinds,
        "samplers": samplers,
        "panels": panels,
        "all_series": all_series,
        "laboratories": laboratories,
        "qc_label_to_id": qc_label_to_id,
        "qc_labels": list(qc_label_to_id.keys()),
        "param_name_to_id": param_name_to_id,
        "sp_label_to_id": sp_label_to_id,
        "ck_label_to_id": ck_label_to_id,
        "sk_name_to_id": sk_name_to_id,
        "mk_name_to_id": mk_name_to_id,
        "sampler_label_to_id": sampler_label_to_id,
        "all_eq_id_to_label": all_eq_id_to_label,
        "all_eq_label_to_id": all_eq_label_to_id,
        "lab_name_to_id": lab_name_to_id,
        "lab_id_to_name": lab_id_to_name,
        "proc_id_to_name": proc_id_to_name,
        "proc_name_to_id": proc_name_to_id,
        "person_id_to_label": person_id_to_label,
        "person_label_to_id": person_label_to_id,
        "default_person_id": current_person_id(persons_full),
    }


def _new_session(default_person_id: int | None) -> dict:
    now = local_now()
    return {
        "mode": "panel",
        "template_id": None,
        "selected_panel_id": None,
        "panel_last_entered_at": None,
        "campaign_id": None,
        "name": "",
        "datetime": now.astimezone(timezone.utc),
        "typed_date": now.date(),
        "typed_time": time(now.hour, now.minute),
        "description": "",
        "created_by_person_id": default_person_id,
        "laboratory_id": None,
        "procedure_id": None,
        "analyst_person_id": None,
        "equipment_id": None,
        "analysis_datetime": now.astimezone(timezone.utc),
        "analysis_edited": False,
        "series": [],
    }


def _reset_session(default_person_id: int | None) -> None:
    next_gen = int(st.session_state.get("ar_upload_gen", 0)) + 1
    st.session_state["ar_session"] = _new_session(default_person_id)
    for key in list(st.session_state.keys()):
        if str(key).startswith("ar_") and key != "ar_session":
            del st.session_state[key]
    st.session_state["ar_upload_gen"] = next_gen


def _refresh_after_save(sess: dict, lk: dict) -> None:
    """Keep the active sheet/series ready for the next batch with fresh grids and refreshed history."""
    _clear_grid_and_image_state()
    now = local_now()
    sess["datetime"] = now.astimezone(timezone.utc)
    sess["typed_date"] = now.date()
    sess["typed_time"] = time(now.hour, now.minute)
    sess["analysis_datetime"] = now.astimezone(timezone.utc)
    sess["analysis_edited"] = False
    sess["description"] = ""
    st.session_state.pop("ar_exp_desc", None)
    st.session_state.pop("ar_exp_date", None)
    st.session_state.pop("ar_exp_time", None)

    panel_id = sess.get("selected_panel_id")
    if sess.get("mode") == "panel" and panel_id is not None:
        panel_name = next(
            (p["name"] for p in lk["panels"] if p["lab_panel_id"] == panel_id),
            None,
        )
        try:
            detail = get_lab_panel(panel_id)
            sess["series"] = list(detail.get("series", []))
            sess["default_sample_collection_kind_id"] = detail.get("default_sample_collection_kind_id")
            sess["default_sample_equipment_id"] = detail.get("default_sample_equipment_id")
            sess["default_sample_kind_id"] = detail.get("default_sample_kind_id")
            sess["default_sample_material_kind_id"] = detail.get("default_sample_material_kind_id")
            if detail.get("last_entered_at"):
                sess["panel_last_entered_at"] = detail["last_entered_at"]
            panel_name = detail.get("name") or panel_name
        except APIError:
            pass
        latest_session: dict | None = st.session_state.get("ar_latest_session")
        try:
            history = list_lab_panel_sessions(panel_id, limit=1, offset=0)
            sessions = history.get("sessions") or []
            if sessions:
                latest_session = sessions[0]
        except APIError:
            pass
        st.session_state["ar_latest_session"] = latest_session
        if latest_session is not None and latest_session.get("experiment_datetime"):
            sess["panel_last_entered_at"] = latest_session["experiment_datetime"]
        elif not sess.get("panel_last_entered_at"):
            sess["panel_last_entered_at"] = sess["datetime"].isoformat()
        _seed_defaults(
            sess,
            _proposed_defaults_with_series_fallback(latest_session, sess.get("series")),
            lk,
        )
        if panel_name:
            sess["name"] = f"{panel_name} — {now.strftime('%Y-%m-%d')}"
            st.session_state["ar_exp_name"] = sess["name"]


def _seed_defaults(sess: dict, proposed: dict[str, int | None], lk: dict) -> None:
    lab_id = proposed.get("laboratory_id")
    lab_label = lk["lab_id_to_name"].get(lab_id) if lab_id is not None else None
    sess["laboratory_id"] = lab_id if lab_label else None
    st.session_state["ar_laboratory"] = lab_label or NONE_LABEL

    proc_id = proposed.get("procedure_id")
    proc_label = lk["proc_id_to_name"].get(proc_id) if proc_id is not None else None
    sess["procedure_id"] = proc_id if proc_label else None
    st.session_state["ar_procedure"] = proc_label or NONE_LABEL

    analyst_id = proposed.get("analyst_person_id")
    analyst_label = lk["person_id_to_label"].get(analyst_id) if analyst_id is not None else None
    sess["analyst_person_id"] = analyst_id if analyst_label else None
    st.session_state["ar_analyst"] = analyst_label or NONE_LABEL

    eq_id = proposed.get("equipment_id")
    eq_label = lk["all_eq_id_to_label"].get(eq_id) if eq_id is not None else None
    sess["equipment_id"] = eq_id if eq_label else None
    st.session_state["ar_instrument"] = eq_label or NONE_LABEL


def _mark_analysis_edited() -> None:
    st.session_state["ar_session"]["analysis_edited"] = True


def _bottle_now(
    remembered: tuple | None, grid: pd.DataFrame, offered: dict[tuple, str]
) -> tuple | None:
    if remembered is None:
        return None
    if remembered[0] == "row":
        first = bottle_of_row(grid, remembered[1])
        remembered = ("row", first) if first is not None else None
    return remembered if remembered in offered else None


def _details_summary(sess: dict, lk: dict) -> str:
    parts: list[str] = []
    if sess.get("laboratory_id") in lk["lab_id_to_name"]:
        parts.append(f"Laboratory: {lk['lab_id_to_name'][sess['laboratory_id']]}")
    if sess.get("procedure_id") in lk["proc_id_to_name"]:
        parts.append(f"Procedure: {lk['proc_id_to_name'][sess['procedure_id']]}")
    if sess.get("analyst_person_id") in lk["person_id_to_label"]:
        parts.append(f"Analyst: {lk['person_id_to_label'][sess['analyst_person_id']]}")
    if sess.get("equipment_id") in lk["all_eq_id_to_label"]:
        parts.append(f"Instrument: {lk['all_eq_id_to_label'][sess['equipment_id']]}")
    tz_name = st.session_state.get("ar_tz") or local_timezone_name()
    parts.append(f"Timezone: {tz_name}")
    return " · ".join(parts)


def _render_sheet_or_series_picker(sess: dict, lk: dict) -> dict | None:
    col_mode, col_camp, col_pick = st.columns([1.45, 1.35, 2.2], gap="medium")
    with col_mode:
        entry_mode = st.radio(
            "Entry source",
            options=["Lab sheet", "Quick series"],
            index=0 if sess.get("mode", "panel") == "panel" else 1,
            horizontal=True,
            key="ar_entry_mode",
            help="Use a saved lab sheet for routine rounds, or pick a single parameter and place for ad-hoc bench results.",
        )
    new_mode = "panel" if entry_mode == "Lab sheet" else "new"
    prev_mode = sess.get("mode", "panel")
    sess["mode"] = new_mode

    with col_camp:
        camp_opts = [{"id": None, "label": NONE_LABEL}] + [
            {"id": c["campaign_id"], "label": c["name"]} for c in lk["campaigns"]
        ]
        prev_camp_id = sess.get("campaign_id")
        sel_camp = st.selectbox(
            "Campaign",
            options=[o["label"] for o in camp_opts],
            index=next((i for i, o in enumerate(camp_opts) if o["id"] == prev_camp_id), 0),
            key="ar_campaign",
            help=describe("LabExperiment", "campaign_id"),
        )
        new_camp_id = next((o["id"] for o in camp_opts if o["label"] == sel_camp), None)
        if new_camp_id != prev_camp_id:
            sess["campaign_id"] = new_camp_id
            st.rerun()

    latest_session: dict | None = st.session_state.get("ar_latest_session")
    active_tz = _active_timezone_name()
    with col_pick:
        if new_mode == "panel":
            panels = lk["panels"]
            panel_opts = [{"id": None, "label": NONE_LABEL}] + [
                {
                    "id": p["lab_panel_id"],
                    "label": f"{p['name']} ({p['series_count']} series)",
                }
                for p in panels
            ]
            panel_labels = [o["label"] for o in panel_opts]
            if st.session_state.get("ar_panel_select") not in panel_labels:
                st.session_state.pop("ar_panel_select", None)
            sel_panel = st.selectbox(
                "Lab sheet",
                options=panel_labels,
                index=next(
                    (i for i, o in enumerate(panel_opts) if o["id"] == sess.get("selected_panel_id")),
                    0,
                ),
                key="ar_panel_select",
                help=describe("LabExperiment", "lab_panel_id"),
            )
            if sess.get("campaign_id"):
                st.checkbox(
                    "Show lab sheets from all campaigns",
                    key="ar_panels_show_all",
                    help="By default only sheets matching this campaign's sampling points are shown.",
                )
            if not panels:
                st.caption("No saved lab sheets yet. Switch to Quick series or create one in Lab Panels.")
                st.page_link(page("lab_panels.py").path, label="Manage Lab Panels")

            panel_id = next((o["id"] for o in panel_opts if o["label"] == sel_panel), None)
            panel_meta = next((p for p in panels if p["lab_panel_id"] == panel_id), None) if panel_id else None

            if panel_id and panel_id != sess.get("selected_panel_id"):
                _clear_grid_and_image_state()
                sess["selected_panel_id"] = panel_id
                sess["template_id"] = panel_id
                try:
                    detail = get_lab_panel(panel_id)
                    sess["series"] = list(detail.get("series", []))
                    sess["default_sample_collection_kind_id"] = detail.get("default_sample_collection_kind_id")
                    sess["default_sample_equipment_id"] = detail.get("default_sample_equipment_id")
                    sess["default_sample_kind_id"] = detail.get("default_sample_kind_id")
                    sess["default_sample_material_kind_id"] = detail.get("default_sample_material_kind_id")
                    sess["panel_last_entered_at"] = detail.get("last_entered_at") or (
                        panel_meta.get("last_entered_at") if panel_meta else None
                    )
                except APIError as exc:
                    st.warning(explain(exc, action="loaded"))
                try:
                    history = list_lab_panel_sessions(panel_id, limit=1, offset=0)
                    sessions = history.get("sessions") or []
                    latest_session = sessions[0] if sessions else None
                except APIError:
                    latest_session = None
                st.session_state["ar_latest_session"] = latest_session
                if sess.get("panel_last_entered_at") is None and latest_session is not None:
                    sess["panel_last_entered_at"] = latest_session.get("experiment_datetime")
                _seed_defaults(
                    sess,
                    _proposed_defaults_with_series_fallback(latest_session, sess.get("series")),
                    lk,
                )
                panel_name = panel_meta["name"] if panel_meta else "Lab sheet"
                sess["name"] = f"{panel_name} — {local_now().strftime('%Y-%m-%d')}"
                st.session_state["ar_exp_name"] = sess["name"]
            elif panel_id is None and sess.get("selected_panel_id") is not None:
                _clear_grid_and_image_state()
                sess["selected_panel_id"] = None
                sess["template_id"] = None
                sess["panel_last_entered_at"] = None
                sess["series"] = []
                latest_session = None
                st.session_state.pop("ar_latest_session", None)
                _seed_defaults(sess, _proposed_defaults_with_series_fallback(None, None), lk)

            if panel_id is not None:
                last_entered = (
                    sess.get("panel_last_entered_at")
                    or (panel_meta.get("last_entered_at") if panel_meta else None)
                    or (latest_session.get("experiment_datetime") if latest_session else None)
                )
                if last_entered:
                    st.caption(f"Last entered: **{_format_local_timestamp(last_entered, active_tz)}**")
                else:
                    st.caption("Never entered yet.")
        else:
            if prev_mode == "panel" and sess.get("selected_panel_id") is not None:
                _clear_grid_and_image_state()
                sess["selected_panel_id"] = None
                sess["template_id"] = None
                sess["panel_last_entered_at"] = None
                latest_session = None
                st.session_state.pop("ar_latest_session", None)
                _seed_defaults(sess, _proposed_defaults_with_series_fallback(None, None), lk)
            _render_quick_series_picker(sess, lk)

    return latest_session if sess["mode"] == "panel" and sess.get("template_id") else None


def _render_quick_series_picker(sess: dict, lk: dict) -> None:
    col_p, col_sp = st.columns(2)
    with col_p:
        sel_param = select_or_none(
            "Parameter",
            [p["parameter_name"] for p in lk["parameters"]],
            key="ar_quick_param",
            help=describe("AnalysisSeries", "parameter_id"),
        )
    with col_sp:
        sel_sp = select_or_none(
            "Place (sampling point)",
            [s["label"] for s in lk["sampling_points"]],
            key="ar_quick_sp",
            help=describe("AnalysisSeries", "sampling_point_id"),
        )

    col_u, col_lab = st.columns(2)
    with col_u:
        unit_id = unit_select(
            "Unit",
            parameter_id=lk["param_name_to_id"].get(sel_param or ""),
            all_units=lk["units"],
            key="ar_quick_unit",
            help=describe("AnalysisSeries", "unit_id"),
        )
    with col_lab:
        sel_lab = select_or_none(
            "Laboratory",
            list(lk["lab_name_to_id"]),
            key="ar_quick_lab",
            help=describe("AnalysisSeries", "laboratory_id"),
        )

    auto_name = auto_series_name(sel_param, sel_sp)
    next_name, next_auto = resolve_quick_series_name(
        st.session_state.get("ar_quick_series_name", ""),
        st.session_state.get("ar_quick_series_name_auto", ""),
        auto_name,
    )
    st.session_state["ar_quick_series_name"] = next_name
    st.session_state["ar_quick_series_name_auto"] = next_auto

    if st.button("Add series to entry", key="ar_quick_add_btn"):
        param_id = lk["param_name_to_id"].get(sel_param or "")
        sp_id = lk["sp_label_to_id"].get(sel_sp or "")
        lab_id = lk["lab_name_to_id"].get(sel_lab or "")
        param_obj = next((p for p in lk["parameters"] if p["parameter_id"] == param_id), None)
        vk_id = param_obj.get("value_kind_id", 1) if param_obj else None
        if not (param_id and sp_id and unit_id and vk_id):
            st.error("Choose a parameter, place, and unit first.")
        else:
            existing = next(
                (
                    s
                    for s in lk["all_series"]
                    if s.get("parameter_id") == param_id
                    and s.get("sampling_point_id") == sp_id
                    and s.get("unit_id") == unit_id
                    and (lab_id is None or s.get("laboratory_id") == lab_id)
                ),
                None,
            )
            already = {s.get("analysis_series_id") for s in sess["series"]}
            if existing is not None:
                if existing["analysis_series_id"] not in already:
                    sess["series"].append(dict(existing))
                    if not (sess.get("name") or "").strip():
                        sess["name"] = f"{sel_param} @ {sel_sp} — {local_now().strftime('%Y-%m-%d')}"
                        st.session_state["ar_exp_name"] = sess["name"]
                    st.rerun()
            else:
                clean_name = (next_name or auto_name or f"{sel_param}@{sel_sp}").strip()
                try:
                    created = create_analysis_series(
                        {
                            "name": clean_name,
                            "parameter_id": param_id,
                            "sampling_point_id": sp_id,
                            "unit_id": unit_id,
                            "value_kind_id": vk_id,
                            "laboratory_id": lab_id,
                        }
                    )
                    sess["series"].append(
                        {
                            "analysis_series_id": created["analysis_series_id"],
                            "name": clean_name,
                            "parameter_id": param_id,
                            "sampling_point_id": sp_id,
                            "unit_id": unit_id,
                            "value_kind_id": vk_id,
                            "laboratory_id": lab_id,
                            "laboratory_name": sel_lab,
                        }
                    )
                    if not (sess.get("name") or "").strip():
                        sess["name"] = f"{sel_param} @ {sel_sp} — {local_now().strftime('%Y-%m-%d')}"
                        st.session_state["ar_exp_name"] = sess["name"]
                    st.rerun()
                except APIError as exc:
                    st.error(explain(exc, action="created"))

    if sess["series"]:
        for idx, s in enumerate(list(sess["series"])):
            pk, sp_label, unit, vk = lookup_series_parts(
                s, lk["parameters"], lk["sampling_points"], lk["units"]
            )
            col_info, col_rm = st.columns([4, 1])
            with col_info:
                st.caption(f"**{pk}** @ {sp_label} ({unit}, {vk}) · {laboratory_label(s)}")
            with col_rm:
                if st.button("Remove", key=f"ar_rm_series_{idx}"):
                    sess["series"].pop(idx)
                    st.rerun()


def _render_lab_details_expander(sess: dict, lk: dict) -> None:
    details_box = st.container(gap=None)
    summary_slot = details_box.empty()
    with details_box.expander(
        "Lab details (laboratory, procedure, analyst, instrument, timezone)",
        expanded=False,
    ):
        if "ar_exp_name" not in st.session_state:
            st.session_state["ar_exp_name"] = sess.get("name", "")
        sess["name"] = st.text_input(
            "Session name *",
            key="ar_exp_name",
            max_chars=max_length("LabExperiment", "name"),
            help=describe("LabExperiment", "name"),
        )

        col_d, col_t, col_tz = st.columns([1, 1, 1.5])
        with col_d:
            exp_date = st.date_input(
                "Session date",
                value=sess.get("typed_date", local_now().date()),
                key="ar_exp_date",
                help="Local date of this lab session.",
            )
        with col_t:
            exp_time = st.time_input(
                "Session time",
                value=sess.get("typed_time", time(12, 0)),
                key="ar_exp_time",
                help="Local time of this lab session.",
            )
        with col_tz:
            tz = timezone_selector(
                key="ar_tz",
                label="Timezone",
                help="Timezone for sample and analysis timestamps. Converted to UTC on submit.",
            )
        safe_exp_date = exp_date or local_now().date()
        safe_exp_time = exp_time or time(12, 0)
        sess["typed_date"] = safe_exp_date
        sess["typed_time"] = safe_exp_time
        sess["datetime"] = (
            datetime.combine(safe_exp_date, safe_exp_time)
            .replace(tzinfo=tz)
            .astimezone(timezone.utc)
        )

        col_lab, col_proc, col_analyst, col_inst = st.columns(4)
        with col_lab:
            picked_lab = select_or_none(
                "Laboratory",
                list(lk["lab_name_to_id"]),
                key="ar_laboratory",
                help="Proposed from this sheet's last entry; series with their own laboratory keep it.",
            )
            sess["laboratory_id"] = lk["lab_name_to_id"].get(picked_lab or "")
        with col_proc:
            picked_proc = select_or_none(
                "Procedure",
                list(lk["proc_name_to_id"]),
                key="ar_procedure",
                help=describe("LabAnalysis", "procedure_id"),
            )
            sess["procedure_id"] = lk["proc_name_to_id"].get(picked_proc or "")
        with col_analyst:
            picked_analyst = select_or_none(
                "Analyst",
                list(lk["person_label_to_id"]),
                key="ar_analyst",
                help=describe("LabAnalysis", "analyst_person_id"),
            )
            sess["analyst_person_id"] = lk["person_label_to_id"].get(picked_analyst or "")
        with col_inst:
            picked_inst = select_or_none(
                "Instrument",
                list(lk["all_eq_label_to_id"]),
                key="ar_instrument",
                help=describe("LabAnalysis", "equipment_id"),
            )
            sess["equipment_id"] = lk["all_eq_label_to_id"].get(picked_inst or "")

        if not sess.get("analysis_edited"):
            default_an = sess["datetime"].astimezone(tz).replace(second=0, microsecond=0)
            st.session_state["ar_an_date"] = default_an.date()
            st.session_state["ar_an_time"] = default_an.time()

        col_ad, col_at, col_by = st.columns([1, 1, 1.5])
        with col_ad:
            an_date = st.date_input(
                "Analysis date",
                key="ar_an_date",
                on_change=_mark_analysis_edited,
                help="Date when the samples were analyzed in the lab.",
            )
        with col_at:
            an_time = st.time_input(
                "Analysis time",
                key="ar_an_time",
                on_change=_mark_analysis_edited,
                help="Time when the samples were analyzed in the lab.",
            )
        with col_by:
            person_opts = [{"id": None, "label": NONE_LABEL}] + [
                {"id": pid, "label": label} for pid, label in lk["person_id_to_label"].items()
            ]
            sel_by = st.selectbox(
                "Recorded by",
                options=[o["label"] for o in person_opts],
                index=next(
                    (i for i, o in enumerate(person_opts) if o["id"] == sess.get("created_by_person_id")),
                    0,
                ),
                key="ar_recorded_by",
                help="Person recording this lab session.",
            )
            sess["created_by_person_id"] = next(
                (o["id"] for o in person_opts if o["label"] == sel_by), None
            )
        safe_an_date = an_date or safe_exp_date
        safe_an_time = an_time or safe_exp_time
        sess["analysis_datetime"] = (
            datetime.combine(safe_an_date, safe_an_time)
            .replace(tzinfo=tz)
            .astimezone(timezone.utc)
        )
        sess["description"] = st.text_area(
            "Session notes",
            value=sess.get("description", ""),
            max_chars=max_length("LabExperiment", "description") or 500,
            key="ar_exp_desc",
            help="Optional remarks about this lab session.",
        )
    summary_slot.caption(_details_summary(sess, lk))


def _render_sp_grid(sess: dict, sp_id: int, series_list: list[dict], lk: dict) -> pd.DataFrame:
    value_cols = grid_value_columns(series_list)
    grid_gen = int(st.session_state.get("ar_upload_gen", 0))
    seed_key = f"ar_grid_seed_{sp_id}"
    editor_key = f"ar_grid_editor_{sp_id}_{grid_gen}"
    sig_key = f"ar_grid_sig_{sp_id}"
    rows_key = f"ar_grid_rows_{sp_id}"
    ids_key = f"ar_grid_ids_{sp_id}"
    next_key = f"ar_grid_next_{sp_id}"

    default_ck_label = next(
        (
            c.get("name")
            for c in lk["collection_kinds"]
            if (c.get("sample_collection_kind_id") or c.get("id"))
            == sess.get("default_sample_collection_kind_id")
        ),
        None,
    )
    default_eq_label = next(
        (
            e.get("identifier")
            for e in lk["samplers"]
            if (e.get("equipment_id") or e.get("id")) == sess.get("default_sample_equipment_id")
        ),
        None,
    )
    default_sk_label = next(
        (
            k.get("name")
            for k in lk["sample_kinds"]
            if k.get("sample_kind_id") == sess.get("default_sample_kind_id")
        ),
        None,
    )
    default_material_label = next(
        (
            m.get("name")
            for m in lk["material_kinds"]
            if m.get("sample_material_kind_id") == sess.get("default_sample_material_kind_id")
        ),
        None,
    )
    default_start = _default_sample_time(_active_timezone_name())

    dtypes = _ordered_grid_dtypes(value_cols)
    col_sig = tuple(dtypes)
    if st.session_state.get(sig_key) != col_sig:
        typed = st.session_state.get(rows_key)
        if typed is None:
            typed = st.session_state.get(seed_key)
        if typed is None or (isinstance(typed, pd.DataFrame) and typed.empty):
            typed = pd.DataFrame(
                [
                    {
                        "sample_label": None,
                        "start": default_start,
                        "sample_kind": default_sk_label,
                        "sample_material": default_material_label,
                        "end": pd.NaT,
                        "collection_kind": default_ck_label,
                        "equipment": default_eq_label,
                    }
                ]
            )
        st.session_state[seed_key] = coerce_grid_df(typed, dtypes)
        st.session_state[sig_key] = col_sig
        st.session_state.pop(editor_key, None)
        st.session_state[ids_key] = []
    seed: pd.DataFrame = st.session_state[seed_key]
    st.session_state[next_key] = max(
        st.session_state.get(next_key, 0), *(int(label) + 1 for label in seed.index), 0
    )

    replicate_slot = st.container()
    grid_config: dict = {
        "sample_label": st.column_config.TextColumn(
            "Sample label",
            max_chars=max_length("Sample", "identifier"),
            help="Bottle or tube label from your bench notes. Reuse the same label on another row for a replicate.",
        ),
        "start": st.column_config.DatetimeColumn(
            "Sample time *",
            default=default_start,
            help=describe("Sample", "sample_date_time_start"),
        ),
        "sample_kind": st.column_config.SelectboxColumn(
            "Sample kind",
            options=[k.get("name", "") for k in lk["sample_kinds"]],
            default=default_sk_label,
            help=describe("Sample", "sample_kind_id"),
        ),
        "sample_material": st.column_config.SelectboxColumn(
            "Material",
            options=[m.get("name", "") for m in lk["material_kinds"]],
            default=default_material_label,
            help=describe("Sample", "sample_material_kind_id"),
        ),
        "end": st.column_config.DatetimeColumn(
            "End time",
            help=describe("Sample", "sample_date_time_end"),
        ),
        "collection_kind": st.column_config.SelectboxColumn(
            "Collection",
            options=[c.get("name", "") for c in lk["collection_kinds"]],
            default=default_ck_label,
            help=describe("Sample", "sample_collection_kind_id"),
        ),
        "equipment": st.column_config.SelectboxColumn(
            "Sampler",
            options=[e.get("identifier", "") for e in lk["samplers"]],
            default=default_eq_label,
            help=describe("Sample", "sample_equipment_id"),
        ),
    }

    headings = grid_column_labels(value_cols, lk["parameters"], lk["sampling_points"], lk["units"])
    for col_key, s in value_cols.items():
        pk, _, unit, _ = lookup_series_parts(s, lk["parameters"], lk["sampling_points"], lk["units"])
        label = headings[col_key]
        col_help = f"{describe('Value', 'value')} for {pk}, in {unit}."
        grid_config[col_key] = (
            st.column_config.NumberColumn(label, help=col_help)
            if s.get("value_kind_id", 1) == 1
            else st.column_config.TextColumn(label, help=col_help)
        )
    if value_cols:
        grid_config["quality_code"] = st.column_config.SelectboxColumn(
            "Quality",
            options=lk["qc_labels"],
            default=None,
            help=describe("Value", "quality_code"),
        )
        grid_config["notes"] = st.column_config.TextColumn(
            "Notes",
            help="Bench remarks (dilution, re-run, blank note).",
        )

    edited = st.data_editor(
        seed,
        column_config=grid_config,
        column_order=list(dtypes.keys()),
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

    if replicate_slot.button(
        "Add replicate of last row",
        key=f"ar_grid_dup_{sp_id}",
        disabled=grid.empty or not value_cols,
    ):
        last = grid.iloc[[-1]].copy()
        last[[*value_cols, "quality_code", "notes"]] = None
        last.index = pd.Index([st.session_state[next_key]], dtype="int64")
        st.session_state[next_key] += 1
        st.session_state[seed_key] = coerce_grid_df(pd.concat([grid, last]), dtypes)
        st.session_state.pop(editor_key, None)
        st.session_state[ids_key] = []
        st.rerun()

    return grid


def _render_previous_panel(
    latest_session: dict, sp_id: int, series_list: list[dict], lk: dict
) -> None:
    active_tz = _active_timezone_name()
    prev_when = _format_local_timestamp(latest_session.get("experiment_datetime"), active_tz)
    with st.container(border=True):
        st.markdown(
            f"**Previous entry** · <span class='deau-num'>{prev_when}</span>",
            unsafe_allow_html=True,
        )
        summary = format_session_metadata_summary(latest_session)
        if summary:
            st.caption(summary)
        prev_df = build_previous_values_frame(
            latest_session,
            sp_id,
            series_list,
            lk["parameters"],
            lk["sampling_points"],
            lk["units"],
        )
        if not prev_df.empty:
            prev_df = prev_df.copy()
            if "Sample" in prev_df.columns and "Sampled" in prev_df.columns:
                # When a previous bottle had no label, build_previous_values_frame falls back
                # to the raw UTC sample timestamp — avoid duplicating Sampled next to it.
                duplicate_ts = prev_df["Sample"].astype(str) == prev_df["Sampled"].astype(str)
                prev_df.loc[duplicate_ts, "Sample"] = "Unlabeled"
            if "Sampled" in prev_df.columns:
                prev_df["Sampled"] = prev_df["Sampled"].map(
                    lambda val: _format_local_timestamp(
                        val[:-4].replace(" ", "T") + "+00:00"
                        if isinstance(val, str) and val.endswith(" UTC")
                        else val,
                        active_tz,
                    )
                )
            prev_col_cfg: dict = {}
            for col_name in prev_df.columns:
                if col_name == "Sample":
                    prev_col_cfg[col_name] = st.column_config.TextColumn(
                        "Sample", width=92, help="Bottle or sample label from the previous entry."
                    )
                elif col_name == "Sampled":
                    prev_col_cfg[col_name] = st.column_config.TextColumn(
                        "Sampled", width=162, help="Sample timestamp in your selected timezone."
                    )
                elif col_name == "Rep":
                    prev_col_cfg[col_name] = st.column_config.TextColumn(
                        "Rep", width=52, help="Replicate number for this sample."
                    )
                elif col_name == "Notes":
                    prev_col_cfg[col_name] = st.column_config.TextColumn(
                        "Notes", width=140, help="Bench notes recorded on the previous entry."
                    )
                else:
                    col_w = max(125, min(230, len(str(col_name)) * 8 + 26))
                    prev_col_cfg[col_name] = st.column_config.TextColumn(
                        str(col_name),
                        width=col_w,
                        help=f"Previous recorded value for {col_name}.",
                    )
            st.dataframe(
                prev_df,
                width="stretch",
                hide_index=True,
                column_config=prev_col_cfg,
            )
        else:
            st.caption("No values recorded at this place in the previous entry.")


def _render_pictures(
    sess: dict, grid_state: dict[int, pd.DataFrame], lk: dict
) -> list[dict]:
    img_series = image_series(sess)
    if not img_series:
        return []

    st.subheader("Microscope & bench pictures")
    st.caption("Attach pictures to a bottle from the grid above or to a recorded sample. Original filenames are kept in the picture notes.")
    remembered: dict[tuple, tuple] = st.session_state.setdefault("ar_img_targets", {})
    upload_gen = int(st.session_state.get("ar_upload_gen", 0))
    chosen: list[dict] = []

    for series_item in img_series:
        series_id = series_item["analysis_series_id"]
        sp_id = series_item.get("sampling_point_id")
        pk, sp_label, unit, _ = lookup_series_parts(
            series_item, lk["parameters"], lk["sampling_points"], lk["units"]
        )
        st.markdown(f"**{pk}** @ {sp_label} ({unit}) · {laboratory_label(series_item)}")
        if sp_id is None:
            st.error("This image series has no sampling point.")
            continue

        uploaded = st.file_uploader(
            "Upload microscope or bench pictures",
            type=["jpg", "jpeg", "png", "tif", "tiff", "bmp"],
            accept_multiple_files=True,
            key=f"ar_img_upload_{series_id}_{upload_gen}",
            help="Attach images to a bottle in this session; original filenames are kept in the picture note.",
        )
        if not uploaded:
            continue

        grid = grid_state.get(sp_id, pd.DataFrame())
        labels: dict[tuple, str] = {
            ("row", uid): f"Bottle: {label}" for uid, label in grid_bottles(grid)
        }
        for sample in lk["samples"]:
            if sample.get("sampling_point_id") == sp_id:
                labels[("sample", sample["sample_id"])] = f"Recorded sample: {sample['label']}"
        if not labels:
            st.warning(f"Add a bottle row to the **{sp_label}** grid above before assigning pictures.")
            continue
        labels = unique_labels(labels, lambda target: f"({target[0]})")

        for uploaded_file in uploaded:
            slot = (series_id, uploaded_file.file_id)
            target = _bottle_now(remembered.get(slot), grid, labels)
            if target is None and len(labels) == 1 and slot not in remembered:
                target = next(iter(labels))
            widget_key = f"ar_img_target_{series_id}_{uploaded_file.file_id}"
            if st.session_state.get(widget_key) not in (None, *labels):
                st.session_state.pop(widget_key, None)

            col_img, col_target = st.columns([1.25, 3], gap="medium")
            with col_img:
                with st.container(gap=None):
                    st.image(uploaded_file, width=156)
                    st.caption(uploaded_file.name)
            with col_target:
                bottle_opts: list[tuple | None] = [None, *labels]
                picked = st.selectbox(
                    f"Bottle for {uploaded_file.name}",
                    options=bottle_opts,
                    index=bottle_opts.index(target) if target is not None else 0,
                    format_func=lambda opt, _labels=labels: NONE_LABEL if opt is None else _labels[opt],
                    key=widget_key,
                    help="Choose which bottle this picture belongs to.",
                )
                pic_note = st.text_input(
                    "Magnification / notes (optional)",
                    key=f"ar_img_note_{series_id}_{uploaded_file.file_id}",
                    placeholder="e.g. 40x brightfield",
                    help="Optional magnification or bench notes saved with this picture.",
                )
            if picked is None:
                remembered.pop(slot, None)
            else:
                remembered[slot] = picked
            chosen.append(
                {
                    "analysis_series_id": series_id,
                    "sampling_point_id": sp_id,
                    "file_name": uploaded_file.name,
                    "content": uploaded_file.getvalue(),
                    "row_uid": picked[1] if picked and picked[0] == "row" else None,
                    "sample_id": picked[1] if picked and picked[0] == "sample" else None,
                    "notes": pic_note.strip() or None,
                }
            )
    return chosen


def _submit_lab_entry(
    sess: dict, grid_state: dict[int, pd.DataFrame], pictures: list[dict], lk: dict
) -> None:
    if not (sess.get("name") or "").strip():
        sess["name"] = f"Lab entry — {local_now().strftime('%Y-%m-%d %H:%M')}"

    samples, measurements, picture_items, errors = build_grid_samples_and_measurements(
        sess,
        grid_state,
        tz_name=_active_timezone_name(),
        ck_label_to_id=lk["ck_label_to_id"],
        sk_name_to_id=lk["sk_name_to_id"],
        mk_name_to_id=lk["mk_name_to_id"],
        eq_label_to_id=lk["sampler_label_to_id"],
        qc_label_to_id=lk["qc_label_to_id"],
        pictures=pictures,
    )
    if errors:
        for err in errors:
            st.error(err)
        return
    if not measurements and not picture_items:
        st.error("Enter at least one measurement or attach a picture before saving.")
        return

    for pic_item, uploaded in zip(picture_items, pictures):
        file_note = f"Original file: {uploaded['file_name']}"
        user_note = (uploaded.get("notes") or "").strip()
        combined = f"{file_note} — {user_note}" if user_note else file_note
        existing_note = (pic_item.get("notes") or "").strip()
        pic_item["notes"] = f"{existing_note} · {combined}" if existing_note else combined

    payload = build_lab_ingest_payload(
        sess, measurements, samples=samples, pictures=picture_items
    )
    image_files = [(p["file_name"], p["content"]) for p in pictures]

    try:
        with st.spinner("Saving lab results..."):
            result = ingest_lab_session(payload, image_files)
    except APIError as exc:
        st.error(explain(exc, action="recorded"))
        return

    rows_written = int(result.get("rows_written") or 0)
    pic_count = len(image_files)
    if pic_count:
        msg = f"Saved {rows_written} observation(s) and {pic_count} picture(s)."
    else:
        msg = f"Saved {rows_written} observation(s)."
    st.session_state["_ar_post_save_refresh"] = True
    st.session_state["_ar_feedback"] = msg
    st.rerun()


def _render_lab_tab(lk: dict) -> None:
    if st.session_state.pop("_ar_pending_reset", False):
        _reset_session(lk["default_person_id"])
    if "ar_session" not in st.session_state:
        st.session_state["ar_session"] = _new_session(lk["default_person_id"])
    sess = st.session_state["ar_session"]
    if st.session_state.pop("_ar_post_save_refresh", False):
        _refresh_after_save(sess, lk)

    if feedback := st.session_state.pop("_ar_feedback", None):
        st.success(feedback)

    latest_session = _render_sheet_or_series_picker(sess, lk)
    _render_lab_details_expander(sess, lk)

    groups = grid_groups(sess)
    grid_state: dict[int, pd.DataFrame] = {}
    if not groups:
        st.info("Select a lab sheet or add a quick series above to start entering measurements.")
    else:
        active_tz = st.session_state.get("ar_tz") or local_timezone_name()
        st.caption(
            "Enter one row per bottle. Reuse the same sample label on another row to record a replicate, "
            f"or pick Blank under Sample kind for method blanks. Sample times use **{active_tz}** and are stored in UTC."
        )
        for sp_id, series_list in groups.items():
            sp_label = next(
                (sp["label"] for sp in lk["sampling_points"] if sp["sampling_point_id"] == sp_id),
                "Sampling point",
            )
            st.markdown(f"#### {sp_label}")
            if latest_session is not None:
                col_entry, col_prev = st.columns([2.4, 2.6], gap="medium")
                with col_entry:
                    grid_state[sp_id] = _render_sp_grid(sess, sp_id, series_list, lk)
                with col_prev:
                    _render_previous_panel(latest_session, sp_id, series_list, lk)
            else:
                grid_state[sp_id] = _render_sp_grid(sess, sp_id, series_list, lk)

    pictures = _render_pictures(sess, grid_state, lk)

    st.divider()
    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        if st.button(
            "Save results",
            type="primary",
            disabled=not bool(sess.get("series")),
            key="ar_submit_btn",
        ):
            _submit_lab_entry(sess, grid_state, pictures, lk)
        if st.button("Reset", key="ar_reset_btn"):
            st.session_state["_ar_pending_reset"] = True
            st.rerun()
        st.space("stretch")
        st.page_link(
            page("lab_ingest.py").path,
            label="Open full lab form (with multi-page sheet history)",
            icon=page("lab_ingest.py").icon,
        )


def _render_spreadsheet_tab() -> None:
    st.subheader("Import spreadsheets & synced workbooks")
    st.markdown(
        "Use the spreadsheet importer when your data already lives in Excel or CSV files:\n"
        "- **Multi-sheet Excel workbooks** and multi-row headers\n"
        "- **Long-format lab reports** and gravimetric or dilution formulas\n"
        "- **Event and calibration worksheets** logged alongside measurements\n"
        "- **Drop-to-Sync Campaign Workbooks** that remember your layout and ingest only new rows"
    )
    if st.button(
        "Open Spreadsheet Mapper & Sync",
        type="primary",
        key="ar_open_import_data",
    ):
        st.switch_page(page("import_data.py").path)


def _render_spectral_tab() -> None:
    st.subheader("Spectra, 2D matrices & sensor files")
    st.markdown(
        "Use the sensor and spectral uploader for instrument outputs that are not flat spreadsheets:\n"
        "- **UV-Vis spectra and 1D distributions** (vector channels)\n"
        "- **2D matrices** such as excitation–emission fluorescence maps\n"
        "- **Sensor camera images** captured at a known timestamp\n"
        "- **Direct scalar sensor CSV uploads** for tagged or tagless channels"
    )
    if st.button(
        "Open Sensor & Spectral Ingest",
        type="primary",
        key="ar_open_sensor_ingest",
    ):
        st.switch_page(page("sensor_ingest.py").path)


def main() -> None:
    st.title("Add Results")
    user = get_current_user()
    if user is not None and org_role() not in ("admin", "member"):
        st.info("Add Results is only available to organization members and administrators.")
        st.stop()
    st.caption(
        "Three ways to record data: enter routine lab sheets and bench pictures directly, "
        "import Excel or CSV spreadsheets, or upload spectra, matrices, and sensor files."
    )

    tab_lab, tab_sheet, tab_spectral = st.tabs(
        [
            "Lab sheet & pictures",
            "Import spreadsheet (Excel / CSV)",
            "Spectra, matrices & sensor files",
        ]
    )

    with tab_lab:
        try:
            with st.spinner("Loading lab sheets and reference data..."):
                lookups = _load_lookups()
        except APIError as exc:
            st.error(explain(exc, action="loaded"))
        else:
            _render_lab_tab(lookups)

    with tab_sheet:
        _render_spreadsheet_tab()

    with tab_spectral:
        _render_spectral_tab()


main()
