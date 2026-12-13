"""Vocal isolation (Chunked Overlap-Add ONNX, optional Demucs, FFmpeg/DSP fallback) and Hybrid Bed gating."""
from __future__ import annotations

import array
import importlib.util
import json
import logging
import math
import os
import re
import sys
import tempfile
import wave
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, cast

from vietsub.core import fsio
from vietsub.v4.audio._dsp import (
    DEFAULT_SAMPLE_RATE,
    PCM16_MAX,
    AudioPipelineError,
    WavAudio,
    check_cancel,
    clamp_pcm16,
    ensure_pcm16_wav,
    is_wav_file,
    notify_progress,
    read_wav_pcm16,
    resolve_ffmpeg,
    run_process,
    s_curve_weight,
    safe_model_filename,
    sha256_file,
    try_import,
    validate_input_file,
    validate_output_path,
    wav_duration_ms,
    write_wav_pcm16,
)
from vietsub.v4.audio.model_manager import AudioModelManager
from vietsub.v4.contracts.common import refuse_links
from vietsub.v4.contracts.project import AudioConfig, CueV4
from vietsub.v4.ffmpeg_compat import filter_complex_file_flag
from vietsub.v4.interfaces.audio import IVocalIsolator, VocalIsolationResult
from vietsub.v4.interfaces.visual import ProgressFn

_LOG = logging.getLogger(__name__)

DEFAULT_PRE_PAD_MS = 120
DEFAULT_POST_PAD_MS = 180
DEFAULT_MIN_ORIGINAL_GAP_MS = 500
DEFAULT_HYBRID_CROSSFADE_MS = 150
DEFAULT_CHUNK_SECONDS = 10.0
DEFAULT_OVERLAP_SECONDS = 1.0
_STREAM_BLOCK_FRAMES = 16_384
_MODEL_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")

ChunkInferenceFn = Callable[[list[list[float]], int], tuple[list[list[float]], list[list[float]]]]


@dataclass(frozen=True)
class VocalSeparationMetadata:
    """Diagnostic metadata describing how stems were generated or loaded from cache."""

    backend: str
    execution_provider: str
    source_sha256: str
    cache_hit: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class HybridBedResult:
    """Result returned by :class:`HybridBedBuilder`."""

    output_path: str
    duration_ms: int
    sample_rate: int
    channels: int
    gated_intervals_ms: tuple[tuple[int, int], ...] = field(default_factory=tuple)
    crossfade_ms: int = DEFAULT_HYBRID_CROSSFADE_MS
    used_hybrid_gating: bool = True


