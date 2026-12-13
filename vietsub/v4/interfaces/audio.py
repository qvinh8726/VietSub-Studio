"""Frozen audio & multi-voice TTS interfaces owned for implementation by ``agent2-audio``."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from threading import Event

from vietsub.v4.contracts.project import AudioConfig, CueV4, VoiceCastEntry
from vietsub.v4.interfaces.visual import ProgressFn

ShortenFn = Callable[[CueV4, float], str]


@dataclass(frozen=True)
class VocalIsolationResult:
    """Separated stems written by an ``IVocalIsolator`` implementation."""

    vocals_path: str
    instrumental_path: str
    model_name: str
    duration_ms: int


@dataclass(frozen=True)
class AudioMixResult:
    """Loudness-normalized master audio output produced by ``IHybridAudioMixer``."""

    output_path: str
    measured_lufs: float
    peak_dbfs: float
    duration_ms: int


class ISpeakerDiarizer(ABC):
    """Assigns stable ``speaker_id`` tags (e.g. ``SPK_01``) to cues from source audio."""

    @abstractmethod
    def diarize(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        """Return updated cues with ``speaker_id`` populated."""


class IVocalIsolator(ABC):
    """Separates vocals and instrumental stems using the configured separation model."""

    @abstractmethod
    def isolate(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> VocalIsolationResult:
        """Separate ``audio_path`` into vocals and instrumental WAV stems inside ``output_dir``."""


class IMultiVoiceTtsEngine(ABC):
    """Synthesizes multi-speaker cues onto non-overlapping lanes within ``max_tts_speed``."""

    @abstractmethod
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
        """Synthesize cues, update ``cue.tts``, and call ``shorten_callback`` if speed exceeds ``max_tts_speed``."""


class IHybridAudioMixer(ABC):
    """Mixes original/instrumental bed with multi-lane TTS using hybrid gating, ducking and LUFS normalization."""

    @abstractmethod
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
        """Mix all tracks and normalize integrated loudness toward ``config.target_lufs``."""


__all__ = [
    "AudioMixResult",
    "IHybridAudioMixer",
    "IMultiVoiceTtsEngine",
    "ISpeakerDiarizer",
    "IVocalIsolator",
    "ShortenFn",
    "VocalIsolationResult",
]
