"""Registries of replaceable engines (speech recognition, speech synthesis, ...).

A provider is declared once, with the facts the rest of the app needs without importing
it: its label, whether it is an official documented service, whether audio stays on this
machine, whether it needs an API key and how many requests it may run at once. The
registry builds a provider only when asked, so optional runtimes and HTTP clients are
never imported at startup.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

_NAME = re.compile(r"^[a-z][a-z0-9_]{1,39}\Z")
MAX_WORKERS = 16

ProgressCallback = Callable[[dict[str, Any]], None]


class CancelToken(Protocol):
    """A ``threading.Event`` or anything else that answers whether the work should stop."""

    def is_set(self) -> bool: ...


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    label: str
    official: bool
    local: bool
    requires_key: bool
    default_workers: int = 1
    max_workers: int = 1
    workers_setting: str = ""

    def __post_init__(self) -> None:
        if not _NAME.match(self.name) or not self.label:
            raise ValueError(f"Invalid provider declaration: {self.name!r}")
        if not 1 <= self.default_workers <= self.max_workers <= MAX_WORKERS:
            raise ValueError(f"Invalid worker bounds for provider {self.name!r}")

    def workers(self, config: Mapping[str, object]) -> int:
        """The value of ``workers_setting`` (1..max_workers); a bad setting is refused, never clamped."""
        if not self.workers_setting:
            return self.default_workers
        value = config.get(self.workers_setting, self.default_workers)
        if type(value) is not int or not 1 <= value <= self.max_workers:
            raise ValueError(f"{self.workers_setting} phải là số nguyên từ 1 đến {self.max_workers}.")
        return value

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "official": self.official, "local": self.local,
                "requires_key": self.requires_key, "max_workers": self.max_workers}


class ProviderRegistry[T]:
    """Providers of one kind, in registration order."""

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._entries: dict[str, tuple[ProviderSpec, Callable[..., T]]] = {}

    def register(self, spec: ProviderSpec, factory: Callable[..., T]) -> None:
        if spec.name in self._entries:
            raise ValueError(f"{self.kind} provider {spec.name!r} is already registered")
        self._entries[spec.name] = (spec, factory)

    def names(self) -> tuple[str, ...]:
        return tuple(self._entries)

    def specs(self) -> tuple[ProviderSpec, ...]:
        return tuple(spec for spec, _ in self._entries.values())

    def spec(self, name: object) -> ProviderSpec:
        if not isinstance(name, str) or name not in self._entries:
            raise ValueError(f"Nhà cung cấp {self.kind} không hợp lệ.")
        return self._entries[name][0]

    def create(self, name: str, /, **options: Any) -> T:
        self.spec(name)
        return self._entries[name][1](**options)

    def describe(self) -> list[dict[str, Any]]:
        return [spec.describe() for spec in self.specs()]
