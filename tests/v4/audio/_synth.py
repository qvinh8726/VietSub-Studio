"""Pure-stdlib synthetic WAV generators for offline v4 audio unit tests."""
from __future__ import annotations

import array
import math
import wave
from collections.abc import Sequence
from pathlib import Path


def write_sine_wav(
    path: Path,
    *,
    duration_ms: int,
    freq_hz: float,
    amplitude: float = 0.5,
    sample_rate: int = 16_000,
    channels: int = 1,
) -> Path:
    """Write a pure sine-wave PCM16 WAV file using stdlib ``wave``."""
    frames = max(1, round(duration_ms * sample_rate / 1000.0))
    pcm = array.array("h")
    two_pi_f = 2.0 * math.pi * freq_hz
    scale = 32767.0 * amplitude
    for idx in range(frames):
        val = round(math.sin(two_pi_f * idx / sample_rate) * scale)
        clamped = max(-32768, min(32767, val))
        for _ in range(channels):
            pcm.append(clamped)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm.tobytes())
    return path


def write_segmented_wav(
    path: Path,
    segments: Sequence[tuple[int, float, float]],
    *,
    sample_rate: int = 16_000,
    channels: int = 1,
) -> Path:
    """Write sequential ``(duration_ms, freq_hz, amplitude)`` tone/silence segments to a WAV."""
    pcm = array.array("h")
    for dur_ms, freq_hz, amplitude in segments:
        frames = max(0, round(dur_ms * sample_rate / 1000.0))
        two_pi_f = 2.0 * math.pi * freq_hz
        scale = 32767.0 * amplitude
        for idx in range(frames):
            val = round(math.sin(two_pi_f * idx / sample_rate) * scale) if freq_hz > 0.0 and amplitude > 0.0 else 0
            clamped = max(-32768, min(32767, val))
            for _ in range(channels):
                pcm.append(clamped)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm.tobytes())
    return path
