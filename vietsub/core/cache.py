"""A small thread-safe cache for values that are costly to recompute and cheap to key."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable


class TtlCache[K: Hashable, V]:
    """Keeps each value for ``ttl_seconds`` and at most ``max_entries`` values.

    A value is computed outside the lock, so a slow computation never blocks other
    keys. Two threads that miss the same key at the same time both compute it; the
    cache is for idempotent work where that is only wasted effort.
    """

    def __init__(self, ttl_seconds: float, *, max_entries: int = 4096,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if ttl_seconds <= 0 or max_entries < 1:
            raise ValueError("ttl_seconds must be positive and max_entries at least 1")
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: dict[K, tuple[float, V]] = {}

    def get_or_compute(self, key: K, compute: Callable[[], V]) -> V:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and entry[0] > now:
                return entry[1]
        value = compute()
        with self._lock:
            self._entries.pop(key, None)          # re-insert so the dict stays ordered by age
            self._entries[key] = (self._clock() + self._ttl, value)
            if len(self._entries) > self._max_entries:
                self._shrink_locked()
        return value

    def _shrink_locked(self) -> None:
        now = self._clock()
        for key in [key for key, (expires, _) in self._entries.items() if expires <= now]:
            del self._entries[key]
        while len(self._entries) > self._max_entries:
            del self._entries[next(iter(self._entries))]      # the oldest remaining entry

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
