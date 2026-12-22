"""The quality-rewrite preview (F14) and the freshness span shown per stream.

Pure helpers — no Streamlit runtime. ``_quality_preview_count`` reads the folio's
loaded timeseries out of session state, so it is exercised with a stand-in.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from app.pages import explore


def _state(data):
    return SimpleNamespace(session_state={"explore_data": data})


def _payload(*timestamps: str) -> dict:
    return {"data": [{"timestamp": ts, "value": 1.0} for ts in timestamps]}


def test_preview_counts_only_loaded_points_inside_the_window():
    data = {
        (5, "a", "b"): _payload(
            "2026-05-01T00:00:00", "2026-05-02T00:00:00", "2026-05-09T00:00:00",
        ),
        (6, "a", "b"): _payload("2026-05-03T00:00:00"),
    }
    with patch.object(explore, "st", _state(data)):
        n = explore._quality_preview_count(
            [5, 6], "2026-05-01T00:00:00", "2026-05-05T00:00:00"
        )
    assert n == 3  # the 2026-05-09 point is outside the window


def test_preview_ignores_channels_that_are_not_selected():
    data = {(5, "a", "b"): _payload("2026-05-02T00:00:00")}
    with patch.object(explore, "st", _state(data)):
        assert explore._quality_preview_count(
            [99], "2026-05-01T00:00:00", "2026-05-05T00:00:00"
        ) == 0


def test_preview_is_zero_when_the_window_is_unusable():
    data = {(5, "a", "b"): _payload("2026-05-02T00:00:00")}
    with patch.object(explore, "st", _state(data)):
        assert explore._quality_preview_count([5], None, "2026-05-05T00:00:00") == 0
        assert explore._quality_preview_count([5], "2026-05-05T00:00:00", "2026-05-01T00:00:00") == 0


def test_stream_span_reports_first_last_and_freshness_mark():
    stats = {"min_timestamp": "2026-05-01T00:00:00", "max_timestamp": "2026-05-08T00:00:00"}
    first, last, (kind, label) = explore._stream_stats_span(stats)
    assert first == "2026-05-01"
    assert last == "2026-05-08"
    # Old enough to read as stale, and the mark carries a label — never colour alone.
    assert kind == "void" and label == "stale"


def test_stream_span_handles_no_stats():
    first, last, (kind, label) = explore._stream_stats_span(None)
    assert (first, last) == ("—", "—")
    assert kind == "todo" and label == "no data"
