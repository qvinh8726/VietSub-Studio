"""Pluggable multi-speaker TTS adapters, duration-aware Auto-Shorten loop, and instant cue proxy."""
from __future__ import annotations

import array
import copy
import hashlib
import http.client
import json
import logging
import math
import os
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import IO, Any

from vietsub.core import fsio
from vietsub.v4.audio._dsp import (
    PCM16_MAX,
    TTS_SAMPLE_RATE,
    AudioPipelineError,
    WavAudio,
    atempo_chain_safe,
    check_cancel,
    clamp_pcm16,
    detect_rubberband,
    ensure_pcm16_wav,
    is_wav_file,
    notify_progress,
    read_wav_pcm16,
    resolve_ffmpeg,
    run_process,
    to_mono_floats,
    trim_silence_pcm16,
    validate_input_file,
    validate_output_path,
    wav_duration_ms,
    write_wav_pcm16,
)
from vietsub.v4.contracts.common import refuse_links
from vietsub.v4.contracts.project import AudioConfig, CueTtsState, CueV4, VoiceCastEntry
from vietsub.v4.interfaces.audio import IMultiVoiceTtsEngine, ShortenFn
from vietsub.v4.interfaces.visual import ProgressFn

_LOG = logging.getLogger(__name__)

MAX_BORROW_GAP_MS = 300
MAX_SHORTEN_ROUNDS = 2
SYLLABLES_PER_SECOND_BUDGET = 4.5
CRITICAL_TTS_SPEED = 1.65
QC_FLAG_TTS_SPEED_EXCEEDED = "TTS_SPEED_EXCEEDED"
QC_FLAG_TTS_SPEED_CRITICAL = "TTS_SPEED_CRITICAL"
MAX_HTTP_AUDIO_BYTES = 64 * 1024 * 1024

_EDGE_WORKER_SCRIPT = r"""
import asyncio, json, sys
from pathlib import Path
cfg = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
async def _run():
    import edge_tts
    comm = edge_tts.Communicate(cfg["text"], cfg["voice"], connect_timeout=10, receive_timeout=30)
    await comm.save(sys.argv[2])
asyncio.run(_run())
"""

EdgeRunnerFn = Callable[[str, str, Path, Event | None], Path]
CloneRunnerFn = Callable[[str, VoiceCastEntry, Path, Event | None], Path]
HttpTransportFn = Callable[[str, Mapping[str, str], bytes, float], tuple[int, bytes]]


@dataclass(frozen=True)
class TtsSynthesisRequest:
    """Normalized request passed into any :class:`ITtsProviderAdapter`."""

    text: str
    voice_entry: VoiceCastEntry
    output_path: Path
    cue_id: str = ""
    cancel: Event | None = None


@dataclass(frozen=True)
class TtsSynthesisOutput:
    """Audio artifact produced by a TTS provider adapter."""

    audio_path: Path
    duration_ms: int
    provider: str
    voice_id: str
    trimmed_leading_ms: int = 0
    trimmed_trailing_ms: int = 0
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ShortenRequestItem:
    """One cue payload inside a batch LLM auto-shortening request."""

    cue_id: str
    original_text: str
    available_slot_ms: int
    syllable_budget: int
    current_speed_ratio: float
    max_tts_speed: float
    speaker_id: str | None = None
    character_name: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "cue_id": self.cue_id,
            "original_text": self.original_text,
            "available_slot_ms": self.available_slot_ms,
            "syllable_budget": self.syllable_budget,
            "current_speed_ratio": round(self.current_speed_ratio, 3),
            "max_tts_speed": self.max_tts_speed,
            "speaker_id": self.speaker_id,
            "character_name": self.character_name,
        }


BatchShortenFn = Callable[[Sequence[ShortenRequestItem]], Mapping[str, str]]


@dataclass(frozen=True)
class SingleCueProxyResult:
    """Fast proxy synthesis result returned for UI auditioning."""

    cue_id: str
    audio_path: str
    duration_ms: int
    speed_ratio: float
    cache_hit: bool
    voice_id: str
    provider: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "cue_id": self.cue_id,
            "audio_path": self.audio_path,
            "duration_ms": self.duration_ms,
            "speed_ratio": self.speed_ratio,
            "cache_hit": self.cache_hit,
            "voice_id": self.voice_id,
            "provider": self.provider,
        }


class ITtsProviderAdapter(ABC):
    """Unified adapter contract for every pluggable v4 TTS backend."""

    provider_name: str

    @abstractmethod
    def synthesize(self, request: TtsSynthesisRequest) -> TtsSynthesisOutput:
        """Synthesize ``request.text`` to a canonical PCM16 WAV at ``request.output_path``."""


