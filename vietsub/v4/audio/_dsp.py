"""Pure-stdlib WAV/PCM DSP utilities, path guards, and safe FFmpeg subprocess helpers.

Zero third-party imports at module load time so unit tests and CPU-only Windows
environments run cleanly without NumPy, ONNX Runtime, or optional audio libraries.
"""
from __future__ import annotations

import array
import hashlib
import importlib
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from types import ModuleType

from vietsub.core import fsio
from vietsub.v4.contracts.common import refuse_links
from vietsub.v4.interfaces.visual import ProgressFn

DEFAULT_SAMPLE_RATE = 48_000
VOICE_SAMPLE_RATE = 16_000
TTS_SAMPLE_RATE = 24_000
PCM16_MAX = 32767.0
PCM16_MIN = -32768
MAX_AUDIO_FILE_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB safety cap


class AudioPipelineError(RuntimeError):
    """Raised when an audio DSP, model, TTS, or FFmpeg stage fails."""


class AudioCancelledError(AudioPipelineError):
    """Raised when a caller-provided ``threading.Event`` cancels an audio stage."""


@dataclass(frozen=True)
class WavAudio:
    """In-memory signed 16-bit PCM waveform."""

    samples: array.array[int]
    sample_rate: int
    channels: int

    @property
    def frame_count(self) -> int:
        return len(self.samples) // max(1, self.channels)

    @property
    def duration_ms(self) -> int:
        if self.sample_rate <= 0:
            return 0
        return round(self.frame_count * 1000.0 / self.sample_rate)


def check_cancel(cancel: Event | None) -> None:
    """Raise :class:`AudioCancelledError` if ``cancel`` has been triggered."""
    if cancel is not None and cancel.is_set():
        raise AudioCancelledError("Audio pipeline stage was cancelled.")


def notify_progress(callback: ProgressFn | None, pct: float, message: str) -> None:
    """Safely invoke an optional progress callback with clamped percentage."""
    if callback is not None:
        clamped = max(0.0, min(100.0, float(pct)))
        callback(clamped, message)


def try_import(module_name: str) -> ModuleType | None:
    """Lazily import an optional heavy library; return ``None`` if unavailable."""
    try:
        return importlib.import_module(module_name)
    except Exception:  # noqa: BLE001 — optional AI libs may fail with OSError/DLL errors on Windows
        return None


def safe_model_filename(filename: str) -> str:
    """Validate that ``filename`` is a plain basename with no path separators or traversal."""
    cleaned = filename.strip()
    if (
        not cleaned
        or len(cleaned) > 200
        or cleaned in {".", ".."}
        or Path(cleaned).name != cleaned
        or any(ch in cleaned for ch in ("/", "\\", ":", "\x00"))
    ):
        raise ValueError(f"Invalid model filename: {filename!r}")
    return cleaned


