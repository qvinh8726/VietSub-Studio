"""The v4 event bus: one envelope for every progress and completion signal.

``GET /api/v4/events`` streams these envelopes as server-sent events; Python code
publishes to a ``V4EventBus``. ``seq`` is strictly increasing, so a client that
reconnects asks for ``after_seq`` and misses nothing still in the ring buffer.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import ContractValidationError

EVENT_TYPES: tuple[str, ...] = (
    "v4.hello", "v4.project.updated", "v4.visual.progress", "v4.visual.completed", "v4.audio.progress",
    "v4.audio.completed", "v4.qc.completed", "v4.render.progress", "v4.render.completed",
    "v4.batch.progress", "v4.batch.completed", "v4.error",
)
MAX_EVENT_HISTORY = 1000
EventCallback = Callable[["V4Event"], None]
_LOG = logging.getLogger(__name__)


@dataclass
class V4Event:
    seq: int
    event_type: str
    project_id: str
    task_id: str = ""
    stage: str = ""
    progress_pct: float = 0.0
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict[str, Any])
    timestamp: str = ""

    def validate(self) -> None:
        common.require_int(self.seq, "seq", min_val=0)
        common.require_choice(self.event_type, "event_type", EVENT_TYPES)
        common.require_str(self.project_id, "project_id", max_len=128)
        common.require_str(self.task_id, "task_id", max_len=128)
        common.require_str(self.stage, "stage", max_len=100)
        common.require_float(self.progress_pct, "progress_pct", min_val=0, max_val=100)
        common.require_str(self.message, "message", max_len=2000, allow_newlines=True)
        common.require_mapping(self.payload, "payload")
        common.require_str(self.timestamp, "timestamp", max_len=64)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> V4Event:
        raw = common.require_mapping(data, "event")
        common.reject_unknown_keys(raw, ("seq", "event_type", "project_id", "task_id", "stage", "progress_pct",
                                         "message", "payload", "timestamp"), "event")
        for key in ("seq", "event_type", "project_id"):
            if key not in raw:
                raise ContractValidationError("missing required field", f"event.{key}")
        progress = raw.get("progress_pct", 0.0)
        value = cls(seq=raw["seq"], event_type=raw["event_type"], project_id=raw["project_id"],
                    task_id=raw.get("task_id", ""), stage=raw.get("stage", ""),
                    progress_pct=float(progress) if type(progress) is int else progress,
                    message=raw.get("message", ""), payload=dict(common.require_mapping(raw.get("payload", {}), "payload")),
                    timestamp=raw.get("timestamp", ""))
        value.validate()
        return value

    def to_sse(self) -> str:
        """One server-sent event; ``id`` lets EventSource resume with ``Last-Event-ID``."""
        body = json.dumps(self.to_dict(), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return f"id: {self.seq}\nevent: {self.event_type}\ndata: {body}\n\n"


class V4EventBus(ABC):
    @abstractmethod
    def publish(self, event_type: str, project_id: str, *, task_id: str = "", stage: str = "",
                progress_pct: float = 0.0, message: str = "", payload: Mapping[str, Any] | None = None) -> V4Event:
        """Record one event and wake every waiting stream."""

    @abstractmethod
    def history(self, after_seq: int = 0, project_id: str | None = None) -> list[V4Event]:
        """Events with ``seq > after_seq`` (of one project when ``project_id`` is given), oldest first."""

    @abstractmethod
    def subscribe(self, callback: EventCallback) -> None: ...

    @abstractmethod
    def unsubscribe(self, callback: EventCallback) -> None: ...


class InMemoryEventBus(V4EventBus):
    """Thread-safe bus with a bounded ring buffer; streams sleep on a condition, not on a timer."""

    def __init__(self, capacity: int = MAX_EVENT_HISTORY) -> None:
        self._condition = threading.Condition()
        self._events: deque[V4Event] = deque(maxlen=capacity)
        self._subscribers: list[EventCallback] = []
        self._seq = 0
        self._closed = False

    @property
    def last_seq(self) -> int:
        with self._condition:
            return self._seq

    @property
    def closed(self) -> bool:
        with self._condition:
            return self._closed

    def publish(self, event_type: str, project_id: str, *, task_id: str = "", stage: str = "",
                progress_pct: float = 0.0, message: str = "", payload: Mapping[str, Any] | None = None) -> V4Event:
        with self._condition:
            event = V4Event(seq=self._seq + 1, event_type=event_type, project_id=project_id, task_id=task_id,
                            stage=stage, progress_pct=float(progress_pct), message=message,
                            payload=dict(payload or {}),
                            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
            event.validate()
            self._seq = event.seq
            self._events.append(event)
            subscribers = list(self._subscribers)
            self._condition.notify_all()
        for callback in subscribers:
            try:
                callback(event)
            except Exception:  # noqa: BLE001 — a broken listener must not stop the publisher
                _LOG.exception("v4 event subscriber failed")
        return event

    def history(self, after_seq: int = 0, project_id: str | None = None) -> list[V4Event]:
        with self._condition:
            return [event for event in self._events
                    if event.seq > after_seq and (project_id is None or event.project_id == project_id)]

    def wait_for(self, after_seq: int, timeout: float) -> int:
        """Sleep until an event newer than ``after_seq`` exists, the bus closes or ``timeout`` passes."""
        with self._condition:
            if self._seq <= after_seq and not self._closed:
                self._condition.wait(max(0.0, timeout))
            return self._seq

    def subscribe(self, callback: EventCallback) -> None:
        with self._condition:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: EventCallback) -> None:
        with self._condition:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()