def _normalize_and_trim_audio(
    raw_audio_path: Path,
    target_wav_path: Path,
    *,
    ffmpeg_path: str | None,
    trim_silence: bool,
    trim_threshold_db: float,
    cancel: Event | None,
) -> tuple[int, int, int]:
    """Decode raw provider audio to canonical 24 kHz mono PCM16 WAV and optionally trim silence."""
    target = validate_output_path(target_wav_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-tts-norm-") as tmp_dir:
        decoded = Path(tmp_dir) / "decoded.wav"
        ensure_pcm16_wav(
            raw_audio_path,
            decoded,
            sample_rate=TTS_SAMPLE_RATE,
            channels=1,
            ffmpeg_path=ffmpeg_path,
            cancel=cancel,
        )
        wav = read_wav_pcm16(decoded)
        lead_ms = 0
        trail_ms = 0
        if trim_silence:
            wav, lead_ms, trail_ms = trim_silence_pcm16(wav, threshold_db=trim_threshold_db)
        write_wav_pcm16(target, wav.samples, wav.sample_rate, wav.channels)
        return wav.duration_ms, lead_ms, trail_ms


class EdgeTtsAdapter(ITtsProviderAdapter):
    """Edge TTS adapter integrated with the v3 external-worker isolation model and silence trimming."""

    provider_name = "edge_tts"

    def __init__(
        self,
        *,
        runtime_python: str | None = None,
        ffmpeg_path: str | None = None,
        trim_silence: bool = True,
        trim_threshold_db: float = -38.0,
        timeout: float = 60.0,
        edge_runner: EdgeRunnerFn | None = None,
    ) -> None:
        self._runtime_python = runtime_python
        self._ffmpeg_path = ffmpeg_path
        self._trim_silence = trim_silence
        self._trim_threshold_db = trim_threshold_db
        self._timeout = timeout
        self._edge_runner = edge_runner

    def _run_edge_worker(self, text: str, voice_id: str, raw_out: Path, cancel: Event | None) -> Path:
        if self._edge_runner is not None:
            return self._edge_runner(text, voice_id, raw_out, cancel)
        python_exe = self._runtime_python or sys.executable
        with tempfile.TemporaryDirectory(dir=raw_out.parent, prefix=".v4-edge-") as tmp_dir:
            req_file = Path(tmp_dir) / "req.json"
            req_file.write_text(
                json.dumps({"text": text, "voice": voice_id}, ensure_ascii=False),
                encoding="utf-8",
            )
            run_process(
                [python_exe, "-c", _EDGE_WORKER_SCRIPT, str(req_file), str(raw_out)],
                cancel=cancel,
                timeout=self._timeout,
            )
        return raw_out

    def synthesize(self, request: TtsSynthesisRequest) -> TtsSynthesisOutput:
        check_cancel(request.cancel)
        text = request.text.strip()
        if not text:
            raise ValueError("TTS text must not be empty.")
        target = validate_output_path(request.output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-edge-out-") as tmp_dir:
            raw_file = Path(tmp_dir) / "edge_raw.mp3"
            produced = self._run_edge_worker(text, request.voice_entry.voice_id, raw_file, request.cancel)
            duration_ms, lead_ms, trail_ms = _normalize_and_trim_audio(
                produced,
                target,
                ffmpeg_path=self._ffmpeg_path,
                trim_silence=self._trim_silence,
                trim_threshold_db=self._trim_threshold_db,
                cancel=request.cancel,
            )
        return TtsSynthesisOutput(
            audio_path=target,
            duration_ms=duration_ms,
            provider=self.provider_name,
            voice_id=request.voice_entry.voice_id,
            trimmed_leading_ms=lead_ms,
            trimmed_trailing_ms=trail_ms,
        )


class LocalVoiceCloneAdapter(ITtsProviderAdapter):
    """Zero-shot voice cloning adapter (F5-TTS / CosyVoice) consuming ``clone_ref_audio_path``."""

    provider_name = "local_voice_clone"

    def __init__(
        self,
        *,
        backend: str = "f5_tts",
        runtime_python: str | None = None,
        ffmpeg_path: str | None = None,
        trim_silence: bool = True,
        timeout: float = 180.0,
        clone_runner: CloneRunnerFn | None = None,
    ) -> None:
        if backend not in {"f5_tts", "cosyvoice"}:
            raise ValueError("LocalVoiceCloneAdapter backend must be 'f5_tts' or 'cosyvoice'.")
        self._backend = backend
        self._runtime_python = runtime_python
        self._ffmpeg_path = ffmpeg_path
        self._trim_silence = trim_silence
        self._timeout = timeout
        self._clone_runner = clone_runner

    @property
    def backend(self) -> str:
        return self._backend

    def _invoke_clone(self, request: TtsSynthesisRequest, raw_out: Path) -> Path:
        ref_path = request.voice_entry.clone_ref_audio_path.strip()
        if not ref_path:
            raise AudioPipelineError(
                f"Voice '{request.voice_entry.voice_id}' requires clone_ref_audio_path for local voice cloning."
            )
        validated_ref = validate_input_file(ref_path)
        if self._clone_runner is not None:
            return self._clone_runner(request.text, request.voice_entry, raw_out, request.cancel)
        python_exe = self._runtime_python or sys.executable
        if self._backend == "f5_tts":
            cmd = [
                python_exe,
                "-m",
                "f5_tts.infer.infer_cli",
                "--ref_audio",
                str(validated_ref),
                "--gen_text",
                request.text,
                "--output_file",
                str(raw_out),
            ]
        else:
            cmd = [
                python_exe,
                "-m",
                "cosyvoice.cli.infer",
                "--prompt_wav",
                str(validated_ref),
                "--text",
                request.text,
                "--output_wav",
                str(raw_out),
            ]
        run_process(cmd, cancel=request.cancel, timeout=self._timeout)
        return raw_out

    def synthesize(self, request: TtsSynthesisRequest) -> TtsSynthesisOutput:
        check_cancel(request.cancel)
        target = validate_output_path(request.output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-clone-") as tmp_dir:
            raw_out = Path(tmp_dir) / "cloned.wav"
            produced = self._invoke_clone(request, raw_out)
            duration_ms, lead_ms, trail_ms = _normalize_and_trim_audio(
                produced,
                target,
                ffmpeg_path=self._ffmpeg_path,
                trim_silence=self._trim_silence,
                trim_threshold_db=-38.0,
                cancel=request.cancel,
            )
        return TtsSynthesisOutput(
            audio_path=target,
            duration_ms=duration_ms,
            provider=request.voice_entry.provider,
            voice_id=request.voice_entry.voice_id,
            trimmed_leading_ms=lead_ms,
            trimmed_trailing_ms=trail_ms,
        )


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent API headers/keys from being forwarded across HTTP redirects."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: http.client.HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def _default_http_transport(
    url: str,
    headers: Mapping[str, str],
    body: bytes,
    timeout: float,
) -> tuple[int, bytes]:
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        raise ValueError("External HTTP TTS endpoint must use HTTPS (or loopback HTTP).")
    req = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as reply:
            payload = reply.read(MAX_HTTP_AUDIO_BYTES + 1)
            if len(payload) > MAX_HTTP_AUDIO_BYTES:
                raise AudioPipelineError("HTTP TTS response exceeded 64 MiB safety limit.")
            return int(reply.status), payload
    except urllib.error.HTTPError as err:
        try:
            return int(err.code), err.read(16_384)
        finally:
            err.close()
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise AudioPipelineError(f"HTTP TTS transport failed: {exc}") from exc


class HttpTtsAdapter(ITtsProviderAdapter):
    """External HTTP/HTTPS TTS API adapter with safe no-redirect transport."""

    provider_name = "http_api"

    def __init__(
        self,
        endpoint_url: str,
        *,
        provider_name: str = "http_api",
        headers: Mapping[str, str] | None = None,
        payload_builder: Callable[[TtsSynthesisRequest], Mapping[str, Any]] | None = None,
        ffmpeg_path: str | None = None,
        trim_silence: bool = True,
        timeout: float = 45.0,
        transport: HttpTransportFn | None = None,
    ) -> None:
        if not endpoint_url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
            raise ValueError("HttpTtsAdapter endpoint_url must use HTTPS or loopback HTTP.")
        self.provider_name = provider_name
        self._endpoint_url = endpoint_url
        self._headers = {"Content-Type": "application/json", **dict(headers or {})}
        self._payload_builder = payload_builder
        self._ffmpeg_path = ffmpeg_path
        self._trim_silence = trim_silence
        self._timeout = timeout
        self._transport = transport or _default_http_transport

    def _build_body(self, request: TtsSynthesisRequest) -> bytes:
        if self._payload_builder is not None:
            payload = dict(self._payload_builder(request))
        else:
            payload = {
                "text": request.text,
                "voice_id": request.voice_entry.voice_id,
                "rate": request.voice_entry.rate,
                "pitch": request.voice_entry.pitch,
            }
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def synthesize(self, request: TtsSynthesisRequest) -> TtsSynthesisOutput:
        check_cancel(request.cancel)
        body = self._build_body(request)
        status, data = self._transport(self._endpoint_url, self._headers, body, self._timeout)
        if not (200 <= status < 300) or not data:
            raise AudioPipelineError(f"External HTTP TTS failed with status HTTP {status}.")
        target = validate_output_path(request.output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-http-tts-") as tmp_dir:
            raw_file = Path(tmp_dir) / "response.audio"
            raw_file.write_bytes(data)
            duration_ms, lead_ms, trail_ms = _normalize_and_trim_audio(
                raw_file,
                target,
                ffmpeg_path=self._ffmpeg_path,
                trim_silence=self._trim_silence,
                trim_threshold_db=-38.0,
                cancel=request.cancel,
            )
        return TtsSynthesisOutput(
            audio_path=target,
            duration_ms=duration_ms,
            provider=self.provider_name,
            voice_id=request.voice_entry.voice_id,
            trimmed_leading_ms=lead_ms,
            trimmed_trailing_ms=trail_ms,
        )


def compute_available_slot_ms(
    cues: Sequence[CueV4],
    cue_index: int,
    *,
    max_borrow_ms: int = MAX_BORROW_GAP_MS,
) -> int:
    """Return available slot duration (ms), borrowing up to ``max_borrow_ms`` from trailing gap."""
    cue = cues[cue_index]
    base_window = max(1, cue.end_ms - cue.start_ms)
    next_start: int | None = None
    for other in cues:
        if other.id == cue.id:
            continue
        if other.start_ms >= cue.end_ms and (next_start is None or other.start_ms < next_start):
            next_start = other.start_ms
    if next_start is None:
        return base_window + max(0, max_borrow_ms)
    gap = max(0, next_start - cue.end_ms)
    return base_window + min(max(0, max_borrow_ms), gap)


def compute_syllable_budget(available_slot_ms: int, *, syllables_per_sec: float = SYLLABLES_PER_SECOND_BUDGET) -> int:
    """Compute target Vietnamese syllable budget ``floor(available_sec * 4.5)`` (minimum 1)."""
    return max(1, math.floor((max(1, available_slot_ms) / 1000.0) * syllables_per_sec))


def _time_stretch_wav(
    input_wav: Path,
    output_wav: Path,
    *,
    speed: float,
    pitch_semitones: float,
    ffmpeg_path: str | None,
    prefer_rubberband: bool,
    cancel: Event | None,
) -> int:
    """Apply high-quality time-stretch & pitch shift via FFmpeg ``rubberband``/``atempo``, or stdlib fallback."""
    if math.isclose(speed, 1.0, abs_tol=1e-3) and math.isclose(pitch_semitones, 0.0, abs_tol=1e-3):
        if input_wav.resolve() != output_wav.resolve():
            fsio.write_bytes_atomic(output_wav, input_wav.read_bytes(), prefix=".v4-ts-", guard=refuse_links)
        return wav_duration_ms(output_wav)

    ffmpeg = resolve_ffmpeg(ffmpeg_path)
    if ffmpeg:
        use_rb = prefer_rubberband and detect_rubberband(ffmpeg)
        factor = 2.0 ** (pitch_semitones / 12.0)
        chain: list[str] = [f"aresample={TTS_SAMPLE_RATE}"]
        if use_rb:
            chain.append(
                f"rubberband=tempo={speed:.8g}:pitch={factor:.8g}:formant=preserved:pitchq=quality"
            )
        elif not math.isclose(factor, 1.0, abs_tol=1e-6):
            chain.extend([f"asetrate={TTS_SAMPLE_RATE}*{factor:.8g}", f"aresample={TTS_SAMPLE_RATE}"])
            comp_tempo = speed / factor
            if not math.isclose(comp_tempo, 1.0, abs_tol=1e-3):
                chain.append(atempo_chain_safe(comp_tempo))
        else:
            chain.append(atempo_chain_safe(speed))
        filter_expr = ",".join(chain)
        with tempfile.TemporaryDirectory(dir=output_wav.parent, prefix=".v4-stretch-") as tmp_dir:
            tmp_out = Path(tmp_dir) / "stretched.wav"
            run_process(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-nostdin",
                    "-y",
                    "-i",
                    str(input_wav),
                    "-af",
                    filter_expr,
                    "-ar",
                    str(TTS_SAMPLE_RATE),
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s16le",
                    str(tmp_out),
                ],
                cancel=cancel,
                timeout=120.0,
            )
            os.replace(tmp_out, output_wav)
        return wav_duration_ms(output_wav)

    return _stretch_wav_stdlib(input_wav, output_wav, speed=speed)


def _stretch_wav_stdlib(input_wav: Path, output_wav: Path, *, speed: float) -> int:
    """Pure-stdlib linear time-compression fallback when FFmpeg is unavailable."""
    wav = read_wav_pcm16(input_wav)
    mono = to_mono_floats(wav)
    if not mono:
        write_wav_pcm16(output_wav, wav.samples, wav.sample_rate, 1)
        return 0
    out_len = max(1, round(len(mono) / max(0.25, speed)))
    last_idx = len(mono) - 1
    out = array.array("h")
    for idx in range(out_len):
        pos = idx * speed
        lo = min(last_idx, int(pos))
        hi = min(last_idx, lo + 1)
        frac = pos - lo
        sample = mono[lo] * (1.0 - frac) + mono[hi] * frac
        out.append(clamp_pcm16(sample * PCM16_MAX))
    write_wav_pcm16(output_wav, out, wav.sample_rate, 1)
    return WavAudio(samples=out, sample_rate=wav.sample_rate, channels=1).duration_ms


def _add_qc_flag(cue: CueV4, flag: str) -> None:
    if flag not in cue.qc_flags:
        cue.qc_flags.append(flag)


def _remove_qc_flag(cue: CueV4, flag: str) -> None:
    if flag in cue.qc_flags:
        cue.qc_flags = [item for item in cue.qc_flags if item != flag]


class TtsTimingOptimizer:
    """Duration-aware Auto-Shorten loop (max 2 batch LLM rounds) + safe time-stretch."""

    def __init__(
        self,
        *,
        max_borrow_ms: int = MAX_BORROW_GAP_MS,
        max_rounds: int = MAX_SHORTEN_ROUNDS,
        critical_speed: float = CRITICAL_TTS_SPEED,
        ffmpeg_path: str | None = None,
        prefer_rubberband: bool = True,
    ) -> None:
        self._max_borrow_ms = max(0, max_borrow_ms)
        self._max_rounds = max(0, max_rounds)
        self._critical_speed = critical_speed
        self._ffmpeg_path = ffmpeg_path
        self._prefer_rubberband = prefer_rubberband

    def optimize_cues(
        self,
        cues: list[CueV4],
        raw_paths: dict[str, Path],
        raw_durations_ms: dict[str, int],
        voice_entries: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: Path,
        synthesize_raw_fn: Callable[[CueV4, VoiceCastEntry, Path], int],
        *,
        batch_shorten_callback: BatchShortenFn | None = None,
        shorten_callback: ShortenFn | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        """Run up to 2 batch auto-shorten rounds, then apply time-stretch and QC flags."""
        slots: dict[str, int] = {
            cue.id: compute_available_slot_ms(cues, idx, max_borrow_ms=self._max_borrow_ms)
            for idx, cue in enumerate(cues)
        }
        max_speed = audio_config.max_tts_speed

        for round_idx in range(1, self._max_rounds + 1):
            check_cancel(cancel)
            slow_items = self._collect_slow_items(cues, raw_durations_ms, slots, max_speed)
            if not slow_items:
                break
            if batch_shorten_callback is None and shorten_callback is None:
                break
            notify_progress(
                on_progress,
                55.0 + round_idx * 10.0,
                f"Auto-shorten round {round_idx}/{self._max_rounds} ({len(slow_items)} cue(s))",
            )
            replacements = self._request_shortened_texts(
                slow_items,
                cues,
                max_speed=max_speed,
                batch_shorten_callback=batch_shorten_callback,
                shorten_callback=shorten_callback,
            )
            changed_any = False
            for cue in cues:
                new_text = replacements.get(cue.id)
                if not new_text or not new_text.strip() or new_text.strip() == cue.translated_text.strip():
                    continue
                cue.translated_text = new_text.strip()
                cue.tts.auto_shortened_count += 1
                raw_target = raw_paths[cue.id]
                raw_durations_ms[cue.id] = synthesize_raw_fn(cue, voice_entries[cue.id], raw_target)
                changed_any = True
            if not changed_any:
                break

        self._finalize_time_stretch(cues, raw_paths, raw_durations_ms, slots, voice_entries, audio_config, output_dir, cancel)
        return cues

    def _collect_slow_items(
        self,
        cues: Sequence[CueV4],
        raw_durations_ms: Mapping[str, int],
        slots: Mapping[str, int],
        max_speed: float,
    ) -> list[ShortenRequestItem]:
        items: list[ShortenRequestItem] = []
        for cue in cues:
            if cue.tts.status == "skipped" or cue.id not in raw_durations_ms:
                continue
            slot_ms = max(1, slots[cue.id])
            ratio = raw_durations_ms[cue.id] / float(slot_ms)
            if ratio > max_speed:
                items.append(
                    ShortenRequestItem(
                        cue_id=cue.id,
                        original_text=cue.translated_text,
                        available_slot_ms=slot_ms,
                        syllable_budget=compute_syllable_budget(slot_ms),
                        current_speed_ratio=ratio,
                        max_tts_speed=max_speed,
                        speaker_id=cue.speaker_id,
                        character_name=cue.character_name,
                    )
                )
        return items

    def _request_shortened_texts(
        self,
        slow_items: Sequence[ShortenRequestItem],
        cues: Sequence[CueV4],
        *,
        max_speed: float,
        batch_shorten_callback: BatchShortenFn | None,
        shorten_callback: ShortenFn | None,
    ) -> dict[str, str]:
        if batch_shorten_callback is not None:
            raw_map = batch_shorten_callback(slow_items)
            return {
                str(cid): text.strip()
                for cid, text in raw_map.items()
                if text.strip()
            }
        if shorten_callback is None:
            return {}
        cue_lookup = {cue.id: cue for cue in cues}
        replacements: dict[str, str] = {}
        for item in slow_items:
            cue = cue_lookup.get(item.cue_id)
            if cue is None:
                continue
            shortened = shorten_callback(cue, max_speed)
            if shortened.strip():
                replacements[cue.id] = shortened.strip()
        return replacements

    def _finalize_time_stretch(
        self,
        cues: Sequence[CueV4],
        raw_paths: Mapping[str, Path],
        raw_durations_ms: Mapping[str, int],
        slots: Mapping[str, int],
        voice_entries: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: Path,
        cancel: Event | None,
    ) -> None:
        for cue in cues:
            check_cancel(cancel)
            if cue.tts.status == "skipped" or cue.id not in raw_paths:
                continue
            slot_ms = max(1, slots[cue.id])
            voice = voice_entries[cue.id]
            raw_ms = max(1, raw_durations_ms[cue.id])
            effective_raw_ms = raw_ms / max(0.5, voice.rate)
            needed_ratio = effective_raw_ms / float(slot_ms)
            stretch_speed = max(1.0, needed_ratio) * voice.rate
            clamped_stretch = max(0.5, min(4.0, stretch_speed))

            final_path = output_dir / f"{cue.id}.wav"
            final_dur_ms = _time_stretch_wav(
                raw_paths[cue.id],
                final_path,
                speed=clamped_stretch,
                pitch_semitones=voice.pitch,
                ffmpeg_path=self._ffmpeg_path,
                prefer_rubberband=self._prefer_rubberband,
                cancel=cancel,
            )
            recorded_ratio = round(max(0.25, min(4.0, max(1.0, needed_ratio))), 3)
            cue.tts = CueTtsState(
                audio_path=str(final_path),
                duration_ms=final_dur_ms,
                speed_ratio=recorded_ratio,
                lane_index=cue.tts.lane_index,
                pitch_shift=voice.pitch,
                status="ready",
                auto_shortened_count=cue.tts.auto_shortened_count,
            )
            _remove_qc_flag(cue, QC_FLAG_TTS_SPEED_EXCEEDED)
            _remove_qc_flag(cue, QC_FLAG_TTS_SPEED_CRITICAL)
            if recorded_ratio > self._critical_speed:
                _add_qc_flag(cue, QC_FLAG_TTS_SPEED_CRITICAL)
                _add_qc_flag(cue, QC_FLAG_TTS_SPEED_EXCEEDED)
            elif recorded_ratio > audio_config.max_tts_speed:
                _add_qc_flag(cue, QC_FLAG_TTS_SPEED_EXCEEDED)
            cue.validate()


def proxy_cache_key(text: str, voice_entry: VoiceCastEntry) -> str:
    """Compute a deterministic SHA-256 cache key over text, provider, voice, pitch, rate, and clone ref."""
    normalized = unicodedata.normalize("NFC", " ".join(text.split()))
    payload = {
        "v": 1,
        "text": normalized,
        "provider": voice_entry.provider,
        "voice_id": voice_entry.voice_id,
        "pitch": round(voice_entry.pitch, 4),
        "rate": round(voice_entry.rate, 4),
        "clone_ref": voice_entry.clone_ref_audio_path,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _assign_preview_lanes(cues: list[CueV4]) -> None:
    """Assign non-overlapping ``lane_index`` for cues of different speakers during synthesis."""
    lane_ends: list[tuple[int, str | None]] = []
    ordered = sorted(range(len(cues)), key=lambda idx: (cues[idx].start_ms, cues[idx].index))
    for idx in ordered:
        cue = cues[idx]
        if cue.tts.status == "skipped":
            cue.tts.lane_index = 0
            continue
        chosen = -1
        for lane_idx, (lane_end, _) in enumerate(lane_ends):
            if cue.start_ms >= lane_end:
                chosen = lane_idx
                break
        if chosen < 0:
            chosen = min(63, len(lane_ends))
            if chosen == len(lane_ends):
                lane_ends.append((0, None))
        effective_end = max(cue.end_ms, cue.start_ms + cue.tts.duration_ms)
        lane_ends[chosen] = (effective_end, cue.speaker_id)
        cue.tts.lane_index = chosen


class MultiVoiceTtsEngine(IMultiVoiceTtsEngine):
    """Pluggable multi-speaker TTS engine with Auto-Shorten loop and cached instant proxy."""

    def __init__(
        self,
        *,
        adapters: Mapping[str, ITtsProviderAdapter] | None = None,
        optimizer: TtsTimingOptimizer | None = None,
        batch_shorten_callback: BatchShortenFn | None = None,
        cache_dir: str | os.PathLike[str] | None = None,
        ffmpeg_path: str | None = None,
        runtime_python: str | None = None,
        prefer_rubberband: bool = True,
    ) -> None:
        self._ffmpeg_path = ffmpeg_path
        self._prefer_rubberband = prefer_rubberband
        self._cache_dir = Path(cache_dir).resolve() if cache_dir is not None else None
        self._batch_shorten_callback = batch_shorten_callback
        self._optimizer = optimizer or TtsTimingOptimizer(
            ffmpeg_path=ffmpeg_path,
            prefer_rubberband=prefer_rubberband,
        )
        edge = EdgeTtsAdapter(runtime_python=runtime_python, ffmpeg_path=ffmpeg_path)
        clone = LocalVoiceCloneAdapter(runtime_python=runtime_python, ffmpeg_path=ffmpeg_path)
        self._adapters: dict[str, ITtsProviderAdapter] = {
            "edge_tts": edge,
            "local_voice_clone": clone,
            "local_clone": clone,
        }
        if adapters:
            for name, adapter in adapters.items():
                self.register_adapter(name, adapter)

    def register_adapter(self, provider_name: str, adapter: ITtsProviderAdapter) -> None:
        """Register or replace a pluggable TTS adapter by provider name."""
        if not provider_name.strip():
            raise ValueError("provider_name must not be empty.")
        self._adapters[provider_name.strip()] = adapter

    def _resolve_adapter(self, provider: str) -> ITtsProviderAdapter:
        adapter = self._adapters.get(provider)
        if adapter is None:
            raise AudioPipelineError(f"No TTS adapter registered for provider {provider!r}.")
        return adapter

    def _resolve_voice_entry(
        self,
        cue: CueV4,
        voice_cast: Mapping[str, VoiceCastEntry],
    ) -> VoiceCastEntry:
        if cue.speaker_id and cue.speaker_id in voice_cast:
            return voice_cast[cue.speaker_id]
        if "DEFAULT" in voice_cast:
            return voice_cast["DEFAULT"]
        if voice_cast:
            return next(iter(voice_cast.values()))
        return VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts")

    def synthesize_single_cue(
        self,
        cue: CueV4,
        voice_entry: VoiceCastEntry,
        output_dir: str | os.PathLike[str],
        *,
        available_slot_ms: int | None = None,
        cancel: Event | None = None,
    ) -> SingleCueProxyResult:
        """Synthesize a single cue with hash-based disk cache for sub-0.5s UI auditioning."""
        check_cancel(cancel)
        voice_entry.validate()
        text = cue.translated_text.strip()
        if not text:
            raise ValueError("Cannot synthesize proxy for empty translated_text.")
        slot_ms = available_slot_ms if available_slot_ms is not None else max(1, cue.end_ms - cue.start_ms)

        out_root = validate_output_path(output_dir)
        cache_root = self._cache_dir if self._cache_dir is not None else (out_root / ".proxy_cache")
        refuse_links(cache_root)
        cache_root.mkdir(parents=True, exist_ok=True)

        digest = proxy_cache_key(text, voice_entry)
        cached_wav = cache_root / f"{digest}.wav"
        if cached_wav.is_file() and cached_wav.stat().st_size >= 44 and is_wav_file(cached_wav):
            duration_ms = wav_duration_ms(cached_wav)
            ratio = round(max(0.25, min(4.0, duration_ms / float(max(1, slot_ms)))), 3)
            return SingleCueProxyResult(
                cue_id=cue.id,
                audio_path=str(cached_wav),
                duration_ms=duration_ms,
                speed_ratio=ratio,
                cache_hit=True,
                voice_id=voice_entry.voice_id,
                provider=voice_entry.provider,
            )

        adapter = self._resolve_adapter(voice_entry.provider)
        with tempfile.TemporaryDirectory(dir=cache_root, prefix=".v4-proxy-") as tmp_dir:
            raw_wav = Path(tmp_dir) / "raw.wav"
            final_tmp = Path(tmp_dir) / "final.wav"
            adapter.synthesize(
                TtsSynthesisRequest(
                    text=text,
                    voice_entry=voice_entry,
                    output_path=raw_wav,
                    cue_id=cue.id,
                    cancel=cancel,
                )
            )
            duration_ms = _time_stretch_wav(
                raw_wav,
                final_tmp,
                speed=voice_entry.rate,
                pitch_semitones=voice_entry.pitch,
                ffmpeg_path=self._ffmpeg_path,
                prefer_rubberband=self._prefer_rubberband,
                cancel=cancel,
            )
            os.replace(final_tmp, cached_wav)

        ratio = round(max(0.25, min(4.0, duration_ms / float(max(1, slot_ms)))), 3)
        return SingleCueProxyResult(
            cue_id=cue.id,
            audio_path=str(cached_wav),
            duration_ms=duration_ms,
            speed_ratio=ratio,
            cache_hit=False,
            voice_id=voice_entry.voice_id,
            provider=voice_entry.provider,
        )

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
        """Implement :meth:`IMultiVoiceTtsEngine.synthesize_cues`."""
        check_cancel(cancel)
        audio_config.validate()
        for entry in voice_cast.values():
            entry.validate()

        out_root = validate_output_path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        cloned_cues = [copy.deepcopy(cue) for cue in cues]
        if not cloned_cues:
            notify_progress(on_progress, 100.0, "No cues to synthesize.")
            return []

        raw_paths: dict[str, Path] = {}
        raw_durations_ms: dict[str, int] = {}
        voice_entries: dict[str, VoiceCastEntry] = {}

        with tempfile.TemporaryDirectory(dir=out_root, prefix=".v4-tts-raw-") as raw_tmp_dir:
            raw_root = Path(raw_tmp_dir)
            total = len(cloned_cues)

            def _synth_raw(cue_obj: CueV4, v_entry: VoiceCastEntry, dest: Path) -> int:
                adapter = self._resolve_adapter(v_entry.provider)
                out = adapter.synthesize(
                    TtsSynthesisRequest(
                        text=cue_obj.translated_text.strip(),
                        voice_entry=v_entry,
                        output_path=dest,
                        cue_id=cue_obj.id,
                        cancel=cancel,
                    )
                )
                return max(1, out.duration_ms)

            for idx, cue in enumerate(cloned_cues, start=1):
                check_cancel(cancel)
                if not cue.translated_text.strip():
                    cue.tts = CueTtsState(
                        audio_path="",
                        duration_ms=0,
                        speed_ratio=1.0,
                        lane_index=0,
                        pitch_shift=0.0,
                        status="skipped",
                        auto_shortened_count=cue.tts.auto_shortened_count,
                    )
                    continue
                voice = self._resolve_voice_entry(cue, voice_cast)
                voice_entries[cue.id] = voice
                raw_path = raw_root / f"{cue.id}.raw.wav"
                raw_paths[cue.id] = raw_path
                raw_durations_ms[cue.id] = _synth_raw(cue, voice, raw_path)
                notify_progress(on_progress, (idx / total) * 55.0, f"Synthesized raw TTS {idx}/{total}")

            effective_batch_shorten = self._batch_shorten_callback if audio_config.auto_shorten_enabled else None
            effective_shorten = shorten_callback if audio_config.auto_shorten_enabled else None
            self._optimizer.optimize_cues(
                cloned_cues,
                raw_paths,
                raw_durations_ms,
                voice_entries,
                audio_config,
                out_root,
                _synth_raw,
                batch_shorten_callback=effective_batch_shorten,
                shorten_callback=effective_shorten,
                cancel=cancel,
                on_progress=on_progress,
            )

        _assign_preview_lanes(cloned_cues)
        for cue in cloned_cues:
            cue.validate()
        notify_progress(on_progress, 100.0, f"TTS synthesis completed ({len(cloned_cues)} cues)")
        return cloned_cues


__all__ = [
    "CRITICAL_TTS_SPEED",
    "MAX_BORROW_GAP_MS",
    "MAX_SHORTEN_ROUNDS",
    "QC_FLAG_TTS_SPEED_CRITICAL",
    "QC_FLAG_TTS_SPEED_EXCEEDED",
    "SYLLABLES_PER_SECOND_BUDGET",
    "BatchShortenFn",
    "CloneRunnerFn",
    "EdgeRunnerFn",
    "EdgeTtsAdapter",
    "HttpTransportFn",
    "HttpTtsAdapter",
    "ITtsProviderAdapter",
    "LocalVoiceCloneAdapter",
    "MultiVoiceTtsEngine",
    "ShortenRequestItem",
    "SingleCueProxyResult",
    "TtsSynthesisOutput",
    "TtsSynthesisRequest",
    "TtsTimingOptimizer",
    "compute_available_slot_ms",
    "compute_syllable_budget",
    "proxy_cache_key",
]
