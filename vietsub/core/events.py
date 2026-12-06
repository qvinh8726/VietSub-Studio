"""A change counter that threads can sleep on, for pushing updates instead of polling."""
from __future__ import annotations

import threading


class ChangeSignal:
    """Publishers ``bump`` the counter; a subscriber waits until it differs from the value it saw.

    Nothing is queued: a subscriber that wakes up reads the current state from wherever
    it lives, so a slow subscriber skips intermediate states instead of falling behind.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._version = 0
        self._closed = False

    @property
    def version(self) -> int:
        with self._changed:
            return self._version

    @property
    def closed(self) -> bool:
        with self._changed:
            return self._closed

    def bump(self) -> int:
        """Record a change and wake every waiting subscriber."""
        with self._changed:
            self._version += 1
            self._changed.notify_all()
            return self._version

    def wait(self, seen: int, timeout: float) -> int:
        """Sleep until the counter differs from ``seen``, the signal closes or ``timeout`` passes."""
        with self._changed:
            if self._version == seen and not self._closed:
                self._changed.wait(max(0.0, timeout))
            return self._version

    def close(self) -> None:
        """Wake everyone for good (shutdown); later waits return at once."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def reopen(self) -> None:
        with self._changed:
            self._closed = False
