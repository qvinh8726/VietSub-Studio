"""The speech-recognition engines the app knows; each is built only when a job needs it.

An engine instance belongs to one run (its model and runtime settings), so the registry holds
factories; it uses the app's ``ProviderRegistry`` and ``ProviderSpec`` with kind "asr".
"""
from __future__ import annotations

from typing import Any, cast

from vietsub.core.providers import (
    Factory,
    ProviderFactory,
    ProviderRegistry,
    ProviderSpec,
)

from .base import AsrProvider
from .settings import AsrSettings

DEFAULT_PROVIDER = "faster_whisper"
ASR_PROVIDERS = ProviderRegistry()


def _faster_whisper(*, settings: AsrSettings, runtime_python: str | None = None) -> AsrProvider:
    from .faster_whisper import FasterWhisperProvider
    return FasterWhisperProvider(settings=settings, runtime_python=runtime_python)


ASR_PROVIDERS.register(Factory(ProviderSpec(kind="asr", id=DEFAULT_PROVIDER, label="faster-whisper (Whisper chạy trên máy)",
                                            capabilities=frozenset({"local", "official"})), _faster_whisper))


def create(provider: str, *, settings: AsrSettings, runtime_python: str | None = None) -> AsrProvider:
    factory = ASR_PROVIDERS.get("asr", provider, ProviderFactory)
    return cast(AsrProvider, factory.create(settings=settings, runtime_python=runtime_python))


def describe() -> list[dict[str, Any]]:
    return [{"name": spec.id, "label": spec.label, "official": "official" in spec.capabilities,
             "local": "local" in spec.capabilities, "requires_key": False} for spec in ASR_PROVIDERS.specs("asr")]
