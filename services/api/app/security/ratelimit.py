"""Token-bucket rate limits, in memory.

Every chat turn spends a shared LLM quota, so one caller must not be able to
use it up. In memory is enough for one API process. With N replicas the real
limit is N times higher; a shared store would fix that when it matters.
"""

from __future__ import annotations

import time
from collections.abc import Callable

MAX_KEYS = 10_000


class RateLimit:
    """`burst` requests at once, refilled at `per_minute`."""

    def __init__(
        self, per_minute: float, burst: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._rate, self._burst, self._clock = per_minute / 60, burst, clock
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, at)

    def take(self, key: str) -> float:
        """0 if the request may proceed, else how many seconds to wait."""
        now = self._clock()
        tokens, at = self._buckets.get(key, (self._burst, now))
        tokens = min(self._burst, tokens + (now - at) * self._rate)
        allowed = tokens >= 1
        self._buckets[key] = (tokens - 1 if allowed else tokens, now)
        if len(self._buckets) > MAX_KEYS:
            self._drop_full(now)
        return 0.0 if allowed else (1 - tokens) / self._rate

    def _drop_full(self, now: float) -> None:
        """Forget callers whose bucket has refilled: the same as never seen."""
        self._buckets = {
            key: (tokens, at)
            for key, (tokens, at) in self._buckets.items()
            if tokens + (now - at) * self._rate < self._burst
        }


CHAT_ANONYMOUS = RateLimit(per_minute=10, burst=5)
CHAT_SIGNED_IN = RateLimit(per_minute=20, burst=10)
