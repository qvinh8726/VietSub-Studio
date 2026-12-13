"""Injectable provider protocols and adapters for VietSub Studio v4 QC & MCP services.

Pure standard library; wraps either real v4 implementations or deterministic mocks from
``vietsub.v4.mocks.providers`` without coupling to concrete external runtimes.
"""
from __future__ import annotations

import copy
import inspect
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event
from typing import Any, Protocol, cast, runtime_checkable

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    CueV4,
    OcrZone,
    ProjectV4,
    RenderState,
    SubtitleStylePreset,
    VideoMeta,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import GlossaryTerm
from vietsub.v4.interfaces.audio import (
    AudioMixResult,
    IHybridAudioMixer,
    IMultiVoiceTtsEngine,
    ISpeakerDiarizer,
    IVocalIsolator,
    ShortenFn,
    VocalIsolationResult,
)
from vietsub.v4.interfaces.visual import (
    IDynamicMaskBuilder,
    IMultiZoneOcrEngine,
    ISemanticLineBreaker,
    ISubtitleRendererV4,
    MaskPreviewResult,
    ProgressFn,
)
from vietsub.v4.mocks.providers import V4ServiceRegistry

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", flags=re.IGNORECASE)


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format (contract-safe <= 64 chars)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def extract_json_object(raw_text: str, *, field: str = "llm_response") -> dict[str, Any]:
    """Parse a strict JSON object from raw LLM output (accepting fenced JSON blocks)."""
    text = raw_text.strip()
    if not text:
        raise ContractValidationError("empty JSON response", field)
    fence = _FENCE_RE.search(text)
    if fence is not None:
        return common.parse_json_strict(fence.group(1).strip(), field=field)
    if text.startswith("{"):
        return common.parse_json_strict(text, field=field)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        return common.parse_json_strict(text[start : end + 1], field=field)
    raise ContractValidationError("response did not contain a JSON object", field)


@runtime_checkable
class LlmProvider(Protocol):
    """Minimal injectable LLM completion interface for QC repair, casting, and continuity."""

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        """Return raw completion text (typically JSON) for the given system and user prompts."""
        ...


class CallableLlmProvider:
    """Adapter turning a ``(system_prompt, user_prompt) -> str`` function into an ``LlmProvider``."""

    def __init__(self, fn: Callable[[str, str], str]) -> None:
        self._fn = fn

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return self._fn(system_prompt, user_prompt)


class MessagesLlmAdapter:
    """Adapter wrapping v3-style ``call_api(messages: list[dict[str, str]]) -> str`` callables."""

    def __init__(self, call_api: Callable[[list[dict[str, str]]], str]) -> None:
        self._call_api = call_api

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return self._call_api([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ])


@runtime_checkable
class VisualProvider(Protocol):
    """Facade over v4 visual pipeline interfaces (OCR, mask, semantic line break, renderer)."""

    def extract_cues(
        self,
        video_path: str,
        zones: Sequence[OcrZone],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]: ...

    def build_mask_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
    ) -> MaskPreviewResult: ...

    def format_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[CueV4]: ...

    def render_video(
        self,
        project: ProjectV4,
        output_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> RenderState: ...


@runtime_checkable
class AudioProvider(Protocol):
    """Facade over v4 audio pipeline interfaces (diarizer, vocal isolator, TTS, mixer)."""

    def diarize(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]: ...

    def isolate(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> VocalIsolationResult: ...

    def synthesize_cues(
        self,
        cues: Sequence[CueV4],
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
        *,
        shorten_callback: ShortenFn | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]: ...

    def synthesize_single_cue(
        self,
        cue: CueV4,
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
    ) -> CueV4: ...

    def mix_tracks(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        config: AudioConfig,
        output_wav_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AudioMixResult: ...


@dataclass(frozen=True)
class RegistryVisualProvider:
    """``VisualProvider`` backed by frozen v4 visual ABC implementations."""

    ocr_engine: IMultiZoneOcrEngine
    mask_builder: IDynamicMaskBuilder
    line_breaker: ISemanticLineBreaker
    renderer: ISubtitleRendererV4

    @classmethod
    def from_registry(cls, registry: V4ServiceRegistry) -> RegistryVisualProvider:
        return cls(
            ocr_engine=registry.ocr_engine,
            mask_builder=registry.mask_builder,
            line_breaker=registry.line_breaker,
            renderer=registry.renderer,
        )

    def extract_cues(
        self,
        video_path: str,
        zones: Sequence[OcrZone],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        return self.ocr_engine.extract_cues(video_path, zones, cancel=cancel, on_progress=on_progress)

    def build_mask_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
    ) -> MaskPreviewResult:
        return self.mask_builder.build_mask_filtergraph(video_meta, blur_zones, cues)

    def format_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[CueV4]:
        return self.line_breaker.format_cues(cues, style, glossary=glossary)

    def render_video(
        self,
        project: ProjectV4,
        output_path: str,
        *,
        extra_audio_path: str | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> RenderState:
        if extra_audio_path is not None:
            sig = inspect.signature(self.renderer.render_video)
            if "extra_audio_path" in sig.parameters:
                renderer_any: Any = self.renderer
                return cast(
                    "RenderState",
                    renderer_any.render_video(
                        project,
                        output_path,
                        extra_audio_path=extra_audio_path,
                        cancel=cancel,
                        on_progress=on_progress,
                    ),
                )
        return self.renderer.render_video(project, output_path, cancel=cancel, on_progress=on_progress)


@dataclass(frozen=True)
class RegistryAudioProvider:
    """``AudioProvider`` backed by frozen v4 audio ABC implementations."""

    diarizer: ISpeakerDiarizer
    vocal_isolator: IVocalIsolator
    tts_engine: IMultiVoiceTtsEngine
    audio_mixer: IHybridAudioMixer

    @classmethod
    def from_registry(cls, registry: V4ServiceRegistry) -> RegistryAudioProvider:
        return cls(
            diarizer=registry.diarizer,
            vocal_isolator=registry.vocal_isolator,
            tts_engine=registry.tts_engine,
            audio_mixer=registry.audio_mixer,
        )

    def diarize(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        return self.diarizer.diarize(audio_path, cues, cancel=cancel, on_progress=on_progress)

    def isolate(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> VocalIsolationResult:
        return self.vocal_isolator.isolate(audio_path, output_dir, config, cancel=cancel, on_progress=on_progress)

    def synthesize_cues(
        self,
        cues: Sequence[CueV4],
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
        *,
        shorten_callback: ShortenFn | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        return self.tts_engine.synthesize_cues(
            cues,
            voice_cast,
            audio_config,
            output_dir,
            shorten_callback=shorten_callback,
            cancel=cancel,
            on_progress=on_progress,
        )

    def synthesize_single_cue(
        self,
        cue: CueV4,
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
    ) -> CueV4:
        synthesized = self.tts_engine.synthesize_cues([copy.deepcopy(cue)], voice_cast, audio_config, output_dir)
        return synthesized[0] if synthesized else copy.deepcopy(cue)

    def mix_tracks(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        config: AudioConfig,
        output_wav_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AudioMixResult:
        return self.audio_mixer.mix_tracks(
            source_audio_path,
            instrumental_path,
            cues,
            config,
            output_wav_path,
            cancel=cancel,
            on_progress=on_progress,
        )


__all__ = [
    "AudioProvider",
    "CallableLlmProvider",
    "LlmProvider",
    "MessagesLlmAdapter",
    "RegistryAudioProvider",
    "RegistryVisualProvider",
    "VisualProvider",
    "extract_json_object",
    "now_iso",
]
