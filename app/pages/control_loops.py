"""Control Loops page with ports management and lifecycle operations.

Note: The API currently exposes read/create endpoints for ControlLoop and
lifecycle endpoints for ports and applications (no PUT/PATCH/DELETE endpoint
exists for ControlLoop itself).
"""

from __future__ import annotations

import json
import sys
from html import escape
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    add_control_loop_port,
    create_control_loop,
    get_active_application,
    get_fallback_chain,
    list_analysis_series_lookup,
    list_channels,
    list_control_loop_ports,
    list_control_loops,
    list_controller_kinds,
    open_application,
    retune_control_loop,
)
from app.components.crud_form import render_form_field, validate_required_fields
from app.components.form_dialog import _serialize_form_data, create_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import display_order, selected_row
from app.components.id_format import record_frame
from app.components.moments import moment
from app.components.problems import explain
from app.components.schema_registry import describe_table
from app.components.wording import words

st.title("Control Loops")
st.caption(describe_table("ControlLoop"))

# Load lookup data and loops on every run so writes show immediately.
try:
    with st.spinner("Loading…"):
        channels = list_channels(page_size=1000).get("items", [])
        lab_series = list_analysis_series_lookup()
        controller_kinds = list_controller_kinds()
        loops = list_control_loops()
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

# A control loop wires Streams — either a sensor Channel or a lab AnalysisSeries.
# Both lookups return the underlying Stream_ID, so they combine into one picker.
stream_options = [
    {
        "id": ch["channel_id"],
        "label": (
            f"Sensor · {ch['signal_interface_name']} / {ch['tag_name']}"
            if ch.get("signal_interface_name")
            else f"Sensor · {ch['display_name']}"
        ),
    }
    for ch in channels
] + [
    {
        "id": s["analysis_series_id"],
        "label": (
            f"Lab · {s['name']} "
            f"({s.get('parameter_name', '?')} @ {s.get('sampling_point_label') or 'no location'})"
        ),
    }
    for s in lab_series
]

# Roles as defined by ControlLoopPortKind seed vocabulary (role_name lookup is
# case-insensitive server-side).
_ROLE_OPTIONS = [
    {"id": "MeasuredVariable", "label": "Measured / Process Variable (PV)"},
    {"id": "ManipulatedVariable", "label": "Manipulated Variable (MV)"},
    {"id": "SetPoint", "label": "Setpoint (SP)"},
    {"id": "Disturbance", "label": "Disturbance (DV)"},
    {"id": "PredictedOutput", "label": "Predicted Output"},
    {"id": "Other", "label": "Other"},
]


def _coerce_param_value(raw: str) -> object:
    """Interpret numeric/boolean JSON literals from the key-value editor, keeping plain strings."""
    stripped = raw.strip()
    if stripped == "":
        return ""
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return stripped


def _params_df_from_json(raw: str | None) -> pd.DataFrame:
    """Seed the key-value tuning editor from an existing JSON string when flat."""
    rows: list[dict[str, str]] = []
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict):
            for k, v in parsed.items():
                val = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
                rows.append({"Parameter": str(k), "Value": val})
    if not rows:
        return pd.DataFrame(
            {"Parameter": pd.Series(dtype="str"), "Value": pd.Series(dtype="str")}
        )
    return pd.DataFrame(rows)


def _params_json_from_df(df: pd.DataFrame) -> str | None:
    """Serialize non-empty rows from the key-value editor to a JSON object string."""
    result: dict[str, object] = {}
    for row in df.itertuples(index=False):
        key_raw = getattr(row, "Parameter", None)
        val_raw = getattr(row, "Value", None)
        key = "" if key_raw is None or (isinstance(key_raw, float) and pd.isna(key_raw)) else str(key_raw).strip()
        val_empty = val_raw is None or (isinstance(val_raw, float) and pd.isna(val_raw)) or str(val_raw).strip() == ""
        if not key and val_empty:
            continue
        if not key:
            continue
        result[key] = _coerce_param_value("" if val_empty else str(val_raw))
    return json.dumps(result) if result else None


