"""Queue-worker TTS service; stdlib at import/startup, optional workers on demand.

Run synthesis on the editor/render queue, NOT inside an async Flask view. HTTP,
FFmpeg, and optional Edge work are synchronous here but bounded/cancellable.

Optional installation is explicit, never performed by this module::

    <runtime_python> -m pip install edge-tts

For portable/frozen applications pass a real external Python interpreter as
``runtime_python`` (the application EXE is not a Python worker). In an ordinary
Python installation it defaults to sys.executable. Edge is imported only inside
the separate worker process; no aiohttp/ONNX/torch imports reach app startup.
Edge itself is an unofficial online provider and may become unavailable.

Speed is a tempo multiplier (0.5–2.0, 2.0 means twice as fast); pitch is
semitones (-12–12). Both are applied locally by FFmpeg to all providers,
avoiding invented CapCut parameters. Neutral pitch (0 st) uses pure ``atempo``
with zero pitch shift; non-zero pitch prefers ``rubberband`` with
``formant=preserved`` when available and falls back to asetrate/resample +
compensating atempo otherwise.
Cached audio is canonical 24 kHz mono PCM WAV, keyed by provider, voice, text,
speed, pitch and cache-format version; text never appears in cache metadata.
"""
from __future__ import annotations

import hashlib
from html import unescape
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave

from vietsub.core import fsio
from vietsub.core.srt_review import is_interjection_only

from .alignment import (
    DEFAULT_FADE_OUT_MS,
    DEFAULT_MAX_FIT_SPEED,
    DEFAULT_MAX_SHIFT_MS,
    DEFAULT_MIN_CUE_GAP_MS,
    AlignmentError,
    cue_audio_filter,
    cue_windows,
    parse_srt,
    plan_cue_schedule,
)
from .audio import aac_args, detect_rubberband, speech_effects
from .capcut_tts import (CapCutClient, ProviderUnavailable, TTSCancelled, TTSError,
                         TTSTimeout, catalog_voices, check_cancel, validate_text)

SAMPLE_RATE = 24000
_EDGE_GUIDANCE = "Install optional edge-tts with: <runtime_python> -m pip install edge-tts; configure a real external runtime_python for portable builds."
_CACHE_VERSION = 1
# Previous cache entries may contain these informational notices. Keep actionable
# warnings (fallback, trimming, provider errors) while retiring success notices.
_SUCCESS_NOTICES = frozenset({
    "CapCut uses an unofficial internal API; live entitlement and protocol stability are not guaranteed.",
    "Edge TTS is an optional unofficial online provider; service availability is not guaranteed.",
})


def _runtime(runtime_python=None) -> str:
    if runtime_python not in (None, ""):
        value = os.fspath(runtime_python)
        if not value or "\x00" in value:
            raise ValueError("runtime_python must be an interpreter path")
        return value
    if getattr(sys, "frozen", False):
        raise ProviderUnavailable("A real external runtime_python is required for portable optional workers")
    return sys.executable


