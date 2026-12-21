"""Readings section of an Event form: reference points and the curve an instrument applied.

``render_readings`` draws the widgets and keeps what was entered in session state under
``prefix``; ``readings_problems`` and ``record_body`` work from that entry, so a
caller can render the section on one wizard step and save it on a later one.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from app import api_client
from app.components.kind_select import pick_id, select_or_none

READING_KINDS = ("Calibration", "Cleaning", "Validation")
MAX_POINTS = 10
MAX_POWER = 5

NO_REFERENCE = "No reference"
BOTTLE = "Standard bottle"
METER = "Meter value"
EXISTING = "Existing lab observation"


def takes_readings(kind_name: str | None) -> bool:
    return kind_name in READING_KINDS


def _entry_key(prefix: str) -> str:
    return f"{prefix}_entry"


def _saved_key(prefix: str) -> str:
    return f"{prefix}_saved"


def clear_readings(prefix: str) -> None:
    """Forget everything entered for ``prefix``: widgets, the saved copy and the entry."""
    for key in [k for k in st.session_state if k.startswith(f"{prefix}_")]:
        del st.session_state[key]


def _reference(prefix: str, i: int, *, channel: dict, lookups: dict, optional: bool) -> dict | None:
    """Draw the reference widgets of point ``i``; return what the user chose, or None."""
    modes = ([NO_REFERENCE] if optional else []) + [BOTTLE, METER, EXISTING]
    mode = st.radio(
        "Reference", modes, horizontal=True, key=f"{prefix}_r{i}_mode",
        help="What this point is compared against: a standard bottle, a value read on a "
        "reference meter, or a lab result already in the database.",
    )
    if mode == NO_REFERENCE:
        return None
    if mode == EXISTING:
        series = {
            f"{s['name']} (#{s['analysis_series_id']})": s["analysis_series_id"]
            for s in lookups["series"]
        }
        picked = select_or_none(
            "Lab series", list(series), key=f"{prefix}_r{i}_series",
            help="The lab series holding the observation to compare against.",
        )
        if picked is None:
            return {"mode": mode}
        points = api_client.get_analysis_series_timeseries(series[picked]).get("data", [])
        labels = {
            f"{p['timestamp']}  —  {p['value']}": p["observation_id"]
            for p in points
            if p.get("observation_id") is not None
        }
        chosen = select_or_none(
            "Observation", list(labels), key=f"{prefix}_r{i}_obs",
            help="The lab result, by sample time and value, to compare the channel against.",
        )
        return {"mode": mode, "observation_id": labels.get(chosen) if chosen is not None else None}

    parameters = {p["parameter_name"]: p["parameter_id"] for p in lookups["parameters"]}
    units = {u["unit"]: u["unit_id"] for u in lookups["units"]}
    default_param = next(
        (n for n, pid in parameters.items() if pid == channel.get("parameter_id")), None
    )
    default_unit = next((n for n, uid in units.items() if uid == channel.get("unit_id")), None)
    ref: dict[str, Any] = {"mode": mode}
    if mode == BOTTLE:
        ref["lot"] = st.text_input("Lot", key=f"{prefix}_r{i}_lot", help="Lot number printed on the bottle.")
        ref["certificate_date"] = st.date_input(
            "Certificate date", value=None, key=f"{prefix}_r{i}_certdate",
            help="The date on the bottle's certificate. Required the first time a lot is "
            "entered; a lot already on record keeps its date.",
        )
        value_label = "Certified value"
    else:
        ref["sampling_point_id"] = pick_id(
            "Sampling point",
            {p["sampling_point_id"]: p["label"] for p in lookups["sampling_points"]},
            key=f"{prefix}_r{i}_sp",
        )
        ref["equipment_id"] = pick_id(
            "Meter (optional)",
            {e["equipment_id"]: e["identifier"] for e in lookups["equipment"]},
            key=f"{prefix}_r{i}_meter",
        )
        value_label = "Meter value"
    ref["value"] = st.number_input(
        value_label, value=None, format="%g", key=f"{prefix}_r{i}_value",
        help="The reference value, in the unit chosen below.",
    )
    seen_key = f"{prefix}_r{i}_defaults_for"
    channel_changed = st.session_state.get(seen_key) != channel["channel_id"]
    st.session_state[seen_key] = channel["channel_id"]
    for name, default in ((f"{prefix}_r{i}_param", default_param), (f"{prefix}_r{i}_unit", default_unit)):
        if default and (channel_changed or name not in st.session_state):
            st.session_state[name] = default
    p_col, u_col = st.columns(2)
    with p_col:
        picked = select_or_none(
            "Parameter", list(parameters), key=f"{prefix}_r{i}_param",
            help="What the reference measures; defaults to the channel's parameter.",
        )
    with u_col:
        unit = select_or_none(
            "Unit", list(units), key=f"{prefix}_r{i}_unit",
            help="Unit of the reference value; defaults to the channel's unit.",
        )
    ref["parameter_id"] = parameters.get(picked)
    ref["unit_id"] = units.get(unit)
    if mode == BOTTLE:
        ref["laboratory_id"] = pick_id(
            "Supplier / laboratory (optional)",
            {lab["laboratory_id"]: lab["name"] for lab in lookups["laboratories"]},
            key=f"{prefix}_r{i}_lab",
        )
    return ref


def _curve(prefix: str, channels: dict[str, dict], units: dict[str, int]) -> dict | None:
    if not st.checkbox(
        "Curve applied by the instrument", key=f"{prefix}_curve_on",
        help="The correction or transfer curve the instrument reports it applied after this calibration.",
    ):
        return None
    label = st.selectbox(
        "Curve channel", list(channels), key=f"{prefix}_curve_channel",
        help="The channel whose instrument applied the curve.",
    )
    unit = select_or_none(
        "Input unit", list(units), key=f"{prefix}_curve_unit",
        help="Unit of the curve's input: the channel's unit for a correction curve, the raw signal's unit for a transfer curve.",
    )
    top = st.number_input(
        "Highest power", 1, MAX_POWER, key=f"{prefix}_curve_top",
        help="Degree of the polynomial: 1 is a straight line (offset and gain).",
    )
    coefficients = []
    for power in range(int(top) + 1):
        value = st.number_input(
            f"Coefficient of x^{power}", value=None, format="%g", key=f"{prefix}_curve_c{power}",
            help="Leave empty to omit this term. A curve with only an offset reads y = x + offset: "
            "an omitted x^1 term is a gain of 1." if power == 0 else "Leave empty to omit this term.",
        )
        if value is not None:
            coefficients.append({"power": power, "value": value})
    lo_col, hi_col = st.columns(2)
    with lo_col:
        lo = st.number_input(
            "Input span min (optional)", value=None, format="%g", key=f"{prefix}_curve_lo",
            help="Lowest input the curve is valid for.",
        )
    with hi_col:
        hi = st.number_input(
            "Input span max (optional)", value=None, format="%g", key=f"{prefix}_curve_hi",
            help="Highest input the curve is valid for.",
        )
    return {
        "channel_id": channels[label]["channel_id"] if label else None,
        "input_unit_id": units.get(unit) if unit is not None else None,
        "input_min": lo,
        "input_max": hi,
        "coefficients": coefficients,
    }


def render_readings(prefix: str, *, kind_name: str | None, channels: list[dict]) -> None:
    """Draw the Readings section for a Calibration, Cleaning or Validation event."""
    if not takes_readings(kind_name):
        st.session_state.pop(_entry_key(prefix), None)
        return
    st.markdown("**Readings**")
    # Widget state is dropped while a wizard step is off screen; put it back.
    for key, value in st.session_state.get(_saved_key(prefix), {}).items():
        st.session_state.setdefault(key, value)
    if not channels:
        st.info("Readings are recorded per channel: choose a channel or an equipment with channels as the target.")
        st.session_state.pop(_entry_key(prefix), None)
        return

    lookups = {
        "series": api_client.list_analysis_series_lookup(),
        "parameters": api_client.list_parameters_lookup(),
        "units": api_client.list_units_lookup(),
        "laboratories": api_client.list_laboratories_lookup(),
        "sampling_points": api_client.list_sampling_points_lookup(),
        "equipment": api_client.list_equipment_lookup(),
    }
    by_label = {c["tag_name"]: c for c in channels}
    st.session_state.setdefault(f"{prefix}_n", 1)
    n = int(
        st.number_input(
            "Reference points", 0, MAX_POINTS, key=f"{prefix}_n",
            help="How many readings were taken against a reference during this event.",
        )
    )
    rows = []
    for i in range(n):
        with st.container(border=True):
            st.caption(f"Point {i + 1}")
            label = st.selectbox(
                "Channel", list(by_label), key=f"{prefix}_r{i}_channel",
                help="The channel this reading belongs to.",
            )
            channel = by_label[label]
            ref = _reference(prefix, i, channel=channel, lookups=lookups, optional=kind_name == "Cleaning")
            as_found = st.number_input(
                "As found", value=None, format="%g", key=f"{prefix}_r{i}_found",
                help="What the channel read before the intervention, in the channel's unit.",
            )
            as_left = st.number_input(
                "As left (optional)", value=None, format="%g", key=f"{prefix}_r{i}_left",
                help="What the channel read after the intervention, in the channel's unit.",
            )
            r_col, u_col = st.columns(2)
            with r_col:
                raw = st.number_input(
                    "Raw signal (optional)", value=None, format="%g", key=f"{prefix}_r{i}_raw",
                    help="Transducer output in its native unit, e.g. mV.",
                )
            with u_col:
                raw_unit = pick_id(
                    "Raw signal unit",
                    {u["unit_id"]: u["unit"] for u in lookups["units"]},
                    key=f"{prefix}_r{i}_rawunit",
                )
            rows.append(
                {
                    "channel_id": channel["channel_id"], "reference": ref,
                    "as_found_value": as_found, "as_left_value": as_left,
                    "raw_signal": raw, "raw_signal_unit_id": raw_unit,
                }
            )
    curve = None
    if kind_name == "Calibration":
        curve = _curve(prefix, by_label, {u["unit"]: u["unit_id"] for u in lookups["units"]})
    st.session_state[_entry_key(prefix)] = {"readings": rows, "curve": curve}
    st.session_state[_saved_key(prefix)] = {
        k: v
        for k, v in st.session_state.items()
        if isinstance(k, str)
        and (k.startswith(f"{prefix}_r") or k.startswith(f"{prefix}_curve") or k == f"{prefix}_n")
    }


def readings_problems(prefix: str) -> list[str]:
    """What is missing from the entered readings; empty when they can be saved."""
    entry = st.session_state.get(_entry_key(prefix))
    if not entry:
        return []
    problems = []
    for n, row in enumerate(entry["readings"], start=1):
        ref = row["reference"]
        if row["as_found_value"] is None:
            problems.append(f"Point {n}: enter the as-found value.")
        if (row["raw_signal"] is None) != (row["raw_signal_unit_id"] is None):
            problems.append(f"Point {n}: give the raw signal and its unit together.")
        if ref is None:
            continue
        if ref["mode"] == EXISTING:
            if ref.get("observation_id") is None:
                problems.append(f"Point {n}: pick the lab observation.")
        elif ref["mode"] == BOTTLE and not (ref.get("lot") or "").strip():
            problems.append(f"Point {n}: enter the bottle's lot.")
        elif ref["mode"] == METER and ref.get("sampling_point_id") is None:
            problems.append(f"Point {n}: pick the sampling point of the meter value.")
        if ref["mode"] != EXISTING and (
            ref.get("value") is None or ref.get("parameter_id") is None or ref.get("unit_id") is None
        ):
            problems.append(f"Point {n}: give the reference value, parameter and unit.")
    curve = entry["curve"]
    if curve and (curve["input_unit_id"] is None or not curve["coefficients"]):
        problems.append("Curve: give the input unit and at least one coefficient.")
    return problems


def record_body(prefix: str) -> tuple[list[dict], list[dict]]:
    """The readings (each with the reference it is compared against) and curves entered under
    ``prefix``, as the API takes them with their event."""
    entry = st.session_state.get(_entry_key(prefix))
    if not entry:
        return [], []
    readings = []
    for row in entry["readings"]:
        ref = row["reference"]
        body: dict[str, Any] = {
            "channel_id": row["channel_id"],
            "as_found_value": row["as_found_value"],
            "as_left_value": row["as_left_value"],
            "raw_signal": row["raw_signal"],
            "raw_signal_unit_id": row["raw_signal_unit_id"],
        }
        if ref is not None and ref["mode"] == EXISTING:
            body["reference_observation_id"] = ref["observation_id"]
        elif ref is not None:
            reference = {
                k: ref.get(k)
                for k in ("parameter_id", "unit_id", "value", "equipment_id")
                if ref.get(k) is not None
            }
            if ref["mode"] == BOTTLE:
                reference["lot"] = ref["lot"].strip()
                if ref.get("laboratory_id") is not None:
                    reference["laboratory_id"] = ref["laboratory_id"]
                if ref.get("certificate_date") is not None:
                    reference["certificate_date"] = f"{ref['certificate_date'].isoformat()}T00:00:00Z"
            else:
                reference["sampling_point_id"] = ref["sampling_point_id"]
            body["reference"] = reference
        readings.append(body)
    return readings, [entry["curve"]] if entry["curve"] else []