def resolve_within_dir(base_dir: str | os.PathLike[str], relative_name: str) -> Path:
    """Resolve ``relative_name`` strictly inside ``base_dir`` and refuse symlinks/junctions."""
    root = Path(base_dir).resolve()
    refuse_links(root)
    candidate = (root / relative_name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Path traversal refused: {relative_name!r}") from exc
    refuse_links(candidate)
    return candidate


def validate_input_file(path: str | os.PathLike[str]) -> Path:
    """Verify an existing, non-empty, symlink-free input media path."""
    target = Path(path).resolve()
    refuse_links(target)
    if not target.is_file():
        raise FileNotFoundError(f"Audio input file not found: {target}")
    size = target.stat().st_size
    if size <= 0 or size > MAX_AUDIO_FILE_BYTES:
        raise ValueError(f"Audio input file size out of range: {size} bytes")
    return target


def validate_output_path(path: str | os.PathLike[str]) -> Path:
    """Verify an output path has no symlink/junction components and return its resolved Path."""
    target = Path(path).resolve()
    refuse_links(target)
    return target


def sha256_file(path: str | os.PathLike[str], *, cancel: Event | None = None) -> str:
    """Compute SHA-256 hex digest of a file in streaming 1 MiB chunks."""
    target = validate_input_file(path)
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        while True:
            check_cancel(cancel)
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def resolve_ffmpeg(explicit: str | None = None) -> str | None:
    """Locate ``ffmpeg`` binary from explicit override or ``PATH``."""
    if explicit:
        candidate = Path(explicit)
        if candidate.is_file():
            return str(candidate)
    found = shutil.which("ffmpeg")
    if found:
        return found
    for fallback in (r"C:\ffmpeg\bin\ffmpeg.exe", r"C:\ffmpeg\ffmpeg.exe"):
        if Path(fallback).is_file():
            return fallback
    return None


def resolve_ffprobe(explicit: str | None = None, ffmpeg_path: str | None = None) -> str | None:
    """Locate ``ffprobe`` binary from explicit override, sibling of ``ffmpeg``, or ``PATH``."""
    if explicit and Path(explicit).is_file():
        return str(Path(explicit))
    if ffmpeg_path:
        sibling = Path(ffmpeg_path).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    found = shutil.which("ffprobe")
    if found:
        return found
    for fallback in (r"C:\ffmpeg\bin\ffprobe.exe", r"C:\ffmpeg\ffprobe.exe"):
        if Path(fallback).is_file():
            return fallback
    return None


def _terminate_process(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


def run_process(
    argv: Sequence[str],
    *,
    cancel: Event | None = None,
    timeout: float = 300.0,
    cwd: str | os.PathLike[str] | None = None,
    max_output_bytes: int = 8 * 1024 * 1024,
) -> tuple[bytes, bytes]:
    """Run ``argv`` safely without a shell, supporting cancellation and bounded output."""
    if not argv:
        raise ValueError("Command argv must not be empty.")
    if timeout <= 0 or not math.isfinite(timeout):
        raise ValueError("Process timeout must be positive and finite.")
    check_cancel(cancel)
    creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    proc: subprocess.Popen[bytes] | None = None
    with tempfile.TemporaryFile() as out_file, tempfile.TemporaryFile() as err_file:
        try:
            proc = subprocess.Popen(
                [os.fspath(item) for item in argv],
                stdin=subprocess.DEVNULL,
                stdout=out_file,
                stderr=err_file,
                shell=False,
                cwd=os.fspath(cwd) if cwd is not None else None,
                creationflags=creationflags,
            )
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                check_cancel(cancel)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Audio process exceeded timeout ({timeout:g}s).")
                try:
                    proc.wait(timeout=min(0.05, max(0.005, remaining)))
                except subprocess.TimeoutExpired:
                    pass
                if out_file.tell() > max_output_bytes or err_file.tell() > max_output_bytes:
                    raise AudioPipelineError("Audio subprocess produced excessive output.")
            check_cancel(cancel)
            out_file.seek(0)
            err_file.seek(0)
            stdout_data = out_file.read(max_output_bytes)
            stderr_data = err_file.read(max_output_bytes)
            if proc.returncode != 0:
                tail = stderr_data.decode("utf-8", errors="replace")[-1200:].strip()
                raise AudioPipelineError(
                    f"Command {Path(argv[0]).name} failed (exit {proc.returncode}): {tail}"
                )
            return stdout_data, stderr_data
        finally:
            if proc is not None:
                _terminate_process(proc)


def detect_rubberband(ffmpeg_path: str | None) -> bool:
    """Return True if ``ffmpeg_path`` supports the ``rubberband`` audio filter."""
    if not ffmpeg_path:
        return False
    try:
        run_process(
            [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=24000:cl=mono:d=0.05",
                "-af",
                "rubberband=tempo=1.0:pitch=1.0:formant=preserved:pitchq=quality",
                "-f",
                "null",
                "-",
            ],
            timeout=10.0,
        )
        return True
    except (AudioPipelineError, OSError, TimeoutError):
        return False


def is_wav_file(path: str | os.PathLike[str]) -> bool:
    """Inspect the first 12 bytes to check whether ``path`` is a RIFF/WAVE file."""
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(12)
        return len(header) == 12 and header[:4] == b"RIFF" and header[8:12] == b"WAVE"
    except OSError:
        return False


def read_wav_pcm16(path: str | os.PathLike[str]) -> WavAudio:
    """Read an uncompressed 16-bit PCM WAV file into :class:`WavAudio`."""
    target = validate_input_file(path)
    try:
        with wave.open(str(target), "rb") as reader:
            channels = reader.getnchannels()
            sampwidth = reader.getsampwidth()
            sample_rate = reader.getframerate()
            comptype = reader.getcomptype()
            if comptype != "NONE" or sampwidth != 2 or channels < 1 or sample_rate <= 0:
                raise AudioPipelineError(
                    f"Unsupported WAV format (ch={channels}, sw={sampwidth}, sr={sample_rate}, comp={comptype})."
                )
            raw = reader.readframes(reader.getnframes())
    except wave.Error as exc:
        raise AudioPipelineError(f"Invalid WAV file {target.name}: {exc}") from exc
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    return WavAudio(samples=samples, sample_rate=sample_rate, channels=channels)


def write_wav_pcm16(
    path: str | os.PathLike[str],
    samples: array.array[int] | Sequence[int],
    sample_rate: int,
    channels: int = 1,
) -> Path:
    """Atomically write signed 16-bit PCM WAV samples to ``path``."""
    target = validate_output_path(path)
    if sample_rate <= 0 or channels < 1:
        raise ValueError("sample_rate and channels must be positive.")
    pcm = samples if isinstance(samples, array.array) and samples.typecode == "h" else array.array("h", samples)
    if sys.byteorder != "little":
        pcm = array.array("h", pcm)
        pcm.byteswap()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".v4-wav-") as tmp_dir:
        tmp_wav = Path(tmp_dir) / "out.wav"
        with wave.open(str(tmp_wav), "wb") as writer:
            writer.setnchannels(channels)
            writer.setsampwidth(2)
            writer.setframerate(sample_rate)
            writer.writeframes(pcm.tobytes())
        raw_bytes = tmp_wav.read_bytes()
    return fsio.write_bytes_atomic(target, raw_bytes, prefix=".v4-wav-", guard=refuse_links)


def wav_duration_ms(path: str | os.PathLike[str]) -> int:
    """Return WAV duration in milliseconds directly from the header."""
    target = validate_input_file(path)
    with wave.open(str(target), "rb") as reader:
        rate = reader.getframerate()
        frames = reader.getnframes()
        return round(frames * 1000.0 / rate) if rate > 0 else 0


def ensure_pcm16_wav(
    source_path: str | os.PathLike[str],
    target_wav_path: str | os.PathLike[str],
    *,
    sample_rate: int | None = None,
    channels: int | None = None,
    ffmpeg_path: str | None = None,
    cancel: Event | None = None,
) -> Path:
    """Convert any audio/video file to PCM16 WAV, or fast-copy if already matching WAV."""
    src = validate_input_file(source_path)
    dst = validate_output_path(target_wav_path)
    if is_wav_file(src):
        try:
            with wave.open(str(src), "rb") as reader:
                cur_sr = reader.getframerate()
                cur_ch = reader.getnchannels()
                cur_sw = reader.getsampwidth()
                cur_comp = reader.getcomptype()
            sr_ok = sample_rate is None or cur_sr == sample_rate
            ch_ok = channels is None or cur_ch == channels
            if cur_comp == "NONE" and cur_sw == 2 and sr_ok and ch_ok:
                if src == dst:
                    return dst
                dst.parent.mkdir(parents=True, exist_ok=True)
                fsio.write_bytes_atomic(dst, src.read_bytes(), prefix=".v4-wav-", guard=refuse_links)
                return dst
        except wave.Error:
            pass
    ffmpeg = resolve_ffmpeg(ffmpeg_path)
    if not ffmpeg:
        if is_wav_file(src):
            wav = read_wav_pcm16(src)
            converted = _resample_and_remix_pcm16(
                wav,
                target_rate=sample_rate or wav.sample_rate,
                target_channels=channels or wav.channels,
            )
            return write_wav_pcm16(dst, converted.samples, converted.sample_rate, converted.channels)
        raise AudioPipelineError("FFmpeg is required to decode non-WAV media files.")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix=".v4-dec-") as tmp_dir:
        tmp_out = Path(tmp_dir) / "decoded.wav"
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(src), "-vn"]
        if sample_rate is not None:
            cmd.extend(["-ar", str(sample_rate)])
        if channels is not None:
            cmd.extend(["-ac", str(channels)])
        cmd.extend(["-c:a", "pcm_s16le", "-f", "wav", str(tmp_out)])
        run_process(cmd, cancel=cancel, timeout=300.0)
        os.replace(tmp_out, dst)
    return dst


