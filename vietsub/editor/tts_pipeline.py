"""Bounded concurrent cue fetching and batched FFmpeg timeline assembly.

The coordinator alone publishes progress and the final WAV. Worker services own
provider state; raw cache locks are shared. Legacy custom adapters remain serial
unless they explicitly advertise concurrent_safe; unsafe fallbacks are serialized.
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import copy
import json
import os
from pathlib import Path
from queue import Empty, Queue
import tempfile
import threading
import time
import wave

from vietsub.core.srt_review import is_interjection_only

from .alignment import (
    cue_audio_filter,
    cue_windows,
    parse_srt,
    plan_cue_schedule,
)
from .audio import detect_rubberband, speech_effects
from .capcut_tts import TTSCancelled, TTSError, TTSTimeout, check_cancel

CHUNK_CUES = 200
MAX_TRACK_BYTES = 8 * 1024 * 1024
TRACK_LIMITS = {
    "max_cues": 20_000,
    "max_total_text": 2_000_000,
    "max_duration_ms": 12 * 3_600_000,
    "max_chars": MAX_TRACK_BYTES,
}


class CombinedCancel:
    def __init__(self, parent, stop):
        self.parent, self.stop = parent, stop

    def is_set(self):
        if self.stop.is_set():
            return True
        return bool(self.parent and (self.parent.is_set() if hasattr(self.parent, "is_set") else self.parent()))

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set():
            left = end - time.monotonic()
            if left <= 0:
                break
            self.stop.wait(min(.05, left))
        return self.is_set()


class AdaptiveThrottle:
    """Reduce only new admissions on 429; never cancel valid in-flight cues."""
    def __init__(self, maximum, *, clock=time.monotonic, cooldown=.4):
        self.maximum = maximum
        self.limit = maximum
        self.clock, self.cooldown = clock, cooldown
        self.until = 0.0
        self.successes = 0

    def rate_limited(self):
        now = self.clock()
        if now < self.until:
            return False  # The HTTP failure and its retry log are one incident.
        self.limit = max(1, self.limit // 2)
        self.until = now + self.cooldown
        self.successes = 0
        return True

    def success(self):
        self.successes += 1
        if self.clock() >= self.until and self.successes >= 3 and self.limit < self.maximum:
            self.limit += 1
            self.successes = 0

    def ready(self):
        return self.clock() >= self.until


def safe_workers(service, provider):
    from .providers import max_workers, tts_names, tts_spec
    maximum = max_workers(tts_spec(provider)) if provider in tts_names() else 8
    value = service.workers.get(provider, 1)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"TTS workers for {provider} must be an integer from 1 to {maximum}")
    return value


def fetch_cues(service, cues, voice, provider, speed, pitch, allow_fallback, *, before=0, total=None, fallback=None,
               throttle=None):
    """Results by source index, and the Edge voice a CapCut failure switched to (None when it did not).

    Progress counts actual completions, not order, after ``before`` of ``total`` cues of the track.
    """
    count = len(cues)
    total = total or count
    maximum = safe_workers(service, provider)
    throttle = AdaptiveThrottle(maximum) if throttle is None else throttle
    stop, events, local = threading.Event(), Queue(), threading.local()
    cancel = CombinedCancel(service.cancel, stop)
    executor = ThreadPoolExecutor(max_workers=maximum, thread_name_prefix="tts-cue")
    from .providers import tts_names, tts_spec
    label = tts_spec(provider).label if provider in tts_names() else provider
    completed, next_index = 0, 0
    pending, results = {}, {}

    def fetch(cue, effective_provider, effective_voice):
        check_cancel(cancel)
        if not hasattr(local, "service"):
            child = copy.copy(service)
            child.cancel, child.progress = cancel, events.put
            child._cue_progress, child._raw_only, child._track_active = {}, True, False
            child._track_fallback = None
            child.providers = {name: adapter.fork(cancel=cancel, progress=child._provider_progress)
                               if getattr(adapter, "concurrent_safe", False) and callable(getattr(adapter, "fork", None)) else adapter
                               for name, adapter in service.providers.items()}
            local.service = child
        return local.service._speech(cue["text"], effective_voice, effective_provider, speed, pitch, allow_fallback)

    def drain():
        while True:
            try:
                event = events.get_nowait()
            except Empty:
                return
            if event.get("http_status") == 429 and throttle.rate_limited():
                service._emit(stage="tts_throttle", provider=provider, workers=throttle.limit,
                              message=f"{label} HTTP 429: tạm giảm còn {throttle.limit} luồng; giãn nhịp {throttle.cooldown:g}s.")
            service._emit(**event)

    try:
        service._cue_update(current=before + 1, completed=before, total=total)
        service._emit(stage="tts_cue", provider=provider)
        while pending or next_index < count:
            check_cancel(cancel)
            if service._deadline is not None and time.monotonic() >= service._deadline:
                raise TTSTimeout("SRT speech track exceeded its bounded deadline")
            drain()
            while next_index < count and len(pending) < throttle.limit and throttle.ready():
                effective_provider, effective_voice = ("edge_tts", fallback) if fallback else (provider, voice)
                future = executor.submit(fetch, cues[next_index], effective_provider, effective_voice)
                pending[future] = next_index
                next_index += 1
            if not pending:
                cancel.wait(.05)
                continue
            done, _ = wait(pending, timeout=.05, return_when=FIRST_COMPLETED)
            drain()
            for future in sorted(done, key=lambda item: pending[item]):
                index = pending.pop(future)
                result = future.result()
                results[index] = result
                if provider == "capcut_internal" and result["provider"] == "edge_tts" and allow_fallback and not fallback:
                    fallback = result["voice"]
                    service._emit(stage="tts_fallback", provider="edge_tts",
                                  message="Đã chuyển sang Edge-TTS cho các câu chưa gửi; giữ kết quả các câu đang chạy.")
                completed += 1
                throttle.success()
                service._cue_update(current=before + completed, completed=before + completed, total=total)
                service._emit(stage="tts_cue_done", provider=result["provider"])
        drain()
        return [results[index] for index in range(count)], fallback
    finally:
        stop.set()
        for future in pending:
            future.cancel()
        # Do not let executor.__exit__ block cancellation on an external adapter.
        # Built-in HTTP/process workers observe CombinedCancel within 50-100ms.
        executor.shutdown(wait=False, cancel_futures=True)


def recover_batch(service, items, directory, speed, pitch, allow_fallback, recovered):
    """Keep the fast batch path; bisect only failed batches to isolate bad audio."""
    items = [(cue, recovered.get(raw["path"], raw)) for cue, raw in items]
    try:
        return canonical_batch(service, items, directory, speed, pitch)
    except (TTSCancelled, TTSTimeout):
        raise
    except TTSError as error:
        if len(items) > 1:
            middle = len(items) // 2
            return (recover_batch(service, items[:middle], directory, speed, pitch, allow_fallback, recovered)
                    + recover_batch(service, items[middle:], directory, speed, pitch, allow_fallback, recovered))
        cue, raw = items[0]
        service._invalidate_raw(raw)
        if not allow_fallback or raw["provider"] != "capcut_internal":
            raise
        fallback_voice = service._fallback_voice(raw.get("cache_voice", raw["voice"]))
        service._emit(stage="tts_fallback", provider="edge_tts", level="warning",
                      message=f"Audio CapCut không giải mã được ({error}); chuyển câu {cue['index']} sang Edge-TTS.")
        replacement = service._raw_cache(cue["text"], fallback_voice, "edge_tts")
        replacement["warnings"] = [*replacement["warnings"],
            f"CapCut audio could not be decoded; used optional Edge voice {fallback_voice}. Voice/timbre may differ."]
        recovered[raw["path"]] = replacement
        return recover_batch(service, [(cue, replacement)], directory, speed, pitch, False, recovered)


def canonical_batch(service, items, directory, speed, pitch):
    """One decode/effects process for <=25 cues; no per-cue ffprobe spawn."""
    from .tts import SAMPLE_RATE, _atomic_json, _wav_info, audio_demuxer, cache_key
    from vietsub.manifest import _safe_path
    inputs, outputs, filters, pending, results = [], [], [], [], []
    cached_info, pending_positions = {}, {}
    use_formant = bool(pitch) and detect_rubberband(service.ffmpeg)
    effects = speech_effects(speed, pitch, sample_rate=SAMPLE_RATE, mono_s16=True, preserve_formant=use_formant)
    for position, (cue, raw) in enumerate(items):
        check_cancel(service.cancel)
        key = cache_key(cue["text"], raw["provider"], raw.get("cache_voice", raw["voice"]), speed, pitch,
                        preserve_formant=use_formant)
        cached, metadata = service.cache_dir / (key + ".wav"), service.cache_dir / (key + ".json")
        _safe_path(str(cached)); _safe_path(str(metadata))
        info = cached_info.get(key)
        if info is None and key not in pending_positions and cached.is_file() and metadata.is_file():
            try:
                if metadata.stat().st_size > 16384:
                    raise ValueError("Metadata limit")
                data = json.loads(metadata.read_text(encoding="utf-8"))
                if data.get("sha256") != service._digest(cached):
                    raise ValueError("Cache mismatch")
                info = _wav_info(cached)
                os.utime(cached, None)
                cached_info[key] = info
            except TTSCancelled:
                raise
            except (OSError, ValueError, TTSError, AttributeError):
                pass
        results.append({**raw, "path": str(cached), **(info or {})})
        if info is not None:
            continue
        if key in pending_positions:
            pending_positions[key].append(position)
            continue
        index = len(pending)
        target = directory / f"normalized-{position}.wav"
        inputs += ["-protocol_whitelist", "file,pipe", "-f", audio_demuxer(raw["path"]), "-i", raw["path"]]
        filters.append(f"[{index}:a:0]{effects}[cue{index}]")
        outputs += ["-map", f"[cue{index}]", "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", "-t", "600", "-f", "wav", str(target)]
        pending_positions[key] = [position]
        pending.append((key, target, cached, metadata))
    if pending:
        service._ffmpeg(["-filter_complex_threads", "1", *inputs, "-filter_complex", ";".join(filters), *outputs])
        for key, target, cached, metadata in pending:
            check_cancel(service.cancel)
            info = _wav_info(target)
            if info["duration_ms"] >= 600000:
                raise TTSError("Cue audio exceeds the 10-minute processed duration limit")
            positions = pending_positions[key]
            result = results[positions[0]]
            data = {field: result[field] for field in ("provider", "voice", "warnings")}
            data["sha256"] = service._digest(target)
            os.replace(target, cached)
            _atomic_json(metadata, data)
            for position in positions:
                results[position].update(info)
    return results


def align_batch(service, items, canonical, directory, *, cursor_ms=0, next_batch_start_ms=None):
    from .tts import SAMPLE_RATE
    cues = [cue for cue, _ in items]
    durations = [result["duration_ms"] for result in canonical]
    schedule = plan_cue_schedule(
        cues,
        durations,
        cursor_ms=cursor_ms,
        next_batch_start_ms=next_batch_start_ms,
        max_speed=service.max_fit_speed,
        max_shift_ms=getattr(service, "max_shift_ms", 350),
        min_gap_ms=getattr(service, "min_cue_gap_ms", 20),
        fade_out_ms=getattr(service, "fade_out_ms", 20),
    )
    active_entries = [
        (cue, result, entry)
        for (cue, _), result, entry in zip(items, canonical, schedule)
        if not entry["skip"] and entry["play_end_ms"] > entry["play_start_ms"]
    ]
    if not active_entries:
        return None, schedule, cursor_ms, cursor_ms
    start = min(entry["play_start_ms"] for _, _, entry in active_entries)
    end = max(entry["play_end_ms"] for _, _, entry in active_entries)
    last_entry = active_entries[-1][2]
    if not last_entry["trimmed"] and last_entry["speed"] > 1.0:
        # Leave a tiny WSOLA slack buffer so FFmpeg atempo rounding never clips the final syllable.
        min_gap_ms = getattr(service, "min_cue_gap_ms", 20)
        if next_batch_start_ms is None:
            end += 40
        else:
            slack = min(40, max(0, next_batch_start_ms - min_gap_ms - end))
            end += slack
    inputs, filters = [], []
    for index, (_cue, result, entry) in enumerate(active_entries):
        play_ms = max(1, entry["play_end_ms"] - entry["play_start_ms"])
        delay_ms = max(0, entry["play_start_ms"] - start)
        inputs += ["-protocol_whitelist", "file,pipe", "-f", "wav", "-i", result["path"]]
        cue_filter = cue_audio_filter(
            play_ms,
            speed=entry["speed"],
            start_ms=delay_ms,
            trim=entry["trimmed"],
            fade_out_ms=entry["fade_out_ms"],
        )
        filters.append(f"[{index}:a:0]{cue_filter}[cue{index}]")
    labels = "".join(f"[cue{index}]" for index in range(len(active_entries)))
    filters.append(f"{labels}amix=inputs={len(active_entries)}:duration=longest:normalize=0,"
                   f"apad,atrim=end_sample={(end - start) * SAMPLE_RATE // 1000}[batch]")
    target = directory / "aligned.wav"
    service._ffmpeg(["-filter_complex_threads", "1", *inputs, "-filter_complex", ";".join(filters), "-map", "[batch]",
                     "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav", str(target)])
    return target, schedule, start, end


def read_track_cues(source):
    """The cues of a long SRT, within the capacity of a chunked track (``TRACK_LIMITS``)."""
    from .alignment import AlignmentError
    if source.stat().st_size > MAX_TRACK_BYTES:
        raise AlignmentError("SRT exceeds the 8 MiB input limit")
    return cue_windows(parse_srt(source.read_text(encoding="utf-8-sig"), allow_empty=True, **TRACK_LIMITS))


def synthesize_srt(service, srt_path, output_path, *, voice, provider, speed, pitch, allow_fallback):
    """The voice track of an SRT, ``CHUNK_CUES`` cues at a time.

    Each chunk is fetched in parallel, then aligned and appended in FFmpeg batches before
    the next one starts, so a long video keeps its cache, memory and progress bounded. A
    chunk gets its own ``track_timeout`` budget; a CapCut-to-Edge switch carries over.
    """
    from .tts import SAMPLE_RATE, _number, speech_text
    from .alignment import AlignmentError
    from vietsub.manifest import _safe_path
    source, output = Path(srt_path), Path(output_path)
    if output.suffix.lower() != ".wav":
        raise ValueError("Aligned SRT output must use .wav")
    cues = read_track_cues(source)
    skip_interjections = getattr(service, "skip_interjections", True)
    interjection_indices = set()
    for cue in cues:
        raw_text = cue["text"]
        if skip_interjections and is_interjection_only(raw_text):
            interjection_indices.add(cue["index"])
            cue["text"] = ""
        else:
            cue["text"] = speech_text(raw_text)
    speakable = [cue for cue in cues if cue["text"] and cue["window_ms"]]
    if not speakable:
        raise AlignmentError("Phụ đề không có câu chứa chữ hoặc số để tạo giọng.")
    speed, pitch = _number(speed, "speed", .5, 2), _number(pitch, "pitch", -12, 12)
    throttle = AdaptiveThrottle(safe_workers(service, provider))
    if type(service.batch_size) is not int or not 1 <= service.batch_size <= 30:
        raise ValueError("TTS batch_size must be from 1 to 30")
    _safe_path(str(service.cache_dir))
    service.cache_dir.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    previous_deadline, previous_progress = service._deadline, service._cue_progress
    deadline = time.monotonic() + service.track_timeout
    service._deadline = min(previous_deadline, deadline) if previous_deadline is not None else deadline
    temporary = None
    published = False
    warnings, records, providers = [], {}, set()

    def checkpoint():
        check_cancel(service.cancel)
        if time.monotonic() >= service._deadline:
            raise TTSTimeout("SRT speech track exceeded its bounded deadline")

    def silence(track, frames):
        while frames > 0:
            checkpoint()
            count = min(frames, SAMPLE_RATE)
            track.writeframesraw(b"\x00" * (count * 2))
            frames -= count

    def batches():
        """(cue, raw audio) batches of the whole track, fetching one chunk at a time."""
        fallback = None
        for first in range(0, len(speakable), CHUNK_CUES):
            budget = time.monotonic() + service.track_timeout
            service._deadline = min(previous_deadline, budget) if previous_deadline is not None else budget
            checkpoint()
            chunk = speakable[first:first + CHUNK_CUES]
            raw, fallback = fetch_cues(service, chunk, voice, provider, speed, pitch, allow_fallback,
                                       before=first, total=len(speakable), fallback=fallback, throttle=throttle)
            for offset in range(0, len(chunk), service.batch_size):
                yield first + offset, list(zip(chunk[offset:offset + service.batch_size], raw[offset:offset + service.batch_size]))
            if first + CHUNK_CUES < len(speakable):
                try:
                    service.prune_cache()
                except (OSError, ValueError):
                    pass

    try:
        checkpoint()
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".tts-track-", suffix=".wav", delete=False) as stream:
            temporary = Path(stream.name)
        with tempfile.TemporaryDirectory(prefix=".tts-batch-", dir=service.cache_dir) as temp, wave.open(str(temporary), "wb") as track:
            directory = Path(temp)
            track.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            written = 0
            cursor_ms = 0
            recovered = {}
            min_gap_ms = getattr(service, "min_cue_gap_ms", 20)
            for offset, items in batches():
                checkpoint()
                service._emit(stage="tts_align", provider=provider,
                              message=f"Đang căn giọng theo lô: {offset + 1}–{offset + len(items)}/{len(speakable)} câu.")
                normalized = recover_batch(service, items, directory, speed, pitch, allow_fallback, recovered)
                next_pos = offset + len(items)
                next_batch_start = speakable[next_pos]["start_ms"] if next_pos < len(speakable) else None
                aligned, fits, start, end = align_batch(
                    service,
                    items,
                    normalized,
                    directory,
                    cursor_ms=cursor_ms,
                    next_batch_start_ms=next_batch_start,
                )
                if aligned is not None and end > start:
                    start_frame, end_frame = start * SAMPLE_RATE // 1000, end * SAMPLE_RATE // 1000
                    silence(track, max(0, start_frame - written))
                    copied = 0
                    with wave.open(str(aligned), "rb") as segment:
                        while copied < end_frame - start_frame:
                            checkpoint()
                            data = segment.readframes(min(SAMPLE_RATE, end_frame - start_frame - copied))
                            if not data:
                                break
                            track.writeframesraw(data)
                            copied += len(data) // 2
                    silence(track, end_frame - start_frame - copied)
                    written = max(written, end_frame)
                    cursor_ms = end + (min_gap_ms if next_batch_start is not None and end + min_gap_ms > next_batch_start else 0)
                for (cue, _), result, fit in zip(items, normalized, fits):
                    providers.add(result["provider"])
                    cue_warnings = [*result["warnings"], *fit["warnings"]]
                    warnings.extend(f"Cue {cue['index']}: {warning}" for warning in cue_warnings)
                    records[cue["index"]] = {key: cue[key] for key in ("index", "start_ms", "end_ms", "window_ms")}
                    records[cue["index"]].update(
                        provider=result["provider"],
                        voice=result["voice"],
                        fit_speed=fit["speed"],
                        trimmed=fit["trimmed"],
                        skipped=fit.get("skip", False),
                        duration_ms=fit["duration_ms"],
                        play_start_ms=fit.get("play_start_ms", cue["start_ms"]),
                        play_end_ms=fit.get("play_end_ms", cue["end_ms"]),
                        shifted_ms=fit.get("shifted_ms", 0),
                        warnings=cue_warnings,
                    )
            final_end_ms = max(max(cue["end_ms"] for cue in cues), cursor_ms)
            silence(track, max(0, final_end_ms * SAMPLE_RATE // 1000 - written))
        for cue in cues:
            if cue["index"] not in records:
                is_interj = cue["index"] in interjection_indices
                warning = (
                    f"Câu SRT {cue['index']}: bỏ qua tiếng cười/thán từ thuần túy để giữ âm thanh gốc."
                    if is_interj
                    else f"Câu SRT {cue['index']}: bỏ qua nội dung rỗng/ký tự đặc biệt hoặc không còn cửa sổ đọc."
                )
                warnings.append(warning)
                records[cue["index"]] = {key: cue[key] for key in ("index", "start_ms", "end_ms", "window_ms")}
                records[cue["index"]].update(
                    provider=None,
                    voice=None,
                    skipped=True,
                    skip_reason="interjection" if is_interj else "empty_or_no_window",
                    warnings=[warning],
                )
                service._emit(stage="tts_skip", provider=provider, message=warning)
        checkpoint()
        os.replace(temporary, output)
        published = True
        return {
            "path": str(output),
            "provider": next(iter(providers)) if len(providers) == 1 else "mixed",
            "warnings": list(dict.fromkeys(warnings)),
            "cues": [records[cue["index"]] for cue in cues],
            "skipped_interjections": len(interjection_indices),
        }
    finally:
        service._deadline, service._cue_progress = previous_deadline, previous_progress
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        # Pruning here happens after readers finish; on cancellation workers might
        # still be unwinding, so leave entries for the next successful run.
        if published:
            try:
                service.prune_cache()
            except (OSError, ValueError):
                pass  # A locked cache entry must not invalidate published audio.
