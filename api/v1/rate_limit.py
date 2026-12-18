"""Thread-safe in-memory sliding-window rate limiter for auth and setup endpoints.

Dependency-free (no FastAPI/Starlette imports) so it can be unit-tested and
enforced cleanly at endpoint boundaries.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable

from .errors import TooManyRequestsError

DEFAULT_WINDOW_SECONDS = 60.0
DEFAULT_IP_LIMIT = 20
DEFAULT_ACCOUNT_LIMIT = 5
_MAX_TRACKED_KEYS = 10_000


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by IP and account."""

    def __init__(
        self,
        *,
        ip_limit: int = DEFAULT_IP_LIMIT,
        account_limit: int = DEFAULT_ACCOUNT_LIMIT,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self.ip_limit = ip_limit
        self.account_limit = account_limit
        self.window_seconds = window_seconds
        self.enabled = enabled
        self._clock = clock

    def configure(
        self,
        *,
        ip_limit: int | None = None,
        account_limit: int | None = None,
        window_seconds: float | None = None,
        enabled: bool | None = None,
    ) -> None:
        """Update limiter settings at runtime (primarily for tests)."""
        with self._lock:
            if ip_limit is not None:
                self.ip_limit = ip_limit
            if account_limit is not None:
                self.account_limit = account_limit
            if window_seconds is not None:
                self.window_seconds = window_seconds
            if enabled is not None:
                self.enabled = enabled

    def reset(self) -> None:
        """Clear all tracked rate-limit buckets."""
        with self._lock:
            self._buckets.clear()

    def _prune_expired(self, bucket: deque[float], cutoff: float) -> None:
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def _sweep_stale_buckets(self, cutoff: float) -> None:
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._buckets[k]

    def enforce(self, scope: str, *, ip: str | None, account: str | None = None) -> None:
        """Record an attempt and raise ``TooManyRequestsError`` if any limit is exceeded.

        Checks both per-IP and per-account (when ``account`` is non-empty)
        sliding windows atomically under one lock.
        """
        if not self.enabled or not _env_bool("APP_RATE_LIMIT_ENABLED", True):
            return

        now = self._clock()
        window = self.window_seconds
        ip_key = f"ip:{scope}:{(ip or 'unknown').strip() or 'unknown'}"
        acct_norm = (account or "").strip().lower()
        acct_key = f"acct:{scope}:{acct_norm}" if acct_norm else None

        with self._lock:
            # Check both limits before recording so a blocked request does not
            # consume capacity in the other bucket unnecessarily, while still
            # enforcing both keys when allowed.
            cutoff = now - window
            retry_waits: list[int] = []

            for key, limit in (
                (ip_key, self.ip_limit),
                *(([(acct_key, self.account_limit)] if acct_key else [])),
            ):
                bucket = self._buckets.get(key)
                if bucket is not None:
                    self._prune_expired(bucket, cutoff)
                    if not bucket:
                        del self._buckets[key]
                        bucket = None
                if bucket is not None and len(bucket) >= limit:
                    retry_waits.append(max(1, math.ceil(bucket[0] + window - now)))

            if retry_waits:
                wait = max(retry_waits)
                raise TooManyRequestsError(
                    f"Too many {scope.replace('_', ' ')} attempts. Try again in {wait} seconds.",
                    retry_after=wait,
                )

            if len(self._buckets) >= _MAX_TRACKED_KEYS:
                self._sweep_stale_buckets(cutoff)

            self._buckets.setdefault(ip_key, deque()).append(now)
            if acct_key:
                self._buckets.setdefault(acct_key, deque()).append(now)


auth_rate_limiter = SlidingWindowRateLimiter(
    ip_limit=_env_int("APP_AUTH_RATE_LIMIT_IP", DEFAULT_IP_LIMIT),
    account_limit=_env_int("APP_AUTH_RATE_LIMIT_ACCOUNT", DEFAULT_ACCOUNT_LIMIT),
    window_seconds=float(_env_int("APP_AUTH_RATE_LIMIT_WINDOW_SECONDS", int(DEFAULT_WINDOW_SECONDS))),
    enabled=_env_bool("APP_RATE_LIMIT_ENABLED", True),
)
