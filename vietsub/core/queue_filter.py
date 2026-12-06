"""Search and filters for the VietSub queue: what a request asks for, and which jobs it keeps.

The queue service applies a filter while it holds the queue lock, so matching has to stay cheap:
folding a text (case and Vietnamese accents) is cached per string.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from functools import lru_cache

#: Job statuses a filter may name.
STATUSES = ("queued", "running", "success", "error", "cancelled")
#: The longest search text a request may send.
MAX_TEXT_LENGTH = 200
#: Job fields the search text is looked for in.
SEARCH_FIELDS = ("project_name", "video_title", "video_id", "source_url")


@lru_cache(maxsize=8192)
def fold(text: str) -> str:
    """text without case or Vietnamese accents, so "tien hiep" finds "Tiên Hiệp"."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(char for char in decomposed if not unicodedata.combining(char)).casefold()


@dataclass(frozen=True)
class QueueFilter:
    """Every search word must appear in a job's searched fields; status and source must be among those named."""

    words: tuple[str, ...] = ()
    statuses: frozenset[str] = field(default_factory=frozenset[str])
    sources: frozenset[str] = field(default_factory=frozenset[str])

    @property
    def active(self) -> bool:
        return bool(self.words or self.statuses or self.sources)

    def matches(self, job: Mapping[str, object], default_source: str = "douyin") -> bool:
        if self.statuses and job.get("status") not in self.statuses:
            return False
        if self.sources and (job.get("source_type") or default_source) not in self.sources:
            return False
        if not self.words:
            return True
        texts = (job.get(name) for name in SEARCH_FIELDS)
        haystack = "\n".join(fold(text) for text in texts if isinstance(text, str) and text)
        return all(word in haystack for word in self.words)


def _choices(raw: str | None, allowed: Collection[str], name: str) -> frozenset[str]:
    values = frozenset(part.strip() for part in (raw or "").split(",") if part.strip())
    unknown = sorted(values.difference(allowed))
    if unknown:
        raise ValueError(f"{name} không hợp lệ: {', '.join(unknown)}.")
    return values


def parse(arguments: Mapping[str, str], sources: Collection[str]) -> QueueFilter:
    """The filter in a request's query: q (search text), status and source (comma-separated).

    Raises ValueError for a search text that is too long or a status or source that does not exist.
    """
    text = (arguments.get("q") or "").strip()
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"q dài tối đa {MAX_TEXT_LENGTH} ký tự.")
    return QueueFilter(tuple(fold(text).split()), _choices(arguments.get("status"), STATUSES, "status"),
                       _choices(arguments.get("source"), sources, "source"))
