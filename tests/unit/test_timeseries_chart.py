"""Unit tests for the reusable vendored uPlot 2D time-series payload builders."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.components import theme
from app.components.timeseries_chart import (
    ESTIMATE_BAND_COLOR,
    build_multipanel_payload,
    build_scalar_timeseries_payload,
    build_timeseries_payload,
    detect_gap_breaks,
    prepare_series_points,
    series_color,
)


def test_series_color_follows_design_palette_and_dashes_from_ninth():
    for i, expected in enumerate(theme.SERIES):
        color, dash = series_color(i)
        assert color == expected
        assert dash is False
    # 9th series wraps palette and switches to dashed stroke
    color8, dash8 = series_color(8)
    assert color8 == theme.SERIES[0]
    assert dash8 is True
    color9, dash9 = series_color(9)
    assert color9 == theme.SERIES[1]
    assert dash9 is True


def test_gap_detection_splits_outages_without_breaking_rate_changes():
    # Regular 60s spacing with one 20-minute outage in the middle
    t0 = 1_700_000_000.0
    ts = [t0 + 60 * i for i in range(10)] + [t0 + 60 * 30 + 60 * i for i in range(10)]
    breaks = detect_gap_breaks(ts)
    assert breaks == {10}

    out_t, out_v, _ = prepare_series_points(ts, [float(i) for i in range(len(ts))], break_gaps=True)
    # One None midpoint inserted between index 9 and index 10
    assert len(out_t) == len(ts) + 1
    assert out_v[10] is None
    assert out_t[10] == pytest.approx((ts[9] + ts[10]) / 2.0)

    # Logging rate change (1 min -> 15 min): NOT an outage because steps on the right are 15 min
    rate_change = [t0 + 60 * i for i in range(10)] + [t0 + 60 * 9 + 900 * (i + 1) for i in range(10)]
    assert detect_gap_breaks(rate_change) == set()


def test_prepare_series_points_sorts_and_normalizes_missing_values():
    t, v, m = prepare_series_points(
        ["2026-05-03T00:00:00Z", "2026-05-01T00:00:00Z", "2026-05-02T00:00:00Z"],
        [3.0, float("nan"), 2.0],
        break_gaps=False,
        markers=[{"note": "c"}, {"note": "a"}, {"note": "b"}],
    )
    assert t == sorted(t)
    assert v == [None, 2.0, 3.0]
    assert [x["note"] for x in m] == ["a", "b", "c"]


def test_build_timeseries_payload_multi_unit_lab_bands_and_hlines():
    payload = build_timeseries_payload(
        [
            {
                "name": "CH-1: Turbidity",
                "kind": "sensor",
                "unit": "NTU",
                "axis_label": "Turbidity (NTU)",
                "timestamps": ["2026-05-01T00:00:00Z", "2026-05-01T01:00:00Z"],
                "values": [4.2, 4.8],
            },
            {
                "name": "CH-2: Flow",
                "kind": "sensor",
                "unit": "m3/h",
                "axis_label": "Flow (m3/h)",
                "timestamps": ["2026-05-01T00:00:00Z", "2026-05-01T01:00:00Z"],
                "values": [120.0, 130.0],
            },
            {
                "name": "LAB-1: TSS",
                "kind": "lab",
                "unit": "NTU",
                "axis_label": "Turbidity (NTU)",
                "timestamps": ["2026-05-01T00:30:00Z"],
                "values": [4.5],
            },
        ],
        bands=[
            {
                "start": datetime(2026, 5, 1, 0, 15, tzinfo=timezone.utc),
                "end": datetime(2026, 5, 1, 0, 45, tzinfo=timezone.utc),
                "color": ESTIMATE_BAND_COLOR,
                "label": "Estimated",
            }
        ],
        hlines=[{"value": 5.0, "label": "limit", "color": theme.CRITICAL}],
        subtitle="test subtitle",
    )

    assert payload["subtitle"] == "test subtitle"
    assert len(payload["panels"]) == 1
    panel = payload["panels"][0]
    assert [ax["scale"] for ax in panel["y_axes"]] == ["y", "y1"]
    assert [ax["side"] for ax in panel["y_axes"]] == ["left", "right"]
    assert panel["y_axes"][0]["label"] == "Turbidity (NTU)"
    assert panel["y_axes"][1]["label"] == "Flow (m3/h)"

    s0, s1, s2 = panel["series"]
    assert s0["color"] == theme.SERIES[0] and s0["dash"] is False and s0["scale"] == "y"
    assert s1["color"] == theme.SERIES[1] and s1["dash"] is False and s1["scale"] == "y1"
    assert s2["color"] == theme.SERIES[2] and s2["kind"] == "lab" and s2["style"] == "scatter"
    assert s2["scale"] == "y"
    assert len(panel["bands"]) == 1
    assert panel["bands"][0]["end"] > panel["bands"][0]["start"]
    assert len(panel["hlines"]) == 1 and panel["hlines"][0]["color"] == theme.CRITICAL
    assert json.dumps(payload)


def test_build_timeseries_payload_empty_data():
    payload = build_timeseries_payload([])
    assert payload["legend"] == []
    assert payload["panels"][0]["series"] == []
    assert payload["panels"][0]["y_axes"][0]["scale"] == "y"
    assert json.dumps(payload)


def test_build_multipanel_payload_deduplicates_shared_legend():
    payload = build_multipanel_payload(
        [
            {
                "y_label": "offset (mg/L)",
                "series": [{"name": "Sensor A", "color": theme.SERIES[0], "timestamps": ["2026-01-01T00:00:00Z"], "values": [-0.5]}],
            },
            {
                "y_label": "gain",
                "series": [{"name": "Sensor A", "color": theme.SERIES[0], "timestamps": ["2026-01-01T00:00:00Z"], "values": [1.02]}],
            },
        ]
    )
    assert len(payload["panels"]) == 2
    assert [item["name"] for item in payload["legend"]] == ["Sensor A"]
    assert json.dumps(payload)


def test_build_scalar_timeseries_payload_sensors_labs_units_and_qc():
    base = datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc)
    sensor_rows = [
        {"timestamp": (base + timedelta(minutes=10 * i)).isoformat(), "value": 10.0 + i, "quality_code": 1 if i < 3 else 3}
        for i in range(5)
    ]
    lab_rows = [
        {"timestamp": (base + timedelta(minutes=25)).isoformat(), "value": 12.5, "quality_code": 1},
        {"timestamp": (base + timedelta(minutes=35)).isoformat(), "value": 14.0, "quality_code": 3},
    ]

    def fake_load(trace):
        kind, _sid = trace
        if kind == "channel":
            return {"parameter": "TSS", "unit": "mg/L", "data": sensor_rows}
        return {"parameter": "Conductivity", "unit": "uS/cm", "data": lab_rows}

    ch_meta = {5: {"equipment_identifier": "EQ5", "parameter_name": "TSS", "unit_name": "mg/L"}}
    s_meta = {1: {"name": "Cond grab", "parameter_name": "Conductivity", "sampling_point_label": "Inlet", "unit_name": "uS/cm"}}

    with patch("app.api_client.list_quality_codes", return_value=[]):
        payload = build_scalar_timeseries_payload(
            [5], ch_meta, [1], s_meta, load=fake_load, overlays=False
        )

    panel = payload["panels"][0]
    assert [ax["label"] for ax in panel["y_axes"]] == ["TSS (mg/L)", "Conductivity (uS/cm)"]
    sensor, lab = panel["series"]
    assert sensor["kind"] == "sensor" and sensor["color"] == theme.SERIES[0]
    assert lab["kind"] == "lab" and lab["color"] == theme.SERIES[1]
    assert lab["style"] == "scatter"
    # Rejected sensor point carries non-color shape + note
    assert sensor["markers"][3]["symbol"] == "square"
    assert sensor["markers"][3]["note"] == "Quality: Rejected"
    # Usable lab diamond vs unusable hollow lab diamond
    assert lab["markers"][0]["symbol"] == "diamond" and lab["markers"][0]["hollow"] is False
    assert lab["markers"][1]["symbol"] == "diamond" and lab["markers"][1]["hollow"] is True
    assert json.dumps(payload)
