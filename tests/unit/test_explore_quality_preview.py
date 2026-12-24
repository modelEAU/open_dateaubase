"""The count shown before a quality rewrite (F14) and the freshness span per stream."""

from __future__ import annotations

import numpy as np

from app.components.explore_data import Points
from app.pages import explore


def _count(a: float, b: float) -> int:
    t = np.array([10.0, 20.0, 30.0])
    points = Points(t, t, np.ones(3, int), t.astype(int).tolist(), "mg/L")
    return len(points.t[points.between(a, b)])


def test_preview_counts_only_loaded_points_inside_the_window():
    assert _count(5, 25) == 2
    assert _count(10, 30) == 3, "both ends are included, as in the API"


def test_preview_is_zero_when_the_window_is_empty_or_backwards():
    assert _count(11, 19) == 0
    assert _count(30, 10) == 0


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