class ChunkedOverlapAddProcessor:
    """Processes long audio in fixed-size overlapping chunks to prevent GPU OOM."""

    def __init__(
        self,
        *,
        chunk_seconds: float = DEFAULT_CHUNK_SECONDS,
        overlap_seconds: float = DEFAULT_OVERLAP_SECONDS,
    ) -> None:
        if chunk_seconds <= 0 or overlap_seconds < 0 or overlap_seconds * 2.0 >= chunk_seconds:
            raise ValueError("chunk_seconds must exceed 2 * overlap_seconds and be positive.")
        self._chunk_seconds = float(chunk_seconds)
        self._overlap_seconds = float(overlap_seconds)

    def _build_window(self, chunk_frames: int, overlap_frames: int, is_first: bool, is_last: bool) -> list[float]:
        weights = [1.0] * chunk_frames
        if overlap_frames <= 0:
            return weights
        fade_len = min(overlap_frames, chunk_frames // 2)
        if not is_first:
            for i in range(fade_len):
                weights[i] = s_curve_weight((i + 0.5) / fade_len)
        if not is_last:
            for i in range(fade_len):
                weights[chunk_frames - 1 - i] = s_curve_weight((i + 0.5) / fade_len)
        return weights

    def process_channels(
        self,
        channels_data: Sequence[Sequence[float]],
        sample_rate: int,
        infer_chunk: ChunkInferenceFn,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> tuple[list[list[float]], list[list[float]]]:
        """Split ``channels_data`` into overlapping chunks, run ``infer_chunk``, and overlap-add."""
        num_channels = len(channels_data)
        if num_channels == 0:
            return [], []
        total_frames = len(channels_data[0])
        if total_frames == 0:
            return [[] for _ in range(num_channels)], [[] for _ in range(num_channels)]

        chunk_frames = max(64, round(self._chunk_seconds * sample_rate))
        overlap_frames = min(round(self._overlap_seconds * sample_rate), chunk_frames // 4)
        hop_frames = max(1, chunk_frames - overlap_frames)

        vocals_acc = [[0.0] * total_frames for _ in range(num_channels)]
        inst_acc = [[0.0] * total_frames for _ in range(num_channels)]
        weight_acc = [0.0] * total_frames

        starts = list(range(0, total_frames, hop_frames))
        if len(starts) > 1 and starts[-1] + overlap_frames >= total_frames:
            starts.pop()
        total_chunks = max(1, len(starts))

        for chunk_idx, start in enumerate(starts):
            check_cancel(cancel)
            end = min(total_frames, start + chunk_frames)
            actual_len = end - start
            chunk_in = [list(ch[start:end]) for ch in channels_data]
            v_chunk, i_chunk = infer_chunk(chunk_in, sample_rate)
            win = self._build_window(
                actual_len,
                overlap_frames,
                is_first=(chunk_idx == 0),
                is_last=(end >= total_frames),
            )
            for c_idx in range(num_channels):
                v_src = v_chunk[c_idx]
                i_src = i_chunk[c_idx]
                v_dst = vocals_acc[c_idx]
                i_dst = inst_acc[c_idx]
                for offset in range(actual_len):
                    w = win[offset]
                    pos = start + offset
                    v_dst[pos] += v_src[offset] * w
                    i_dst[pos] += i_src[offset] * w
            for offset in range(actual_len):
                weight_acc[start + offset] += win[offset]
            notify_progress(
                on_progress,
                15.0 + ((chunk_idx + 1) / total_chunks) * 75.0,
                f"Chunked vocal separation {chunk_idx + 1}/{total_chunks}",
            )

        for pos in range(total_frames):
            denom = weight_acc[pos]
            if denom > 1e-9:
                inv = 1.0 / denom
                for c_idx in range(num_channels):
                    vocals_acc[c_idx][pos] *= inv
                    inst_acc[c_idx][pos] *= inv
        return vocals_acc, inst_acc


def _wav_to_channel_floats(wav: WavAudio) -> list[list[float]]:
    ch = wav.channels
    inv = 1.0 / 32768.0
    frames = wav.frame_count
    result = [[0.0] * frames for _ in range(ch)]
    samples = wav.samples
    for frame_idx in range(frames):
        base = frame_idx * ch
        for c_idx in range(ch):
            result[c_idx][frame_idx] = samples[base + c_idx] * inv
    return result


def _channel_floats_to_wav(channels_data: Sequence[Sequence[float]], sample_rate: int) -> WavAudio:
    ch = len(channels_data)
    frames = len(channels_data[0]) if ch else 0
    out = array.array("h")
    for frame_idx in range(frames):
        for c_idx in range(ch):
            out.append(clamp_pcm16(channels_data[c_idx][frame_idx] * PCM16_MAX))
    return WavAudio(samples=out, sample_rate=sample_rate, channels=max(1, ch))


def _make_onnx_chunk_infer(session: Any, model_name: str) -> ChunkInferenceFn | None:
    """Create a chunk inference callback wrapping an ONNX vocal/instrumental model."""
    np_mod = try_import("numpy")
    if np_mod is None:
        return None
    np_any: Any = np_mod
    inputs = cast("list[Any]", session.get_inputs())
    if not inputs:
        return None
    input_name = str(inputs[0].name)
    input_shape = list(cast("Sequence[Any]", inputs[0].shape))
    is_vocal_target = "vocal" in model_name.lower()

    def _infer(chunk_ch: list[list[float]], sample_rate: int) -> tuple[list[list[float]], list[list[float]]]:
        _ = sample_rate
        stereo = chunk_ch if len(chunk_ch) >= 2 else [chunk_ch[0], list(chunk_ch[0])]
        arr = np_any.asarray(stereo[:2], dtype=np_any.float32)  # (2, T)
        if len(input_shape) == 3:
            tensor = arr.reshape(1, 2, -1)
            out = cast("list[Any]", session.run(None, {input_name: tensor}))
            est = np_any.asarray(out[0], dtype=np_any.float32).reshape(2, -1)
            t_len = min(int(arr.shape[1]), int(est.shape[1]))
            est = est[:, :t_len]
            if t_len < int(arr.shape[1]):
                est = np_any.pad(est, ((0, 0), (0, int(arr.shape[1]) - t_len)))
        else:
            raise AudioPipelineError(f"Unsupported ONNX vocal separation input rank: {input_shape}")
        if is_vocal_target:
            vocals_arr = est
            inst_arr = arr - est
        else:
            inst_arr = est
            vocals_arr = arr - est
        v_list = [[float(x) for x in row] for row in cast("list[list[float]]", vocals_arr.tolist())]
        i_list = [[float(x) for x in row] for row in cast("list[list[float]]", inst_arr.tolist())]
        if len(chunk_ch) == 1:
            return (
                [[0.5 * (a + b) for a, b in zip(v_list[0], v_list[1], strict=True)]],
                [[0.5 * (a + b) for a, b in zip(i_list[0], i_list[1], strict=True)]],
            )
        return v_list, i_list

    return _infer


def _dsp_fallback_chunk_infer(chunk_ch: list[list[float]], sample_rate: int) -> tuple[list[list[float]], list[list[float]]]:
    """Pure-stdlib Mid-Side + first-order vocal bandpass fallback separator."""
    if len(chunk_ch) >= 2:
        left, right = chunk_ch[0], chunk_ch[1]
        mid = [0.5 * (a + b) for a, b in zip(left, right, strict=True)]
        side = [0.5 * (a - b) for a, b in zip(left, right, strict=True)]
        vocal_mid = _simple_vocal_bandpass(mid, sample_rate)
        non_vocal_mid = [m - 0.75 * v for m, v in zip(mid, vocal_mid, strict=True)]
        inst_l = [nm + s for nm, s in zip(non_vocal_mid, side, strict=True)]
        inst_r = [nm - s for nm, s in zip(non_vocal_mid, side, strict=True)]
        return [vocal_mid, list(vocal_mid)], [inst_l, inst_r]
    mono = chunk_ch[0]
    vocal = _simple_vocal_bandpass(mono, sample_rate)
    inst = [x - 0.75 * v for x, v in zip(mono, vocal, strict=True)]
    return [vocal], [inst]


def _simple_vocal_bandpass(samples: Sequence[float], sample_rate: int) -> list[float]:
    """Single-pole highpass (~180 Hz) + lowpass (~3600 Hz) vocal isolation filter."""
    if not samples or sample_rate <= 0:
        return list(samples)
    dt = 1.0 / sample_rate
    rc_hp = 1.0 / (2.0 * math.pi * 180.0)
    alpha_hp = rc_hp / (rc_hp + dt)
    rc_lp = 1.0 / (2.0 * math.pi * 3600.0)
    alpha_lp = dt / (rc_lp + dt)
    out: list[float] = [0.0] * len(samples)
    prev_x = 0.0
    prev_hp = 0.0
    prev_lp = 0.0
    for idx, x in enumerate(samples):
        hp = alpha_hp * (prev_hp + x - prev_x)
        lp = prev_lp + alpha_lp * (hp - prev_lp)
        out[idx] = lp
        prev_x = x
        prev_hp = hp
        prev_lp = lp
    return out


class VocalSeparator(IVocalIsolator):
    """Separates vocals and instrumental/SFX stems with SHA-256 caching and graceful fallback."""

    def __init__(
        self,
        *,
        model_manager: AudioModelManager | None = None,
        cache_dir: str | os.PathLike[str] | None = None,
        ffmpeg_path: str | None = None,
        chunk_seconds: float = DEFAULT_CHUNK_SECONDS,
        overlap_seconds: float = DEFAULT_OVERLAP_SECONDS,
        enable_demucs: bool = True,
        runtime_python: str | None = None,
        chunk_inference_fn: ChunkInferenceFn | None = None,
    ) -> None:
        self._model_manager = model_manager
        self._cache_dir = Path(cache_dir).resolve() if cache_dir is not None else None
        self._ffmpeg_path = ffmpeg_path
        self._ola = ChunkedOverlapAddProcessor(chunk_seconds=chunk_seconds, overlap_seconds=overlap_seconds)
        self._enable_demucs = enable_demucs
        self._runtime_python = runtime_python
        self._chunk_inference_fn = chunk_inference_fn
        self._last_metadata: VocalSeparationMetadata | None = None

    @property
    def last_metadata(self) -> VocalSeparationMetadata | None:
        return self._last_metadata

    def _cache_slot(self, output_dir: Path, source_sha256: str, model_name: str) -> Path:
        root = self._cache_dir if self._cache_dir is not None else (output_dir / ".stem_cache")
        refuse_links(root)
        slug = _MODEL_SLUG_RE.sub("_", model_name.strip())[:48] or "default"
        return root / f"{source_sha256[:24]}_{slug}"

    def _try_load_cache(
        self,
        slot: Path,
        target_vocals: Path,
        target_inst: Path,
        model_name: str,
        source_sha256: str,
    ) -> tuple[VocalIsolationResult, VocalSeparationMetadata] | None:
        cached_v = slot / "vocals.wav"
        cached_i = slot / "instrumental_sfx.wav"
        meta_path = slot / "meta.json"
        if not (cached_v.is_file() and cached_i.is_file() and meta_path.is_file()):
            return None
        try:
            meta_raw = cast("dict[str, Any]", json.loads(meta_path.read_text(encoding="utf-8")))
            if meta_raw.get("source_sha256") != source_sha256 or meta_raw.get("model_name") != model_name:
                return None
            fsio.write_bytes_atomic(target_vocals, cached_v.read_bytes(), prefix=".v4-voc-", guard=refuse_links)
            fsio.write_bytes_atomic(target_inst, cached_i.read_bytes(), prefix=".v4-ins-", guard=refuse_links)
            duration_ms = wav_duration_ms(target_inst)
            warnings = tuple(str(w) for w in cast("list[object]", meta_raw.get("warnings", [])))
            result = VocalIsolationResult(
                vocals_path=str(target_vocals),
                instrumental_path=str(target_inst),
                model_name=model_name,
                duration_ms=duration_ms,
            )
            meta = VocalSeparationMetadata(
                backend=str(meta_raw.get("backend", "cache")),
                execution_provider=str(meta_raw.get("execution_provider", "cache")),
                source_sha256=source_sha256,
                cache_hit=True,
                warnings=warnings,
            )
            return result, meta
        except (OSError, ValueError, wave.Error):
            return None

    def _save_cache(
        self,
        slot: Path,
        vocals_path: Path,
        inst_path: Path,
        *,
        model_name: str,
        metadata: VocalSeparationMetadata,
    ) -> None:
        try:
            slot.mkdir(parents=True, exist_ok=True)
            fsio.write_bytes_atomic(slot / "vocals.wav", vocals_path.read_bytes(), prefix=".v4-cv-", guard=refuse_links)
            fsio.write_bytes_atomic(
                slot / "instrumental_sfx.wav",
                inst_path.read_bytes(),
                prefix=".v4-ci-",
                guard=refuse_links,
            )
            fsio.write_json_atomic(
                slot / "meta.json",
                {
                    "source_sha256": metadata.source_sha256,
                    "model_name": model_name,
                    "backend": metadata.backend,
                    "execution_provider": metadata.execution_provider,
                    "warnings": list(metadata.warnings),
                },
                guard=refuse_links,
            )
        except OSError:
            _LOG.debug("Skipping stem cache write due to filesystem error.", exc_info=True)

    def _try_run_demucs(
        self,
        source_wav: Path,
        vocals_out: Path,
        inst_out: Path,
        cancel: Event | None,
    ) -> bool:
        if not self._enable_demucs:
            return False
        if self._runtime_python is None and importlib.util.find_spec("demucs") is None:
            return False
        python_exe = self._runtime_python or sys.executable
        with tempfile.TemporaryDirectory(prefix="v4-demucs-") as tmp_dir:
            cmd = [python_exe, "-m", "demucs", "--two-stems=vocals", "-o", tmp_dir, str(source_wav)]
            try:
                run_process(cmd, cancel=cancel, timeout=900.0)
            except (AudioPipelineError, OSError, TimeoutError):
                _LOG.warning("Demucs separation failed; falling back.", exc_info=True)
                return False
            root = Path(tmp_dir)
            vocals_found = next(root.rglob("vocals.wav"), None)
            no_vocals_found = next(root.rglob("no_vocals.wav"), None)
            if vocals_found is None or no_vocals_found is None:
                return False
            fsio.write_bytes_atomic(vocals_out, vocals_found.read_bytes(), prefix=".v4-dv-", guard=refuse_links)
            fsio.write_bytes_atomic(inst_out, no_vocals_found.read_bytes(), prefix=".v4-di-", guard=refuse_links)
            return True

    def _run_ffmpeg_attenuation(
        self,
        source_wav: Path,
        vocals_out: Path,
        inst_out: Path,
        ffmpeg: str,
        cancel: Event | None,
    ) -> None:
        """Center-channel + vocal bandpass attenuation using FFmpeg ``-filter_complex_script``."""
        script = (
            "[0:a]asplit=2[in_v][in_i];"
            "[in_v]pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,"
            "highpass=f=180,lowpass=f=3800[voc];"
            "[in_i]asplit=2[in_side][in_bed];"
            "[in_side]pan=stereo|c0=0.5*c0-0.5*c1|c1=0.5*c1-0.5*c0[side];"
            "[in_bed]equalizer=f=1100:t=q:w=1.0:g=-9,equalizer=f=2400:t=q:w=1.2:g=-7,volume=0.75[bed];"
            "[bed][side]amix=inputs=2:duration=longest:normalize=0[inst]"
        )
        with tempfile.TemporaryDirectory(dir=vocals_out.parent, prefix=".v4-sep-") as tmp_dir:
            tmp_path = Path(tmp_dir)
            script_path = tmp_path / "separate.ffscript"
            script_path.write_text(script, encoding="utf-8")
            tmp_v = tmp_path / "vocals.wav"
            tmp_i = tmp_path / "instrumental_sfx.wav"
            cmd = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(source_wav),
                filter_complex_file_flag(ffmpeg),
                str(script_path),
                "-map",
                "[voc]",
                "-c:a",
                "pcm_s16le",
                str(tmp_v),
                "-map",
                "[inst]",
                "-c:a",
                "pcm_s16le",
                str(tmp_i),
            ]
            run_process(cmd, cancel=cancel, timeout=300.0)
            os.replace(tmp_v, vocals_out)
            os.replace(tmp_i, inst_out)

    def _run_ola_pipeline(
        self,
        source_wav: Path,
        vocals_out: Path,
        inst_out: Path,
        infer_fn: ChunkInferenceFn,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> None:
        wav = read_wav_pcm16(source_wav)
        ch_data = _wav_to_channel_floats(wav)
        v_ch, i_ch = self._ola.process_channels(
            ch_data,
            wav.sample_rate,
            infer_fn,
            cancel=cancel,
            on_progress=on_progress,
        )
        v_wav = _channel_floats_to_wav(v_ch, wav.sample_rate)
        i_wav = _channel_floats_to_wav(i_ch, wav.sample_rate)
        write_wav_pcm16(vocals_out, v_wav.samples, v_wav.sample_rate, v_wav.channels)
        write_wav_pcm16(inst_out, i_wav.samples, i_wav.sample_rate, i_wav.channels)

    def isolate_with_metadata(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> tuple[VocalIsolationResult, VocalSeparationMetadata]:
        """Separate vocals and instrumental stems and return result plus backend metadata."""
        check_cancel(cancel)
        config.validate()
        source = validate_input_file(audio_path)
        model_name = safe_model_filename(config.model_name)
        out_root = validate_output_path(output_dir)
        out_root.mkdir(parents=True, exist_ok=True)
        vocals_out = out_root / "vocals.wav"
        inst_out = out_root / "instrumental_sfx.wav"

        notify_progress(on_progress, 5.0, "Hashing source media for stem cache lookup")
        source_sha256 = sha256_file(source, cancel=cancel)
        slot = self._cache_slot(out_root, source_sha256, model_name)
        cached = self._try_load_cache(slot, vocals_out, inst_out, model_name, source_sha256)
        if cached is not None:
            result, meta = cached
            self._last_metadata = meta
            notify_progress(on_progress, 100.0, "Loaded separated stems from SHA-256 cache")
            return result, meta

        warnings: list[str] = []
        backend = "dsp_fallback"
        provider = "cpu_fallback"

        with tempfile.TemporaryDirectory(dir=out_root, prefix=".v4-src-") as tmp_dir:
            work_wav = Path(tmp_dir) / "source_stereo.wav"
            ensure_pcm16_wav(
                source,
                work_wav,
                sample_rate=None if is_wav_file(source) else DEFAULT_SAMPLE_RATE,
                channels=None if is_wav_file(source) else 2,
                ffmpeg_path=self._ffmpeg_path,
                cancel=cancel,
            )
            check_cancel(cancel)
            notify_progress(on_progress, 15.0, f"Separating vocals using {model_name}")

            if self._chunk_inference_fn is not None:
                self._run_ola_pipeline(work_wav, vocals_out, inst_out, self._chunk_inference_fn, cancel, on_progress)
                backend = "onnx_ola_custom"
                provider = "custom"
            elif self._try_onnx_separation(work_wav, vocals_out, inst_out, model_name, cancel, on_progress):
                probe = self._model_manager.detect_execution_providers() if self._model_manager else None
                backend = "onnx_chunked_ola"
                provider = probe.active_provider if probe is not None else "CPUExecutionProvider"
            elif self._try_run_demucs(work_wav, vocals_out, inst_out, cancel):
                backend = "demucs"
                provider = "demucs_external"
            else:
                warnings.append(
                    f"AI vocal separation model '{model_name}' is not installed or unavailable; "
                    "using center-channel/bandpass attenuation fallback."
                )
                ffmpeg = resolve_ffmpeg(self._ffmpeg_path)
                if ffmpeg:
                    self._run_ffmpeg_attenuation(work_wav, vocals_out, inst_out, ffmpeg, cancel)
                    backend = "ffmpeg_attenuation_fallback"
                    provider = "ffmpeg_cli"
                else:
                    self._run_ola_pipeline(work_wav, vocals_out, inst_out, _dsp_fallback_chunk_infer, cancel, on_progress)
                    backend = "stdlib_dsp_fallback"
                    provider = "cpu_fallback"

        duration_ms = wav_duration_ms(inst_out)
        result = VocalIsolationResult(
            vocals_path=str(vocals_out),
            instrumental_path=str(inst_out),
            model_name=model_name,
            duration_ms=duration_ms,
        )
        metadata = VocalSeparationMetadata(
            backend=backend,
            execution_provider=provider,
            source_sha256=source_sha256,
            cache_hit=False,
            warnings=tuple(warnings),
        )
        self._save_cache(slot, vocals_out, inst_out, model_name=model_name, metadata=metadata)
        self._last_metadata = metadata
        notify_progress(on_progress, 100.0, f"Vocal separation completed ({backend})")
        return result, metadata

    def _try_onnx_separation(
        self,
        work_wav: Path,
        vocals_out: Path,
        inst_out: Path,
        model_name: str,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> bool:
        if self._model_manager is None or not self._model_manager.is_model_installed(model_name):
            return False
        model_path = self._model_manager.get_model_path(model_name)
        session = self._model_manager.create_onnx_session(model_path)
        if session is None:
            return False
        infer_fn = _make_onnx_chunk_infer(session, model_name)
        if infer_fn is None:
            return False
        try:
            self._run_ola_pipeline(work_wav, vocals_out, inst_out, infer_fn, cancel, on_progress)
            return True
        except Exception:  # noqa: BLE001 — incompatible ONNX signature falls back gracefully
            _LOG.warning("ONNX vocal separation failed; falling back to Demucs/FFmpeg.", exc_info=True)
            return False

    def isolate(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> VocalIsolationResult:
        """Implement :meth:`IVocalIsolator.isolate`."""
        result, _ = self.isolate_with_metadata(
            audio_path,
            output_dir,
            config,
            cancel=cancel,
            on_progress=on_progress,
        )
        return result


def compute_gating_intervals(
    cues: Sequence[CueV4],
    total_duration_ms: int,
    *,
    pre_pad_ms: int = DEFAULT_PRE_PAD_MS,
    post_pad_ms: int = DEFAULT_POST_PAD_MS,
    min_original_gap_ms: int = DEFAULT_MIN_ORIGINAL_GAP_MS,
) -> list[tuple[int, int]]:
    """Compute merged ``[start_ms, end_ms]`` regions that switch to ``instrumental_sfx.wav``.

    Expands every active TTS cue by ``pre_pad_ms`` before and ``post_pad_ms`` after, and
    only returns to original audio on gaps strictly larger than ``min_original_gap_ms``.
    """
    if total_duration_ms <= 0:
        return []
    raw_intervals: list[tuple[int, int]] = []
    for cue in cues:
        if cue.tts.status == "skipped":
            continue
        if not cue.translated_text.strip() and not cue.tts.audio_path:
            continue
        start = max(0, cue.start_ms - pre_pad_ms)
        end = min(total_duration_ms, cue.end_ms + post_pad_ms)
        if end > start:
            raw_intervals.append((start, end))
    if not raw_intervals:
        return []
    raw_intervals.sort()
    merged: list[tuple[int, int]] = [raw_intervals[0]]
    for start, end in raw_intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start - prev_end <= min_original_gap_ms:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _interval_alpha_at_frame(
    frame_idx: int,
    intervals_frames: Sequence[tuple[int, int]],
    crossfade_frames: int,
    total_frames: int,
) -> float:
    """Return instrumental mix weight ``alpha in [0.0, 1.0]`` for one audio frame."""
    for start, end in intervals_frames:
        if frame_idx < start:
            return 0.0
        if frame_idx >= end:
            continue
        if crossfade_frames <= 0:
            return 1.0
        span = end - start
        eff_cf = min(crossfade_frames, max(1, span // 2))
        if start > 0 and frame_idx < start + eff_cf:
            return s_curve_weight((frame_idx - start) / float(eff_cf))
        if end < total_frames and frame_idx >= end - eff_cf:
            return 1.0 - s_curve_weight((frame_idx - (end - eff_cf)) / float(eff_cf))
        return 1.0
    return 0.0


class HybridBedBuilder:
    """Blends original audio and isolated ``instrumental_sfx.wav`` with S-curve hybrid gating.

    Preserves 100% of original laughter, gunshots, ambience, and BGM in regions outside
    Vietnamese TTS cues (gaps > 500ms) while switching cleanly to the vocal-removed stem
    during speech regions (pre-padded 120ms, post-padded 180ms).
    """

    def __init__(
        self,
        *,
        pre_pad_ms: int = DEFAULT_PRE_PAD_MS,
        post_pad_ms: int = DEFAULT_POST_PAD_MS,
        min_original_gap_ms: int = DEFAULT_MIN_ORIGINAL_GAP_MS,
        default_crossfade_ms: int = DEFAULT_HYBRID_CROSSFADE_MS,
        ffmpeg_path: str | None = None,
    ) -> None:
        self._pre_pad_ms = max(0, pre_pad_ms)
        self._post_pad_ms = max(0, post_pad_ms)
        self._min_original_gap_ms = max(0, min_original_gap_ms)
        self._default_crossfade_ms = max(0, default_crossfade_ms)
        self._ffmpeg_path = ffmpeg_path

    def _prepare_matching_wavs(
        self,
        source_path: Path,
        inst_path: Path,
        tmp_dir: Path,
        cancel: Event | None,
    ) -> tuple[Path, Path, int, int]:
        src_wav = tmp_dir / "src.wav"
        ins_wav = tmp_dir / "ins.wav"
        if is_wav_file(source_path) and is_wav_file(inst_path):
            try:
                with wave.open(str(source_path), "rb") as s_r, wave.open(str(inst_path), "rb") as i_r:
                    if (
                        s_r.getcomptype() == "NONE"
                        and i_r.getcomptype() == "NONE"
                        and s_r.getsampwidth() == 2
                        and i_r.getsampwidth() == 2
                        and s_r.getframerate() == i_r.getframerate()
                        and s_r.getnchannels() == i_r.getnchannels()
                    ):
                        return source_path, inst_path, s_r.getframerate(), s_r.getnchannels()
            except wave.Error:
                pass
        ensure_pcm16_wav(
            source_path,
            src_wav,
            sample_rate=DEFAULT_SAMPLE_RATE,
            channels=2,
            ffmpeg_path=self._ffmpeg_path,
            cancel=cancel,
        )
        ensure_pcm16_wav(
            inst_path,
            ins_wav,
            sample_rate=DEFAULT_SAMPLE_RATE,
            channels=2,
            ffmpeg_path=self._ffmpeg_path,
            cancel=cancel,
        )
        return src_wav, ins_wav, DEFAULT_SAMPLE_RATE, 2

    def _stream_crossfade_wavs(
        self,
        src_wav: Path,
        ins_wav: Path,
        out_wav: Path,
        intervals_ms: Sequence[tuple[int, int]],
        crossfade_ms: int,
        sample_rate: int,
        channels: int,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> int:
        with wave.open(str(src_wav), "rb") as src_r, wave.open(str(ins_wav), "rb") as ins_r:
            total_frames = src_r.getnframes()
            intervals_frames = [
                (
                    max(0, round(s_ms * sample_rate / 1000.0)),
                    min(total_frames, round(e_ms * sample_rate / 1000.0)),
                )
                for s_ms, e_ms in intervals_ms
            ]
            cf_frames = round(crossfade_ms * sample_rate / 1000.0)
            with tempfile.TemporaryDirectory(dir=out_wav.parent, prefix=".v4-bed-") as tmp_out_dir:
                tmp_target = Path(tmp_out_dir) / "hybrid_bed.wav"
                with wave.open(str(tmp_target), "wb") as writer:
                    writer.setnchannels(channels)
                    writer.setsampwidth(2)
                    writer.setframerate(sample_rate)
                    frame_cursor = 0
                    while frame_cursor < total_frames:
                        check_cancel(cancel)
                        to_read = min(_STREAM_BLOCK_FRAMES, total_frames - frame_cursor)
                        src_samples = _read_pcm16_block(src_r, to_read)
                        ins_samples = _read_pcm16_block(ins_r, to_read)
                        out_block = _blend_pcm16_block(
                            src_samples,
                            ins_samples,
                            frame_cursor=frame_cursor,
                            channels=channels,
                            intervals_frames=intervals_frames,
                            cf_frames=cf_frames,
                            total_frames=total_frames,
                        )
                        writer.writeframes(out_block.tobytes())
                        frame_cursor += to_read
                        if total_frames > 0:
                            notify_progress(
                                on_progress,
                                10.0 + (frame_cursor / total_frames) * 85.0,
                                "Building S-curve hybrid audio bed",
                            )
                os.replace(tmp_target, out_wav)
        return round(total_frames * 1000.0 / sample_rate) if sample_rate > 0 else 0

    def build_hybrid_bed(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        output_wav_path: str,
        *,
        config: AudioConfig | None = None,
        crossfade_ms: int | None = None,
        pre_pad_ms: int | None = None,
        post_pad_ms: int | None = None,
        min_original_gap_ms: int | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> HybridBedResult:
        """Build the hybrid background bed WAV atomically at ``output_wav_path``."""
        check_cancel(cancel)
        source = validate_input_file(source_audio_path)
        target = validate_output_path(output_wav_path)
        target.parent.mkdir(parents=True, exist_ok=True)

        eff_cf = (
            crossfade_ms
            if crossfade_ms is not None
            else (config.gating_crossfade_ms if config is not None else self._default_crossfade_ms)
        )
        eff_pre = self._pre_pad_ms if pre_pad_ms is None else max(0, pre_pad_ms)
        eff_post = self._post_pad_ms if post_pad_ms is None else max(0, post_pad_ms)
        eff_gap = self._min_original_gap_ms if min_original_gap_ms is None else max(0, min_original_gap_ms)
        hybrid_enabled = config.hybrid_gating_enabled if config is not None else True
        audio_mode = config.audio_mode if config is not None else "instrumental"

        if audio_mode == "mute":
            return self._write_silent_bed(source, target, eff_cf, cancel, on_progress)

        if instrumental_path is None or not Path(instrumental_path).is_file():
            ensure_pcm16_wav(source, target, ffmpeg_path=self._ffmpeg_path, cancel=cancel)
            wav = read_wav_pcm16(target)
            notify_progress(on_progress, 100.0, "Using original audio bed (no instrumental stem)")
            return HybridBedResult(
                output_path=str(target),
                duration_ms=wav.duration_ms,
                sample_rate=wav.sample_rate,
                channels=wav.channels,
                gated_intervals_ms=(),
                crossfade_ms=eff_cf,
                used_hybrid_gating=False,
            )

        inst = validate_input_file(instrumental_path)
        if not hybrid_enabled:
            chosen = inst if audio_mode == "instrumental" else source
            ensure_pcm16_wav(chosen, target, ffmpeg_path=self._ffmpeg_path, cancel=cancel)
            wav = read_wav_pcm16(target)
            notify_progress(on_progress, 100.0, "Hybrid gating disabled; exported single bed")
            return HybridBedResult(
                output_path=str(target),
                duration_ms=wav.duration_ms,
                sample_rate=wav.sample_rate,
                channels=wav.channels,
                gated_intervals_ms=(),
                crossfade_ms=eff_cf,
                used_hybrid_gating=False,
            )

        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-hprep-") as tmp_dir:
            src_wav, ins_wav, sample_rate, channels = self._prepare_matching_wavs(
                source, inst, Path(tmp_dir), cancel
            )
            total_ms = wav_duration_ms(src_wav)
            intervals = compute_gating_intervals(
                cues,
                total_ms,
                pre_pad_ms=eff_pre,
                post_pad_ms=eff_post,
                min_original_gap_ms=eff_gap,
            )
            duration_ms = self._stream_crossfade_wavs(
                src_wav,
                ins_wav,
                target,
                intervals,
                eff_cf,
                sample_rate,
                channels,
                cancel,
                on_progress,
            )

        notify_progress(on_progress, 100.0, f"Hybrid bed ready ({len(intervals)} gated region(s))")
        return HybridBedResult(
            output_path=str(target),
            duration_ms=duration_ms,
            sample_rate=sample_rate,
            channels=channels,
            gated_intervals_ms=tuple(intervals),
            crossfade_ms=eff_cf,
            used_hybrid_gating=True,
        )

    def _write_silent_bed(
        self,
        source: Path,
        target: Path,
        crossfade_ms: int,
        cancel: Event | None,
        on_progress: ProgressFn | None,
    ) -> HybridBedResult:
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-mute-") as tmp_dir:
            probe_wav = Path(tmp_dir) / "probe.wav"
            ensure_pcm16_wav(source, probe_wav, ffmpeg_path=self._ffmpeg_path, cancel=cancel)
            with wave.open(str(probe_wav), "rb") as reader:
                sample_rate = reader.getframerate()
                channels = reader.getnchannels()
                total_frames = reader.getnframes()
        silent = array.array("h", [0]) * (total_frames * channels)
        write_wav_pcm16(target, silent, sample_rate, channels)
        duration_ms = round(total_frames * 1000.0 / sample_rate) if sample_rate > 0 else 0
        notify_progress(on_progress, 100.0, "Generated silent bed (mute mode)")
        return HybridBedResult(
            output_path=str(target),
            duration_ms=duration_ms,
            sample_rate=sample_rate,
            channels=channels,
            gated_intervals_ms=(),
            crossfade_ms=crossfade_ms,
            used_hybrid_gating=False,
        )


def _read_pcm16_block(reader: wave.Wave_read, frames: int) -> array.array[int]:
    raw = reader.readframes(frames)
    arr = array.array("h")
    arr.frombytes(raw)
    if sys.byteorder != "little":
        arr.byteswap()
    return arr


def _blend_pcm16_block(
    src_samples: array.array[int],
    ins_samples: array.array[int],
    *,
    frame_cursor: int,
    channels: int,
    intervals_frames: Sequence[tuple[int, int]],
    cf_frames: int,
    total_frames: int,
) -> array.array[int]:
    frames = len(src_samples) // channels
    ins_len = len(ins_samples)
    out = array.array("h", src_samples)
    for local_frame in range(frames):
        alpha = _interval_alpha_at_frame(frame_cursor + local_frame, intervals_frames, cf_frames, total_frames)
        if alpha <= 0.0:
            continue
        base = local_frame * channels
        if alpha >= 1.0:
            for c_idx in range(channels):
                pos = base + c_idx
                out[pos] = ins_samples[pos] if pos < ins_len else 0
            continue
        inv_alpha = 1.0 - alpha
        for c_idx in range(channels):
            pos = base + c_idx
            s_val = src_samples[pos]
            i_val = ins_samples[pos] if pos < ins_len else 0
            out[pos] = clamp_pcm16(s_val * inv_alpha + i_val * alpha)
    if sys.byteorder != "little":
        out.byteswap()
    return out


__all__ = [
    "DEFAULT_CHUNK_SECONDS",
    "DEFAULT_HYBRID_CROSSFADE_MS",
    "DEFAULT_MIN_ORIGINAL_GAP_MS",
    "DEFAULT_OVERLAP_SECONDS",
    "DEFAULT_POST_PAD_MS",
    "DEFAULT_PRE_PAD_MS",
    "ChunkInferenceFn",
    "ChunkedOverlapAddProcessor",
    "HybridBedBuilder",
    "HybridBedResult",
    "VocalSeparationMetadata",
    "VocalSeparator",
    "compute_gating_intervals",
]