def _resample_and_remix_pcm16(wav: WavAudio, *, target_rate: int, target_channels: int) -> WavAudio:
    """Pure-stdlib linear resampler and mono/stereo converter for fallback paths."""
    mono = to_mono_floats(wav)
    if target_rate != wav.sample_rate and mono:
        ratio = wav.sample_rate / float(target_rate)
        out_frames = max(1, round(len(mono) / ratio))
        resampled: list[float] = []
        last_idx = len(mono) - 1
        for idx in range(out_frames):
            pos = idx * ratio
            lo = min(last_idx, int(pos))
            hi = min(last_idx, lo + 1)
            frac = pos - lo
            resampled.append(mono[lo] * (1.0 - frac) + mono[hi] * frac)
        mono = resampled
    out = array.array("h")
    if target_channels == 1:
        for val in mono:
            out.append(clamp_pcm16(val * PCM16_MAX))
    else:
        for val in mono:
            sample = clamp_pcm16(val * PCM16_MAX)
            for _ in range(target_channels):
                out.append(sample)
    return WavAudio(samples=out, sample_rate=target_rate, channels=target_channels)


def clamp_pcm16(value: float) -> int:
    """Round and clamp a float sample into signed 16-bit PCM range."""
    rounded = round(value)
    if rounded > 32767:
        return 32767
    if rounded < PCM16_MIN:
        return PCM16_MIN
    return rounded


