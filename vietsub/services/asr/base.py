"""What a speech-recognition engine must offer, its errors, and the process boundary it runs behind."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from vietsub.core.providers import ProgressCallback
from vietsub.core.transcript import Transcript


class AsrError(RuntimeError):
    """A user-facing recognition failure; never contains the recognized text."""


class AsrUnavailable(AsrError):
    """The engine, its runtime or its model is missing or cannot start."""


class AsrCancelled(AsrError):
    """The caller cancelled the work."""


class AsrTimeout(AsrError):
    """The engine exceeded its time budget."""


class AsrProvider(Protocol):
    def availability(self) -> dict[str, Any]: ...

    def transcribe(self, audio_path: str, *, language: str | None, cancel: object = None,
                   progress: ProgressCallback | None = None, timeout: float = 6 * 3600) -> Transcript: ...


def check_cancel(cancel: object) -> None:
    """``cancel`` is a ``threading.Event``-like object or a zero-argument callable."""
    if cancel is None:
        return
    is_set = getattr(cancel, "is_set", None)
    probe = is_set if callable(is_set) else cancel
    if callable(probe) and probe():
        raise AsrCancelled("Đã huỷ nhận dạng giọng nói.")


def emit(progress: ProgressCallback | None, **value: Any) -> None:
    if progress is not None:
        progress(value)


def _stop_process_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        taskkill = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "taskkill.exe")
        try:
            subprocess.run(
                [taskkill, "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


def run_process(argv: Sequence[str], *, label: str, cancel: object = None, timeout: float = 3600.0,
                on_tick: Callable[[], None] | None = None, env: Mapping[str, str] | None = None) -> tuple[int, str]:
    """Run ``argv`` without a shell; returns its exit code and the tail of its stderr.

    Cancellation or the timeout ends only this child process. ``on_tick`` runs about five
    times a second while it works, for callers that follow its output file.
    """
    check_cancel(cancel)
    with tempfile.TemporaryFile() as stderr:
        try:
            process = subprocess.Popen(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=stderr,
                                       env=None if env is None else dict(env),
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as error:
            raise AsrUnavailable(f"Không chạy được {label}: {error.strerror or error}") from None
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    code = process.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if on_tick is not None:
                    on_tick()
                check_cancel(cancel)
                if time.monotonic() > deadline:
                    raise AsrTimeout(f"{label} vượt quá thời gian cho phép.")
        finally:
            if process.poll() is None:
                _stop_process_tree(process)
        if on_tick is not None:
            on_tick()
        size = stderr.seek(0, os.SEEK_END)
        stderr.seek(max(0, size - 8000))
        return code, stderr.read().decode("utf-8", "replace")


def last_line(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""
