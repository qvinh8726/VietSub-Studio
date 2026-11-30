"""Locks by resource group, so steps that need different resources can run side by side.

A step declares what it uses ("gpu" for OCR and NVENC, "cpu" for software encodes,
"network" for downloads and API calls). Groups are always acquired in name order,
which makes a deadlock between two steps impossible.
"""
from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager

DEFAULT_CAPACITY: Mapping[str, int] = {"gpu": 1, "cpu": 1, "network": 4}


class ResourceBusy(TimeoutError):
    """The requested groups did not become free within the timeout."""


class ResourceLocks:
    def __init__(self, capacity: Mapping[str, int] = DEFAULT_CAPACITY) -> None:
        if any(isinstance(size, bool) or not isinstance(size, int) or size < 1 for size in capacity.values()):
            raise ValueError("Every resource group needs a capacity of at least 1")
        self._capacity = dict(capacity)
        self._free = dict(capacity)
        self._changed = threading.Condition()

    def _take(self, group: str, timeout: float | None, cancel: threading.Event | None) -> None:
        waited = 0.0
        with self._changed:
            while self._free[group] == 0:
                if cancel is not None and cancel.is_set():
                    raise ResourceBusy(f"Cancelled while waiting for {group}")
                if timeout is not None and waited >= timeout:
                    raise ResourceBusy(f"{group} is still busy after {timeout} s")
                step = 0.1 if timeout is None else min(0.1, timeout - waited)
                self._changed.wait(step)
                waited += step
            self._free[group] -= 1

    def _give(self, group: str) -> None:
        with self._changed:
            self._free[group] += 1
            self._changed.notify_all()

    @contextmanager
    def hold(self, groups: Iterable[str], *, timeout: float | None = None,
             cancel: threading.Event | None = None) -> Iterator[None]:
        """Hold one slot of each group for the duration of the block."""
        wanted = sorted(set(groups))
        unknown = [group for group in wanted if group not in self._capacity]
        if unknown:
            raise ValueError(f"Unknown resource groups: {unknown}")
        taken: list[str] = []
        try:
            for group in wanted:
                self._take(group, timeout, cancel)
                taken.append(group)
            yield
        finally:
            for group in reversed(taken):
                self._give(group)

    def in_use(self) -> dict[str, int]:
        with self._changed:
            return {group: self._capacity[group] - free for group, free in self._free.items()}
