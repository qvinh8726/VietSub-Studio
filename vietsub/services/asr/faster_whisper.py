"""Local speech recognition with faster-whisper (Whisper on CTranslate2), in the optional Python runtime.

The model runs in a separate process of the runtime chosen for Auto Edit (the one that
also serves Edge TTS and audio separation), so the app never imports CTranslate2, PyAV or a
model. Install it there with ``python -m pip install faster-whisper``. A model name such as
``small`` or ``large-v3`` is downloaded by faster-whisper the first time it is used, into
the Hugging Face cache or the model folder of the settings; a folder path uses a model that
is already on disk. With ``device="auto"``, a GPU whose CUDA libraries are missing falls back
to the CPU instead of failing the job. The worker reads the 16 kHz WAV the app's FFmpeg
decoded, so faster-whisper's own PyAV decoder (whose options change between PyAV releases)
is never used. Segments stream back through a JSON-lines file, which gives real progress.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

from vietsub.core.providers import ProgressCallback
from vietsub.core.transcript import Segment, Transcript

from .base import AsrError, AsrUnavailable, emit, last_line, run_process
from .settings import INSTALL_COMMAND, AsrSettings

PROVIDER = "faster_whisper"
LABEL = "faster-whisper"
MAX_SEGMENTS = 100_000
MAX_LINE_BYTES = 64 * 1024
_CHECK = "import importlib.util,json; print(json.dumps({'installed': importlib.util.find_spec('faster_whisper') is not None}))"
_WORKER = r'''
import json, sys
from pathlib import Path
config = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
stream = open(sys.argv[2], "w", encoding="utf-8")
def emit(**value):
    stream.write(json.dumps(value, ensure_ascii=False) + "\n")
    stream.flush()
def gpu_error(error):
    text = str(error).lower()
    return any(word in text for word in ("cuda", "cublas", "cudnn", "nvrtc", "gpu"))
def load_audio(path):
    import wave
    import numpy
    with wave.open(path, "rb") as source:
        frames = source.readframes(source.getnframes())
    return numpy.frombuffer(frames, dtype="<i2").astype(numpy.float32) / 32768.0
def run(device, compute_type, audio):
    from faster_whisper import WhisperModel
    emit(type="loading", device=device)
    model = WhisperModel(config["model"], device=device, compute_type=compute_type,
                         download_root=config["download_root"] or None, local_files_only=config["local_files_only"])
    segments, info = model.transcribe(audio, language=config["language"] or None,
                                      beam_size=config["beam_size"], vad_filter=config["vad_filter"],
                                      condition_on_previous_text=False)
    emit(type="info", language=info.language, probability=info.language_probability, duration=info.duration,
         device=device)
    for segment in segments:
        emit(type="segment", start=segment.start, end=segment.end, text=segment.text)
try:
    audio = load_audio(config["audio"])
    try:
        run(config["device"], config["compute_type"], audio)
    except Exception as error:
        if config["device"] != "auto" or not gpu_error(error):
            raise
        emit(type="restart", message=str(error)[:300])
        run("cpu", "int8", audio)
    emit(type="done")
except BaseException as error:
    emit(type="error", kind=type(error).__name__, message=str(error)[:500])
    raise SystemExit(3)
finally:
    stream.close()
'''


def interpreter(runtime_python: str | None) -> str:
    if runtime_python:
        return runtime_python
    if getattr(sys, "frozen", False):
        raise AsrUnavailable("Bản EXE cần một Python runtime ngoài có faster-whisper: chọn python.exe trong "
                             f"Runtime của Auto Edit, rồi chạy {INSTALL_COMMAND} trong runtime đó.")
    return sys.executable


def _environment() -> dict[str, str]:
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
            "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class _Events:
    """Follows the worker's JSON-lines file and turns its events into a transcript and progress."""

    def __init__(self, path: Path, progress: ProgressCallback | None) -> None:
        self.path, self.progress = path, progress
        self.offset = 0
        self.segments: list[Segment] = []
        self.language, self.probability, self.duration, self.device = "", None, None, ""
        self.warnings: list[str] = []
        self.error: dict[str, str] | None = None
        self.done = False
        self._percent = -1

    def read(self) -> None:
        with self.path.open("rb") as stream:
            stream.seek(self.offset)
            data = stream.read()
        end = data.rfind(b"\n") + 1
        self.offset += end
        for line in data[:end].splitlines():
            if len(line) <= MAX_LINE_BYTES:
                try:
                    event: object = json.loads(line.decode("utf-8"))
                except (UnicodeError, ValueError):
                    continue
                if isinstance(event, dict):
                    self._handle(cast(dict[str, object], event))

    def _handle(self, event: dict[str, object]) -> None:
        kind = event.get("type")
        if kind == "loading":
            emit(self.progress, stage="asr_model", message="Đang nạp model Whisper (lần đầu có thể phải tải về).")
        elif kind == "info":
            language, self.probability, self.duration = event.get("language"), _number(event.get("probability")), _number(event.get("duration"))
            self.language = language if isinstance(language, str) else ""
            device = event.get("device")
            self.device = device if isinstance(device, str) else ""
            emit(self.progress, stage="asr", percent=0, message=f"Đang nhận dạng giọng nói ({self.language or '?'}).")
        elif kind == "segment" and len(self.segments) < MAX_SEGMENTS:
            start, end, text = _number(event.get("start")), _number(event.get("end")), event.get("text")
            if start is not None and end is not None and isinstance(text, str):
                self.segments.append(Segment(start, end, text[:2000]))
                self._report(end)
        elif kind == "restart":
            self.segments.clear()
            self.warnings.append("GPU không dùng được cho faster-whisper; đã nhận dạng lại bằng CPU.")
            emit(self.progress, stage="asr", percent=0, level="warning", message=self.warnings[-1])
        elif kind == "error":
            self.error = {key: str(event.get(key) or "")[:500] for key in ("kind", "message")}
        elif kind == "done":
            self.done = True

    def _report(self, end: float) -> None:
        if not self.duration or self.duration <= 0:
            return
        percent = min(99, int(end * 100 / self.duration))
        if percent > self._percent:
            self._percent = percent
            emit(self.progress, stage="asr", percent=percent,
                 message=f"Đang nhận dạng giọng nói: {len(self.segments)} đoạn ({percent}%).")


