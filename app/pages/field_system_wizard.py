"""New Field System Wizard — create Data Acquisition Systems, signal interfaces, equipment, and channels."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_channel,
    create_das,
    create_equipment,
    create_equipment_model,
    create_signal_interface,
    list_das_kinds,
    list_data_provenance_lookup,
    list_equipment_lookup,
    list_equipment_models_lookup,
    list_parameters_lookup,
    list_units_lookup,
    register_equipment_at_interface,
)
from app.components.kind_select import kind_options
from app.components.labels import NONE_LABEL
from app.components.param_unit import unit_select
from app.components.problems import explain
from app.components.schema_registry import describe, max_length
from app.components.wizard_helpers import (
    clear_wizard,
    nav,
    render_wizard_header,
    render_wizard_result,
    resolve_id,
    restore_snapshot,
)
from app.navigation import page

_WIZ = "fs_wiz"

STEPS = [
    "Data Acquisition System",
    "Signal Interfaces",
    "Equipment",
    "Channels",
    "Review & Create",
    "Summary",
]

_STEP_PREFIXES: dict[int, list[str]] = {
    0: [f"{_WIZ}_s0_"],
    1: [f"{_WIZ}_si_"],
    2: [f"{_WIZ}_eq_"],
    3: [f"{_WIZ}_ch_"],
    4: [],
    5: [],
}

_VALUE_TYPES = [
    {"id": 1, "label": "Scalar"},
    {"id": 2, "label": "Vector"},
    {"id": 3, "label": "Matrix"},
    {"id": 4, "label": "Image"},
]


def _init() -> None:
    defaults: dict = {
        f"{_WIZ}_step": 0,
        f"{_WIZ}_si_ids": [],
        f"{_WIZ}_si_next_id": 0,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


# Channels made here hold readings from an instrument, as the importer's channels do.
_SENSOR_PROVENANCE = "Sensor"


def _cancel() -> None:
    clear_wizard(_WIZ)


def _load_lookups() -> dict | None:
    try:
        return {
            "equipment": list_equipment_lookup(),
            "equipment_models": list_equipment_models_lookup(),
            "parameters": list_parameters_lookup(),
            "das_kinds": list_das_kinds(),
            "units": list_units_lookup(),
            "provenance": list_data_provenance_lookup(),
        }
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return None


def _model_label(m: dict) -> str:
    parts = [p for p in [m.get("manufacturer"), m.get("model_name")] if p]
    return " - ".join(parts) if parts else f"Model {m.get('model_id', '?')}"


def _kind_caption(opts: list[dict], label: str | None) -> None:
    """Show the picked Kind's definition under its selectbox, as kind_select does."""
    desc = next((o.get("description") for o in opts if o.get("label") == label), "")
    if desc:
        st.caption(desc)


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def _step_das(lookups: dict) -> None:
    restore_snapshot(_WIZ, 0)

    st.caption(
        "A Data Acquisition System (DAS) is the computer or device at your field site "
        "that collects measurements from instruments — a logger, a SCADA station, or a "
        "laptop running your instrument software."
    )
    st.text_input(
        "Data Acquisition System name *",
        key=f"{_WIZ}_s0_name",
        max_chars=max_length("DataAcquisitionSystem", "Name"),
        help=describe("DataAcquisitionSystem", "Name"),
    )

    das_kinds = lookups.get("das_kinds", [])
    kind_opts = [{"id": None, "label": NONE_LABEL, "description": ""}] + kind_options(
        das_kinds, "das_kind_id"
    )
    kind_labels = [o["label"] for o in kind_opts]
    kind_idx = st.selectbox(
        "Data Acquisition System Kind (optional)",
        range(len(kind_labels)),
        format_func=lambda i: kind_labels[i],
        key=f"{_WIZ}_s0_kind_idx",
        help=describe("DataAcquisitionSystem", "DataAcquisitionSystemKind_ID"),
    )
    st.session_state[f"{_WIZ}_s0_kind_id"] = kind_opts[kind_idx]["id"]
    _kind_caption(kind_opts, kind_labels[kind_idx])

    st.text_area(
        "Description (optional)",
        key=f"{_WIZ}_s0_description",
        max_chars=max_length("DataAcquisitionSystem", "Description") or 2000,
        help=describe("DataAcquisitionSystem", "Description"),
    )

    def on_next() -> list[str]:
        errors: list[str] = []
        if not (st.session_state.get(f"{_WIZ}_s0_name") or "").strip():
            errors.append("DAS name is required.")
        return errors

    is_dirty = bool(
        (st.session_state.get(f"{_WIZ}_s0_name") or "").strip()
        or (st.session_state.get(f"{_WIZ}_s0_description") or "").strip()
        or st.session_state.get(f"{_WIZ}_s0_kind_id") is not None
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


def _step_signal_interfaces(lookups: dict) -> None:  # lookups unused; consistent signature
    restore_snapshot(_WIZ, 1)

    si_ids: list[int] = st.session_state[f"{_WIZ}_si_ids"]

    st.caption(
        "Signal interfaces are the software windows or connections through which your "
        "DAS receives data from instruments. Each vendor typically has its own interface "
        "— for example, a Hach SC1000 controller or a WTW IQ Sensor Net basestation."
    )

    if st.button("+ Add Signal Interface", key=f"{_WIZ}_si_add_btn"):
        nid = st.session_state[f"{_WIZ}_si_next_id"]
        st.session_state[f"{_WIZ}_si_ids"].append(nid)
        st.session_state[f"{_WIZ}_si_next_id"] = nid + 1
        # Initialize per-SI equipment and channel lists
        st.session_state[f"{_WIZ}_eq_{nid}_ids"] = []
        st.session_state[f"{_WIZ}_eq_{nid}_next_id"] = 0
        st.session_state[f"{_WIZ}_ch_{nid}_ids"] = []
        st.session_state[f"{_WIZ}_ch_{nid}_next_id"] = 0
        st.rerun()

    for si_id in list(si_ids):
        si_name = (st.session_state.get(f"{_WIZ}_si_{si_id}_name") or "").strip()
        is_complete = bool(si_name)
        mfr = (st.session_state.get(f"{_WIZ}_si_{si_id}_manufacturer") or "").strip()
        mdl = (st.session_state.get(f"{_WIZ}_si_{si_id}_model_name") or "").strip()
        meta = " ".join(p for p in (mfr, mdl) if p)
        label = (
            f"{si_name} ({meta})" if si_name and meta else (si_name or f"Signal Interface {si_id + 1}")
        )
        with st.expander(label, expanded=not is_complete):
            st.text_input(
                "Name *",
                key=f"{_WIZ}_si_{si_id}_name",
                max_chars=max_length("SignalInterface", "Name"),
                help=describe("SignalInterface", "Name"),
            )
            show_advanced = st.checkbox(
                "Show advanced fields (manufacturer, model, serial number)",
                key=f"{_WIZ}_si_{si_id}_show_advanced",
                help=(
                    "Reveals the manufacturer, model and serial-number inputs for this "
                    "interface; leave it off to record the name only."
                ),
            )
            if show_advanced:
                col_manufacturer, col_model, col_serial = st.columns(3)
                with col_manufacturer:
                    st.text_input(
                        "Manufacturer",
                        key=f"{_WIZ}_si_{si_id}_manufacturer",
                        max_chars=max_length("SignalInterface", "Manufacturer"),
                        help=describe("SignalInterface", "Manufacturer"),
                    )
                with col_model:
                    st.text_input(
                        "Model",
                        key=f"{_WIZ}_si_{si_id}_model_name",
                        max_chars=max_length("SignalInterface", "Model"),
                        help=describe("SignalInterface", "Model"),
                    )
                with col_serial:
                    st.text_input(
                        "Serial number",
                        key=f"{_WIZ}_si_{si_id}_serial",
                        max_chars=max_length("SignalInterface", "SerialNumber"),
                        help=describe("SignalInterface", "SerialNumber"),
                    )
            if st.button("Remove", key=f"{_WIZ}_si_{si_id}_remove_btn"):
                st.session_state[f"{_WIZ}_si_ids"].remove(si_id)
                st.rerun()

    def on_next() -> list[str]:
        errors: list[str] = []
        if not st.session_state[f"{_WIZ}_si_ids"]:
            errors.append("At least one signal interface is required.")
        for si_id in st.session_state[f"{_WIZ}_si_ids"]:
            if not (st.session_state.get(f"{_WIZ}_si_{si_id}_name") or "").strip():
                errors.append(f"Signal Interface {si_id + 1}: name is required.")
        return errors

    nav(
        wiz_id=_WIZ,
        step=1,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _equipment_errors(si_ids: list[int]) -> list[str]:
    """New equipment needs an identifier; a new model needs manufacturer and name."""
    errors: list[str] = []
    for si_id in si_ids:
        for eq_id in st.session_state.get(f"{_WIZ}_eq_{si_id}_ids", []):
            prefix = f"{_WIZ}_eq_{si_id}_{eq_id}"
            if st.session_state.get(f"{prefix}_mode", "Existing") != "New":
                continue
            where = f"Signal Interface {si_id + 1}, equipment {eq_id + 1}"
            if not (st.session_state.get(f"{prefix}_identifier") or "").strip():
                errors.append(f"{where}: identifier is required.")
            if st.session_state.get(f"{prefix}_model", NONE_LABEL) != "(new model)":
                continue
            mfr = (st.session_state.get(f"{prefix}_model_manufacturer") or "").strip()
            mname = (st.session_state.get(f"{prefix}_model_name") or "").strip()
            if (mfr or mname) and not (mfr and mname):
                errors.append(f"{where}: a new model needs both manufacturer and model name.")
    return errors


def _equipment_card_complete(prefix: str) -> bool:
    """Return True when an equipment card has all required fields filled."""
    mode = st.session_state.get(f"{prefix}_mode", "Existing")
    if mode == "Existing":
        return bool(st.session_state.get(f"{prefix}_existing"))
    ident = (st.session_state.get(f"{prefix}_identifier") or "").strip()
    if not ident:
        return False
    if st.session_state.get(f"{prefix}_model", NONE_LABEL) == "(new model)":
        mfr = (st.session_state.get(f"{prefix}_model_manufacturer") or "").strip()
        mname = (st.session_state.get(f"{prefix}_model_name") or "").strip()
        if (mfr or mname) and not (mfr and mname):
            return False
    return True


def _step_equipment(lookups: dict) -> None:
    restore_snapshot(_WIZ, 2)

    eq_opts = [
        {"id": e["equipment_id"], "label": e["identifier"]}
        for e in lookups["equipment"]
    ]
    eq_labels = [o["label"] for o in eq_opts]
    model_opts = [
        {"id": m["model_id"], "label": _model_label(m)}
        for m in lookups["equipment_models"]
    ]
    model_labels = [NONE_LABEL] + [o["label"] for o in model_opts] + ["(new model)"]

    si_ids: list[int] = st.session_state.get(f"{_WIZ}_si_ids", [])

    st.info(
        "Wire existing or new equipment to each signal interface (optional). "
        "New equipment requires an identifier; select an existing model, leave unset, or define a new model."
    )

    for si_id in si_ids:
        si_name = st.session_state.get(f"{_WIZ}_si_{si_id}_name") or f"SI {si_id + 1}"
        st.markdown(f"#### {si_name}")

        # Ensure equipment list exists for this SI
        if f"{_WIZ}_eq_{si_id}_ids" not in st.session_state:
            st.session_state[f"{_WIZ}_eq_{si_id}_ids"] = []
            st.session_state[f"{_WIZ}_eq_{si_id}_next_id"] = 0

        eq_ids: list[int] = st.session_state[f"{_WIZ}_eq_{si_id}_ids"]

        if st.button(f"+ Add Equipment to {si_name}", key=f"{_WIZ}_eq_{si_id}_add_btn"):
            nid = st.session_state[f"{_WIZ}_eq_{si_id}_next_id"]
            st.session_state[f"{_WIZ}_eq_{si_id}_ids"].append(nid)
            st.session_state[f"{_WIZ}_eq_{si_id}_next_id"] = nid + 1
            st.rerun()

        for eq_id in list(eq_ids):
            prefix = f"{_WIZ}_eq_{si_id}_{eq_id}"
            mode_val = st.session_state.get(f"{prefix}_mode", "Existing")
            if mode_val == "Existing":
                existing_val = st.session_state.get(f"{prefix}_existing")
                eq_label = f"{existing_val} (existing)" if existing_val else f"Equipment {eq_id + 1}"
            else:
                ident_val = (st.session_state.get(f"{prefix}_identifier") or "").strip()
                mdl_val = st.session_state.get(f"{prefix}_model", NONE_LABEL)
                if ident_val:
                    eq_label = (
                        f"{ident_val} ({mdl_val})"
                        if mdl_val and mdl_val not in (NONE_LABEL, "(new model)")
                        else f"{ident_val} (new)"
                    )
                else:
                    eq_label = f"Equipment {eq_id + 1}"
            is_complete = _equipment_card_complete(prefix)
            with st.expander(eq_label, expanded=not is_complete):
                mode = st.radio(
                    "Equipment",
                    ["Existing", "New"],
                    key=f"{prefix}_mode",
                    horizontal=True,
                    help=(
                        "Existing wires an instrument already in the database to this "
                        "interface; New creates the Equipment record first, then wires it."
                    ),
                )
                if mode == "Existing":
                    if eq_labels:
                        st.selectbox(
                            "Select equipment",
                            eq_labels,
                            key=f"{prefix}_existing",
                            help=describe("EquipmentWiringHistory", "Equipment_ID"),
                        )
                    else:
                        st.info("No equipment found. Switch to New to create one.")
                else:
                    st.text_input(
                        "Identifier *",
                        key=f"{prefix}_identifier",
                        max_chars=max_length("Equipment", "Identifier"),
                        help=describe("Equipment", "Identifier"),
                    )
                    st.text_input(
                        "Serial number",
                        key=f"{prefix}_serial",
                        max_chars=max_length("Equipment", "SerialNumber"),
                        help=describe("Equipment", "SerialNumber"),
                    )
                    st.selectbox(
                        "Model",
                        model_labels,
                        key=f"{prefix}_model",
                        help=describe("Equipment", "EquipmentModel_ID"),
                    )
                    if st.session_state.get(f"{prefix}_model") == "(new model)":
                        col_mfr, col_mname = st.columns(2)
                        with col_mfr:
                            st.text_input(
                                "Manufacturer",
                                key=f"{prefix}_model_manufacturer",
                                max_chars=max_length("EquipmentModel", "Manufacturer"),
                                help=describe("EquipmentModel", "Manufacturer"),
                            )
                        with col_mname:
                            st.text_input(
                                "Model name",
                                key=f"{prefix}_model_name",
                                max_chars=max_length("EquipmentModel", "EquipmentModel"),
                                help=describe("EquipmentModel", "EquipmentModel"),
                            )

                if st.button("Remove", key=f"{prefix}_remove_btn"):
                    st.session_state[f"{_WIZ}_eq_{si_id}_ids"].remove(eq_id)
                    st.rerun()

    nav(
        wiz_id=_WIZ,
        step=2,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=lambda: _equipment_errors(si_ids),
        on_cancel=_cancel,
    )


def _step_channels(lookups: dict) -> None:
    restore_snapshot(_WIZ, 3)

    param_opts = [
        {"id": p["parameter_id"], "label": p["parameter_name"]}
        for p in lookups["parameters"]
    ]
    param_labels = [NONE_LABEL] + [o["label"] for o in param_opts]
    vt_labels = [NONE_LABEL] + [o["label"] for o in _VALUE_TYPES]

    si_ids: list[int] = st.session_state.get(f"{_WIZ}_si_ids", [])

    st.info("Define data channels (tag names) published by each signal interface.")

    for si_id in si_ids:
        si_name = st.session_state.get(f"{_WIZ}_si_{si_id}_name") or f"SI {si_id + 1}"
        st.markdown(f"#### {si_name}")

        if f"{_WIZ}_ch_{si_id}_ids" not in st.session_state:
            st.session_state[f"{_WIZ}_ch_{si_id}_ids"] = []
            st.session_state[f"{_WIZ}_ch_{si_id}_next_id"] = 0

        ch_ids: list[int] = st.session_state[f"{_WIZ}_ch_{si_id}_ids"]

        # Compact summary table of configured channels so long lists stay scannable
        summary_rows = []
        for ch_id in ch_ids:
            tag_val = (st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_tag") or "").strip()
            if tag_val:
                summary_rows.append(
                    {
                        "Tag name": tag_val,
                        "Parameter": st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_parameter") or NONE_LABEL,
                        "Value type": st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_value_type") or NONE_LABEL,
                        "Unit": st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_unit") or NONE_LABEL,
                    }
                )
        if summary_rows:
            st.dataframe(pd.DataFrame(summary_rows), hide_index=True, width="stretch")

        if st.button(f"+ Add Channel to {si_name}", key=f"{_WIZ}_ch_{si_id}_add_btn"):
            nid = st.session_state[f"{_WIZ}_ch_{si_id}_next_id"]
            st.session_state[f"{_WIZ}_ch_{si_id}_ids"].append(nid)
            st.session_state[f"{_WIZ}_ch_{si_id}_next_id"] = nid + 1
            st.rerun()

        for ch_id in list(ch_ids):
            tag_val = (st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_tag") or "").strip()
            param_val = st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_parameter") or NONE_LABEL
            if tag_val:
                card_label = (
                    f"{tag_val} — {param_val}" if param_val != NONE_LABEL else tag_val
                )
            else:
                card_label = f"Channel {ch_id + 1}"
            is_complete = bool(tag_val)
            with st.expander(card_label, expanded=not is_complete):
                col_tag, col_param = st.columns(2)
                with col_tag:
                    st.text_input(
                        "Tag name *",
                        key=f"{_WIZ}_ch_{si_id}_{ch_id}_tag",
                        max_chars=max_length("Channel", "TagName"),
                        help=describe("Channel", "TagName"),
                    )
                with col_param:
                    st.selectbox(
                        "Parameter",
                        param_labels,
                        key=f"{_WIZ}_ch_{si_id}_{ch_id}_parameter",
                        help=describe("Channel", "Parameter_ID"),
                    )
                selected_param_label = st.session_state.get(
                    f"{_WIZ}_ch_{si_id}_{ch_id}_parameter"
                )
                selected_param_id = (
                    resolve_id(selected_param_label, param_opts)
                    if selected_param_label and selected_param_label != NONE_LABEL
                    else None
                )
                col_vt, col_unit = st.columns(2)
                with col_vt:
                    st.selectbox(
                        "Value type",
                        vt_labels,
                        key=f"{_WIZ}_ch_{si_id}_{ch_id}_value_type",
                        help=describe("Channel", "ValueKind_ID"),
                    )
                with col_unit:
                    selected_unit_id = unit_select(
                        "Unit",
                        parameter_id=selected_param_id,
                        all_units=lookups.get("units", []),
                        key=f"{_WIZ}_ch_{si_id}_{ch_id}_unit",
                        help=describe("Channel", "Unit_ID"),
                    )
                st.session_state[f"{_WIZ}_ch_{si_id}_{ch_id}_unit_id"] = selected_unit_id
                if st.button("Remove", key=f"{_WIZ}_ch_{si_id}_{ch_id}_remove_btn"):
                    st.session_state[f"{_WIZ}_ch_{si_id}_ids"].remove(ch_id)
                    st.rerun()

    def on_next() -> list[str]:
        errors: list[str] = []
        for si_id in st.session_state.get(f"{_WIZ}_si_ids", []):
            for ch_id in st.session_state.get(f"{_WIZ}_ch_{si_id}_ids", []):
                if not (st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_tag") or "").strip():
                    errors.append(f"Channel {ch_id + 1} on SI {si_id + 1}: tag name is required.")
        return errors

    nav(
        wiz_id=_WIZ,
        step=3,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
    )


def _step_review(lookups: dict) -> None:
    # Streamlit clears widget-bound session_state keys for widgets not
    # rendered in the current run; restore them before reading.
    for s in range(4):
        restore_snapshot(_WIZ, s)

    das_name = st.session_state.get(f"{_WIZ}_s0_name", "")
    das_desc = st.session_state.get(f"{_WIZ}_s0_description", "")
    si_ids = st.session_state.get(f"{_WIZ}_si_ids", [])

    st.markdown("### Data Acquisition System")
    st.write(f"**Name:** {das_name}")
    if das_desc:
        st.write(f"**Description:** {das_desc}")

    for si_id in si_ids:
        si_name = st.session_state.get(f"{_WIZ}_si_{si_id}_name", "")
        with st.expander(f"Signal Interface: {si_name}", expanded=True):
            eq_ids = st.session_state.get(f"{_WIZ}_eq_{si_id}_ids", [])
            if eq_ids:
                st.markdown("**Equipment:**")
                for eq_id in eq_ids:
                    mode = st.session_state.get(f"{_WIZ}_eq_{si_id}_{eq_id}_mode", "Existing")
                    if mode == "Existing":
                        label = st.session_state.get(f"{_WIZ}_eq_{si_id}_{eq_id}_existing", "?")
                        st.write(f"- Existing: {label}")
                    else:
                        ident = st.session_state.get(f"{_WIZ}_eq_{si_id}_{eq_id}_identifier", "?")
                        st.write(f"- New: {ident}")
            ch_ids = st.session_state.get(f"{_WIZ}_ch_{si_id}_ids", [])
            if ch_ids:
                st.markdown("**Channels:**")
                for ch_id in ch_ids:
                    tag = st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_tag", "?")
                    param = st.session_state.get(f"{_WIZ}_ch_{si_id}_{ch_id}_parameter", "")
                    st.write(f"- `{tag}` ({param})")
            if not eq_ids and not ch_ids:
                st.caption("No equipment or channels defined.")

    def on_next() -> list[str]:
        created, errors = _execute_creates(lookups)
        st.session_state[f"_{_WIZ}_created"] = created
        st.session_state[f"_{_WIZ}_errors"] = errors
        return []

    nav(
        wiz_id=_WIZ,
        step=4,
        steps=STEPS,
        step_prefixes=_STEP_PREFIXES,
        on_next=on_next,
        on_cancel=_cancel,
        next_label="Confirm & Create",
        show_spinner=True,
        spinner_text="Creating field system…",
    )


def _step_summary(lookups: dict) -> None:
    render_wizard_result(
        wiz_id=_WIZ,
        title="Field system",
        created=st.session_state.get(f"_{_WIZ}_created", []),
        errors=st.session_state.get(f"_{_WIZ}_errors", []),
        on_restart=lambda: clear_wizard(_WIZ),
        next_links=[
            (page("equipment.py").path, "View Equipment"),
            (page("channels.py").path, "View Channels"),
            (page("campaign_wizard_page.py").path, "Next: New Campaign Wizard"),
        ],
    )


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def _execute_creates(lookups: dict) -> tuple[list[dict], list[str]]:
    for s in range(4):
        restore_snapshot(_WIZ, s)

    created: list[dict] = []
    errors: list[str] = []
    si_id_map: dict[int, int] = {}  # wiz_si_id → DB SignalInterface_ID

    eq_opts = [
        {"id": e["equipment_id"], "label": e["identifier"]}
        for e in lookups["equipment"]
    ]
    model_opts = [
        {"id": m["model_id"], "label": _model_label(m)}
        for m in lookups["equipment_models"]
    ]
    param_opts = [
        {"id": p["parameter_id"], "label": p["parameter_name"]}
        for p in lookups["parameters"]
    ]
    # 1. Create DAS
    try:
        das = create_das(
            {
                "name": (st.session_state.get(f"{_WIZ}_s0_name") or "").strip(),
                "description": st.session_state.get(f"{_WIZ}_s0_description") or None,
                "das_kind_id": st.session_state.get(f"{_WIZ}_s0_kind_id"),
            }
        )
        das_id: int = das["das_id"]
        created.append({"label": f"DAS: {das.get('name', '')}", "detail": f"id={das_id}"})
    except APIError as e:
        errors.append(f"DAS: {explain(e, action='created')}")
        return created, errors

    # 2. Create signal interfaces
    for si_wiz_id in st.session_state.get(f"{_WIZ}_si_ids", []):
        si_name = (st.session_state.get(f"{_WIZ}_si_{si_wiz_id}_name") or "").strip()
        try:
            si = create_signal_interface(
                {
                    "data_acquisition_system_id": das_id,
                    "name": si_name,
                    "manufacturer": st.session_state.get(f"{_WIZ}_si_{si_wiz_id}_manufacturer") or None,
                    "model": st.session_state.get(f"{_WIZ}_si_{si_wiz_id}_model_name") or None,
                    "serial_number": st.session_state.get(f"{_WIZ}_si_{si_wiz_id}_serial") or None,
                }
            )
            si_id_map[si_wiz_id] = si["signal_interface_id"]
            created.append({"label": f"Signal interface: {si_name}", "detail": f"id={si['signal_interface_id']}"})
        except APIError as e:
            errors.append(f"Signal interface '{si_name}': {explain(e, action='created')}")
            continue

        actual_si_id = si_id_map[si_wiz_id]

        # 3. Wire equipment to this SI
        for eq_wiz_id in st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_ids", []):
            mode = st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_mode", "Existing")
            actual_eq_id: int | None = None

            if mode == "Existing":
                existing_label = st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_existing")
                actual_eq_id = resolve_id(existing_label, eq_opts)
            else:
                # Resolve or create model
                model_label = st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_model") or NONE_LABEL
                resolved_model_id: int | None = None
                if model_label == "(new model)":
                    mfr = (st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_model_manufacturer") or "").strip()
                    mname = (st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_model_name") or "").strip()
                    if mfr and mname:
                        try:
                            new_model = create_equipment_model(
                                {"equipment_model": mname, "manufacturer": mfr}
                            )
                            resolved_model_id = new_model["model_id"]
                        except APIError as e:
                            errors.append(f"Equipment model: {explain(e, action='created')}")
                            continue
                elif model_label != NONE_LABEL:
                    resolved_model_id = resolve_id(model_label, model_opts)

                try:
                    eq = create_equipment(
                        {
                            "model_id": resolved_model_id,
                            "identifier": (st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_identifier") or "").strip(),
                            "serial_number": st.session_state.get(f"{_WIZ}_eq_{si_wiz_id}_{eq_wiz_id}_serial") or None,
                        }
                    )
                    actual_eq_id = eq["equipment_id"]
                    created.append({"label": f"Equipment: {eq.get('identifier') or actual_eq_id}", "detail": f"id={actual_eq_id}"})
                except APIError as e:
                    errors.append(f"Equipment: {explain(e, action='created')}")
                    continue

            if actual_eq_id is not None:
                try:
                    register_equipment_at_interface(
                        actual_eq_id,
                        {
                            "signal_interface_id": actual_si_id,
                            "valid_from": datetime.now(timezone.utc).isoformat(),
                        },
                    )
                except APIError as e:
                    errors.append(f"Equipment wiring: {explain(e, action='saved')}")

        # 4. Create channels for this SI
        sensor_kind_id = next(
            (
                p["data_provenance_kind_id"]
                for p in lookups.get("provenance", [])
                if p.get("name") == _SENSOR_PROVENANCE
            ),
            None,
        )
        for ch_wiz_id in st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_ids", []):
            tag = (st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_{ch_wiz_id}_tag") or "").strip()
            if not tag:
                continue
            param_label = st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_{ch_wiz_id}_parameter")
            vt_label = st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_{ch_wiz_id}_value_type")
            param_id = (
                resolve_id(param_label, param_opts)
                if param_label and param_label != NONE_LABEL
                else None
            )
            vt_id = (
                resolve_id(vt_label, _VALUE_TYPES)
                if vt_label and vt_label != NONE_LABEL
                else None
            )
            unit_id = st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_{ch_wiz_id}_unit_id")
            if unit_id is None:
                unit_name = st.session_state.get(f"{_WIZ}_ch_{si_wiz_id}_{ch_wiz_id}_unit")
                if unit_name:
                    unit_id = next(
                        (u["unit_id"] for u in lookups.get("units", []) if u.get("unit") == unit_name),
                        None,
                    )
            if sensor_kind_id is None:
                errors.append(
                    f"Channel '{tag}': the data provenance '{_SENSOR_PROVENANCE}' is not in the database"
                )
                continue
            try:
                ch = create_channel(
                    {
                        "signal_interface_id": actual_si_id,
                        "tag_name": tag,
                        "parameter_id": param_id,
                        "value_kind_id": vt_id,
                        "unit_id": unit_id,
                        "data_provenance_kind_id": sensor_kind_id,
                    }
                )
                ch_id = ch.get("channel_id") if isinstance(ch, dict) else None
                created.append({"label": f"Channel: {tag}", "detail": f"id={ch_id}" if ch_id else None})
            except APIError as e:
                errors.append(f"Channel '{tag}': {explain(e, action='created')}")

    return created, errors


# ---------------------------------------------------------------------------
# Page entry point
# ---------------------------------------------------------------------------


def main() -> None:
    st.title("New Field System Wizard")
    _init()

    with st.spinner("Loading lookup data…"):
        lookups = _load_lookups()
    if lookups is None:
        return

    step = st.session_state[f"{_WIZ}_step"]
    render_wizard_header(step, STEPS)

    {
        0: _step_das,
        1: _step_signal_interfaces,
        2: _step_equipment,
        3: _step_channels,
        4: _step_review,
        5: _step_summary,
    }[step](lookups)


main()
