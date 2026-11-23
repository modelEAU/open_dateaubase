"""Calibration & Fouling — drift of a channel against its references and cleanings.

Everything shown is read from ``GET /channels/{id}/calibration-history``; fits
are computed on load and labelled "estimated from readings".
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st
from streamlit_echarts import st_echarts

from app import calibration_analysis as analysis
from app import calibration_reconstruction as reconstruction
from app.api_client import (
    APIError,
    get_channel_calibration_history,
    get_channel_timeseries,
    list_channels,
    list_equipment_lookup,
    put_channel_reconstructed,
)
from app.components import calibration_charts as charts

_EQUIPMENT_KEY = "calibration_fouling_equipment"
_CHANNEL_KEY = "calibration_fouling_channel"
_SIGNALS = ("As found", "Reconstructed")
_PRESELECT = {
    "calibration_page_equipment_id": _EQUIPMENT_KEY,
    "calibration_page_channel_id": _CHANNEL_KEY,
}


def _history(channel_id: int, start: date, end: date) -> dict:
    return get_channel_calibration_history(
        channel_id,
        start=datetime.combine(start, time.min).isoformat(),
        end=datetime.combine(end, time.max).isoformat(),
    )


def _preselect(key: str, valid_ids: list[int]) -> None:
    """Move a preselection handed over by another page into its widget, if still valid."""
    page_key = next(k for k, v in _PRESELECT.items() if v == key)
    wanted = st.session_state.pop(page_key, None)
    if wanted is not None and int(wanted) in valid_ids:
        st.session_state[key] = int(wanted)


def _summary_line(
    pairs: list[analysis.Pair], adjustments: list[analysis.Adjustment], unit: str
) -> str:
    summary = analysis.summarize_errors(pairs)
    if summary.mean is None:
        return "No sensor/reference pairs in this range."
    spread = f" ± {summary.sd:.3g}" if summary.sd is not None else ""
    total = adjustments[-1].total if adjustments else 0.0
    return (
        f"{summary.n} pairs · mean error {summary.mean:.3g}{spread} {unit} · "
        f"total adjustment {total:+.3g} {unit} over {len(adjustments)} adjustments"
    )


def _reconstruction_panel(
    channel_id: int,
    tag_name: str,
    segments: list[reconstruction.Segment],
    start: date,
    end: date,
    unit: str,
) -> None:
    st.subheader("Recorded vs reconstructed signal")
    st.caption(
        "The signal with the adjustments of every calibration on record undone. "
        "Shaded stretches rest on an adjustment estimated from readings."
    )
    try:
        recorded = get_channel_timeseries(
            channel_id,
            start=datetime.combine(start, time.min).isoformat(),
            end=datetime.combine(end, time.max).isoformat(),
        ).get("data", [])
    except APIError as exc:
        st.error(f"Could not load the signal: {exc.message}")
        return
    recorded = [r for r in recorded if r.get("value") is not None]
    if not recorded:
        st.info("No data for this channel in this range.")
        return
    rebuilt = reconstruction.reconstruct_rows(recorded, segments)
    last = max(reconstruction.parse_timestamp(r["timestamp"]) for r in recorded)
    spans = reconstruction.estimated_spans(segments, last)
    if len(rebuilt) < len(recorded):
        st.caption(
            f"{len(recorded) - len(rebuilt)} recorded values lie outside the range of the "
            "calibration curve in effect and have no reconstruction."
        )
    st_echarts(
        options=charts.reconstruction_option(recorded, rebuilt, spans, unit),
        height="440px",
        key="calfoul_reconstruction",
    )
    if st.button(
        "Save as derived series",
        key="calibration_fouling_save_derived",
        help="Saves the whole signal with every calibration undone, whatever range is shown. "
        "A channel has one such series; saving again replaces it.",
    ):
        _save_reconstruction(channel_id, tag_name)


def _save_reconstruction(channel_id: int, tag_name: str) -> None:
    try:
        history = get_channel_calibration_history(channel_id)
        recorded = [
            r for r in get_channel_timeseries(channel_id).get("data", [])
            if r.get("value") is not None
        ]
        segments = reconstruction.build_segments(history["events"], history.get("unit_id"))
        rebuilt = reconstruction.reconstruct_rows(recorded, segments)
        if not rebuilt:
            st.info("Nothing to save: no signal values fall inside the calibration curves.")
            return
        last = max(reconstruction.parse_timestamp(r["timestamp"]) for r in recorded)
        left_out = len(recorded) - len(rebuilt)
        saved = put_channel_reconstructed(
            channel_id,
            {
                "method_parameters": reconstruction.method_parameters(segments, last, left_out),
                "values": rebuilt,
            },
        )
    except ValueError as exc:
        st.error(f"Cannot reconstruct the signal: {exc}")
        return
    except APIError as exc:
        st.error(f"Could not save the derived series: {exc.message}")
        return
    if saved["status"] == "unchanged":
        st.success(
            f"The derived series of {tag_name} (channel {saved['channel_id']}) is already up to date."
        )
    else:
        st.success(
            f"Saved {saved['rows_written']} values as derived channel {saved['channel_id']} "
            f"of {tag_name}. Find it in Explore's provenance panel."
            + (f" {left_out} values outside a curve's range were left out." if left_out else "")
        )


def main() -> None:
    st.title("Calibration & Fouling")

    try:
        equipment = list_equipment_lookup()
    except APIError as exc:
        st.error(f"Could not load equipment: {exc.message}")
        return
    equipment_ids = [e["equipment_id"] for e in equipment]
    _preselect(_EQUIPMENT_KEY, equipment_ids)
    names = {e["equipment_id"]: e["identifier"] for e in equipment}

    left, right = st.columns(2)
    equipment_id = left.selectbox(
        "Equipment", equipment_ids, format_func=names.get, key=_EQUIPMENT_KEY
    )
    if equipment_id is None:
        st.info("No equipment yet.")
        return
    try:
        channels = list_channels(equipment_id=equipment_id)["items"]
    except APIError as exc:
        st.error(f"Could not load channels: {exc.message}")
        return
    channel_ids = [c["channel_id"] for c in channels]
    _preselect(_CHANNEL_KEY, channel_ids)
    by_id = {c["channel_id"]: c for c in channels}
    channel_id = right.selectbox(
        "Channel", channel_ids, format_func=lambda i: by_id[i]["tag_name"], key=_CHANNEL_KEY
    )
    if channel_id is None:
        st.info("This equipment has no channels.")
        return

    c1, c2, c3 = st.columns([2, 2, 1])
    default_range = (date.today() - timedelta(days=730), date.today())
    picked = c1.date_input("Date range", value=default_range, key="calibration_fouling_range")
    if not isinstance(picked, tuple) or len(picked) != 2:
        st.info("Pick an end date.")
        return
    start, end = picked
    mode_name = c2.radio(
        "Mode",
        list(analysis.MODES),
        horizontal=True,
        help="Sensor drift compares calibrations and validations with their references; "
        "fouling drift compares each cleaning's before and after readings.",
    )
    tolerance = c3.number_input(
        "Tolerance ±", min_value=0.0, value=0.0, help="Display band only; 0 hides it."
    )
    mode = analysis.MODES[mode_name]
    signal = st.radio(
        "Sensor signal",
        _SIGNALS,
        horizontal=True,
        help="Which sensor value is compared with the reference: as the instrument showed "
        "it, or with the adjustments of every calibration undone.",
    )

    try:
        history = _history(channel_id, start, end)
    except APIError as exc:
        st.error(f"Could not load calibration history: {exc.message}")
        return
    unit = history.get("unit_name") or ""
    events = history["events"]
    if not events:
        st.info("No calibration, cleaning or validation events on this channel in this range.")
        return

    try:
        whole = get_channel_calibration_history(channel_id)
        segments = reconstruction.build_segments(whole["events"], whole.get("unit_id"))
    except APIError as exc:
        st.error(f"Could not load calibration history: {exc.message}")
        return
    except ValueError as exc:
        st.error(f"Cannot reconstruct the signal: {exc}")
        segments = []
        signal = _SIGNALS[0]
    transform = reconstruction.pair_transform(segments) if signal == "Reconstructed" else None

    pairs = analysis.build_pairs(events, mode, transform)
    adjustments = analysis.cumulative_adjustment(events, mode)
    st.markdown(f"**{mode_name}** — {_summary_line(pairs, adjustments, unit)}")

    tol = tolerance or None
    st.subheader("Error over time")
    st_echarts(
        options=charts.error_over_time_option(pairs, adjustments, unit, tol),
        height="440px",
        key="calfoul_error",
    )

    col_a, col_b = st.columns(2)
    with col_a:
        st.subheader("Sensor vs reference")
        st_echarts(
            options=charts.sensor_vs_reference_option(pairs, unit, signal),
            height="360px",
            key="calfoul_scatter",
        )
    with col_b:
        st.subheader("Mean-difference (Tukey)")
        st_echarts(
            options=charts.tukey_option(pairs, unit, tol),
            height="360px",
            key="calfoul_tukey",
        )

    st.subheader("Fouling error vs days since previous cleaning")
    fouling = analysis.fouling_points(events)
    st_echarts(
        options=charts.fouling_option(fouling, analysis.fit_drift_rate(fouling), unit),
        height="360px",
        key="calfoul_fouling",
    )

    st.subheader("Calibration parameters over time")
    parameter_id = by_id[channel_id].get("parameter_id")
    siblings: dict[int, str] = {}
    if parameter_id is not None:
        siblings = {
            c["channel_id"]: c["tag_name"]
            for c in list_channels(parameter_id=parameter_id)["items"]
            if c["channel_id"] != channel_id
        }
    others = st.multiselect(
        "Overlay other sensors",
        list(siblings),
        format_func=siblings.get,
        key="calibration_fouling_overlay",
        help="Other channels measuring the same parameter, drawn on the parameter plot.",
    )
    histories = {by_id[channel_id]["tag_name"]: analysis.parameter_history(events)}
    for other in others:
        try:
            other_events = _history(other, start, end)["events"]
        except APIError:
            continue
        histories[siblings[other]] = analysis.parameter_history(other_events)
    st_echarts(
        options=charts.parameters_option(histories, unit),
        height="440px",
        key="calfoul_parameters",
    )

    if segments:
        _reconstruction_panel(channel_id, by_id[channel_id]["tag_name"], segments, start, end, unit)


main()
