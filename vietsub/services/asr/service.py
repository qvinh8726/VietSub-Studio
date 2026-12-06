"""Subtitles from the speech of a video: FFmpeg extracts the audio, an ASR engine recognizes it, an SRT is written.

The audio is decoded once by the app's FFmpeg into 16 kHz mono PCM, the input Whisper
models expect, in a temporary folder outside the project (no OneDrive sync of a large
WAV). The SRT is validated and written atomically, so a failed or cancelled run never
leaves a partial file behind.
"""
from __future__ import annotations

import tempfile
import time
import wave
from os import PathLike
from pathlib import Path
from typing import Any

from vietsub.core import srt_utils, transcript
from vietsub.core.providers import ProgressCallback

from . import registry
from .base import (
    AsrError,
    AsrProvider,
    AsrUnavailable,
    check_cancel,
    emit,
    last_line,
    run_process,
)
from .registry import DEFAULT_PROVIDER
from .settings import AsrSettings

SAMPLE_RATE = 16000
MAX_TIMEOUT = 12 * 3600


def extract_audio(ffmpeg: str, source: Path, target: Path, *, cancel: object = None) -> float:
    """Decode the first audio track of ``source`` to 16 kHz mono WAV; returns its duration in seconds."""
    argv = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(source), "-map", "0:a:0",
            "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", "-f", "wav", str(target)]
    code, stderr = run_process(argv, label="FFmpeg", cancel=cancel, timeout=3600)
    if code:
        if "matches no streams" in stderr or "does not contain any stream" in stderr:
            raise AsrError("Video không có track âm thanh để nhận dạng giọng nói.")
        raise AsrError(f"FFmpeg không tách được âm thanh để nhận dạng: {last_line(stderr) or f'mã {code}'}")
    try:
        with wave.open(str(target), "rb") as stream:
            frames, rate = stream.getnframes(), stream.getframerate()
    except (OSError, EOFError, wave.Error):
        raise AsrError("FFmpeg không tạo được file âm thanh hợp lệ để nhận dạng.") from None
    if not frames or not rate:
        raise AsrError("Track âm thanh của video rỗng.")
    return frames / rate


def transcribe_media(media: str | PathLike[str], output_srt: str | PathLike[str], *, ffmpeg: str | None,
                     settings: AsrSettings, runtime_python: str | None = None, language: str | None = None,
                     cancel: object = None, progress: ProgressCallback | None = None,
                     provider: str = DEFAULT_PROVIDER, engine: AsrProvider | None = None) -> dict[str, Any]:
    """Recognize the speech of ``media`` into the SRT ``output_srt``; returns a summary of the run."""
    source, output = Path(media), Path(output_srt)
    if output.suffix.lower() != ".srt":
        raise ValueError("ASR output must use .srt")
    if not source.is_file():
        raise AsrError("Không tìm thấy video nguồn để nhận dạng giọng nói.")
    if not ffmpeg:
        raise AsrUnavailable("Nhận dạng giọng nói cần FFmpeg trong PATH.")
    recognizer = engine or registry.create(provider, settings=settings, runtime_python=runtime_python)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="vietsub-asr-audio-") as directory:
        audio = Path(directory) / "speech.wav"
        emit(progress, stage="asr_audio", percent=0, message="Đang tách âm thanh để nhận dạng giọng nói.")
        duration = extract_audio(ffmpeg, source, audio, cancel=cancel)
        result = recognizer.transcribe(str(audio), language=language or settings.language or None, cancel=cancel,
                                       progress=progress, timeout=min(MAX_TIMEOUT, 1800 + 6 * duration))
    cues = transcript.to_cues(result.segments, duration_ms=round(duration * 1000))
    if not cues:
        raise AsrError("Không nhận dạng được lời thoại nào trong video: video im lặng, chỉ có nhạc, hoặc sai ngôn ngữ.")
    check_cancel(cancel)
    srt_utils.write_srt_atomic(output, [dict(cue) for cue in cues], backup=False)  # pyright: ignore[reportUnknownMemberType]
    emit(progress, stage="asr_done", percent=100,
         message=f"Đã nhận dạng {len(cues)} câu phụ đề (ngôn ngữ {result.language or 'không rõ'}).")
    return {"path": str(output), "cues": len(cues), "language": result.language,
            "language_probability": result.language_probability, "duration": duration, "device": result.device,
            "provider": provider, "model": settings.model, "warnings": list(result.warnings),
            "elapsed": round(time.monotonic() - started, 3)}
