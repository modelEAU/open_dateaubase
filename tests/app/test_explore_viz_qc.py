"""Quality codes stay with their readings: in the campaign pages' uPlot charts, and
on the way to the Explore graph, which is sent everything."""

from __future__ import annotations

import zlib
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context

from app.components import explore_data, timeseries_chart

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
        uplot_payload = timeseries_chart.build_scalar_timeseries_payload(
            [5], _CH_META, [], {}
        )

    series = uplot_payload["panels"][0]["series"][0]
    values = series["v"]
    markers = series["markers"]
    # Vendored uPlot receives every reading without LTTB thinning
    assert len(values) == 1200
    assert len(markers) == 1200

    # Mid-bucket ISO spike preserved
    assert values[540] == 888.0

    # Late Rejected points retain Rejected color, distinct square symbol, and label
    for idx in range(900, 1200):
        assert markers[idx]["color"] == explore_data.QUALITY_COLORS[3]
        assert markers[idx]["symbol"] == "square"
        assert markers[idx]["note"] == "Quality: Rejected"

    # Early Accepted point carries Accepted label without cluttering with a non-circle marker
    assert markers[0]["note"] == "Quality: Accepted"
    assert "symbol" not in markers[0]


def test_the_page_sends_every_reading_with_its_quality_code():
    """Nothing is thinned on the way to the graph: a flagged run or a spike that Python
    dropped is one the graph could never show."""
    rows = _make_1200_rows()
    payload = {"channel_id": 5, "parameter": "TSS", "unit": "mg/L", "row_count": len(rows), "data": rows}

    with ExitStack() as stack:
        patch_empty_context(stack)
        for target, answer in (
            (f"{MOD}.list_analysis_series_lookup", []),
            (f"{MOD}.list_deployment_traces_lookup", []),
            (f"{MOD}.get_channel_stats", {}),
            (f"{DATA}.get_channel_timeseries", payload),
        ):
            stack.enter_context(patch(target, return_value=answer))
        feed = stack.enter_context(patch("app.components.workspace.feed"))
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = _CH_META
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 10)
        at.run()

    assert not at.exception
    header, body = next(c.args[1:] for c in feed.call_args_list if c.args[0] == "ch:5")
    raw, n = zlib.decompress(body), header["n"]
    assert n == len(rows)
    t = np.cumsum(np.frombuffer(raw, "<f8", n))
    v = np.frombuffer(raw, "<f4", n, 8 * n)
    q = np.frombuffer(raw, "<u2", n, 12 * n)
    assert t[0] == datetime(2026, 5, 1, tzinfo=timezone.utc).timestamp()
    assert set(np.diff(t)) == {300.0}
    assert v.tolist() == pytest.approx([r["value"] for r in rows])
    assert q.tolist() == [r["quality_code"] for r in rows]
