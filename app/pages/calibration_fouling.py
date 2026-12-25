"""Calibration & Fouling — drift of a channel against its references and cleanings.

Everything shown is read from ``GET /channels/{id}/calibration-history``; fits
are computed on load and labelled "estimated from readings".
"""

from __future__ import annotations

import html
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from open_dateaubase.calibration import analysis, reconstruction
from app.api_client import (
    APIError,
    get_channel_calibration_history,
    get_channel_timeseries,
    list_channels,
    list_equipment_lookup,
    put_channel_reconstructed,
)
from app.auth import get_current_user, org_role
from app.components import calibration_charts as charts
from app.components.moments import span
from app.components.problems import explain
from app.components.echarts_render import render_echarts
from app.components.timeseries_chart import render_timeseries_chart
from app.components.wizard_helpers import render_page_link

_EQUIPMENT_KEY = "calibration_fouling_equipment"
_CHANNEL_KEY = "calibration_fouling_channel"
_SIGNALS = ("As found", "Reconstructed")
_PRESELECT = {
    "calibration_page_equipment_id": _EQUIPMENT_KEY,
    "calibration_page_channel_id": _CHANNEL_KEY,
}


def _preselect(key: str, valid_ids: list[int]) -> None:
    """Move a preselection handed over by another page into its widget, if still valid."""
    page_key = next(k for k, v in _PRESELECT.items() if v == key)
    wanted = st.session_state.pop(page_key, None)
    if wanted is not None and int(wanted) in valid_ids:
        st.session_state[key] = int(wanted)


