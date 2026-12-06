"""Official text-to-speech providers, called by the Auto Edit speech service (vietsub/editor/tts.py)."""
from __future__ import annotations

from os import PathLike
from typing import Any, Protocol


class TtsProvider(Protocol):
    """What ``TTSService`` calls on a speech adapter: a voice list and one utterance per call.

    ``synthesize`` writes WAV, MP3 or FLAC to ``output_path`` and returns
    ``{"path", "provider", "voice", "warnings"}``. Adapters that set ``concurrent_safe``
    also offer ``fork(cancel=..., progress=...)`` for the parallel pipeline.
    """

    def voices(self, language: str = "vi") -> list[dict[str, Any]]: ...

    def synthesize(self, text: str, voice: str, output_path: str | PathLike[str]) -> dict[str, Any]: ...