def _render_tuning_parameters(ctx: dict) -> str | None:
    """Structured key-value editor for controller tuning parameters, with raw JSON toggle."""
    scope = ctx.get("_scope_key") or "wizard"
    initial_raw = ctx.get("value") if isinstance(ctx.get("value"), str) else ""
    st.markdown(f"**{ctx['label']}**")
    raw_mode = st.toggle(
        "Edit as raw JSON",
        key=f"cl_params_raw_mode_{scope}",
        help="Switch to raw JSON for nested parameter structures.",
    )
    if raw_mode:
        text = st.text_area(
            "Parameters (JSON)",
            value=initial_raw,
            key=f"cl_params_raw_{scope}",
            placeholder='{"Kp": 1.2, "Ki": 0.05}',
            help='Controller tuning parameters as a JSON object, e.g. {"Kp": 1.2, "Ki": 0.05}.',
        )
        return (text or "").strip() or None

    init_key = f"cl_params_init_{scope}"
    if init_key not in st.session_state:
        st.session_state[init_key] = _params_df_from_json(initial_raw or None)

    edited = st.data_editor(
        st.session_state[init_key],
        column_config={
            "Parameter": st.column_config.TextColumn(
                "Parameter",
                help="Tuning parameter name (e.g. Kp, Ki, Kd).",
            ),
            "Value": st.column_config.TextColumn(
                "Value",
                help="Numeric, boolean, or text value for the parameter.",
            ),
        },
        num_rows="dynamic",
        width="stretch",
        hide_index=True,
        key=f"cl_params_editor_{scope}",
    )
    return _params_json_from_df(edited)


def _prepare_application_payload(data: dict) -> dict | None:
    """Validate tuning parameters as JSON before posting; return None on error."""
    payload = dict(data)
    raw = payload.get("parameters")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        payload["parameters"] = None
        return payload
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            st.error(
                f"Tuning parameters must be valid JSON: {exc.msg} (character {exc.pos})."
            )
            return None
        if not isinstance(parsed, dict):
            st.error(
                "Tuning parameters must be a JSON object mapping parameter names to values."
            )
            return None
        payload["parameters"] = json.dumps(parsed)
    return payload


def _loop_identity_fields() -> list[dict]:
    """Create-loop fields with controller-kind and fallback-loop dropdowns populated."""
    kind_options = [
        {"id": k["controller_kind_id"], "label": k["name"]} for k in controller_kinds
    ]
    fallback_options = [
        {
            "id": lp["control_loop_id"],
            "label": f"{lp['name']} (#{lp['control_loop_id']})",
        }
        for lp in display_order(loops, "control_loop_id")
    ]
    fields = []
    for f in get_form_fields("control_loop"):
        f = dict(f)
        if f["name"] == "controller_kind_id":
            f["options"] = kind_options
        elif f["name"] == "fallback_control_loop_id":
            f["type"] = "select"
            f["label"] = "Fallback Control Loop"
            f["options"] = fallback_options
        fields.append(f)
    return fields


def _port_fields() -> list[dict]:
    """Add-port fields matching ControlLoopPortAddRequest (stream_id + role_name)."""
    return [
        {"name": "stream_id", "type": "select", "required": True, "options": stream_options},
        {"name": "role_name", "type": "select", "required": True, "options": _ROLE_OPTIONS},
    ]


def _application_fields(initial_parameters: str | None = None) -> list[dict]:
    """Open/retune-application fields matching Application{Open,Retune}Request."""
    return [
        {"name": "start_time", "type": "datetime", "required": True},
        {
            "name": "parameters",
            "type": "textarea",
            "required": False,
            "label": "Controller parameters",
            "value": initial_parameters or "",
            "render_fn": _render_tuning_parameters,
            "help": 'Controller parameters as key-value pairs or JSON, e.g. {"Kp": 1.2, "Ki": 0.05}',
        },
        {"name": "notes", "type": "text", "required": False},
    ]


