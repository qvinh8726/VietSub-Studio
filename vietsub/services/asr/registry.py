"""The speech-recognition engines the app knows; each is built only when a job needs it."""
from __future__ import annotations

from vietsub.core.providers import ProviderRegistry, ProviderSpec

from .base import AsrProvider
from .settings import AsrSettings

DEFAULT_PROVIDER = "faster_whisper"
ASR_PROVIDERS: ProviderRegistry[AsrProvider] = ProviderRegistry("ASR")


def _faster_whisper(*, settings: AsrSettings, runtime_python: str | None = None) -> AsrProvider:
    from .faster_whisper import FasterWhisperProvider
    return FasterWhisperProvider(settings=settings, runtime_python=runtime_python)


ASR_PROVIDERS.register(ProviderSpec(DEFAULT_PROVIDER, "faster-whisper (Whisper chạy trên máy)", official=True, local=True,
                                    requires_key=False), _faster_whisper)
