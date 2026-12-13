"""Streaming normalized waveform peak extractor for instant UI Mini Waveform rendering."""
from __future__ import annotations

import array
import math
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Any

from vietsub.v4.audio._dsp import (
    DEFAULT_SAMPLE_RATE,
    check_cancel,
    ensure_pcm16_wav,
    is_wav_file,
    validate_input_file,
)

DEFAULT_PEAKS_PER_SECOND = 50
MIN_PEAKS_PER_SECOND = 1
MAX_PEAKS_PER_SECOND = 500
_READ_BLOCK_FRAMES = 16_384


@dataclass(frozen=True)
class WaveformPeaks:
    """Normalized ``[0.0..1.0]`` peak envelope of a single audio track."""

    peaks: tuple[float, ...]
    peaks_per_second: int
    duration_ms: int
    sample_rate: int
    channels: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "peaks": list(self.peaks),
            "peaks_per_second": self.peaks_per_second,
            "duration_ms": self.duration_ms,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "count": len(self.peaks),
        }


@dataclass(frozen=True)
class DualWaveformPeaks:
    """Paired normalized peaks for the original source audio and the Vietnamese TTS track."""

    source: WaveformPeaks
    tts: WaveformPeaks | None
    peaks_per_second: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "peaks_per_second": self.peaks_per_second,
            "source": self.source.to_dict(),
            "tts": self.tts.to_dict() if self.tts is not None else None,
        }


def _validate_peaks_per_second(peaks_per_second: int) -> int:
    if isinstance(peaks_per_second, bool) or not MIN_PEAKS_PER_SECOND <= peaks_per_second <= MAX_PEAKS_PER_SECOND:
        raise ValueError(
            f"peaks_per_second must be an integer between {MIN_PEAKS_PER_SECOND} and {MAX_PEAKS_PER_SECOND}."
        )
    return peaks_per_second


def _extract_peaks_from_wav(
    wav_path: Path,
    peaks_per_second: int,
    cancel: Event | None,
) -> WaveformPeaks:
    with wave.open(str(wav_path), "rb") as reader:
        sample_rate = reader.getframerate()
        channels = reader.getnchannels()
        total_frames = reader.getnframes()
        if sample_rate <= 0 or channels <= 0 or total_frames <= 0:
            return WaveformPeaks(
                peaks=(),
                peaks_per_second=peaks_per_second,
                duration_ms=0,
                sample_rate=sample_rate,
                channels=channels,
            )
        duration_sec = total_frames / float(sample_rate)
        num_buckets = max(1, math.ceil(duration_sec * peaks_per_second))
        bucket_max: list[int] = [0] * num_buckets
        frames_per_bucket = sample_rate / float(peaks_per_second)

        frame_cursor = 0
        while frame_cursor < total_frames:
            check_cancel(cancel)
            to_read = min(_READ_BLOCK_FRAMES, total_frames - frame_cursor)
            raw = reader.readframes(to_read)
            pcm = array.array("h")
            pcm.frombytes(raw)
            if sys.byteorder != "little":
                pcm.byteswap()
            actual_frames = len(pcm) // channels
            for local_idx in range(actual_frames):
                bucket = min(num_buckets - 1, int((frame_cursor + local_idx) / frames_per_bucket))
                base = local_idx * channels
                peak = bucket_max[bucket]
                for c_idx in range(channels):
                    mag = abs(pcm[base + c_idx])
                    peak = max(peak, mag)
                bucket_max[bucket] = peak
            frame_cursor += actual_frames

    inv = 1.0 / 32768.0
    normalized = tuple(round(min(1.0, val * inv), 4) for val in bucket_max)
    duration_ms = round(total_frames * 1000.0 / sample_rate)
    return WaveformPeaks(
        peaks=normalized,
        peaks_per_second=peaks_per_second,
        duration_ms=duration_ms,
        sample_rate=sample_rate,
        channels=channels,
    )


class WaveformPeakExtractor:
    """Extracts normalized ``[0.0..1.0]`` waveform peak arrays at 50–100 peaks/sec."""

    def __init__(
        self,
        *,
        default_peaks_per_second: int = DEFAULT_PEAKS_PER_SECOND,
        ffmpeg_path: str | None = None,
    ) -> None:
        self._default_pps = _validate_peaks_per_second(default_peaks_per_second)
        self._ffmpeg_path = ffmpeg_path

    def extract_peaks(
        self,
        audio_path: str,
        *,
        peaks_per_second: int | None = None,
        cancel: Event | None = None,
    ) -> WaveformPeaks:
        """Extract normalized amplitude peaks from a WAV or FFmpeg-decodable media file."""
        check_cancel(cancel)
        pps = _validate_peaks_per_second(
            self._default_pps if peaks_per_second is None else peaks_per_second
        )
        source = validate_input_file(audio_path)
        if is_wav_file(source):
            try:
                with wave.open(str(source), "rb") as reader:
                    if reader.getcomptype() == "NONE" and reader.getsampwidth() == 2:
                        return _extract_peaks_from_wav(source, pps, cancel)
            except wave.Error:
                pass
        with tempfile.TemporaryDirectory(prefix="v4-peaks-") as tmp_dir:
            wav_tmp = Path(tmp_dir) / "decoded.wav"
            ensure_pcm16_wav(
                source,
                wav_tmp,
                sample_rate=DEFAULT_SAMPLE_RATE,
                channels=1,
                ffmpeg_path=self._ffmpeg_path,
                cancel=cancel,
            )
            return _extract_peaks_from_wav(wav_tmp, pps, cancel)

    def extract_dual_tracks(
        self,
        source_audio_path: str,
        tts_audio_path: str | None = None,
        *,
        peaks_per_second: int | None = None,
        cancel: Event | None = None,
    ) -> DualWaveformPeaks:
        """Extract aligned peak arrays for both original source audio and TTS audio."""
        pps = _validate_peaks_per_second(
            self._default_pps if peaks_per_second is None else peaks_per_second
        )
        source_peaks = self.extract_peaks(source_audio_path, peaks_per_second=pps, cancel=cancel)
        tts_peaks = (
            self.extract_peaks(tts_audio_path, peaks_per_second=pps, cancel=cancel)
            if tts_audio_path is not None
            else None
        )
        return DualWaveformPeaks(source=source_peaks, tts=tts_peaks, peaks_per_second=pps)


__all__ = [
    "DEFAULT_PEAKS_PER_SECOND",
    "MAX_PEAKS_PER_SECOND",
    "MIN_PEAKS_PER_SECOND",
    "DualWaveformPeaks",
    "WaveformPeakExtractor",
    "WaveformPeaks",
]
