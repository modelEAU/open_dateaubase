"""App-level regression tests for Explore viz mode (>1000 rows, LTTB + QC alignment)."""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context

from app.components import explore_data, explore_echarts

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"

_CH_META = {
    5: {
        "channel_id": 5,
        "equipment_id": 5,
        "equipment_identifier": "EQ5",
        "parameter_id": 5,
        "parameter_name": "TSS",
        "unit_name": "mg/L",
        "value_kind_id": 1,
        "sampling_point_label": "Effluent",
        "campaign_name": "Campaign A",
    }
}


def _make_1200_rows() -> list[dict]:
    start = datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)
    rows: list[dict] = []
    for i in range(1200):
        qc = 1 if i < 900 else 3  # Accepted early, Rejected late
        val = 12.0 + (i % 5) * 0.2
        if i == 540:
            val = 888.0  # mid-bucket ISO spike
        rows.append(
            {
                "timestamp": (start + timedelta(minutes=5 * i)).isoformat().replace("+00:00", "Z"),
                "value": val,
                "quality_code": qc,
                "observation_id": 50_000 + i,
            }
        )
    return rows


def test_viz_builder_non_mocked_preserves_late_rejected_styling_and_iso_spike():
    rows = _make_1200_rows()
    payload = {"channel_id": 5, "parameter": "TSS", "unit": "mg/L", "row_count": len(rows), "data": rows}
    fake_state = SimpleNamespace(
        explore_start=date(2026, 5, 1),
        explore_end=date(2026, 5, 10),
        explore_data={},
        explore_annotations={},
        explore_series_annotations={},
        explore_eq_events={},
        explore_ctx_events={},
    )
    qc_rows = [
        {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
        {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
    ]

    with (
        patch.object(explore_data, "st", SimpleNamespace(session_state=fake_state, error=lambda *_: None, warning=lambda *_: None)),
        patch(f"{DATA}.get_channel_timeseries", return_value=payload),
        patch(f"{DATA}._api_list_annotations_for_channel", return_value=[]),
        patch(f"{DATA}.get_equipment_events", return_value=[]),
        patch(f"{DATA}.get_stream_pedigree", return_value={"kind": "sensor", "stream_id": 5, "deployments": []}),
        patch(f"{DATA}.get_context_events", return_value=[]),
        patch("app.api_client.list_quality_codes", return_value=qc_rows),
    ):
        option, smap, _ = explore_echarts.build_scalar_echarts_option(
            [5], _CH_META, "viz", [], {}
        )

    pts = smap[1]["points"]
    markers = option["series"][1]["data"]
    assert len(pts) == explore_data.VIZ_MAX_POINTS == 1000
    assert len(markers) == 1000

    # Mid-bucket ISO spike preserved
    spike_indices = [i for i, p in enumerate(pts) if p["y"] == 888.0]
    assert spike_indices, "mid-bucket ISO spike must be preserved by LTTB"
    assert pts[spike_indices[0]]["obs_id"] == 50_540

    # Late Rejected points retain Rejected color, non-circle symbol, and label
    late_indices = [i for i, p in enumerate(pts) if p["obs_id"] >= 50_900]
    assert len(late_indices) > 10
    for idx in late_indices:
        assert markers[idx]["itemStyle"]["color"] == explore_data.QUALITY_COLORS[3]
        assert markers[idx]["symbol"] != "circle"
        assert markers[idx]["qc_label"] == "Rejected"

    # Early Accepted point retains Accepted styling
    assert markers[0]["itemStyle"]["color"] == explore_data.QUALITY_COLORS[1]
    assert markers[0]["symbol"] == "circle"
    assert markers[0]["qc_label"] == "Accepted"

    # qc-legend rendered without dummy series entries
    assert [s["type"] for s in option["series"]] == ["line", "scatter"]
    assert any(g.get("id") == "qc-legend" for g in option.get("graphic", []))


def test_explore_page_viz_mode_with_1200_rows_runs_cleanly():
    rows = _make_1200_rows()
    payload = {"channel_id": 5, "parameter": "TSS", "unit": "mg/L", "row_count": len(rows), "data": rows}

    with ExitStack() as stack:
        patch_empty_context(stack)
        stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=[]))
        stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=[]))
        stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=payload))
        stack.enter_context(
            patch(
                f"{MOD}.get_channel_stats",
                return_value={
                    "channel_id": 5,
                    "min_timestamp": rows[0]["timestamp"],
                    "max_timestamp": rows[-1]["timestamp"],
                    "row_count": len(rows),
                },
            )
        )
        stack.enter_context(patch(f"{DATA}._api_list_annotations_for_channel", return_value=[]))
        stack.enter_context(patch(f"{DATA}.get_equipment_events", return_value=[]))
        stack.enter_context(
            patch(
                "app.api_client.list_quality_codes",
                return_value=[
                    {"quality_code_id": 1, "name": "Accepted", "is_usable": True},
                    {"quality_code_id": 3, "name": "Rejected", "is_usable": False},
                ],
            )
        )

        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = _CH_META
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 10)
        at.session_state["explore_mode"] = "viz"
        # Select the final downsampled point (index 999 -> obs_id 51199)
        at.session_state["scalar_chart_p1"] = [{"seriesIndex": 1, "dataIndex": [999]}]
        at.run()

    assert not at.exception
    sel_tables = [
        df.value for df in at.dataframe
        if "Observation" in getattr(df.value, "columns", [])
    ]
    assert sel_tables
    recs = sel_tables[0].to_dict("records")
    assert [r["Observation"] for r in recs] == [51_199]
