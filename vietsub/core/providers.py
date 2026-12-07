"""Which backend does a step: one registry for the source, OCR, ASR, translation, TTS and publish providers.

A provider is an object with a ``spec`` (what the app knows without calling it) and the
methods of its kind's protocol. The app registers its built-in providers when it starts
(vietsub/services/providers.py); a step asks the registry for a provider by id instead of
branching on provider names. Kinds without a protocol here have no caller yet.
"""
from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Protocol, TypeVar, get_args, runtime_checkable

from vietsub.core.ratelimit import RateLimit

ProviderKind = Literal["source", "ocr", "asr", "translation", "tts", "publish"]
PROVIDER_KINDS: tuple[ProviderKind, ...] = get_args(ProviderKind)
ProgressCallback = Callable[[dict[str, Any]], None]
_PROVIDER_ID = re.compile(r"[a-z][a-z0-9_]{0,39}")


@dataclass(frozen=True)
class ProviderSpec:
    """Identity, capabilities, call limits and default settings of one provider."""

    kind: ProviderKind
    id: str
    label: str
    capabilities: frozenset[str] = frozenset()
    rate_limit: RateLimit = field(default_factory=RateLimit)
    defaults: Mapping[str, Any] = field(default_factory=dict[str, Any])

    def __post_init__(self) -> None:
        if self.kind not in PROVIDER_KINDS:
            raise ValueError(f"Unknown provider kind {self.kind!r}")
        if not _PROVIDER_ID.fullmatch(self.id):
            raise ValueError(f"Provider id {self.id!r} must be lower-case letters, digits or '_'")
        if not self.label.strip():
            raise ValueError(f"Provider {self.id!r} needs a label")
        object.__setattr__(self, "capabilities", frozenset(self.capabilities))
        object.__setattr__(self, "defaults", MappingProxyType(dict(self.defaults)))


@runtime_checkable
class Provider(Protocol):
    @property
    def spec(self) -> ProviderSpec: ...


@runtime_checkable
class OcrProvider(Provider, Protocol):
    def recognize(self, video_path: str, *, ocr_lang: str, output_srt: str, crop_coords: Any,
                  use_saved_crop: bool, video_resolution: Any) -> str:
        """Read the hard subtitles of ``video_path`` into ``output_srt``; return the path written."""
        ...


@runtime_checkable
class TranslationProvider(Provider, Protocol):
    def translate_srt(self, srt_path: str, config: Mapping[str, Any], *, output_srt: str, source_lang: str) -> str:
        """Translate the SRT at ``srt_path`` with the job's translation ``config``; return the path written."""
        ...


@runtime_checkable
class ProviderFactory(Provider, Protocol):
    """A provider built for each task (TTS, ASR): the instance carries that task's cancel token, progress and key."""

    def create(self, **options: Any) -> Any: ...


@dataclass(frozen=True)
class Factory:
    """A ``ProviderFactory`` from a spec and the function that builds an instance."""

    spec: ProviderSpec
    build: Callable[..., Any]

    def create(self, **options: Any) -> Any:
        return self.build(**options)


P = TypeVar("P", bound=Provider)


class UnknownProvider(LookupError):
    """No provider of that kind has that id."""


class ProviderRegistry:
    """Providers by kind and id, in registration order. Registered at start-up, read by every job."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._providers: dict[tuple[str, str], Provider] = {}

    def register(self, provider: Provider) -> None:
        spec = provider.spec
        with self._lock:
            if (spec.kind, spec.id) in self._providers:
                raise ValueError(f"The {spec.kind} provider {spec.id!r} is already registered")
            self._providers[(spec.kind, spec.id)] = provider

    def unregister(self, kind: ProviderKind, provider_id: str) -> bool:
        """Remove a registered provider (used when unloading plugins). Returns True if it existed."""
        with self._lock:
            return self._providers.pop((kind, provider_id), None) is not None

    def has(self, kind: ProviderKind, provider_id: str) -> bool:
        with self._lock:
            return (kind, provider_id) in self._providers

    def get(self, kind: ProviderKind, provider_id: str, protocol: type[P]) -> P:
        with self._lock:
            provider = self._providers.get((kind, provider_id))
        if provider is None:
            raise UnknownProvider(f"No {kind} provider {provider_id!r}")
        if not isinstance(provider, protocol):
            raise TypeError(f"The {kind} provider {provider_id!r} does not implement {protocol.__name__}")
        return provider

    def ocr(self, provider_id: str) -> OcrProvider:
        return self.get("ocr", provider_id, OcrProvider)

    def translation(self, provider_id: str) -> TranslationProvider:
        return self.get("translation", provider_id, TranslationProvider)

    def spec(self, kind: ProviderKind, provider_id: str) -> ProviderSpec:
        return self.get(kind, provider_id, Provider).spec

    def specs(self, kind: ProviderKind) -> tuple[ProviderSpec, ...]:
        with self._lock:
            return tuple(provider.spec for (entry_kind, _), provider in self._providers.items() if entry_kind == kind)

    def all_specs(self) -> tuple[ProviderSpec, ...]:
        """Every registered spec across all kinds, in registration order."""
        with self._lock:
            return tuple(provider.spec for provider in self._providers.values())

    def ids(self, kind: ProviderKind) -> tuple[str, ...]:
        return tuple(spec.id for spec in self.specs(kind))
