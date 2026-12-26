"""Import Data — unified 3-lane Column-to-Field Flow Work Surface & Living Sheet.

Replaces both legacy ``sheet_import.py`` and ``mapper.py`` with one viewport-filling
surface supporting Live Sheet, Drop-to-Sync, and Multi-Tab Sweep across Lab, Sensor,
Event, and Calibration targets, backed by campaign-owned workbooks and portable
cross-org recipes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_root = str(Path(__file__).resolve().parent.parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

import streamlit as st

from app import api_client
from app.api_client import APIError
from app.auth import require_auth
from app.components import import_workspace
from app.components.fk_options import may_create
from app.components.generic_crud import confirm_delete_dialog
from app.components.import_workspace.adapter import (
    SubmitSummary,
    apply_ui_action,
    create_inline_entity,
    evaluate_workspace,
    initial_workspace_state,
    load_workbook_into_state,
    read_uploaded_grids,
    state_to_portable_recipe,
    state_to_workbook_config,
    submit_built_payloads,
)
from app.components.problems import explain

TARGET_LABELS = {
    "lab": "Lab Bench",
    "sensor": "Sensor Data",
    "event": "Logbook Events",
    "calibration": "Calibration",
}
VISIBILITY_LABELS = {
    "private": "Private (only me)",
    "org": "Organization",
    "shared_orgs": "Shared with selected orgs",
    "public_template": "Public template",
}


def _safe_lookup(fn, *args, default=None):
    try:
        return fn(*args)
    except APIError:
        return [] if default is None else default


def _load_lookups() -> dict[str, list[dict[str, Any]]]:
    """Fetch org & vocabulary lookup pools for live entity resolution."""
    return {
        "SamplingPoint": _safe_lookup(api_client.list_sampling_points_lookup),
        "Parameter": _safe_lookup(api_client.list_parameters_lookup),
        "Unit": _safe_lookup(api_client.list_units_lookup),
        "Laboratory": _safe_lookup(api_client.list_laboratories_lookup),
        "SampleKind": _safe_lookup(api_client.list_sample_kinds_lookup),
        "SampleMaterialKind": _safe_lookup(api_client.list_sample_material_kind_lookup),
        "SampleCollectionKind": _safe_lookup(api_client.list_sample_collection_kinds_lookup),
        "Equipment": _safe_lookup(api_client.list_equipment_lookup),
        "Channel": _safe_lookup(api_client.list_channel_lookup),
        "Person": _safe_lookup(api_client.list_persons_lookup),
        "QualityCode": _safe_lookup(api_client.list_quality_code_lookup),
        "EventKind": _safe_lookup(api_client.list_event_kinds_lookup),
        "Site": _safe_lookup(api_client.list_sites_lookup),
        "ProcessUnit": _safe_lookup(api_client.list_process_units_lookup),
        "SignalInterface": _safe_lookup(api_client.list_signal_interfaces_lookup),
        "DataAcquisitionSystem": _safe_lookup(api_client.list_das_lookup),
        "Campaign": _safe_lookup(api_client.list_campaigns_lookup),
    }


def _ensure_state() -> dict[str, Any]:
    if "import_ws_state" not in st.session_state:
        st.session_state["import_ws_state"] = initial_workspace_state()
    if "import_ws_grids" not in st.session_state:
        st.session_state["import_ws_grids"] = {}
    return st.session_state["import_ws_state"]


def _open_delete_workbook_dialog(campaign_id: int, wid: int, wb_label: str) -> None:
    """Open the shared confirmation dialog before deleting a campaign workbook."""

    def _do_delete_wb() -> bool:
        try:
            api_client.delete_campaign_workbook(campaign_id, wid)
        except APIError as exc:
            st.error(explain(exc, action="deleted"))
            return False
        st.session_state.pop("import_ws_workbook_id", None)
        st.toast(f"Deleted workbook '{wb_label}'.")
        return True

    confirm_delete_dialog(
        title="Campaign Workbooks",
        item_label=wb_label,
        on_confirm=_do_delete_wb,
        singular="workbook",
    )


def _render_workbooks_popover(
    campaign_id: int | None,
    workbooks: list[dict[str, Any]],
    active_wb: dict[str, Any] | None,
    recipes: list[dict[str, Any]],
    state: dict[str, Any],
) -> None:
    """Compact popover managing campaign workbooks, portable recipes & JSON I/O."""
    tab_wb, tab_rec = st.tabs(["Campaign Workbooks", "Portable Recipes"])

    with tab_wb:
        if campaign_id is None:
            st.caption("Select or create a campaign to save shared campaign workbooks.")
        else:
            wb_name = st.text_input(
                "Workbook name",
                value=str(state.get("workbook_name") or ""),
                key="imp_wb_name",
                help="Name of this campaign-owned workbook (shared with all members of the campaign).",
            )
            recipe_opts: dict[str, int | None] = {"Blank workbook": None}
            for r in recipes:
                origin = f" ({r['shared_by']})" if r.get("shared_by") else ""
                recipe_opts[f"{r['name']}{origin} [{r['target_kind']}]"] = int(r["import_recipe_id"])
            from_recipe_label = st.selectbox(
                "Instantiate from recipe",
                list(recipe_opts.keys()),
                key="imp_wb_from_recipe",
                help="Optionally seed a new campaign workbook from an organization, cross-org, or public portable recipe.",
            )
            c1, c2 = st.columns(2)
            if c1.button("New workbook", key="imp_wb_create", width="stretch"):
                name = wb_name.strip() or f"{TARGET_LABELS[state['target_kind']]} Sheet"
                src_recipe_id = recipe_opts[from_recipe_label]
                body: dict[str, Any] = {
                    "name": name,
                    "target_kind": state["target_kind"],
                    "config_json": state_to_workbook_config(state, campaign_id=campaign_id),
                }
                if src_recipe_id is not None:
                    body["import_recipe_id"] = src_recipe_id
                else:
                    body["recipe_json"] = state_to_portable_recipe(state)
                try:
                    created = api_client.create_campaign_workbook(campaign_id, body)
                    st.session_state["import_ws_workbook_id"] = created["campaign_workbook_id"]
                    st.session_state["import_ws_loaded_wb_id"] = created["campaign_workbook_id"]
                    st.session_state["imp_bar_workbook"] = (
                        f"{created['name']} · {TARGET_LABELS.get(created['target_kind'], created['target_kind'])}"
                    )
                    st.session_state["import_ws_state"] = load_workbook_into_state(created, state)
                    st.toast(f"Workbook '{created['name']}' created on campaign.")
                    st.rerun()
                except APIError as exc:
                    st.error(explain(exc, action="created"))

            if c2.button(
                "Save workbook",
                key="imp_wb_save",
                disabled=active_wb is None,
                width="stretch",
            ):
                assert active_wb is not None
                try:
                    updated = api_client.update_campaign_workbook(
                        campaign_id,
                        int(active_wb["campaign_workbook_id"]),
                        {
                            "name": wb_name.strip() or active_wb["name"],
                            "recipe_json": state_to_portable_recipe(state),
                            "config_json": state_to_workbook_config(state, campaign_id=campaign_id),
                        },
                    )
                    st.session_state["import_ws_state"]["workbook_name"] = updated["name"]
                    st.toast(f"Saved '{updated['name']}'.")
                    st.rerun()
                except APIError as exc:
                    st.error(explain(exc, action="saved"))

            if active_wb is not None and st.button(
                "Delete workbook", key="imp_wb_delete_btn", width="stretch"
            ):
                _open_delete_workbook_dialog(
                    campaign_id, int(active_wb["campaign_workbook_id"]), str(active_wb["name"])
                )

    with tab_rec:
        rec_name = st.text_input(
            "Recipe name",
            value=f"{state.get('workbook_name') or 'Sheet'} recipe",
            key="imp_rec_name",
            help="Portable template name (contains structure and transforms only — never data rows or org IDs).",
        )
        vis = st.selectbox(
            "Visibility",
            list(VISIBILITY_LABELS.keys()),
            format_func=lambda k: VISIBILITY_LABELS[k],
            index=1,
            key="imp_rec_vis",
            help="Choose who can view and instantiate this portable recipe template.",
        )
        if st.button("Publish portable recipe", key="imp_rec_publish", width="stretch"):
            try:
                created_rec = api_client.create_import_recipe(
                    {
                        "name": rec_name.strip() or "Portable Recipe",
                        "target_kind": state["target_kind"],
                        "visibility": vis,
                        "recipe_json": state_to_portable_recipe(state),
                    }
                )
                st.toast(f"Published portable recipe '{created_rec['name']}'.")
                st.rerun()
            except APIError as exc:
                st.error(explain(exc, action="published"))

        portable_json = json.dumps(
            {
                "schema_version": "1.0",
                "name": str(state.get("workbook_name") or "Recipe"),
                "target_kind": state["target_kind"],
                "recipe": state_to_portable_recipe(state),
            },
            indent=2,
        )
        st.download_button(
            "Export recipe JSON",
            data=portable_json.encode("utf-8"),
            file_name=f"{str(state.get('workbook_name') or 'recipe').lower().replace(' ', '_')}.recipe.json",
            mime="application/json",
            key="imp_rec_export",
            width="stretch",
        )
        uploaded_rec = st.file_uploader(
            "Import recipe JSON",
            type=["json"],
            key="imp_rec_import_file",
            label_visibility="collapsed",
            help="Upload a previously exported portable recipe JSON file.",
        )
        if uploaded_rec is not None and st.button("Apply recipe JSON", key="imp_rec_apply", width="stretch"):
            try:
                envelope = json.loads(uploaded_rec.getvalue().decode("utf-8"))
                imported = api_client.import_recipe_from_json(envelope)
                st.session_state["import_ws_state"] = load_workbook_into_state(
                    {
                        "name": imported["name"],
                        "target_kind": imported["target_kind"],
                        "recipe_json": imported["recipe_json"],
                        "config_json": {},
                        "committed_hashes": {},
                    },
                    state,
                )
                st.toast(f"Imported recipe '{imported['name']}'.")
                st.rerun()
            except (ValueError, KeyError, APIError) as exc:
                st.error(explain(exc, action="imported") if isinstance(exc, APIError) else str(exc))


def _save_and_rerun(state: dict[str, Any]) -> None:
    state["state_rev"] = int(state.get("state_rev", 0)) + 1
    st.session_state["import_ws_state"] = state
    st.rerun()


def _finish_import(
    state: dict[str, Any],
    summary: SubmitSummary,
    campaign_id: int | None,
    active_wb: dict[str, Any] | None,
) -> None:
    """Remember what is now recorded, and keep what is not for another try."""
    failures = list(summary.failures)
    state["committed_ledger"].update(summary.ledger_updates)
    if campaign_id is not None and active_wb is not None and summary.ledger_updates:
        row_hashes = [f"{id_h}:{content_h}" for id_h, content_h in summary.ledger_updates.items()]
        try:
            api_client.record_workbook_commits(
                campaign_id, int(active_wb["campaign_workbook_id"]), {"row_hashes": row_hashes}
            )
        except APIError as exc:
            failures.append(
                f"The records are in, but the workbook could not remember them: {explain(exc, action='saved')}"
            )
    if state["mode"] == "live_sheet":
        filled = [r for r in state["live_rows"] if any(str(v or "").strip() for v in r.values())]
        start_idx = len(state["committed_rows"]) + 1
        left = {row for _, row in summary.failed_rows}
        done = [r for row, r in enumerate(filled, start=1) if row not in left]
        state["committed_rows"] += [{"row_idx": start_idx + i, "values": dict(r)} for i, r in enumerate(done)]
        state["live_rows"] = [r for row, r in enumerate(filled, start=1) if row in left]
    state["last_import"] = {"text": summary.text(), "failures": failures}


def import_data_page() -> None:
    require_auth()
    import_workspace.page_css()
    state = _ensure_state()

    campaigns = _safe_lookup(api_client.list_campaigns)
    recipes = _safe_lookup(api_client.list_import_recipes)
    lookups = _load_lookups()

    campaign_id: int | None = None
    workbooks: list[dict[str, Any]] = []
    active_wb: dict[str, Any] | None = None

    with st.container(key="import_ws"):
        with st.container(key="import_bar", horizontal=True):
            st.html("<h1>Import Data</h1>")

            if campaigns:
                camp_map = {str(c.get("name") or f"Campaign #{c['campaign_id']}"): int(c["campaign_id"]) for c in campaigns}
                camp_names = list(camp_map.keys())
                sel_camp = st.selectbox(
                    "Campaign",
                    camp_names,
                    key="imp_bar_campaign",
                    label_visibility="collapsed",
                    help="Active campaign that owns and shares the workbooks listed beside this selector.",
                )
                campaign_id = camp_map[sel_camp]
                workbooks = _safe_lookup(api_client.list_campaign_workbooks, campaign_id)

            wb_labels = ["(unsaved draft)"] + [
                f"{w['name']} · {TARGET_LABELS.get(w['target_kind'], w['target_kind'])}"
                for w in workbooks
            ]
            current_wb_id = st.session_state.get("import_ws_workbook_id")
            default_idx = next(
                (i + 1 for i, w in enumerate(workbooks) if int(w["campaign_workbook_id"]) == current_wb_id),
                0,
            )
            picked_wb_label = st.selectbox(
                "Workbook",
                wb_labels,
                index=default_idx,
                key="imp_bar_workbook",
                label_visibility="collapsed",
                help="Select a saved campaign workbook to open in Live Sheet, Drop-to-Sync, or Multi-Tab mode.",
            )
            if picked_wb_label != "(unsaved draft)":
                wb_idx = wb_labels.index(picked_wb_label) - 1
                active_wb = workbooks[wb_idx]
                wid = int(active_wb["campaign_workbook_id"])
                if st.session_state.get("import_ws_loaded_wb_id") != wid:
                    state = load_workbook_into_state(active_wb, state)
                    st.session_state["import_ws_state"] = state
                    st.session_state["import_ws_workbook_id"] = wid
                    st.session_state["import_ws_loaded_wb_id"] = wid

            picked_target = st.selectbox(
                "Target",
                list(TARGET_LABELS.keys()),
                index=list(TARGET_LABELS.keys()).index(state["target_kind"]),
                format_func=lambda k: TARGET_LABELS[k],
                key="imp_bar_target",
                label_visibility="collapsed",
                help="Target database domain (Lab Bench, Sensor Data, Logbook Events, or Calibration).",
            )
            if picked_target != state["target_kind"]:
                state["target_kind"] = picked_target
                state["sheet_settings"] = {}
                state["mapping"] = {}
                state["constants"] = {}
                state["last_import"] = None
                state["state_rev"] = int(state.get("state_rev", 0)) + 1

            with st.popover("Upload file"):
                up = st.file_uploader(
                    "CSV or Excel workbook",
                    type=["csv", "xlsx", "xls"],
                    key="imp_file_upload",
                    label_visibility="collapsed",
                    help="Drop a CSV or Excel workbook (.xlsx/.xls) to preview, clean, map, and import rows.",
                )
                if up is not None:
                    sig = f"{up.name}:{up.size}"
                    if st.session_state.get("import_ws_file_sig") != sig:
                        try:
                            grids = read_uploaded_grids(up.getvalue(), up.name)
                            st.session_state["import_ws_grids"] = grids
                            st.session_state["import_ws_file_sig"] = sig
                            state["file_name"] = up.name
                            if not active_wb:
                                state["workbook_name"] = Path(up.name).stem
                            if not state.get("active_sheet") or state["active_sheet"] not in grids:
                                state["active_sheet"] = next(iter(grids.keys()), "")
                            state["cell_edits"] = {}
                            state["sheet_settings"] = {}
                            state["last_import"] = None
                            if active_wb and (state.get("mapping") or state.get("constants")):
                                state["active_step"] = 4
                            else:
                                state["active_step"] = 1
                            state["state_rev"] = int(state.get("state_rev", 0)) + 1
                            st.toast(f"Loaded '{up.name}' ({len(grids)} sheet{'s' if len(grids) != 1 else ''}).")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Could not read file: {exc}")

            with st.popover("Workbooks & Recipes"):
                _render_workbooks_popover(campaign_id, workbooks, active_wb, recipes, state)

        grids = st.session_state.get("import_ws_grids") or {}
        surface_data, build_res, sync_diff = evaluate_workspace(
            state, grids=grids, lookups=lookups, may_create=may_create
        )
        result = import_workspace.flow_surface(surface_data, key="import_flow")

        action = getattr(result, "action", None)
        if isinstance(action, dict) and action.get("type"):
            atype = action["type"]
            if atype == "resolve_entity" and action.get("action") == "create":
                sites = lookups["Site"]
                default_site = sites[0].get("site_id") if len(sites) == 1 else None
                try:
                    new_id = create_inline_entity(
                        str(action.get("table") or ""),
                        str(action.get("raw_value") or ""),
                        api=api_client,
                        site_id=default_site,
                    )
                    if new_id is not None:
                        action = {**action, "target_id": new_id}
                        st.session_state["import_ws_state"] = apply_ui_action(state, action)
                        st.toast(f"Created {action['table']} '{action['raw_value']}'.")
                        st.rerun()
                except APIError as exc:
                    st.error(explain(exc, action="created"))
            elif atype == "commit":
                if action.get("mode") == "live_sheet" and isinstance(action.get("rows"), list):
                    state = apply_ui_action(state, {"type": "live_rows_change", "rows": action["rows"]})
                surface_data, build_res, sync_diff = evaluate_workspace(
                    state, grids=grids, lookups=lookups, full=True
                )
                if surface_data["accounting"]["errored_rows"]:
                    state["last_import"] = {
                        "text": "Nothing was imported: correct these rows first.",
                        "failures": surface_data["build_errors"],
                    }
                    _save_and_rerun(state)
                elif build_res is None or not build_res.payloads:
                    st.warning("Nothing ready to commit yet — map the required target fields first.")
                else:
                    try:
                        with st.spinner("Committing records..."):
                            summary = submit_built_payloads(
                                state["target_kind"],
                                build_res,
                                sync_diff,
                                api=api_client,
                            )
                    except APIError as exc:
                        st.error(explain(exc, action="submitted"))
                    else:
                        _finish_import(state, summary, campaign_id, active_wb)
                        _save_and_rerun(state)
            else:
                st.session_state["import_ws_state"] = apply_ui_action(state, action)
                st.rerun()


import_data_page()