class FasterWhisperProvider:
    provider = PROVIDER

    def __init__(self, *, settings: AsrSettings, runtime_python: str | None = None) -> None:
        self.settings, self.runtime_python = settings, runtime_python

    def availability(self) -> dict[str, Any]:
        base: dict[str, Any] = {"provider": PROVIDER, "label": LABEL, "local": True, "install_command": INSTALL_COMMAND,
                                "model": self.settings.model, "device": self.settings.device}
        try:
            completed = subprocess.run([interpreter(self.runtime_python), "-c", _CHECK], stdin=subprocess.DEVNULL,
                                       capture_output=True, timeout=30, check=False,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            found: object = json.loads(completed.stdout.decode("utf-8", "replace") or "{}") if completed.returncode == 0 else {}
        except AsrUnavailable as error:
            return {**base, "available": False, "installed": False, "reason": str(error)}
        except (OSError, ValueError, subprocess.SubprocessError):
            return {**base, "available": False, "installed": False,
                    "reason": "Không kiểm tra được Python runtime đã chọn; kiểm tra lại đường dẫn python.exe."}
        installed = isinstance(found, dict) and cast(dict[str, object], found).get("installed") is True
        reason = ("Đã có faster-whisper trong runtime; model được nạp (và tải lần đầu) khi nhận dạng."
                  if installed else f"Runtime chưa có faster-whisper. Cài bằng: {INSTALL_COMMAND}")
        return {**base, "available": installed, "installed": installed, "reason": reason}

    def transcribe(self, audio_path: str, *, language: str | None, cancel: object = None,
                   progress: ProgressCallback | None = None, timeout: float = 6 * 3600) -> Transcript:
        settings = self.settings
        python = interpreter(self.runtime_python)
        with tempfile.TemporaryDirectory(prefix="vietsub-asr-") as directory:
            request, output = Path(directory) / "request.json", Path(directory) / "events.jsonl"
            request.write_text(json.dumps({
                "audio": str(audio_path), "model": settings.model, "language": language or "",
                "device": settings.device, "compute_type": settings.compute_type, "beam_size": settings.beam_size,
                "vad_filter": settings.vad_filter, "download_root": settings.model_dir,
                "local_files_only": settings.local_files_only}, ensure_ascii=False), encoding="utf-8")
            output.touch()
            events = _Events(output, progress)
            code, stderr = run_process([python, "-c", _WORKER, str(request), str(output)], label=LABEL, cancel=cancel,
                                       timeout=timeout, on_tick=events.read, env=_environment())
        if events.error is not None:
            raise _failure(events.error, settings)
        if code or not events.done:
            detail = last_line(stderr)
            raise AsrError(f"faster-whisper dừng bất thường (mã {code}){': ' + detail if detail else ''}.")
        return Transcript(segments=tuple(events.segments), language=events.language,
                          language_probability=events.probability, duration=events.duration, device=events.device,
                          warnings=tuple(events.warnings))


def _failure(error: dict[str, str], settings: AsrSettings) -> AsrError:
    kind, message = error.get("kind", ""), error.get("message", "")
    if kind in ("ModuleNotFoundError", "ImportError"):
        return AsrUnavailable(f"Runtime chưa có faster-whisper. Cài bằng: {INSTALL_COMMAND}")
    if kind == "LocalEntryNotFoundError":
        return AsrUnavailable(f"Model {settings.model} chưa có trên máy và không tải được (mất mạng hoặc đang tắt tải model).")
    if kind == "ValueError" and "model size" in message:
        return AsrUnavailable(f"Tên model Whisper không hợp lệ: {settings.model}.")
    if kind in ("RepositoryNotFoundError", "HfHubHTTPError", "HFValidationError", "ConnectionError"):
        return AsrUnavailable(f"Không tải được model {settings.model} ({kind}): {message[:300]}")
    return AsrError(f"faster-whisper lỗi ({kind or 'không rõ'}): {message[:300]}")