# Handler functions
def handle_create_loop(data: dict) -> int | None:
    """Create a loop; return its new id (or None on failure)."""
    try:
        result = create_control_loop(data)
    except APIError as e:
        st.error(explain(e, action="created"))
        return None
    st.toast("Control loop created.")
    return result["control_loop_id"]


def handle_add_port(loop_id: int, data: dict) -> bool:
    try:
        add_control_loop_port(loop_id, data)
    except APIError as e:
        st.error(explain(e, action="added"))
        return False
    st.toast("Port added to control loop.")
    return True


def handle_open_application(loop_id: int, data: dict) -> bool:
    payload = _prepare_application_payload(data)
    if payload is None:
        return False
    try:
        open_application(loop_id, payload)
    except APIError as e:
        st.error(explain(e, action="opened"))
        return False
    st.toast("Application opened.")
    return True


def handle_retune(loop_id: int, data: dict) -> bool:
    payload = _prepare_application_payload(data)
    if payload is None:
        return False
    try:
        retune_control_loop(loop_id, payload)
    except APIError as e:
        st.error(explain(e, action="retuned"))
        return False
    st.toast("Control loop retuned.")
    return True


def _render_fields(fields: list[dict], *, scope_key: str | None = None) -> tuple[dict, list[str]]:
    """Render a list of field specs inline; return (form_data, required_names)."""
    data: dict = {}
    required: list[str] = []
    for f in fields:
        if f.get("required"):
            required.append(f["name"])
        data[f["name"]] = render_form_field(
            field_name=f["name"],
            field_type=f.get("type", "text"),
            value=f.get("value"),
            required=f.get("required", False),
            options=f.get("options"),
            help_text=f.get("help"),
            label=f.get("label"),
            render_fn=f.get("render_fn"),
            max_length=f.get("max_length"),
            fk_table=f.get("fk_table"),
            number_kind=f.get("number_kind"),
            scope_key=scope_key,
        )
    return data, required


def _close_wizard() -> None:
    for k in ("cl_wizard_open", "cl_wizard_step", "cl_wizard_loop_id"):
        st.session_state.pop(k, None)
    for k in list(st.session_state.keys()):
        if isinstance(k, str) and k.startswith("cl_params_init_wizard"):
            st.session_state.pop(k, None)


def _finish_wizard() -> None:
    st.session_state.selected_loop_id = st.session_state.get("cl_wizard_loop_id")
    _close_wizard()


def _submit(data: dict, required: list[str], action) -> bool:
    """Validate required fields, then run ``action(serialized_data)``."""
    errors = validate_required_fields(data, required)
    if errors:
        for e in errors:
            st.error(e)
        return False
    return bool(action(_serialize_form_data(data)))


