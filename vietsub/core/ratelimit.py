"""How hard one job may call a remote API: requests in flight, requests per minute, a shared pause.

The translation workers of one job share a RequestGate and hold one of its slots for the
duration of each HTTP request. When the API answers "slow down" (HTTP 429 or 503), the
worker that got the answer calls ``back_off``: no worker starts a request until the pause
is over, and fewer requests run at once for the rest of the job.
"""
from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass

#: The most requests one job may have in flight against one provider.
MAX_CONCURRENCY = 16

#: How often a waiting request checks whether its job was cancelled.
POLL_SECONDS = 0.25


@dataclass(frozen=True)
class RateLimit:
    """Call limits of a provider for one job: requests in flight, and request starts per minute (0: none)."""

    max_concurrency: int = 1
    requests_per_minute: float = 0.0

    def __post_init__(self) -> None:
        concurrency: object = self.max_concurrency
        if type(concurrency) is not int or not 1 <= concurrency <= MAX_CONCURRENCY:
            raise ValueError(f"max_concurrency must be an integer from 1 to {MAX_CONCURRENCY}")
        rate: object = self.requests_per_minute
        if type(rate) not in (int, float) or not math.isfinite(self.requests_per_minute) or self.requests_per_minute < 0:
            raise ValueError("requests_per_minute must be a finite number, 0 or more")


class RequestGate:
    """Admits the requests of one job to one provider, within its RateLimit."""

    def __init__(self, limit: RateLimit) -> None:
        self._concurrency = limit.max_concurrency
        self._interval = 60.0 / limit.requests_per_minute if limit.requests_per_minute else 0.0
        self._in_flight = 0
        self._next_start = -math.inf
        self._resume_at = -math.inf
        self._changed = threading.Condition()

    @property
    def concurrency(self) -> int:
        """Requests allowed in flight now; ``back_off`` lowers it."""
        with self._changed:
            return self._concurrency

    @contextmanager
    def slot(self, check_cancel: Callable[[], None]) -> Generator[None, None, None]:
        """Hold one request slot for the block. ``check_cancel`` runs while waiting; what it raises ends the wait."""
        self._acquire(check_cancel)
        try:
            yield
        finally:
            with self._changed:
                self._in_flight -= 1
                self._changed.notify_all()

    def back_off(self, seconds: float) -> None:
        """The API asked to slow down: start no request for ``seconds``, and halve the requests in flight."""
        with self._changed:
            self._resume_at = max(self._resume_at, time.monotonic() + max(0.0, seconds))
            self._concurrency = max(1, self._concurrency // 2)
            self._changed.notify_all()

    def _acquire(self, check_cancel: Callable[[], None]) -> None:
        while True:
            check_cancel()
            with self._changed:
                now = time.monotonic()
                wait = POLL_SECONDS if self._in_flight >= self._concurrency else max(
                    self._resume_at - now, self._next_start - now)
                if wait <= 0:
                    self._in_flight += 1
                    self._next_start = now + self._interval
                    return
                self._changed.wait(min(wait, POLL_SECONDS))
