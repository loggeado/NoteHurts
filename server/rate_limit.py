"""Limitador de tasa (sliding window) en memoria para proteger la API 24/7."""

from __future__ import annotations

from collections import defaultdict, deque
import time
from typing import Deque, Dict, Tuple


class SlidingWindowRateLimiter:
    """Evita fuerza bruta y abuso por IP o por usuario sin dependencias externas."""

    def __init__(self, max_requests: int, window_seconds: int, max_keys: int = 20_000) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self.max_keys = max_keys
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._last_gc = time.monotonic()

    def allow(self, key: str) -> Tuple[bool, int]:
        """Retorna (permitido, retry_after_segundos)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        if now - self._last_gc > self.window_seconds or len(self._hits) > self.max_keys:
            self._gc(cutoff)
            self._last_gc = now

        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
            return False, retry_after

        bucket.append(now)
        return True, 0

    def _gc(self, cutoff: float) -> None:
        stale_keys = []
        for key, bucket in self._hits.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                stale_keys.append(key)
        for key in stale_keys:
            del self._hits[key]
