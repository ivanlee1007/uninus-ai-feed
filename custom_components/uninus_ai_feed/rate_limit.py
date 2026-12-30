"""Pure sliding-window rate limiter (no Home Assistant imports — unit-testable).

Guards the two write paths (post_message / request_ai) against runaway loops
from a buggy agent or automation. In-memory by design: a restart resets the
window, which is acceptable for abuse control (the feed itself is durable).
"""
from __future__ import annotations

from collections import deque
from typing import Dict, List


class SlidingWindowLimiter:
    """Per-key sliding-window hit counter.

    ``allow(key, now, limit_per_min)`` records one hit and returns False when
    the key already holds ``limit_per_min`` hits inside the trailing 60-second
    window. ``limit_per_min <= 0`` disables limiting entirely (no recording).
    ``now`` is an injected monotonic timestamp so tests stay deterministic.
    """

    WINDOW_SEC = 60.0

    def __init__(self) -> None:
        self._hits: Dict[str, deque] = {}

    def allow(self, key: str, now: float, limit_per_min: int) -> bool:
        if limit_per_min is None or limit_per_min <= 0:
            return True
        dq = self._hits.get(key)
        if dq is None:
            dq = self._hits[key] = deque()
        cutoff = now - self.WINDOW_SEC
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= limit_per_min:
            return False
        dq.append(now)
        return True

    def retry_after(self, key: str, now: float) -> float:
        """Seconds until the oldest hit leaves the window (0.0 when free)."""
        dq = self._hits.get(key)
        if not dq:
            return 0.0
        cutoff = now - self.WINDOW_SEC
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if not dq:
            return 0.0
        return max(0.0, dq[0] + self.WINDOW_SEC - now)

    def prune(self, now: float) -> int:
        """Drop keys whose window emptied; returns the number removed."""
        cutoff = now - self.WINDOW_SEC
        removed = 0
        for key in list(self._hits):
            dq = self._hits[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                del self._hits[key]
                removed += 1
        return removed

    def keys_snapshot(self) -> List[str]:
        return list(self._hits)