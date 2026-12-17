"""Largest-Triangle-Three-Buckets (LTTB) downsampling algorithm.

Reduces a time series to at most n_out points while preserving visual shape,
following Steinarsson (2013), "Downsampling Time Series for Visual Representation"
(Handle 1946/15343). No external dependencies required.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math


def _is_valid_value(value) -> bool:
    """Return True if value is a finite numeric reading (not None, NaN, or ±inf)."""
    if value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def lttb_indices(timestamps: list, values: list, n_out: int = 1000) -> list[int]:
    """Return strictly increasing indices selecting at most ``n_out`` points via LTTB.

    Implements Steinarsson (2013, Handle 1946/15343):
    - Preserves endpoints ``0`` and ``n - 1``.
    - Splits interior points ``[1, n - 1)`` into ``n_out - 2`` buckets starting
      from bucket 0 (``int(i * bucket_size) + 1``) and uses the final point as
      the lookahead reference for the last bucket.
    - Ignores ``None`` / NaN values during triangle-area and lookahead-average
      calculations without coercing gaps to ``0.0`` when real readings exist.
    """
    n = len(timestamps)
    if len(values) != n:
        raise ValueError(
            f"timestamps and values must have the same length ({n} != {len(values)})"
        )
    if n <= n_out or n_out < 3:
        return list(range(n))

    ts_num = [_to_numeric(ts) for ts in timestamps]

    # Precompute nearest valid numeric values in either direction so None gaps
    # never bias triangle areas toward 0.0 when numeric data exists.
    prev_valid: list[float | None] = [None] * n
    last_val: float | None = None
    for idx, v in enumerate(values):
        if _is_valid_value(v):
            last_val = float(v)
        prev_valid[idx] = last_val

    next_valid: list[float | None] = [None] * n
    next_val: float | None = None
    for idx in range(n - 1, -1, -1):
        v = values[idx]
        if _is_valid_value(v):
            next_val = float(v)
        next_valid[idx] = next_val

    def _fallback_at(idx: int) -> float:
        if prev_valid[idx] is not None:
            return prev_valid[idx]  # type: ignore[return-value]
        if next_valid[idx] is not None:
            return next_valid[idx]  # type: ignore[return-value]
        return 0.0

    indices: list[int] = [0]
    bucket_size = (n - 2) / (n_out - 2)
    prev_idx = 0

    for i in range(n_out - 2):
        bucket_start = int(i * bucket_size) + 1
        bucket_end = (
            n - 1
            if i == n_out - 3
            else min(int((i + 1) * bucket_size) + 1, n - 1)
        )

        if i < n_out - 3:
            next_start = bucket_end
            next_end = (
                n - 1
                if i + 1 == n_out - 3
                else min(int((i + 2) * bucket_size) + 1, n - 1)
            )
            prev_v = prev_valid[next_start - 1] if next_start > 0 else None
            next_v = next_valid[next_end] if next_end < n else None
            fallback_v = (
                prev_v
                if prev_v is not None
                else (next_v if next_v is not None else _fallback_at(prev_idx))
            )
            avg_ts, avg_v = _bucket_avg(
                ts_num, values, next_start, next_end, fallback_v=fallback_v
            )
        else:
            avg_ts = ts_num[-1]
            avg_v = float(values[-1]) if _is_valid_value(values[-1]) else _fallback_at(n - 1)

        prev_ts_val = ts_num[prev_idx]
        prev_v_val = (
            float(values[prev_idx])
            if _is_valid_value(values[prev_idx])
            else _fallback_at(prev_idx)
        )

        max_area = -1.0
        max_idx: int | None = None
        for j in range(bucket_start, bucket_end):
            v = values[j]
            if not _is_valid_value(v):
                continue
            area = _triangle_area(
                prev_ts_val,
                prev_v_val,
                ts_num[j],
                float(v),
                avg_ts,
                avg_v,
            )
            if area > max_area:
                max_area = area
                max_idx = j

        if max_idx is None:
            # All points in this bucket are gaps; keep bucket_start to represent the gap.
            max_idx = bucket_start

        indices.append(max_idx)
        prev_idx = max_idx

    indices.append(n - 1)
    return indices


def lttb(timestamps: list, values: list, n_out: int = 1000) -> tuple[list, list]:
    """Downsample (timestamps, values) to at most n_out points using LTTB.

    Returns a tuple (timestamps_out, values_out). If len(timestamps) <= n_out,
    the input is returned unchanged. None values are kept as-is (gaps preserved).
    """
    n = len(timestamps)
    if n <= n_out or n_out < 3:
        return timestamps, values
    indices = lttb_indices(timestamps, values, n_out)
    return [timestamps[i] for i in indices], [values[i] for i in indices]


def _to_numeric(ts) -> float:
    """Convert a timestamp (ISO-8601 str, datetime-like, or number) to a float."""
    if isinstance(ts, str):
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return float(dt.timestamp())
        except ValueError:
            pass
    if isinstance(ts, datetime):
        dt = ts if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
        return float(dt.timestamp())
    ts_method = getattr(ts, "timestamp", None)
    if callable(ts_method):
        raw_ts = ts_method()
        if isinstance(raw_ts, (int, float)):
            return float(raw_ts)
    try:
        return float(ts)
    except (TypeError, ValueError):
        return 0.0


def _bucket_avg(
    timestamps: list,
    values: list,
    start: int,
    end: int,
    fallback_v: float = 0.0,
) -> tuple[float, float]:
    """Compute average (timestamp, value) across [start, end), ignoring None values."""
    ts_count = 0
    ts_sum = 0.0
    v_count = 0
    v_sum = 0.0
    for i in range(start, end):
        ts_val = timestamps[i]
        ts_sum += float(ts_val) if isinstance(ts_val, (int, float)) else _to_numeric(ts_val)
        ts_count += 1
        v = values[i]
        if _is_valid_value(v):
            v_sum += float(v)
            v_count += 1
    if ts_count == 0:
        return 0.0, fallback_v
    avg_ts = ts_sum / ts_count
    avg_v = (v_sum / v_count) if v_count > 0 else fallback_v
    return avg_ts, avg_v


def _triangle_area(
    ax: float, ay: float, bx: float, by: float, cx: float, cy: float
) -> float:
    return abs((ax - cx) * (by - ay) - (ax - bx) * (cy - ay)) * 0.5