def _render_loop_ports(loop_id: int) -> None:
    """Show the ports already wired to a loop (best-effort)."""
    try:
        resp = list_control_loop_ports(loop_id)
        ports = resp.get("ports") if resp else None
        if ports:
            st.dataframe(
                record_frame(pd.DataFrame(ports), pk_field="control_loop_port_id"),
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("No ports wired yet.")
    except APIError as e:
        st.error(explain(e, action="loaded"))


def _render_fact_table(rows: list[tuple[str, str]], headers: tuple[str, str] | None = None) -> None:
    body = "".join(
        f"<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>" for k, v in rows
    )
    head = (
        f"<thead><tr><th>{escape(headers[0])}</th><th>{escape(headers[1])}</th></tr></thead>"
        if headers
        else ""
    )
    st.markdown(
        f"<table class='deau-table'>{head}<tbody>{body}</tbody></table>",
        unsafe_allow_html=True,
    )


def _render_active_application(active_app: dict) -> None:
    """Render an active ControlLoopApplication as clean deau-table fact tables."""
    summary_rows = [
        ("Application ID", str(active_app.get("control_loop_application_id", "—"))),
        ("Started", moment(active_app.get("start_time"))),
        (
            "Ended",
            moment(active_app["end_time"])
            if active_app.get("end_time")
            else "Active (ongoing)",
        ),
        (
            "Applied by",
            f"Person #{active_app['applied_by_person_id']}"
            if active_app.get("applied_by_person_id") is not None
            else "—",
        ),
        ("Notes", str(active_app["notes"]) if active_app.get("notes") else "—"),
    ]
    _render_fact_table(summary_rows)

    raw_params = active_app.get("parameters")
    if raw_params:
        st.caption("Tuning parameters")
        parsed: object = raw_params
        if isinstance(raw_params, str):
            try:
                parsed = json.loads(raw_params)
            except json.JSONDecodeError:
                st.code(raw_params, language=None)
                return
        if isinstance(parsed, dict):
            scalar_rows: list[tuple[str, str]] = []
            nested: list[tuple[str, object]] = []
            for k, v in parsed.items():
                if isinstance(v, (dict, list)):
                    nested.append((str(k), v))
                else:
                    scalar_rows.append((str(k), "—" if v is None else str(v)))
            if scalar_rows:
                _render_fact_table(scalar_rows, headers=("Parameter", "Value"))
            for k, v in nested:
                st.caption(words(k))
                st.code(json.dumps(v, indent=2, default=str), language="json")
        else:
            st.code(json.dumps(parsed, indent=2, default=str), language="json")


@st.dialog("Create Control Loop", width="large", on_dismiss=_close_wizard)
def _create_loop_wizard() -> None:
    step = st.session_state.get("cl_wizard_step", 1)
    loop_id = st.session_state.get("cl_wizard_loop_id")
    st.caption(f"Step {step} of 3")

    if step == 1:
        st.markdown("#### 1 · Loop identity")
        data, required = _render_fields(_loop_identity_fields(), scope_key="wizard_s1")
        feedback = st.container()
        c1, c2 = st.columns([1, 4])
        with c1:
            proceed = st.button("Create →", type="primary")
        with c2:
            cancelled = st.button("Cancel")
        if cancelled:
            _close_wizard()
            st.rerun()
        if proceed:
            with feedback:
                errors = validate_required_fields(data, required)
                if errors:
                    for e in errors:
                        st.error(e)
                else:
                    new_id = handle_create_loop(_serialize_form_data(data))
                    if new_id is not None:
                        st.session_state.cl_wizard_loop_id = new_id
                        st.session_state.cl_wizard_step = 2
                        st.rerun()

    elif step == 2:
        assert loop_id is not None  # set before advancing past step 1
        st.markdown("#### 2 · Ports (optional)")
        st.caption(f"Loop #{loop_id} created. Wire streams to their roles, or skip.")
        _render_loop_ports(loop_id)
        data, required = _render_fields(_port_fields(), scope_key="wizard_s2")
        feedback = st.container()
        c1, c2, c3 = st.columns([1, 1, 3])
        with c1:
            add_clicked = st.button("Add port")
        with c2:
            next_clicked = st.button("Next →", type="primary")
        with c3:
            finish_clicked = st.button("Finish")
        if add_clicked:
            with feedback:
                if _submit(data, required, lambda d: handle_add_port(loop_id, d)):
                    st.rerun()
        if next_clicked:
            st.session_state.cl_wizard_step = 3
            st.rerun()
        if finish_clicked:
            _finish_wizard()
            st.rerun()

    else:  # step 3
        assert loop_id is not None  # set before advancing past step 1
        st.markdown("#### 3 · Initial tuning (optional)")
        st.caption("Record the controller's first parameter set / application.")
        data, required = _render_fields(_application_fields(), scope_key="wizard_s3")
        feedback = st.container()
        c1, c2 = st.columns([1, 4])
        with c1:
            open_clicked = st.button("Open application", type="primary")
        with c2:
            finish_clicked = st.button("Finish without tuning")
        if open_clicked:
            with feedback:
                if _submit(
                    data, required, lambda d: handle_open_application(loop_id, d)
                ):
                    _finish_wizard()
                    st.rerun()
        if finish_clicked:
            _finish_wizard()
            st.rerun()


# Action buttons
actions = st.container(horizontal=True, vertical_alignment="center")
with actions:
    if st.button("New Loop", type="primary"):
        st.session_state.cl_wizard_open = True
        st.session_state.cl_wizard_step = 1
        st.session_state.pop("cl_wizard_loop_id", None)

if st.session_state.get("cl_wizard_open"):
    _create_loop_wizard()

# Store selected row
if "selected_loop_id" not in st.session_state:
    st.session_state.selected_loop_id = None

# Display table
selected_loop: dict | None = None
if loops:
    shown = display_order(loops, "control_loop_id")
    df = pd.DataFrame(shown)
    selected_indices = st.dataframe(
        record_frame(df, pk_field="control_loop_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selected_indices or {}).get("selection", {}).get("rows", [])
    selected_loop = selected_row(loops, "control_loop_id", rows)
    st.session_state.selected_loop_id = (
        selected_loop["control_loop_id"] if selected_loop else None
    )
else:
    st.info("No control loops found. Click ‘New Loop’ to create one.")
    st.session_state.selected_loop_id = None

# Detail panel when loop is selected
if selected_loop:
    st.markdown("---")
    st.subheader(f"Control Loop: {selected_loop['name']}")

    tab_ports, tab_application, tab_fallback = st.tabs(
        ["Ports", "Active Application", "Fallback Chain"]
    )

    with tab_ports:
        if st.button("Add Port"):
            create_form_dialog(
                fields=_port_fields(),
                on_submit=lambda data: handle_add_port(
                    selected_loop["control_loop_id"], data
                ),
                title="Add Port to Control Loop",
            )

        _render_loop_ports(selected_loop["control_loop_id"])

    with tab_application:
        try:
            active_app = get_active_application(selected_loop["control_loop_id"])

            if active_app:
                st.markdown("##### Active Controller Application")
                _render_active_application(active_app)

                if st.button("Retune Controller", type="secondary"):
                    create_form_dialog(
                        fields=_application_fields(
                            initial_parameters=active_app.get("parameters")
                        ),
                        on_submit=lambda data: handle_retune(
                            selected_loop["control_loop_id"], data
                        ),
                        title="Retune Control Loop",
                    )
            else:
                st.info("No active application running on this control loop.")

                if st.button("Open Application", type="secondary"):
                    create_form_dialog(
                        fields=_application_fields(),
                        on_submit=lambda data: handle_open_application(
                            selected_loop["control_loop_id"], data
                        ),
                        title="Open Application on Control Loop",
                    )
        except APIError as e:
            st.error(explain(e, action="loaded"))

    with tab_fallback:
        try:
            fallback_chain = get_fallback_chain(selected_loop["control_loop_id"])
            st.markdown("##### Controller Fallback Chain")

            if fallback_chain and fallback_chain.get("chain"):
                for i, entry in enumerate(fallback_chain["chain"], 1):
                    with st.container(border=True):
                        st.markdown(f"**Level {i}**: {entry.get('name', 'Unknown')}")
                        parts = []
                        if entry.get("controller_kind_name"):
                            parts.append(str(entry["controller_kind_name"]))
                        if entry.get("priority") is not None:
                            parts.append(f"Priority: {entry['priority']}")
                        if entry.get("status"):
                            parts.append(f"Status: {entry['status']}")
                        if parts:
                            st.caption(" · ".join(parts))
            else:
                st.info("No fallback chain configured for this control loop.")

        except APIError as e:
            st.error(explain(e, action="loaded"))
