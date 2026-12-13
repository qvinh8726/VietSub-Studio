"""FFmpeg cross-version compatibility helpers shared across v4 audio and visual pipelines.

FFmpeg 7.0 introduced ``-/option <file>`` to load option arguments from a file and
deprecated ``-filter_complex_script``; FFmpeg 9.0 removed ``-filter_complex_script``
completely. This module probes the target FFmpeg binary once per ``(path, mtime_ns)``
and selects ``-/filter_complex`` on FFmpeg 7/8/9+ while preserving automatic fallback
to ``-filter_complex_script`` on older FFmpeg 5/6 installations.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

FILTER_COMPLEX_MODERN_FLAG = "-/filter_complex"
FILTER_COMPLEX_LEGACY_FLAG = "-filter_complex_script"
# Native AAC "fast" coder avoids an infinite loop in FFmpeg 9.1 on near-silent
# speech onsets (FFmpeg issue #25580) while matching v3's ``vietsub.editor.audio``.
AAC_FAST_ARGS: tuple[str, ...] = ("-c:a", "aac", "-aac_coder", "fast")

_FLAG_CACHE: dict[tuple[str, int], str] = {}
_FLAG_LOCK = threading.Lock()


def clear_ffmpeg_compat_cache() -> None:
    """Clear the cached FFmpeg flag detection table (primarily for unit tests)."""
    with _FLAG_LOCK:
        _FLAG_CACHE.clear()


def _resolve_executable(ffmpeg_path: str | None) -> str | None:
    if not ffmpeg_path:
        return None
    raw = os.fspath(ffmpeg_path)
    if os.path.isfile(raw):
        return os.path.abspath(raw)
    return shutil.which(raw)


def _probe_flag(binary: str, flag: str, script_path: Path) -> bool:
    creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    cmd = [
        binary,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=8000:cl=mono:d=0.01",
        flag,
        str(script_path),
        "-map",
        "[a]",
        "-f",
        "null",
        "-",
    ]
    try:
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10.0,
            check=False,
            creationflags=creationflags,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def filter_complex_file_flag(ffmpeg_path: str | None, *, refresh: bool = False) -> str:
    """Return ``'-/filter_complex'`` (FFmpeg 7/8/9+) or ``'-filter_complex_script'`` (<=6)."""
    binary = _resolve_executable(ffmpeg_path)
    if not binary:
        return FILTER_COMPLEX_MODERN_FLAG
    try:
        mtime_ns = os.stat(binary).st_mtime_ns
    except OSError:
        mtime_ns = 0
    cache_key = (binary, mtime_ns)
    with _FLAG_LOCK:
        if not refresh and cache_key in _FLAG_CACHE:
            return _FLAG_CACHE[cache_key]

    detected = FILTER_COMPLEX_MODERN_FLAG
    should_cache = False
    with tempfile.TemporaryDirectory(prefix="vss-ffcompat-") as tmp_dir:
        script_path = Path(tmp_dir) / "probe.ffscript"
        script_path.write_text("[0:a]anull[a]\n", encoding="utf-8")
        if _probe_flag(binary, FILTER_COMPLEX_MODERN_FLAG, script_path):
            detected = FILTER_COMPLEX_MODERN_FLAG
            should_cache = True
        elif _probe_flag(binary, FILTER_COMPLEX_LEGACY_FLAG, script_path):
            detected = FILTER_COMPLEX_LEGACY_FLAG
            should_cache = True

    if should_cache:
        with _FLAG_LOCK:
            _FLAG_CACHE[cache_key] = detected
    return detected


__all__ = [
    "AAC_FAST_ARGS",
    "FILTER_COMPLEX_LEGACY_FLAG",
    "FILTER_COMPLEX_MODERN_FLAG",
    "clear_ffmpeg_compat_cache",
    "filter_complex_file_flag",
]
