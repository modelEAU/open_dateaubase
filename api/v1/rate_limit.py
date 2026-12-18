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
    """Thread-safe in-memory sliding-window rate limiter keyed by account.

    Attempts are counted against what they try to open (an account, or the
    install for the setup code), never the caller's address, which a proxy
    hides and an attacker changes at will.
    """

    def __init__(
        self,
        *,
        account_limit: int = DEFAULT_ACCOUNT_LIMIT,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        enabled: bool = True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self.account_limit = account_limit
        self.window_seconds = window_seconds
        self.enabled = enabled
        self._clock = clock

    def configure(
        self,
        *,
        account_limit: int | None = None,
        window_seconds: float | None = None,
        enabled: bool | None = None,
    ) -> None:
        """Update limiter settings at runtime (primarily for tests)."""
        with self._lock:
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

    def _sweep_stale_buckets(self, cutoff: float) -> None:
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._buckets[k]

    def enforce(self, scope: str, account: str) -> None:
        """Record an attempt on ``account`` and raise ``TooManyRequestsError`` past the limit.

        ``account`` is compared case-insensitively, so ``A@x.org`` and
        ``a@x.org`` share one budget.
        """
        if not self.enabled or not _env_bool("APP_RATE_LIMIT_ENABLED", True):
            return

        now = self._clock()
        window = self.window_seconds
        cutoff = now - window
        key = f"{scope}:{account.strip().lower()}"

        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= self.account_limit:
                    wait = max(1, math.ceil(bucket[0] + window - now))
                    raise TooManyRequestsError(
                        f"Too many {scope.replace('_', ' ')} attempts. Try again in {wait} seconds.",
                        retry_after=wait,
                    )

            if len(self._buckets) >= _MAX_TRACKED_KEYS:
                self._sweep_stale_buckets(cutoff)

            self._buckets.setdefault(key, deque()).append(now)


auth_rate_limiter = SlidingWindowRateLimiter(
    account_limit=_env_int("APP_AUTH_RATE_LIMIT_ACCOUNT", DEFAULT_ACCOUNT_LIMIT),
    window_seconds=float(_env_int("APP_AUTH_RATE_LIMIT_WINDOW_SECONDS", int(DEFAULT_WINDOW_SECONDS))),
    enabled=_env_bool("APP_RATE_LIMIT_ENABLED", True),
)
