"""FFmpeg CLI loudness (EBU R128 / loudnorm) and audio/video duration prober.

Pure standard library + optional FFmpeg/FFprobe CLI execution using argv lists (never
``shell=True``) and strict symlink/junction refusal via ``vietsub.v4.contracts.common``.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import ContractValidationError

_EBUR128_I_RE = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s*LUFS\b", re.MULTILINE)
_EBUR128_PEAK_RE = re.compile(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?)\s*dBFS\b", re.MULTILINE)

CommandRunner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class MediaMetrics:
    """Measured loudness, true peak and stream durations of a rendered media file."""

    measured_lufs: float | None = None
    true_peak_dbtp: float | None = None
    audio_duration_ms: int | None = None
    video_duration_ms: int | None = None


@runtime_checkable
class MediaProber(Protocol):
    """Injectable probe boundary for measuring rendered media files."""

    def probe(self, media_path: str | os.PathLike[str]) -> MediaMetrics: ...


def _finite_float(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        try:
            val = float(text)
        except ValueError:
            return None
        return val if math.isfinite(val) else None
    return None


def parse_loudnorm_stderr(stderr: str) -> tuple[float | None, float | None]:
    """Extract ``(input_i_lufs, input_tp_dbtp)`` from FFmpeg ``loudnorm=print_format=json`` stderr."""
    end = stderr.rfind("}")
    if end == -1:
        return None, None
    start = stderr.rfind("{", 0, end)
    if start == -1:
        return None, None
    try:
        parsed: object = json.loads(stderr[start : end + 1])
    except ValueError:
        return None, None
    if not isinstance(parsed, dict):
        return None, None
    mapping = cast("dict[str, Any]", parsed)
    lufs = _finite_float(mapping.get("input_i"))
    peak = _finite_float(mapping.get("input_tp"))
    return lufs, peak


def parse_ebur128_stderr(stderr: str) -> tuple[float | None, float | None]:
    """Extract ``(integrated_lufs, true_peak_dbtp)`` from FFmpeg ``ebur128=peak=true`` summary stderr."""
    lufs_matches = _EBUR128_I_RE.findall(stderr)
    peak_matches = _EBUR128_PEAK_RE.findall(stderr)
    lufs = _finite_float(lufs_matches[-1]) if lufs_matches else None
    peak = _finite_float(peak_matches[-1]) if peak_matches else None
    return lufs, peak


def parse_ffprobe_durations(stdout: str) -> tuple[int | None, int | None]:
    """Extract ``(audio_duration_ms, video_duration_ms)`` from ``ffprobe -of json`` output."""
    try:
        raw: object = json.loads(stdout)
    except ValueError:
        return None, None
    if not isinstance(raw, dict):
        return None, None
    payload = cast("dict[str, Any]", raw)
    audio_ms: int | None = None
    video_ms: int | None = None
    raw_streams = payload.get("streams")
    if isinstance(raw_streams, list):
        for item in cast("list[object]", raw_streams):
            if not isinstance(item, dict):
                continue
            stream = cast("dict[str, Any]", item)
            codec_type = stream.get("codec_type")
            dur = _finite_float(stream.get("duration"))
            if dur is None or dur < 0:
                continue
            ms = round(dur * 1000.0)
            if codec_type == "audio" and audio_ms is None:
                audio_ms = ms
            elif codec_type == "video" and video_ms is None:
                video_ms = ms
    raw_format = payload.get("format")
    if isinstance(raw_format, dict):
        fmt_dur = _finite_float(cast("dict[str, Any]", raw_format).get("duration"))
        if fmt_dur is not None and fmt_dur >= 0:
            fmt_ms = round(fmt_dur * 1000.0)
            if video_ms is None and audio_ms is not None:
                video_ms = fmt_ms
    return audio_ms, video_ms


def _default_run(argv: Sequence[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(argv),
        shell=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )


class FfmpegMediaProber:
    """Measure integrated loudness, true peak, and stream durations via FFmpeg/FFprobe CLI."""

    def __init__(
        self,
        *,
        ffmpeg_bin: str | None = None,
        ffprobe_bin: str | None = None,
        timeout_seconds: float = 60.0,
        runner: CommandRunner | None = None,
    ) -> None:
        self._ffmpeg = ffmpeg_bin or shutil.which("ffmpeg") or "ffmpeg"
        self._ffprobe = ffprobe_bin or shutil.which("ffprobe") or "ffprobe"
        self._timeout = float(timeout_seconds)
        self._runner: CommandRunner = runner if runner is not None else _default_run

    def _measure_loudness(self, media_path: str) -> tuple[float | None, float | None]:
        loudnorm_cmd = [
            self._ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            media_path,
            "-af",
            "loudnorm=I=-14:TP=-1.0:LRA=11:print_format=json",
            "-f",
            "null",
            "-",
        ]
        try:
            proc = self._runner(loudnorm_cmd, self._timeout)
        except (OSError, subprocess.SubprocessError):
            return None, None
        lufs, peak = parse_loudnorm_stderr(proc.stderr or "")
        if lufs is not None or peak is not None:
            return lufs, peak
        ebur_cmd = [
            self._ffmpeg,
            "-hide_banner",
            "-i",
            media_path,
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ]
        try:
            ebur_proc = self._runner(ebur_cmd, self._timeout)
        except (OSError, subprocess.SubprocessError):
            return None, None
        return parse_ebur128_stderr(ebur_proc.stderr or "")

    def _measure_durations(self, media_path: str) -> tuple[int | None, int | None]:
        cmd = [
            self._ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,duration:format=duration",
            "-of",
            "json",
            media_path,
        ]
        try:
            proc = self._runner(cmd, self._timeout)
        except (OSError, subprocess.SubprocessError):
            return None, None
        if proc.returncode != 0:
            return None, None
        return parse_ffprobe_durations(proc.stdout or "")

    def probe(self, media_path: str | os.PathLike[str]) -> MediaMetrics:
        target = Path(media_path)
        common.refuse_links(target)
        if not target.is_file():
            raise ContractValidationError("media file does not exist", str(target))
        resolved = str(target.resolve())
        lufs, peak = self._measure_loudness(resolved)
        audio_ms, video_ms = self._measure_durations(resolved)
        return MediaMetrics(
            measured_lufs=lufs,
            true_peak_dbtp=peak,
            audio_duration_ms=audio_ms,
            video_duration_ms=video_ms,
        )


__all__ = [
    "CommandRunner",
    "FfmpegMediaProber",
    "MediaMetrics",
    "MediaProber",
    "parse_ebur128_stderr",
    "parse_ffprobe_durations",
    "parse_loudnorm_stderr",
]