def _summary_line(
    pairs: list[analysis.Pair],
    adjustments: list[analysis.Adjustment],
    unit: str,
    total_label: str = "total adjustment",
    error_label: str = "error",
) -> str:
    summary = analysis.summarize_errors(pairs)
    if summary.mean is None:
        return "No sensor/reference pairs in this range."
    spread = f" ± {summary.sd:.3g}" if summary.sd is not None else ""
    total = adjustments[-1].total if adjustments else 0.0
    return (
        f"{summary.n} pairs · mean {error_label} {summary.mean:.3g}{spread} {unit} · "
        f"{total_label} {total:+.3g} {unit} over {len(adjustments)} events "
        "(estimated from readings)"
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
    start_iso = datetime.combine(start, time.min, tzinfo=timezone.utc).isoformat()
    end_iso = datetime.combine(end, time.max, tzinfo=timezone.utc).isoformat()
    try:
        recorded = get_channel_timeseries(
            channel_id,
            start=start_iso,
            end=end_iso,
        ).get("data", [])
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    recorded = sorted(
        (r for r in recorded if r.get("value") is not None),
        key=lambda r: reconstruction.parse_timestamp(r["timestamp"]),
    )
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
    render_timeseries_chart(
        charts.reconstruction_payload(recorded, rebuilt, spans, unit),
        height=440,
        key="calfoul_reconstruction",
    )
    include_full_history = st.checkbox(
        "Include full channel history (outside viewed range)",
        value=False,
        key="calibration_fouling_full_history",
        help="When checked, reconstruct and save the channel's entire recorded history "
        "rather than only the date range currently shown above.",
    )
    first_ts = recorded[0]["timestamp"]
    last_ts = recorded[-1]["timestamp"]
    if include_full_history:
        st.caption(
            f"Save scope: **Full channel history** of {tag_name} "
            f"(beyond viewed window {span(start_iso, end_iso)})."
        )
    else:
        st.caption(
            f"Save scope: **{len(rebuilt):,}** reconstructed point(s) in viewed window "
            f"{span(start_iso, end_iso)} (recorded data span: {span(first_ts, last_ts)})."
        )
    if st.button(
        "Save as derived series",
        key="calibration_fouling_save_derived",
        help="Reconstructs and saves the viewed range (or full channel history if checked) "
        "on the server with all calibration adjustments on record undone. The newest saved "
        "series is the current one; saving an identical recipe again changes nothing.",
    ):
        _save_reconstruction(
            channel_id,
            tag_name,
            start_iso=None if include_full_history else start_iso,
            end_iso=None if include_full_history else end_iso,
        )


def _save_reconstruction(
    channel_id: int,
    tag_name: str,
    start_iso: str | None = None,
    end_iso: str | None = None,
) -> None:
    payload: dict[str, str] = {}
    if start_iso is not None:
        payload["start"] = start_iso
    if end_iso is not None:
        payload["end"] = end_iso
    try:
        with st.spinner("Saving derived series…"):
            saved = put_channel_reconstructed(channel_id, payload)
    except APIError as exc:
        st.error(explain(exc, action="saved"))
        return
    left_out = saved.get("left_out", 0)
    left_note = f" {left_out} values outside a curve's range were left out." if left_out else ""
    scope_note = (
        f" ({span(start_iso, end_iso)})"
        if start_iso is not None and end_iso is not None
        else " (full channel history)"
    )
    if saved["status"] == "unchanged":
        st.toast("Derived series is already up to date.")
        st.success(
            f"The derived series of {tag_name} (channel {saved['channel_id']}) is already up "
            f"to date{scope_note}; nothing was written.{left_note}"
        )
    else:
        st.toast(f"Saved {saved['rows_written']} values as derived channel {saved['channel_id']}.")
        st.success(
            f"Saved {saved['rows_written']} values{scope_note} as derived channel "
            f"{saved['channel_id']} of {tag_name}. Find it in Data's provenance panel.{left_note}"
        )


def main() -> None:
    st.title("Calibration & Fouling")
    user = get_current_user()
    if user is not None and org_role() not in ("admin", "member"):
        st.info("Calibration & Fouling is only available to organization members and administrators.")
        st.stop()
    st.caption(
        "Check sensor drift, fouling bias, and signal reconstruction. "
        "To see which sensors have gone longest without a calibration, open Plant or Last Calibrations."
    )
    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        render_page_link("pages/plant.py", label="Plant", icon=":material/factory:")
        render_page_link(
            "pages/sensor_calibrations.py",
            label="Last Calibrations",
            icon=":material/event_available:",
        )

    try:
        equipment = list_equipment_lookup()
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    equipment_ids = [e["equipment_id"] for e in equipment]
    _preselect(_EQUIPMENT_KEY, equipment_ids)
    names = {e["equipment_id"]: e["identifier"] for e in equipment}

    left, right = st.columns(2, gap="medium")
    equipment_id = left.selectbox(
        "Equipment",
        equipment_ids,
        format_func=lambda eid: names.get(eid, str(eid)),
        key=_EQUIPMENT_KEY,
        help="Choose the sensor or instrument whose calibration and fouling history to inspect.",
    )
    if equipment_id is None:
        st.info("No equipment yet.")
        return
    try:
        channels = list_channels(equipment_id=equipment_id)["items"]
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    channel_ids = [c["channel_id"] for c in channels]
    _preselect(_CHANNEL_KEY, channel_ids)
    by_id = {c["channel_id"]: c for c in channels}
    channel_id = right.selectbox(
        "Channel",
        channel_ids,
        format_func=lambda i: by_id[i]["tag_name"],
        key=_CHANNEL_KEY,
        help="Measurement channel on this sensor to analyze.",
    )
    if channel_id is None:
        st.info("This equipment has no channels.")
        return

    c1, c2, c3 = st.columns([2, 2, 1], gap="medium")
    default_range = (date.today() - timedelta(days=730), date.today())
    picked = c1.date_input(
        "Date range",
        value=default_range,
        key="calibration_fouling_range",
        help="Window of calibration, validation, and cleaning events to include.",
    )
    if not isinstance(picked, tuple) or len(picked) != 2:
        st.info("Pick an end date.")
        return
    start, end = picked
    mode_name = c2.radio(
        "Mode",
        list(analysis.MODES),
        horizontal=True,
        help="Sensor drift compares calibrations and validations with their references; "
        "fouling drift compares each cleaning's before and after readings; fouling bias is "
        "as found minus as left (negative: the sensor read low).",
    )
    tolerance = c3.number_input(
        "Tolerance ±", min_value=0.0, value=0.0, help="Display band only; 0 hides it."
    )
    mode = analysis.MODES[mode_name]

    try:
        whole = get_channel_calibration_history(channel_id)
    except APIError as exc:
        st.error(explain(exc, action="loaded"))
        return
    unit_id = whole.get("unit_id")
    unit = whole.get("unit_name") or ""
    segments: list[reconstruction.Segment] = []
    segments_problem = None
    try:
        segments = reconstruction.build_segments(whole["events"], unit_id)
    except ValueError as exc:
        segments_problem = str(exc)

    signal = _SIGNALS[0]
    if mode.reference == "reference":
        available = _SIGNALS if segments_problem is None else _SIGNALS[:1]
        signal = st.radio(
            "Sensor signal",
            available,
            horizontal=True,
            help="Which sensor value is compared with the reference: as the instrument showed "
            "it, or with the adjustments of every calibration undone.",
        )
        if segments_problem is not None:
            st.caption(f"Reconstructed is unavailable: {segments_problem}")
    transform = reconstruction.pair_transform(segments) if signal == "Reconstructed" else None

    window = (
        datetime.combine(start, time.min),
        datetime.combine(end, time.max),
    )
    events = [
        e for e in whole["events"]
        if window[0] <= reconstruction.parse_timestamp(e["start_datetime"]) <= window[1]
    ]
    if not events:
        st.info("No calibration, cleaning or validation events on this channel in this range.")
        if len(segments) > 1:
            _reconstruction_panel(
                channel_id, by_id[channel_id]["tag_name"], segments, start, end, unit
            )
        return

    pairs = analysis.build_pairs(events, mode, transform)
    adjustments = analysis.cumulative_adjustment(events, mode, unit_id)
    summary_text = _summary_line(pairs, adjustments, unit, mode.total_label, mode.error_label)
    st.markdown(
        f'<div class="deau-summary-bar"><strong>{html.escape(mode_name)}</strong> — '
        f"{html.escape(summary_text)}</div>",
        unsafe_allow_html=True,
    )
    if mode.reference == "reference":
        st.caption(
            "Cumulative adjustment sums incremental per-event shifts evaluated at each event's "
            "check-point readings (relative to the previous active curve when no as-left reading "
            "is recorded); when calibration standards vary across slope changes, the sum reflects "
            "check-point deltas."
        )

    tol = tolerance or None
    st.subheader(mode.heading)
    render_timeseries_chart(
        charts.error_over_time_payload(
            pairs, adjustments, unit, tol, mode.error_label, mode.total_label
        ),
        height=520,
        key="calfoul_error",
    )

    st.divider()
    col_a, col_b = st.columns(2, gap="large")
    with col_a:
        st.subheader("Sensor vs reference")
        render_echarts(
            charts.sensor_vs_reference_option(
                pairs, unit, signal, mode.reference_label
            ),
            height=360,
            key="calfoul_scatter",
        )
    with col_b:
        st.subheader("Difference vs reference (Bland-Altman)")
        render_echarts(
            charts.tukey_option(
                pairs, unit, tol, mode.reference_label, mode.error_label
            ),
            height=360,
            key="calfoul_tukey",
        )
        st.caption(
            "Limits of agreement are descriptive when repeated or drifting observations "
            "come from the same sensor (Bland & Altman 2007)."
        )

    st.divider()
    st.subheader("Fouling bias vs days since previous cleaning")
    fouling = analysis.within(analysis.fouling_points(whole["events"]), *window)
    fouling_opt = charts.fouling_option(fouling, analysis.fit_drift_rate(fouling), unit)
    fouling_subtext = (fouling_opt.get("title") or {}).get("subtext")
    if isinstance(fouling_subtext, str) and " +- " in fouling_subtext:
        fouling_opt["title"]["subtext"] = fouling_subtext.replace(" +- ", " ± ")
    render_echarts(
        fouling_opt,
        height=360,
        key="calfoul_fouling",
    )

    st.divider()
    st.subheader("Calibration parameters over time")
    parameter_id = by_id[channel_id].get("parameter_id")
    siblings: dict[int, str] = {}
    if parameter_id is not None:
        siblings = {
            c["channel_id"]: c["tag_name"]
            for c in list_channels(parameter_id=parameter_id)["items"]
            if c["channel_id"] != channel_id
            and c.get("unit_id") == by_id[channel_id].get("unit_id")
            and c.get("produced_by_step_id") is None
        }
    others = st.multiselect(
        "Overlay other sensors",
        list(siblings),
        format_func=lambda cid: siblings.get(cid, str(cid)),
        key="calibration_fouling_overlay",
        help="Other channels measuring the same parameter in the same unit, drawn on the "
        "parameter plot.",
    )
    histories = {
        by_id[channel_id]["tag_name"]: analysis.within(
            analysis.parameter_history(whole["events"], unit_id), *window
        )
    }
    for other in others:
        try:
            other_history = get_channel_calibration_history(other)
        except APIError:
            continue
        histories[siblings[other]] = analysis.within(
            analysis.parameter_history(
                other_history["events"], other_history.get("unit_id", unit_id)
            ),
            *window,
        )
    render_timeseries_chart(
        charts.parameters_payload(histories, unit),
        height=440,
        key="calfoul_parameters",
    )

    if len(segments) > 1:
        st.divider()
        _reconstruction_panel(channel_id, by_id[channel_id]["tag_name"], segments, start, end, unit)


main()