def _process(argv, *, cancel=None, timeout=120.0, cwd=None, max_stdout=2 * 1024 * 1024) -> bytes:
    """Run argv without shell/pipes; drain to temporary files with bounded waits.

    This prevents stdout/stderr pipe deadlocks and lets the queue terminate a
    cancelled worker. No arbitrary upstream stderr is exposed (it may echo text
    or credentials). Background jobs/process trees are never killed by name.
    """
    if isinstance(timeout, bool) or not math.isfinite(float(timeout)) or timeout <= 0:
        raise ValueError("Process timeout must be positive")
    check_cancel(cancel)
    process = None
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            try:
                process = subprocess.Popen([os.fspath(arg) for arg in argv], stdin=subprocess.DEVNULL,
                                           stdout=stdout, stderr=stderr, shell=False, cwd=cwd,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError:
                raise ProviderUnavailable("Required audio executable/runtime could not be started") from None
            deadline = time.monotonic() + float(timeout)
            while process.poll() is None:
                check_cancel(cancel)
                if time.monotonic() >= deadline:
                    raise TTSTimeout("Audio process exceeded its deadline")
                # Wait on this specific process, not a busy-poll/sleep loop.
                try:
                    process.wait(timeout=min(.05, max(.001, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    pass
                if stdout.tell() > max_stdout or stderr.tell() > 8 * 1024 * 1024:
                    raise TTSError("Audio worker produced excessive diagnostic output")
            check_cancel(cancel)
            if process.returncode:
                raise ProviderUnavailable(f"Audio worker failed (exit {process.returncode}); check optional runtime, network, model, or media configuration")
            if stdout.tell() > max_stdout or stderr.tell() > 8 * 1024 * 1024:
                raise TTSError("Audio worker returned excessive output")
            stdout.seek(0)
            return stdout.read(max_stdout + 1)
        finally:
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)


_EDGE_CHECK = "import importlib.util,json; print(json.dumps({'installed':importlib.util.find_spec('edge_tts') is not None}))"
_EDGE_WORKER = r'''
import asyncio,json,sys
from pathlib import Path
config=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
async def main():
    import edge_tts
    if config["action"] == "voices":
        result=await edge_tts.list_voices()
        Path(sys.argv[2]).write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
    else:
        communicate=edge_tts.Communicate(config["text"],config["voice"],connect_timeout=8,receive_timeout=30)
        await communicate.save(sys.argv[2])
asyncio.run(main())
'''


class EdgeProvider:
    """Lazy external-runtime adapter; even ordinary installs isolate async imports."""
    provider = "edge_tts"

    concurrent_safe = True

    def __init__(self, *, runtime_python=None, cancel=None, timeout=120.0):
        self.runtime_python, self.cancel, self.timeout = runtime_python, cancel, timeout
        self._available = False

    def fork(self, *, cancel=None, progress=None):
        return EdgeProvider(runtime_python=self.runtime_python, cancel=cancel, timeout=self.timeout)

    def availability(self) -> dict:
        try:
            python = _runtime(self.runtime_python)
            raw = _process([python, "-c", _EDGE_CHECK], cancel=self.cancel, timeout=10)
            installed = json.loads(raw.decode("utf-8")).get("installed") is True
            return {"provider": self.provider, "available": installed, "installed": installed,
                    "service_verified": False, "network_checked": False,
                    "reason": "Optional edge-tts found; online availability is unverified." if installed else "Optional edge-tts is not installed.",
                    "guidance": _EDGE_GUIDANCE}
        except TTSCancelled:
            raise
        except (TTSError, ValueError, UnicodeError, AttributeError):
            return {"provider": self.provider, "available": False, "installed": False,
                    "service_verified": False, "network_checked": False,
                    "reason": "Optional Python runtime/edge-tts could not be checked.", "guidance": _EDGE_GUIDANCE}

    def _worker(self, config: dict, output_path):
        budget = min(self.timeout, 20.0) if config.get("action") == "synthesize" else self.timeout
        deadline = time.monotonic() + budget
        if not self._available:
            if not self.availability()["available"]:
                raise ProviderUnavailable("Optional Edge provider unavailable. " + _EDGE_GUIDANCE)
            self._available = True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TTSTimeout("Edge worker deadline exceeded during runtime check")
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        # Text is passed via a private temporary UTF-8 file, not process argv/logs.
        with tempfile.TemporaryDirectory(prefix="vietsub-edge-") as directory:
            request = Path(directory) / "request.json"
            request.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
            _process([_runtime(self.runtime_python), "-c", _EDGE_WORKER, request, output],
                     cancel=self.cancel, timeout=remaining)
        if not output.is_file() or output.stat().st_size == 0:
            raise ProviderUnavailable("Edge returned no output")

    def voices(self, language="vi") -> list[dict]:
        with tempfile.TemporaryDirectory(prefix="vietsub-edge-voices-") as directory:
            output = Path(directory) / "voices.json"
            self._worker({"action": "voices"}, output)
            if output.stat().st_size > 2 * 1024 * 1024:
                raise TTSError("Edge voice response exceeds size limit")
            try:
                data = json.loads(output.read_text(encoding="utf-8"))
            except (ValueError, UnicodeError):
                raise ProviderUnavailable("Edge returned malformed voice data") from None
        if not isinstance(data, list) or len(data) > 5000:
            raise ProviderUnavailable("Edge returned invalid voice list")
        language = str(language or "").lower().replace("_", "-")
        result = []
        for voice in data:
            if not isinstance(voice, dict):
                raise ProviderUnavailable("Edge returned invalid voice data")
            identifier, locale = voice.get("ShortName"), voice.get("Locale")
            if not isinstance(identifier, str) or not isinstance(locale, str):
                raise ProviderUnavailable("Edge voice lacks identifier/language")
            if (not language or language == "*" or locale.lower() == language
                    or ("-" not in language and locale.lower().split("-")[0] == language)):
                result.append({"id": identifier, "name": voice.get("FriendlyName") or voice.get("LocalName") or identifier,
                               "language": locale, "provider": self.provider})
        return result

    def synthesize(self, text, voice, output_path) -> dict:
        text = validate_text(text)
        if not isinstance(voice, str) or not voice or len(voice) > 200 or not voice.endswith("Neural"):
            raise ValueError("Edge voice must be a listed Neural voice identifier")
        self._worker({"action": "synthesize", "text": text, "voice": voice}, output_path)
        return {"path": str(output_path), "provider": self.provider, "voice": voice,
                "warnings": []}


def _number(value, name: str, low: float, high: float) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number between {low:g} and {high:g}")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} must be a finite number between {low:g} and {high:g}") from None
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{name} must be a finite number between {low:g} and {high:g}")
    return 0.0 if number == 0 else number


def cache_key(text: str, provider: str, voice, speed=1.0, pitch=0.0, *, preserve_formant: bool = False) -> str:
    """Stable identity; provider-specific fallback never poisons the requested key."""
    norm_pitch = _number(pitch, "pitch", -12, 12)
    payload = {"version": _CACHE_VERSION, "text": validate_text(text), "provider": provider,
               "voice": voice, "speed": _number(speed, "speed", .5, 2), "pitch": norm_pitch}
    if preserve_formant and norm_pitch != 0.0:
        payload["formant"] = True
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _wav_info(path, *, max_seconds=600) -> dict:
    try:
        with wave.open(str(path), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, SAMPLE_RATE, "NONE"):
                raise TTSError("Audio is not canonical 24 kHz mono PCM WAV")
            frames = source.getnframes()
            if frames <= 0 or (max_seconds is not None and frames > SAMPLE_RATE * max_seconds):
                raise TTSError("Cue audio duration is empty or exceeds its limit")
            if Path(path).stat().st_size < frames * 2 + 44:
                raise TTSError("Cue WAV is incomplete")
            return {"frames": frames, "duration_ms": frames * 1000 / SAMPLE_RATE}
    except (OSError, EOFError, wave.Error):
        raise TTSError("Invalid or unreadable cue WAV") from None


def _atomic_json(path: Path, value):
    fsio.write_json_atomic(path, value, indent=None, allow_nan=True, prefix=".tts-meta-", make_parents=False)


def audio_demuxer(path):
    """Only allow audio containers, never auto-probe an untrusted playlist."""
    with open(path, "rb") as stream:
        header = stream.read(12)
    if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "wav"
    if header.startswith(b"ID3") or (len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0):
        return "mp3"
    if header.startswith(b"fLaC"):
        return "flac"
    raise TTSError("Provider response is not a supported WAV/MP3/FLAC audio artifact")


def speech_text(text: str) -> str:
    """Strip subtitle markup; retain Unicode speech, omit punctuation-only cues."""
    text = re.sub(r"<[^>]*>|\{\\[^}]*\}", "", unescape(text))
    text = " ".join(text.replace("\u200b", "").replace("\ufeff", "").split())
    return text if any(char.isalnum() for char in text) else ""


class TTSService:
    """Synchronous service for editor workers, with replaceable provider adapters.

    ``progress`` receives one dict, e.g. ``{stage, provider, current, total}``.
    ``cancel`` is a threading.Event or zero-argument bool callback. ``register``
    accepts adapters exposing ``voices(language)``, ``synthesize(text,voice,path)``
    and optionally ``availability()``. Providers must honor their cancel/deadline.
    """
    def __init__(self, ffmpeg, ffprobe, cache_dir, runtime_python=None, cancel=None, progress=None):
        self.ffmpeg, self.ffprobe = os.fspath(ffmpeg), os.fspath(ffprobe)
        self.cache_dir = Path(cache_dir)
        from vietsub.manifest import _safe_path
        _safe_path(str(self.cache_dir))
        self.runtime_python, self.cancel, self.progress = runtime_python, cancel, progress
        self.process_timeout = 120.0
        self.track_timeout = 1800.0
        self.max_fit_speed = DEFAULT_MAX_FIT_SPEED
        self.max_shift_ms = DEFAULT_MAX_SHIFT_MS
        self.min_cue_gap_ms = DEFAULT_MIN_CUE_GAP_MS
        self.fade_out_ms = DEFAULT_FADE_OUT_MS
        self.skip_interjections = True
        self._deadline = None
        self._cue_progress = {}
        self._track_active = False
        self._track_fallback = None
        self.workers = {"capcut_internal": 3, "edge_tts": 5}
        self.batch_size = 25
        self.cache_max_entries = 2048
        self.cache_max_bytes = 512 * 1024 * 1024
        self.cache_max_age = 30 * 86400
        self._raw_only = False
        self._cache_locks = {}
        self._adapter_locks = {}
        self._adapter_timeouts = {}
        self._cache_guard = threading.Lock()
        self.providers = {"capcut_internal": CapCutClient(cancel=cancel, progress=self._provider_progress),
                          "edge_tts": EdgeProvider(runtime_python=runtime_python, cancel=cancel)}

    def register(self, provider: str, adapter):
        if not isinstance(provider, str) or not provider or len(provider) > 80:
            raise ValueError("Invalid provider name")
        if not callable(getattr(adapter, "voices", None)) or not callable(getattr(adapter, "synthesize", None)):
            raise TypeError("Provider must implement voices and synthesize")
        self.providers[provider] = adapter

    def _provider(self, provider):
        if provider not in self.providers:
            raise ValueError("Unknown speech provider")
        return self.providers[provider]

    def availability(self, provider="capcut_internal") -> dict:
        adapter = self._provider(provider)
        if callable(getattr(adapter, "availability", None)):
            return adapter.availability()
        return {"provider": provider, "available": True, "service_verified": False, "network_checked": False,
                "reason": "Custom provider registered; live availability unverified."}

    def voices(self, provider="capcut_internal", language="vi") -> list[dict]:
        check_cancel(self.cancel)
        return self._provider(provider).voices(language)

    def _emit(self, **value):
        check_cancel(self.cancel)
        if self.progress:
            if self._cue_progress and value.get("message"):
                value["message"] = f"{self._cue_progress['message']} · {value['message']}"
            self.progress({**self._cue_progress, **value})

    def _provider_progress(self, value):
        # Poll/cache/fallback events must keep the last completed cue count.
        self._emit(**value)

    def _cue_update(self, *, current, completed, total):
        percent = completed * 100 // total
        self._cue_progress = {"current": current, "completed": completed, "total": total,
                              "percent": percent,
                              "message": f"Đang tạo giọng: câu {current}/{total} ({percent}%)"}

    def _ffmpeg(self, arguments):
        timeout = self.process_timeout
        if self._deadline is not None:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise TTSTimeout("SRT speech track exceeded its bounded deadline")
            timeout = min(timeout, remaining)
        return _process([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *arguments],
                        cancel=self.cancel, timeout=timeout)

    def _canonical(self, source, target, *, speed=1.0, pitch=0.0, fit_filter=None):
        # Force an audio demuxer rather than letting an untrusted response masquerade
        # as a playlist that instructs FFmpeg to open more URLs/local files.
        with open(source, "rb") as stream:
            header = stream.read(12)
        if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
            demuxer = "wav"
        elif header.startswith(b"ID3") or (len(header) >= 2 and header[0] == 0xFF and header[1] & 0xE0 == 0xE0):
            demuxer = "mp3"
        elif header.startswith(b"fLaC"):
            demuxer = "flac"
        else:
            raise TTSError("Provider response is not a supported WAV/MP3/FLAC audio artifact")
        if fit_filter is None:
            probe_timeout = min(self.process_timeout, 15)
            if self._deadline is not None:
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    raise TTSTimeout("SRT speech track exceeded its bounded deadline")
                probe_timeout = min(probe_timeout, remaining)
            duration_data = _process([self.ffprobe, "-v", "error", "-protocol_whitelist", "file,pipe", "-f", demuxer,
                                      "-i", str(source), "-show_entries", "format=duration", "-of", "json"],
                                     cancel=self.cancel, timeout=probe_timeout)
            try:
                duration = float(json.loads(duration_data.decode("utf-8"))["format"]["duration"])
            except (ValueError, KeyError, TypeError, UnicodeError):
                raise TTSError("Could not determine provider audio duration") from None
            if not math.isfinite(duration) or duration <= 0 or duration / speed > 600:
                raise TTSError("Cue audio is empty or exceeds the 10-minute processed duration limit")
        use_formant = bool(pitch) and detect_rubberband(self.ffmpeg)
        effects = speech_effects(speed, pitch, sample_rate=SAMPLE_RATE, mono_s16=True, preserve_formant=use_formant)
        if fit_filter:
            effects += "," + fit_filter
        arguments = ["-protocol_whitelist", "file,pipe", "-f", demuxer, "-i", str(source), "-vn", "-af", effects,
                     "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le"]
        if fit_filter is None:
            arguments.extend(["-t", "600"])
        arguments.extend(["-f", "wav", str(target)])
        self._ffmpeg(arguments)
        return _wav_info(target, max_seconds=None if fit_filter else 600)

    def _digest(self, path):
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            while True:
                check_cancel(self.cancel)
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def _cache_voice(self, provider, voice):
        """What identifies a voice's audio; an adapter whose output also depends on a setting (a model) extends it.

        Only a method its class defines counts, so a mock adapter keeps the plain voice.
        """
        adapter = self.providers.get(provider)
        identity = getattr(type(adapter), "cache_identity", None)
        return identity(adapter, voice) if callable(identity) else voice

    def _invoke_adapter(self, adapter, text, voice, output):
        if isinstance(adapter, (CapCutClient, EdgeProvider)):
            adapter.cancel = self.cancel
            if isinstance(adapter, CapCutClient):
                adapter.progress = self._provider_progress
        attribute = "task_timeout" if isinstance(adapter, CapCutClient) else "timeout"
        if self._deadline is None:
            return adapter.synthesize(text, voice, output)
        timeout_key = (id(adapter), attribute)
        baseline = None
        tracked = False
        with self._cache_guard:
            entry = self._adapter_timeouts.get(timeout_key)
            if entry is not None:
                baseline, active = entry
                self._adapter_timeouts[timeout_key] = (baseline, active + 1)
                tracked = True
            else:
                original = getattr(adapter, attribute, None)
                if (
                    isinstance(original, (int, float))
                    and not isinstance(original, bool)
                    and math.isfinite(original)
                    and original > 0
                ):
                    baseline = original
                    self._adapter_timeouts[timeout_key] = (baseline, 1)
                    tracked = True
        if not tracked:
            return adapter.synthesize(text, voice, output)
        try:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise TTSTimeout("SRT speech track exceeded its bounded deadline")
            try:
                setattr(adapter, attribute, min(baseline, max(.001, remaining)))
            except AttributeError:
                return adapter.synthesize(text, voice, output)
            return adapter.synthesize(text, voice, output)
        finally:
            with self._cache_guard:
                current = self._adapter_timeouts.get(timeout_key)
                if current is not None:
                    saved_baseline, active = current
                    if active <= 1:
                        self._adapter_timeouts.pop(timeout_key, None)
                        try:
                            setattr(adapter, attribute, saved_baseline)
                        except AttributeError:
                            pass
                    else:
                        self._adapter_timeouts[timeout_key] = (saved_baseline, active - 1)

    def _adapter_synthesize(self, adapter, text, voice, output):
        # One service instance belongs to one queue job. Propagate the caller's
        # current cancellation and the full-track remaining budget to adapters.
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise TTSTimeout("SRT speech track exceeded its bounded deadline")
        if isinstance(adapter, (CapCutClient, EdgeProvider)) or getattr(adapter, "concurrent_safe", False):
            return self._invoke_adapter(adapter, text, voice, output)
        # A parallel CapCut track may fall back to a legacy custom adapter.
        # All worker copies share these locks; opt-in must apply to it too.
        with self._cache_guard:
            lock = self._adapter_locks.setdefault(id(adapter), threading.Lock())
        while not lock.acquire(timeout=.05):
            check_cancel(self.cancel)
            if self._deadline is not None and time.monotonic() >= self._deadline:
                raise TTSTimeout("SRT speech track exceeded its bounded deadline")
        try:
            check_cancel(self.cancel)
            return self._invoke_adapter(adapter, text, voice, output)
        finally:
            lock.release()

    def _raw_cache(self, text, voice, provider, *, refresh=False):
        """Immutable provider audio, independent of timeline, tempo and local pitch.

        Providers currently synthesize at native speed (tts_raw_speed=1). The
        normalized text and actual provider never appear as plaintext on disk.
        """
        from vietsub.manifest import _safe_path
        text = unicodedata.normalize("NFC", " ".join(validate_text(text).split()))
        identity = self._cache_voice(provider, voice)
        key = cache_key(text, provider, identity, 1, 0)
        root = self.cache_dir / "raw-v1"
        _safe_path(str(root))
        root.mkdir(parents=True, exist_ok=True)
        cached, metadata = root / (key + ".audio"), root / (key + ".json")
        with self._cache_guard:
            lock = self._cache_locks.setdefault(key, threading.Lock())
        while not lock.acquire(timeout=.05):
            check_cancel(self.cancel)
        try:
            _safe_path(str(cached)); _safe_path(str(metadata))
            check_cancel(self.cancel)
            if not refresh and cached.is_file() and metadata.is_file():
                try:
                    if metadata.stat().st_size > 16384 or not 0 < cached.stat().st_size <= 128 * 1024 * 1024:
                        raise ValueError("Cache too large")
                    data = json.loads(metadata.read_text(encoding="utf-8"))
                    if (not isinstance(data, dict) or data.get("provider") != provider
                            or not isinstance(data.get("voice"), str) or not isinstance(data.get("warnings"), list)
                            or any(not isinstance(w, str) for w in data["warnings"])
                            or data.get("sha256") != self._digest(cached)):
                        raise ValueError("Cache mismatch")
                    audio_demuxer(cached)
                    os.utime(cached, None)
                    return {**data, "path": str(cached), "cached": True, "cache_voice": identity}
                except TTSCancelled:
                    raise
                except (TTSError, OSError, ValueError, UnicodeError):
                    pass
            self._emit(stage="tts_synthesize", provider=provider)
            with tempfile.TemporaryDirectory(prefix=".tts-raw-", dir=root) as directory:
                raw = Path(directory) / "source.audio"
                response = self._adapter_synthesize(self._provider(provider), text, voice, raw)
                if (not isinstance(response, dict) or not raw.is_file() or not 0 < raw.stat().st_size <= 128 * 1024 * 1024):
                    raise TTSError("Provider returned no valid bounded audio file")
                actual_voice, warnings = response.get("voice"), response.get("warnings", [])
                if response.get("provider", provider) != provider:
                    raise TTSError("Provider returned a mismatched provider identity")
                if (not isinstance(actual_voice, str) or not actual_voice or not isinstance(warnings, list)
                        or len(warnings) > 20 or any(not isinstance(w, str) or len(w) > 2000 for w in warnings)):
                    raise TTSError("Provider returned invalid voice/warning metadata")
                audio_demuxer(raw)
                data = {"provider": provider, "voice": actual_voice, "warnings": warnings,
                        "tts_raw_speed": 1, "sha256": self._digest(raw)}
                check_cancel(self.cancel)
                os.replace(raw, cached)
                _atomic_json(metadata, data)
            return {**data, "path": str(cached), "cached": False, "cache_voice": identity}
        finally:
            lock.release()

    def _invalidate_raw(self, raw):
        """Forget only an owned raw entry that FFmpeg proved undecodable."""
        from vietsub.manifest import _safe_path
        path = Path(raw["path"])
        root = self.cache_dir / "raw-v1"
        if path.parent.resolve() != root.resolve() or not re.fullmatch(r"[a-f0-9]{64}\.audio", path.name):
            raise TTSError("Invalid raw cache entry")
        for owned in (path, path.with_suffix(".json")):
            _safe_path(str(owned))
            owned.unlink(missing_ok=True)

    def prune_cache(self, *, protected=None):
        """Evict only verified, hash-named owned cache entries; never follow links."""
        from vietsub.manifest import _safe_path
        _safe_path(str(self.cache_dir))
        protected_paths = {
            os.path.normcase(os.path.abspath(os.fspath(item)))
            for item in (protected or ())
            if item
        }
        entries = []
        for root, suffix in ((self.cache_dir, ".wav"), (self.cache_dir / "raw-v1", ".audio")):
            _safe_path(str(root))
            if not root.exists():
                continue
            for path in root.glob("*" + suffix):
                if not re.fullmatch(r"[a-f0-9]{64}", path.stem) or path.is_symlink():
                    continue
                if os.path.normcase(os.path.abspath(os.fspath(path))) in protected_paths:
                    continue
                try:
                    _safe_path(str(path))
                    stat = path.stat()
                    entries.append((stat.st_mtime, stat.st_size, path))
                except (OSError, ValueError):
                    continue
        count, size, cutoff = len(entries), sum(e[1] for e in entries), time.time() - self.cache_max_age
        for modified, length, path in sorted(entries):
            if count <= self.cache_max_entries and size <= self.cache_max_bytes and modified >= cutoff:
                continue
            for owned in (path, path.with_suffix(".json")):
                _safe_path(str(owned))
                owned.unlink(missing_ok=True)
            count -= 1
            size -= length

    def _cache(self, text, voice, provider, speed, pitch) -> dict:
        if self._raw_only:
            return self._raw_cache(text, voice, provider)
        from vietsub.manifest import _safe_path
        _safe_path(str(self.cache_dir))
        use_formant = bool(pitch) and detect_rubberband(self.ffmpeg)
        key = cache_key(text, provider, self._cache_voice(provider, voice), speed, pitch,
                        preserve_formant=use_formant)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cached = self.cache_dir / (key + ".wav")
        metadata = self.cache_dir / (key + ".json")
        _safe_path(str(cached)); _safe_path(str(metadata))
        check_cancel(self.cancel)
        corrupt = False
        if cached.is_file() and metadata.is_file():
            try:
                info = _wav_info(cached)
                if metadata.stat().st_size > 16384:
                    raise ValueError("Excessive cache metadata")
                data = json.loads(metadata.read_text(encoding="utf-8"))
                if (not isinstance(data, dict) or data.get("provider") != provider
                        or not isinstance(data.get("voice"), str) or not isinstance(data.get("warnings"), list)
                        or any(not isinstance(item, str) for item in data["warnings"])
                        or data.get("sha256") != self._digest(cached)):
                    raise ValueError("Invalid or mismatched cache metadata")
                data["warnings"] = [item for item in data["warnings"] if item not in _SUCCESS_NOTICES]
                os.utime(cached, None)
                return {**data, **info, "path": str(cached), "cached": True}
            except TTSCancelled:
                raise
            except (TTSError, OSError, ValueError, UnicodeError):
                corrupt = True  # Don't trust other derivatives of a tampered entry.
        raw = self._raw_cache(text, voice, provider, refresh=corrupt)
        with tempfile.TemporaryDirectory(prefix=".tts-cue-", dir=self.cache_dir) as directory:
            normalized = Path(directory) / "normalized.wav"
            try:
                info = self._canonical(raw["path"], normalized, speed=speed, pitch=pitch)
            except (TTSCancelled, TTSTimeout):
                raise
            except TTSError:
                self._invalidate_raw(raw)
                raise
            data = {"provider": provider, "voice": raw["voice"], "warnings": raw["warnings"],
                    "sha256": self._digest(normalized)}
            _atomic_json(metadata, data)
            check_cancel(self.cancel)
            os.replace(normalized, cached)
        return {**data, **info, "path": str(cached), "cached": False}

    def _fallback_voice(self, voice) -> str:
        identifier = voice.get("id") if isinstance(voice, dict) else voice
        if isinstance(identifier, str) and identifier.endswith("Neural"):
            return identifier
        record = next((item for item in catalog_voices(None) if item["id"] == identifier), None)
        language = (voice.get("language") if isinstance(voice, dict) else None) or (record or {}).get("language")
        # A mapping is explicit, not a silent claim that CapCut voices are identical.
        if language and language.lower().startswith("vi"):
            if identifier in {"BV075_streaming", "multi_male_felipe_uranus_bigtts"}:
                return "vi-VN-NamMinhNeural"
            return "vi-VN-HoaiMyNeural"
        raise ProviderUnavailable("No safe Edge voice mapping for this CapCut voice; choose an explicit Edge voice")

    def _speech(self, text, voice, provider, speed, pitch, allow_fallback):
        check_cancel(self.cancel)
        if provider == "capcut_internal" and allow_fallback and self._track_fallback:
            return self._cache(text, self._track_fallback, "edge_tts", speed, pitch)
        try:
            return self._cache(text, voice, provider, speed, pitch)
        except TTSCancelled:
            raise
        except TTSError as original:
            check_cancel(self.cancel)
            if provider != "capcut_internal":
                raise
            if not allow_fallback:
                message = f"Không tạo được giọng CapCut: {original}. Chuyển sang Edge-TTS đang tắt; đã dừng tác vụ."
                self._emit(stage="tts_error", provider=provider, message=message, level="error")
                raise type(original)(message) from original
            # Report the reason BEFORE calling Edge, so a slow/missing Edge worker
            # cannot hide the CapCut failure from the live application log.
            message = f"CapCut lỗi ({type(original).__name__}): {original}. Đang chuyển sang Edge-TTS."
            self._emit(stage="tts_fallback", provider="edge_tts", message=message, level="warning")
            try:
                fallback_voice = self._fallback_voice(voice)
                result = self._cache(text, fallback_voice, "edge_tts", speed, pitch)
            except TTSCancelled:
                raise
            except TTSError as fallback_error:
                raise ProviderUnavailable(f"CapCut lỗi: {original}. Không thể chuyển sang Edge-TTS: {fallback_error}. " + _EDGE_GUIDANCE) from None
            if self._track_active:
                # Once a provider fails, don't spend another poll budget on every
                # remaining cue of a long video. A new job tries CapCut afresh.
                self._track_fallback = fallback_voice
                self._emit(stage="tts_fallback", provider="edge_tts", level="warning",
                           message=f"Đã chuyển sang Edge-TTS ({fallback_voice}) cho các câu còn lại của tác vụ; giọng có thể khác CapCut.")
            warning = f"CapCut unavailable ({type(original).__name__}: {original}); used optional Edge voice {fallback_voice} instead. Voice/timbre may differ."
            return {**result, "warnings": [warning, *result["warnings"]]}

    def _publish(self, source, output_path):
        output = Path(output_path)
        extension = output.suffix.lower()
        formats = {".wav": ("wav", "pcm_s16le"), ".mp3": ("mp3", "libmp3lame"),
                   ".flac": ("flac", "flac"), ".m4a": ("ipod", "aac"), ".ogg": ("ogg", "libvorbis")}
        if extension not in formats:
            raise ValueError("Audio output extension must be .wav, .mp3, .flac, .m4a, or .ogg")
        if Path(source).resolve() == output.resolve():
            return str(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".tts-out-", suffix=extension, delete=False) as stream:
                temporary = Path(stream.name)
            if extension == ".wav":
                with open(source, "rb") as src, open(temporary, "wb") as dst:
                    while True:
                        check_cancel(self.cancel)
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
                    dst.flush()
                    os.fsync(dst.fileno())
            else:
                form, codec = formats[extension]
                codec_args = aac_args() if codec == "aac" else ("-c:a", codec)
                self._ffmpeg(["-i", str(source), "-vn", *codec_args, "-f", form, str(temporary)])
            if not temporary.stat().st_size:
                raise TTSError("Audio output is empty")
            check_cancel(self.cancel)
            os.replace(temporary, output)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return str(output)

    def synthesize(self, text, voice, output_path, *, provider="capcut_internal", speed=1.0,
                   pitch=0.0, allow_fallback=True) -> dict:
        text = validate_text(text)
        speed, pitch = _number(speed, "speed", .5, 2), _number(pitch, "pitch", -12, 12)
        self._provider(provider)
        result = self._speech(text, voice, provider, speed, pitch, bool(allow_fallback))
        path = self._publish(result["path"], output_path)
        try:
            self.prune_cache()
        except (OSError, ValueError):
            # A locked cache entry on Windows must not invalidate good audio.
            pass
        return {"path": path, "provider": result["provider"], "voice": result["voice"], "warnings": list(result["warnings"])}

    def preview(self, text, voice, output_path, **kwargs) -> dict:
        """Normal synthesis, capped to 300 characters and a shared 60-second budget."""
        validate_text(text, max_text=300)
        previous = self._deadline
        deadline = time.monotonic() + 60
        self._deadline = min(previous, deadline) if previous is not None else deadline
        try:
            return self.synthesize(text, voice, output_path, **kwargs)
        finally:
            self._deadline = previous

    def synthesize_srt(self, srt_path, output_path, *, voice, provider="capcut_internal", speed=1.0,
                       pitch=0.0, allow_fallback=True) -> dict:
        """Build a full-track PCM WAV; streaming assembly keeps memory/argv bounded.

        Concurrent providers (all built-ins) take long files: at most 20,000 cues/12h/
        2M text characters, processed in chunks of ``tts_pipeline.CHUNK_CUES`` cues,
        each with its own ``track_timeout``. Legacy serial adapters keep 1000 cues/2h/
        200k characters. Speech fitting borrows silence gaps, accelerates via
        pitch-preserving ``atempo`` up to ``max_fit_speed`` (default 1.85x) with
        bounded ripple pacing, avoids cutting the final cue, and only applies
        trim + short tail fade-out on unavoidable collisions. Pure laughter/
        interjection cues are skipped by default to preserve original audio.
        """
        adapter = self._provider(provider)
        if getattr(adapter, "concurrent_safe", False):
            from .tts_pipeline import synthesize_srt
            return synthesize_srt(self, srt_path, output_path, voice=voice, provider=provider,
                                  speed=speed, pitch=pitch, allow_fallback=allow_fallback)
        # Legacy custom adapters have no thread-safety contract. Keep their serial
        # execution until they opt in, without altering the public provider API.
        path, output = Path(srt_path), Path(output_path)
        if output.suffix.lower() != ".wav":
            raise ValueError("Aligned SRT output must use .wav")
        if path.stat().st_size > 4 * 1024 * 1024:
            raise AlignmentError("SRT exceeds the 4 MiB input limit")
        with path.open("r", encoding="utf-8-sig") as stream:
            contents = stream.read(4 * 1024 * 1024 + 1)
        cues = cue_windows(parse_srt(contents, allow_empty=True))
        interjection_indices = set()
        for cue in cues:
            raw_text = cue["text"]
            if self.skip_interjections and is_interjection_only(raw_text):
                interjection_indices.add(cue["index"])
                cue["text"] = ""
            else:
                cue["text"] = speech_text(raw_text)
        speakable_positions = [pos for pos, cue in enumerate(cues) if cue["text"] and cue["window_ms"]]
        total = len(speakable_positions)
        if not total:
            raise AlignmentError("Phụ đề không có câu chứa chữ hoặc số để tạo giọng; đã bỏ qua các câu rỗng/ký tự đặc biệt.")
        next_speakable_start = {}
        for idx, pos in enumerate(speakable_positions):
            next_speakable_start[pos] = cues[speakable_positions[idx + 1]]["start_ms"] if idx + 1 < total else None
        speed, pitch = _number(speed, "speed", .5, 2), _number(pitch, "pitch", -12, 12)
        self._provider(provider)
        output.parent.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + self.track_timeout
        warnings, records, providers = [], [], set()
        temporary = None
        published = False
        silence = b"\x00" * (SAMPLE_RATE * 2)

        def checkpoint():
            check_cancel(self.cancel)
            if time.monotonic() > deadline:
                raise TTSTimeout("SRT speech track exceeded its bounded deadline")

        def write_silence(destination, frames):
            while frames > 0:
                checkpoint()
                count = min(SAMPLE_RATE, frames)
                destination.writeframesraw(silence[:count * 2])
                frames -= count

        previous_deadline = self._deadline
        previous_progress, previous_active, previous_fallback = self._cue_progress, self._track_active, self._track_fallback
        self._deadline = deadline
        self._track_active, self._track_fallback = True, None
        self._cue_update(current=1, completed=0, total=total)
        completed = 0
        try:
            with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".tts-track-", suffix=".wav", delete=False) as stream:
                temporary = Path(stream.name)
            with wave.open(str(temporary), "wb") as track, tempfile.TemporaryDirectory(prefix=".tts-fit-", dir=self.cache_dir) as directory:
                track.setnchannels(1)
                track.setsampwidth(2)
                track.setframerate(SAMPLE_RATE)
                written = 0
                cursor_ms = 0
                for pos, cue in enumerate(cues):
                    checkpoint()
                    base = {"index": cue["index"], "start_ms": cue["start_ms"], "end_ms": cue["end_ms"],
                            "window_ms": cue["window_ms"]}
                    if not cue["window_ms"] or not cue["text"]:
                        is_interj = cue["index"] in interjection_indices
                        warning = (
                            f"Cue {cue['index']}: no window before next cue; omitted." if not cue["window_ms"]
                            else f"Câu SRT {cue['index']}: bỏ qua tiếng cười/thán từ thuần túy để giữ âm thanh gốc."
                            if is_interj
                            else f"Câu SRT {cue['index']}: bỏ qua nội dung rỗng/chỉ có ký tự đặc biệt."
                        )
                        warnings.append(warning)
                        records.append({
                            **base,
                            "provider": None,
                            "voice": None,
                            "skipped": True,
                            "skip_reason": "interjection" if is_interj else "empty_or_no_window",
                            "warnings": [warning],
                        })
                        self._emit(stage="tts_skip", provider=provider, message=warning)
                        continue
                    self._cue_update(current=completed + 1, completed=completed, total=total)
                    self._emit(stage="tts_cue", provider="edge_tts" if self._track_fallback else provider)
                    result = self._speech(cue["text"], voice, provider, speed, pitch, bool(allow_fallback))
                    checkpoint()
                    providers.add(result["provider"])
                    next_start = next_speakable_start.get(pos)
                    fit = plan_cue_schedule(
                        [cue],
                        [result["duration_ms"]],
                        cursor_ms=cursor_ms,
                        next_batch_start_ms=next_start,
                        max_speed=self.max_fit_speed,
                        max_shift_ms=self.max_shift_ms,
                        min_gap_ms=self.min_cue_gap_ms,
                        fade_out_ms=self.fade_out_ms,
                    )[0]
                    play_start_ms = fit["play_start_ms"]
                    play_end_ms = fit["play_end_ms"]
                    play_ms = max(1, play_end_ms - play_start_ms)
                    start_frame = play_start_ms * SAMPLE_RATE // 1000
                    if start_frame > written:
                        write_silence(track, start_frame - written)
                        written = start_frame
                    if not fit["skip"]:
                        fitted = Path(directory) / "fitted.wav"
                        self._canonical(
                            result["path"],
                            fitted,
                            fit_filter=cue_audio_filter(
                                play_ms,
                                speed=fit["speed"],
                                trim=fit["trimmed"],
                                fade_out_ms=fit["fade_out_ms"],
                            ),
                        )
                        target_frames = max(1, play_end_ms * SAMPLE_RATE // 1000 - written)
                        copied = 0
                        with wave.open(str(fitted), "rb") as segment:
                            read_limit = target_frames if fit["trimmed"] else max(target_frames, segment.getnframes())
                            while copied < read_limit:
                                checkpoint()
                                data = segment.readframes(min(SAMPLE_RATE, read_limit - copied))
                                if not data:
                                    break
                                track.writeframesraw(data)
                                copied += len(data) // 2
                        if copied < target_frames:
                            write_silence(track, target_frames - copied)
                            written += target_frames
                        else:
                            written += copied
                        actual_end_ms = math.ceil(written * 1000 / SAMPLE_RATE)
                        cursor_ms = actual_end_ms + (
                            self.min_cue_gap_ms if next_start is not None and actual_end_ms + self.min_cue_gap_ms > next_start else 0
                        )
                    cue_warnings = [*result["warnings"], *fit["warnings"]]
                    warnings.extend(f"Cue {cue['index']}: {warning}" for warning in cue_warnings)
                    records.append({
                        **base,
                        "provider": result["provider"],
                        "voice": result["voice"],
                        "fit_speed": fit["speed"],
                        "trimmed": fit["trimmed"],
                        "skipped": fit["skip"],
                        "duration_ms": fit["duration_ms"],
                        "play_start_ms": play_start_ms,
                        "play_end_ms": play_end_ms,
                        "shifted_ms": fit["shifted_ms"],
                        "warnings": cue_warnings,
                    })
                    completed += 1
                    self._cue_update(current=completed, completed=completed, total=total)
                    self._emit(stage="tts_cue_done", provider=result["provider"])
                duration_frames = max(max(cue["end_ms"] for cue in cues), cursor_ms) * SAMPLE_RATE // 1000
                write_silence(track, max(0, duration_frames - written))
            checkpoint()
            os.replace(temporary, output)
            published = True
            return {
                "path": str(output),
                "provider": next(iter(providers)) if len(providers) == 1 else "mixed",
                "warnings": list(dict.fromkeys(warnings)),
                "cues": records,
                "skipped_interjections": len(interjection_indices),
            }
        finally:
            self._deadline = previous_deadline
            self._cue_progress, self._track_active, self._track_fallback = previous_progress, previous_active, previous_fallback
            if temporary is not None and temporary.exists():
                temporary.unlink()
            if published:
                try:
                    self.prune_cache()
                except (OSError, ValueError):
                    pass
