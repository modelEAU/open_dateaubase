"""Event numbers above a chart print only where they have room."""

from __future__ import annotations

from app.components.explore_echarts import _qc_symbol, _thin_ref_labels


def _line(day: int, hour: int = 0) -> dict:
    return {"xAxis": f"2026-01-{day:02d}T{hour:02d}:00:00", "label": {"show": True}}


def test_crowded_labels_are_hidden_and_every_line_stays():
    lines = [_line(1), _line(1, 6), _line(15), _line(15, 1), _line(30)]
    series = [{"markLine": {"data": lines}}]
    points = [{"x": "2026-01-01T00:00:00Z"}, {"x": "2026-01-31T00:00:00Z"}]
    _thin_ref_labels(series, [{"points": points}, {"kind": "decor"}])
    assert [line["label"]["show"] for line in lines] == [True, False, True, False, True]
    assert len(series[0]["markLine"]["data"]) == 5


def test_no_lines_is_fine():
    _thin_ref_labels([{}], [])


def test_quality_codes_do_not_share_a_symbol():
    symbols = [_qc_symbol(code, {}) for code in range(1, 7)]
    assert len(set(symbols)) == len(symbols)