def db_to_linear(db: float) -> float:
    """Convert decibels to a linear amplitude ratio."""
    return 10.0 ** (db / 20.0)


def linear_to_db(amplitude: float, floor_db: float = -96.0) -> float:
    """Convert a linear amplitude ratio to decibels, clamped at ``floor_db``."""
    if amplitude <= 0.0:
        return floor_db
    return max(floor_db, 20.0 * math.log10(amplitude))


def to_mono_floats(wav: WavAudio) -> list[float]:
    """Convert a :class:`WavAudio` waveform to normalized mono floats in ``[-1.0, 1.0]``."""
    inv = 1.0 / 32768.0
    if wav.channels == 1:
        return [sample * inv for sample in wav.samples]
    ch = wav.channels
    samples = wav.samples
    frames = len(samples) // ch
    scale = inv / ch
    return [sum(samples[i * ch : (i + 1) * ch]) * scale for i in range(frames)]


def slice_mono_ms(mono: Sequence[float], sample_rate: int, start_ms: int, end_ms: int) -> list[float]:
    """Slice a normalized mono float sequence by ``[start_ms, end_ms]``."""
    start_idx = max(0, round(start_ms * sample_rate / 1000.0))
    end_idx = min(len(mono), round(end_ms * sample_rate / 1000.0))
    if end_idx <= start_idx:
        return []
    return list(mono[start_idx:end_idx])


def rms_energy(samples: Sequence[float]) -> float:
    """Root-mean-square amplitude in ``[0.0, 1.0]``."""
    if not samples:
        return 0.0
    total = 0.0
    for val in samples:
        total += val * val
    return math.sqrt(total / len(samples))


def zero_crossing_rate(samples: Sequence[float]) -> float:
    """Fraction of adjacent sample pairs that cross zero."""
    n = len(samples)
    if n < 2:
        return 0.0
    crossings = 0
    prev = samples[0]
    for cur in samples[1:]:
        if (prev >= 0.0) != (cur >= 0.0):
            crossings += 1
        prev = cur
    return crossings / float(n - 1)


def _frame_f0_autocorr(frame: Sequence[float], sample_rate: int, min_hz: float, max_hz: float) -> float | None:
    """Estimate pitch (Hz) of one voiced frame via normalized autocorrelation."""
    n = len(frame)
    min_lag = max(2, int(sample_rate / max_hz))
    max_lag = min(n - 2, int(sample_rate / min_hz))
    if max_lag <= min_lag:
        return None
    mean_val = sum(frame) / n
    centered = [x - mean_val for x in frame]
    energy = sum(x * x for x in centered)
    if energy < 1e-7:
        return None
    corr: list[float] = [0.0] * (max_lag + 2)
    best_lag = -1
    best_val = -1.0
    for lag in range(min_lag, max_lag + 1):
        dot = 0.0
        for idx in range(n - lag):
            dot += centered[idx] * centered[idx + lag]
        norm = dot / energy
        corr[lag] = norm
        if norm > best_val:
            best_val = norm
            best_lag = lag
    if best_lag < min_lag or best_val < 0.35:
        return None
    refined = float(best_lag)
    if min_lag < best_lag < max_lag:
        left = corr[best_lag - 1]
        center = corr[best_lag]
        right = corr[best_lag + 1]
        denom = left - 2.0 * center + right
        if abs(denom) > 1e-12:
            refined += max(-0.5, min(0.5, 0.5 * (left - right) / denom))
    return sample_rate / refined if refined > 0.0 else None


