"""Unit tests for Steinarsson (2013) LTTB downsampling in app.components.lttb."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.components.lttb import lttb, lttb_indices


def _iso_series(
    n: int,
    *,
    fmt: str = "naive",
    spike_idx: int | None = None,
    spike_val: float = 500.0,
    base: float = 10.0,
) -> tuple[list[str], list[float]]:
    start = datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)
    ts: list[str] = []
    vals: list[float] = []
    for i in range(n):
        dt = start + timedelta(minutes=10 * i)
        if fmt == "naive":
            ts.append(dt.replace(tzinfo=None).isoformat())
        elif fmt == "Z":
            ts.append(dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
        elif fmt == "offset":
            ts.append(dt.astimezone(timezone(timedelta(hours=2))).isoformat())
        else:
            raise ValueError(fmt)
        vals.append(spike_val if i == spike_idx else base + (i % 3) * 0.1)
    return ts, vals


def test_passthrough_when_short_or_small_n_out():
    ts = ["2026-05-01T00:00:00", "2026-05-01T00:10:00", "2026-05-01T00:20:00"]
    vals = [1.0, 2.0, 3.0]
    assert lttb_indices(ts, vals, n_out=3) == [0, 1, 2]
    assert lttb_indices(ts, vals, n_out=10) == [0, 1, 2]
    assert lttb(ts, vals, n_out=10) == (ts, vals)
    assert lttb_indices([], [], n_out=5) == []
    assert lttb([], [], n_out=5) == ([], [])
    # n_out < 3 cannot form triangles; returns inputs unchanged
    assert lttb_indices(ts, vals, n_out=2) == [0, 1, 2]
    assert lttb(ts, vals, n_out=2) == (ts, vals)


def test_mismatched_lengths_raise():
    with pytest.raises(ValueError, match="same length"):
        lttb_indices([1, 2, 3], [1.0, 2.0], n_out=3)


@pytest.mark.parametrize("fmt", ["naive", "Z", "offset"])
@pytest.mark.parametrize("spike_idx", [2, 50, 97])
def test_spike_preserved_in_first_middle_and_last_buckets_for_iso_strings(fmt, spike_idx):
    # n=100, n_out=10 -> 8 interior buckets of ~12 points each:
    # bucket 0 covers [1..13), middle covers ~[49..62), last interior covers ~[86..99)
    ts, vals = _iso_series(100, fmt=fmt, spike_idx=spike_idx, spike_val=999.0)
    idx = lttb_indices(ts, vals, n_out=10)

    assert idx[0] == 0
    assert idx[-1] == 99
    assert len(idx) == 10
    assert len(set(idx)) == 10
    assert idx == sorted(idx)
    assert spike_idx in idx

    ts_out, v_out = lttb(ts, vals, n_out=10)
    assert ts_out == [ts[i] for i in idx]
    assert v_out == [vals[i] for i in idx]
    assert 999.0 in v_out


@pytest.mark.parametrize("aware", [False, True])
@pytest.mark.parametrize("spike_idx", [2, 50, 97])
def test_spike_preserved_for_datetime_objects(aware, spike_idx):
    tz = timezone.utc if aware else None
    base_dt = datetime(2026, 6, 1, 0, 0, 0, tzinfo=tz)
    ts = [base_dt + timedelta(minutes=5 * i) for i in range(100)]
    vals = [1000.0 if i == spike_idx else 5.0 for i in range(100)]

    idx = lttb_indices(ts, vals, n_out=10)
    assert idx[0] == 0 and idx[-1] == 99
    assert spike_idx in idx
    assert all(a < b for a, b in zip(idx, idx[1:]))


@pytest.mark.parametrize("spike_idx", [3, 45, 96])
def test_spike_preserved_for_numeric_x_values(spike_idx):
    ts = [float(i * 10) for i in range(100)]
    vals = [250.0 if i == spike_idx else 20.0 for i in range(100)]

    idx = lttb_indices(ts, vals, n_out=12)
    assert len(idx) == 12
    assert idx[0] == 0 and idx[-1] == 99
    assert spike_idx in idx
    assert all(a < b for a, b in zip(idx, idx[1:]))


def test_none_gaps_do_not_bias_toward_zero():
    # Baseline sits at 100.0; bucket 1 has a small spike at 105.0 alongside None.
    # If None were coerced to 0.0, a naive algorithm could treat 0.0 as a 100-unit
    # drop from baseline, or bias the lookahead average toward 0.0 instead of 100.0.
    ts = list(range(30))
    vals: list[float | None] = [100.0] * 30
    vals[0] = None   # leading gap
    vals[2] = None   # gap in first bucket
    vals[4] = 105.0  # genuine spike in first bucket
    vals[10] = None
    vals[11] = None
    vals[12] = None  # all-None bucket (or partial gap)
    vals[16] = 120.0  # genuine spike in middle bucket
    vals[-1] = None  # trailing gap

    idx = lttb_indices(ts, vals, n_out=8)
    assert idx[0] == 0
    assert idx[-1] == 29
    assert len(idx) == 8
    assert all(a < b for a, b in zip(idx, idx[1:]))
    assert 4 in idx
    assert 16 in idx

    ts_out, v_out = lttb(ts, vals, n_out=8)
    # Endpoints retain original None (never coerced to 0.0 in output)
    assert v_out[0] is None
    assert v_out[-1] is None
    assert len(ts_out) == 8


def test_all_none_bucket_and_all_none_series_do_not_raise():
    ts = [f"2026-05-01T{h:02d}:00:00Z" for h in range(24)]
    all_none = [None] * 24
    idx = lttb_indices(ts, all_none, n_out=6)
    assert idx[0] == 0 and idx[-1] == 23
    assert len(idx) == 6
    assert all(a < b for a, b in zip(idx, idx[1:]))

    # Partial all-None middle bucket: bucket still yields a valid index and keeps spike
    partial: list[float | None] = [50.0] * 24
    for k in range(6, 12):
        partial[k] = None
    partial[15] = 90.0
    idx2 = lttb_indices(ts, partial, n_out=6)
    assert 15 in idx2
    _, v_out = lttb(ts, partial, n_out=6)
    assert 90.0 in v_out


def test_inf_values_treated_as_non_finite_gaps_and_spike_preserved():
    ts = list(range(30))
    vals: list[float] = [10.0] * 30
    vals[0] = float("inf")
    vals[3] = float("-inf")
    vals[4] = 150.0  # genuine finite spike in same bucket as -inf
    vals[15] = float("inf")
    vals[16] = 200.0  # genuine finite spike in middle bucket
    vals[-1] = float("-inf")

    idx = lttb_indices(ts, vals, n_out=8)
    assert idx[0] == 0 and idx[-1] == 29
    assert len(idx) == 8
    assert all(a < b for a, b in zip(idx, idx[1:]))
    assert 4 in idx
    assert 16 in idx

    _, v_out = lttb(ts, vals, n_out=8)
    # Original endpoint values preserved in output
    assert v_out[0] == float("inf")
    assert v_out[-1] == float("-inf")
    assert 150.0 in v_out and 200.0 in v_out


def test_mixed_naive_and_z_iso_strings_do_not_shift_timezone():
    from app.components.lttb import _to_numeric

    # Naive ISO string and equivalent Z ISO string must normalize identically to UTC
    assert _to_numeric("2026-05-01T12:00:00") == _to_numeric("2026-05-01T12:00:00Z")
    assert _to_numeric(datetime(2026, 5, 1, 12, 0, 0)) == _to_numeric(
        datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
    )

    # Mixed naive + Z series preserves spike in bucket 1 without timezone jump
    start = datetime(2026, 5, 1, 0, 0, 0, tzinfo=timezone.utc)
    ts = [
        (start + timedelta(minutes=10 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if i % 2 == 0
        else (start + timedelta(minutes=10 * i)).replace(tzinfo=None).isoformat()
        for i in range(60)
    ]
    vals = [500.0 if i == 25 else 10.0 for i in range(60)]

    idx = lttb_indices(ts, vals, n_out=10)
    assert 25 in idx
    assert idx[0] == 0 and idx[-1] == 59