def estimate_median_f0_hz(
    samples: Sequence[float],
    sample_rate: int,
    *,
    min_hz: float = 65.0,
    max_hz: float = 450.0,
    frame_ms: int = 32,
    hop_ms: int = 16,
    energy_threshold: float = 0.015,
) -> float:
    """Estimate median fundamental frequency (Hz) across voiced frames using autocorrelation."""
    if not samples or sample_rate <= 0:
        return 0.0
    frame_len = max(64, int(sample_rate * frame_ms / 1000))
    hop_len = max(32, int(sample_rate * hop_ms / 1000))
    if len(samples) < frame_len:
        f0 = _frame_f0_autocorr(samples, sample_rate, min_hz, max_hz)
        return f0 or 0.0
    estimates: list[float] = []
    pos = 0
    while pos + frame_len <= len(samples) and len(estimates) < 80:
        frame = samples[pos : pos + frame_len]
        if rms_energy(frame) >= energy_threshold:
            f0 = _frame_f0_autocorr(frame, sample_rate, min_hz, max_hz)
            if f0 is not None:
                estimates.append(f0)
        pos += hop_len
    if not estimates:
        return 0.0
    estimates.sort()
    mid = len(estimates) // 2
    if len(estimates) % 2 == 1:
        return estimates[mid]
    return 0.5 * (estimates[mid - 1] + estimates[mid])


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length vectors in ``[-1.0, 1.0]``."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a_val, b_val in zip(vec_a, vec_b, strict=True):
        dot += a_val * b_val
        norm_a += a_val * a_val
        norm_b += b_val * b_val
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    return max(-1.0, min(1.0, dot / denom)) if denom > 1e-12 else 0.0


def s_curve_weight(t: float) -> float:
    """Smooth raised-cosine S-curve in ``[0.0, 1.0]`` for click-free crossfades."""
    clamped = max(0.0, min(1.0, t))
    return 0.5 * (1.0 - math.cos(math.pi * clamped))


def trim_silence_pcm16(
    wav: WavAudio,
    *,
    threshold_db: float = -38.0,
    frame_ms: int = 10,
    pad_ms: int = 20,
) -> tuple[WavAudio, int, int]:
    """Trim leading and trailing silence by frame RMS energy threshold.

    Returns ``(trimmed_wav, trimmed_leading_ms, trimmed_trailing_ms)``.
    """
    mono = to_mono_floats(wav)
    if not mono:
        return wav, 0, 0
    frame_len = max(1, int(wav.sample_rate * frame_ms / 1000))
    threshold = db_to_linear(threshold_db)
    total_frames = len(mono)
    first_active: int | None = None
    last_active: int | None = None
    for pos in range(0, total_frames, frame_len):
        if rms_energy(mono[pos : pos + frame_len]) >= threshold:
            if first_active is None:
                first_active = pos
            last_active = min(total_frames, pos + frame_len)
    if first_active is None or last_active is None:
        return wav, 0, 0
    pad_frames = int(wav.sample_rate * pad_ms / 1000)
    start_frame = max(0, first_active - pad_frames)
    end_frame = min(total_frames, last_active + pad_frames)
    if start_frame == 0 and end_frame == total_frames:
        return wav, 0, 0
    ch = wav.channels
    sliced = array.array("h", wav.samples[start_frame * ch : end_frame * ch])
    lead_ms = round(start_frame * 1000.0 / wav.sample_rate)
    trail_ms = round((total_frames - end_frame) * 1000.0 / wav.sample_rate)
    return WavAudio(samples=sliced, sample_rate=wav.sample_rate, channels=ch), lead_ms, trail_ms


def atempo_chain_safe(speed: float) -> str:
    """Build an FFmpeg ``atempo`` chain whose every stage stays inside ``[0.5, 2.0]``."""
    if isinstance(speed, bool) or not math.isfinite(speed) or not (1.0 / 64.0) <= speed <= 64.0:
        raise ValueError(f"atempo speed out of safe bounds: {speed!r}")
    remaining = float(speed)
    factors: list[float] = []
    while remaining > 2.0 + 1e-9:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5 - 1e-9:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={factor:.8g}" for factor in factors)
