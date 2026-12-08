"""Pure, bounded subtitle/audio timeline helpers (no FFmpeg or optional imports).

All cue times are integer milliseconds. ``parse_srt`` takes *contents*, not a
filename, and returns JSON-friendly records. Overlapping subtitles are accepted;
``cue_windows`` records both each cue's clipped subtitle window (``window_ms``)
and the full available acoustic slot before the next cue (``available_ms``).

Speech fitting prioritizes completing every utterance without hard mid-sentence
truncation: it borrows silence gaps, applies pitch-preserving ``atempo``
acceleration (up to ``max_speed``, default 1.85x), and allows bounded ripple
pacing (``plan_cue_schedule``). Only unavoidable direct collisions with the
next cue apply a short tail fade-out (15–25ms).
"""
from __future__ import annotations

import math
import re
from typing import Mapping, Sequence

from vietsub import srt_utils


class AlignmentError(ValueError):
    """Malformed or excessively large subtitle/timeline input."""


_LABEL = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,47}$")
DEFAULT_MAX_FIT_SPEED = 1.85
DEFAULT_COMFORT_SPEED = 1.25
DEFAULT_MAX_SHIFT_MS = 350
DEFAULT_MIN_CUE_GAP_MS = 20
DEFAULT_FADE_OUT_MS = 20


def _positive_number(value, name: str) -> float:
    if isinstance(value, bool):
        raise AlignmentError(f"{name} must be a finite positive number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AlignmentError(f"{name} must be a finite positive number") from exc
    if not math.isfinite(number) or number <= 0:
        raise AlignmentError(f"{name} must be a finite positive number")
    return number


def _milliseconds(value, name: str, *, zero: bool = True) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < (0 if zero else 1):
        raise AlignmentError(f"{name} must be {'non-negative' if zero else 'positive'} integer milliseconds")
    if value > 86_400_000:
        raise AlignmentError(f"{name} exceeds the 24-hour timeline limit")
    return value


def _srt_error_message(error: srt_utils.SrtSyntaxError, max_text: int) -> str:
    cue, position, limit = error.cue, error.position, error.limit
    text_length = f"Cue {cue}: text must contain 1–{max_text} characters"
    timing = f"Cue {cue}: invalid, unordered, or excessive timing"
    shape = f"Cue {position}: expected an index, timestamps, and text"
    too_large = (
        f"SRT exceeds {limit // (1024 * 1024)} MiB of text"
        if isinstance(limit, int) and limit > 0 and limit % (1024 * 1024) == 0
        else f"SRT exceeds {limit} characters" if isinstance(limit, int)
        else "SRT exceeds 4 MiB of text"
    )
    return {
        "too_large": too_large,
        "empty": "SRT contains no cues",
        "control_chars": "SRT contains unsupported control characters or invalid Unicode",
        "too_many_cues": f"SRT exceeds {limit} cues",
        "block_shape": shape,
        "index_too_long": shape,
        "index_invalid": f"Cue {position}: index must be positive and unique",
        "timing_invalid": f"Cue {cue}: invalid SRT timestamps",
        "timing_order": timing,
        "timing_too_late": timing,
        "missing_separator": f"Cue {cue}: a timestamp line inside the text; the blank line between cues is missing",
        "text_empty": text_length,
        "text_too_long": text_length,
        "total_text_too_long": f"SRT exceeds {limit} text characters",
    }[error.code]


def parse_srt(contents: str, *, max_text: int = 2000, max_cues: int = 1000,
              max_total_text: int = 200_000, max_duration_ms: int = 7_200_000,
              max_chars: int = 4 * 1024 * 1024, allow_empty: bool = False) -> list[dict]:
    """Parse SRT for TTS with the app's single grammar (``srt_utils.parse_cues``).

    Only the capacity limits are specific to TTS: cue count, characters per cue
    (``max_text``), total characters, raw text length (``max_chars``) and timeline
    length. Invalid blocks are never silently skipped. ``allow_empty`` retains
    timed empty cues for TTS to omit speech while keeping the original timeline.
    """
    if not isinstance(contents, str):
        raise AlignmentError("SRT contents must be text")
    for value, name in ((max_text, "max_text"), (max_cues, "max_cues"),
                        (max_total_text, "max_total_text"), (max_duration_ms, "max_duration_ms"),
                        (max_chars, "max_chars")):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise AlignmentError(f"{name} must be a positive integer")
    limits = srt_utils.SrtLimits(max_cues=max_cues, max_cue_chars=max_text, max_total_chars=max_total_text,
                                 max_end_ms=max_duration_ms, max_bytes=None, max_chars=max_chars)
    try:
        return srt_utils.parse_cues(contents, allow_empty=allow_empty, limits=limits, strip_lines=True)
    except srt_utils.SrtSyntaxError as error:
        raise AlignmentError(_srt_error_message(error, max_text)) from None


def atempo_chain(speed: float) -> str:
    """Return an FFmpeg atempo chain whose individual factors lie in [0.5, 2]."""
    remaining = _positive_number(speed, "speed")
    if not 1 / 64 <= remaining <= 64:
        raise AlignmentError("speed must be between 1/64 and 64")
    factors = []
    while remaining > 2.0 + 1e-12:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5 - 1e-12:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={factor:.10g}" for factor in factors)


def cue_windows(cues: Sequence[Mapping]) -> list[dict]:
    """Copy cues with ``window_ms``/``window_end_ms`` and acoustic ``available_ms`` before next start."""
    result, previous = [], -1
    for position, cue in enumerate(cues):
        start = _milliseconds(cue["start_ms"], "start_ms")
        end = _milliseconds(cue["end_ms"], "end_ms", zero=False)
        if end <= start or start < previous:
            raise AlignmentError("Cue times must be ordered with end > start")
        next_start = None
        if position + 1 < len(cues):
            next_start = _milliseconds(cues[position + 1]["start_ms"], "next start")
            if next_start < start:
                raise AlignmentError("Cue starts must be ordered")
            end = min(end, next_start)
        available_ms = max(0, next_start - start) if next_start is not None else None
        result.append({
            **cue,
            "window_end_ms": end,
            "window_ms": max(0, end - start),
            "next_start_ms": next_start,
            "available_ms": available_ms,
        })
        previous = start
    return result


def fit_cue(
    duration_ms: float,
    window_ms: int,
    *,
    max_speed: float = DEFAULT_MAX_FIT_SPEED,
    available_ms: int | None = None,
    has_next: bool = True,
    comfort_speed: float = DEFAULT_COMFORT_SPEED,
    fade_out_ms: int = DEFAULT_FADE_OUT_MS,
) -> dict:
    """Plan pitch-preserving acceleration to read the full sentence without mid-word cutoff.

    - Fits within ``window_ms`` at 1.0x when already short enough.
    - When ``available_ms`` provides silence before the next cue, gently speeds up
      (up to ``comfort_speed``) and flows into the gap rather than truncating.
    - When there is no following cue (``has_next=False`` and ``available_ms is None``),
      never truncates the trailing sentence; applies at most a gentle speedup.
    - When tightly followed by the next cue, accelerates up to ``max_speed`` (default 1.85x)
      so the full utterance finishes cleanly; only unavoidable collisions trim with a
      short tail fade-out (default 20ms).
    """
    duration = _positive_number(duration_ms, "duration_ms")
    window = _milliseconds(window_ms, "window_ms")
    limit = _positive_number(max_speed, "max_speed")
    if not 1 <= limit <= 2.5:
        raise AlignmentError("max_speed must lie between 1 and 2.5")
    comfort = min(limit, _positive_number(comfort_speed, "comfort_speed"))
    if isinstance(fade_out_ms, bool) or not isinstance(fade_out_ms, int) or not 0 <= fade_out_ms <= 200:
        raise AlignmentError("fade_out_ms must be an integer between 0 and 200")
    slot = _milliseconds(available_ms, "available_ms") if available_ms is not None else (window if has_next else None)
    if slot == 0 or (window == 0 and slot is None):
        return {
            "speed": 1.0,
            "trimmed": True,
            "skip": True,
            "duration_ms": 0.0,
            "fade_out_ms": 0,
            "warnings": ["No speech window before the next cue; cue omitted."],
        }
    if window > 0 and duration <= window:
        return {
            "speed": 1.0,
            "trimmed": False,
            "skip": False,
            "duration_ms": duration,
            "fade_out_ms": 0,
            "warnings": [],
        }
    if slot is None:
        # Final cue of the track: never truncate its tail; gently accelerate if notably longer than its subtitle box.
        target = max(1, window)
        natural_cap = min(limit, max(comfort, 1.35))
        speed = min(natural_cap, max(1.0, duration / target))
        return {
            "speed": speed,
            "trimmed": False,
            "skip": False,
            "duration_ms": duration / speed,
            "fade_out_ms": 0,
            "warnings": [],
        }
    if duration <= slot:
        # Exceeds subtitle end_ms slightly, but fits completely inside the silence gap before the next cue.
        target = max(1, window) if window > 0 else slot
        speed = min(comfort, max(1.0, duration / target))
        return {
            "speed": speed,
            "trimmed": False,
            "skip": False,
            "duration_ms": duration / speed,
            "fade_out_ms": 0,
            "warnings": [],
        }
    needed_speed = duration / slot
    if needed_speed <= limit:
        return {
            "speed": needed_speed,
            "trimmed": False,
            "skip": False,
            "duration_ms": duration / needed_speed,
            "fade_out_ms": 0,
            "warnings": [],
        }
    effective_fade = min(fade_out_ms, max(0, slot // 4))
    return {
        "speed": limit,
        "trimmed": True,
        "skip": False,
        "duration_ms": float(slot),
        "fade_out_ms": effective_fade,
        "warnings": [
            f"Speech exceeds its available slot at {limit:g}x; applied {effective_fade}ms tail fade-out to avoid overlap."
            if effective_fade
            else f"Speech exceeds its window at {limit:g}x; tail trimmed to avoid overlap."
        ],
    }


def plan_cue_schedule(
    cues: Sequence[Mapping],
    durations_ms: Sequence[float],
    *,
    cursor_ms: int = 0,
    next_batch_start_ms: int | None = None,
    max_speed: float = DEFAULT_MAX_FIT_SPEED,
    max_shift_ms: int = DEFAULT_MAX_SHIFT_MS,
    min_gap_ms: int = DEFAULT_MIN_CUE_GAP_MS,
    comfort_speed: float = DEFAULT_COMFORT_SPEED,
    fade_out_ms: int = DEFAULT_FADE_OUT_MS,
) -> list[dict]:
    """Schedule a sequence of speakable cues with bounded ripple pacing to avoid mid-sentence truncation.

    Each returned item contains ``play_start_ms``, ``play_end_ms``, ``shifted_ms``,
    ``speed``, ``trimmed``, ``skip``, ``duration_ms``, ``fade_out_ms`` and ``warnings``.
    """
    if len(cues) != len(durations_ms):
        raise AlignmentError("cues and durations_ms must have equal length")
    if isinstance(cursor_ms, bool) or not isinstance(cursor_ms, int) or cursor_ms < 0:
        raise AlignmentError("cursor_ms must be a non-negative integer")
    if isinstance(max_shift_ms, bool) or not isinstance(max_shift_ms, int) or not 0 <= max_shift_ms <= 2000:
        raise AlignmentError("max_shift_ms must be an integer between 0 and 2000")
    if isinstance(min_gap_ms, bool) or not isinstance(min_gap_ms, int) or not 0 <= min_gap_ms <= 500:
        raise AlignmentError("min_gap_ms must be an integer between 0 and 500")

    schedule: list[dict] = []
    running_cursor = cursor_ms
    total = len(cues)
    for idx, (cue, duration_ms) in enumerate(zip(cues, durations_ms)):
        start_ms = _milliseconds(cue["start_ms"], "start_ms")
        end_ms = _milliseconds(cue["end_ms"], "end_ms", zero=False)
        next_start = _milliseconds(cues[idx + 1]["start_ms"], "next_start_ms") if idx + 1 < total else (
            _milliseconds(next_batch_start_ms, "next_batch_start_ms") if next_batch_start_ms is not None else None
        )
        # Never push a cue further than max_shift_ms past its nominal start unless cursor forces non-overlap.
        play_start = max(start_ms, running_cursor)
        sub_window = max(0, end_ms - start_ms)

        if next_start is None:
            fit = fit_cue(
                duration_ms,
                sub_window,
                max_speed=max_speed,
                available_ms=None,
                has_next=False,
                comfort_speed=comfort_speed,
                fade_out_ms=fade_out_ms,
            )
            play_dur_ms = max(1, math.ceil(fit["duration_ms"])) if not fit["skip"] else 0
            play_end = play_start + play_dur_ms
            running_cursor = play_end
        else:
            gap = min_gap_ms if next_start - play_start > min_gap_ms else 0
            base_slot = max(0, next_start - play_start - gap)
            # Only borrow ripple shift when accelerating to max_speed still would truncate the sentence.
            needed_at_max = math.ceil(_positive_number(duration_ms, "duration_ms") / max_speed)
            max_allowed_end = next_start + max_shift_ms - min_gap_ms
            extended_slot = base_slot
            if needed_at_max > base_slot and max_allowed_end > play_start + base_slot:
                extended_slot = min(needed_at_max, max(base_slot, max_allowed_end - play_start))
            fit = fit_cue(
                duration_ms,
                min(sub_window, extended_slot) if extended_slot > 0 else 0,
                max_speed=max_speed,
                available_ms=extended_slot,
                has_next=True,
                comfort_speed=comfort_speed,
                fade_out_ms=fade_out_ms,
            )
            play_dur_ms = max(1, math.ceil(fit["duration_ms"])) if not fit["skip"] else 0
            if fit["trimmed"] and extended_slot > 0:
                play_dur_ms = min(play_dur_ms, extended_slot)
            play_end = play_start + play_dur_ms
            # Leave a tiny breathing gap when pushing into the next cue; if we finished early, next cue stays on time.
            running_cursor = play_end + (min_gap_ms if play_end + min_gap_ms > next_start else 0)

        schedule.append({
            **fit,
            "play_start_ms": play_start,
            "play_end_ms": play_end,
            "shifted_ms": play_start - start_ms,
        })
    return schedule


def cue_audio_filter(
    window_ms: int,
    *,
    speed: float = 1.0,
    start_ms: int = 0,
    trim: bool = True,
    fade_out_ms: int = 0,
) -> str:
    """Fit/pad one cue and align it via adelay (all channels, millisecond time).

    When ``trim=False``, avoids hard mid-sentence ``atrim`` so TTS reads the full
    utterance cleanly at pitch-preserving ``atempo``. When ``trim=True`` and
    ``fade_out_ms > 0``, applies a short smooth tail fade-out before padding.
    """
    window = _milliseconds(window_ms, "window_ms", zero=False)
    start = _milliseconds(start_ms, "start_ms")
    if isinstance(fade_out_ms, bool) or not isinstance(fade_out_ms, int) or not 0 <= fade_out_ms <= 200:
        raise AlignmentError("fade_out_ms must be an integer between 0 and 200")
    seconds = window / 1000
    parts = [atempo_chain(speed)]
    if trim:
        parts.append(f"atrim=duration={seconds:.6f}")
        parts.append("asetpts=PTS-STARTPTS")
        eff_fade = min(fade_out_ms, max(0, window // 4))
        if eff_fade >= 5:
            fade_sec = eff_fade / 1000
            fade_start = max(0.0, seconds - fade_sec)
            parts.append(f"afade=t=out:st={fade_start:.6f}:d={fade_sec:.6f}")
        parts.append(f"apad=whole_dur={seconds:.6f}")
        parts.append(f"atrim=duration={seconds:.6f}")
    else:
        parts.append("asetpts=PTS-STARTPTS")
    if start > 0 or trim:
        parts.append(f"adelay={start}:all=1")
    return ",".join(parts)


def build_alignment_filter(cues: Sequence[Mapping], *, output_label: str = "tts",
                           input_offset: int = 0, duration_ms: int | None = None) -> str:
    """Build a bounded adelay/amix graph for already-fitted audio inputs.

    ``fit_speed`` on a cue optionally supplies its modest fitting factor. For
    large SRTs the service streams PCM instead of opening hundreds of inputs.
    """
    if not _LABEL.fullmatch(output_label):
        raise AlignmentError("Invalid output filter label")
    if isinstance(input_offset, bool) or not isinstance(input_offset, int) or input_offset < 0:
        raise AlignmentError("input_offset must be a non-negative integer")
    if not cues or len(cues) > 256:
        raise AlignmentError("Alignment graph requires 1–256 cues")
    windows = cue_windows(cues)
    pieces, labels = [], []
    for position, cue in enumerate(windows):
        if not cue["window_ms"]:
            continue
        label = f"tts_cue_{position}"
        pieces.append(f"[{input_offset + position}:a]" + cue_audio_filter(
            cue["window_ms"], speed=cue.get("fit_speed", 1), start_ms=cue["start_ms"]
        ) + f"[{label}]")
        labels.append(f"[{label}]")
    if not labels:
        raise AlignmentError("No non-empty speech windows")
    duration = (_milliseconds(duration_ms, "duration_ms", zero=False) if duration_ms is not None
                else max(cue["end_ms"] for cue in windows))
    pieces.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=longest,"
                  f"apad=whole_dur={duration / 1000:.6f},atrim=duration={duration / 1000:.6f}[{output_label}]")
    return ";".join(pieces)


def ducking_filter(*, background: str = "0:a", speech: str = "1:a", output_label: str = "mixed",
                   background_gain: float = 1.0, speech_gain: float = 1.0,
                   threshold: float = 0.03, ratio: float = 8.0) -> str:
    """Sidechain-duck BGM under speech and mix without halving voice volume.

    Inputs should cover the same timeline (pad/trim upstream as appropriate).
    Labels are validated; paths, text, and arbitrary filter syntax are rejected.
    """
    for label in (background, speech):
        if not isinstance(label, str) or not re.fullmatch(r"(?:\d+:a(?::\d+)?|[A-Za-z][A-Za-z0-9_]{0,47})", label):
            raise AlignmentError("Invalid audio input label")
    if not _LABEL.fullmatch(output_label):
        raise AlignmentError("Invalid output filter label")
    gain_bg = _positive_number(background_gain, "background_gain")
    gain_speech = _positive_number(speech_gain, "speech_gain")
    thresh = _positive_number(threshold, "threshold")
    compression = _positive_number(ratio, "ratio")
    if gain_bg > 4 or gain_speech > 4 or not 0.000976563 <= thresh <= 1 or not 1 <= compression <= 20:
        raise AlignmentError("Ducking parameters exceed safe bounds")
    return (f"[{speech}]volume={gain_speech:.8g},asplit=2[tts_sc][tts_mix];"
            f"[{background}]volume={gain_bg:.8g}[tts_bg];"
            f"[tts_bg][tts_sc]sidechaincompress=threshold={thresh:.8g}:ratio={compression:.8g}:"
            "attack=20:release=250[tts_ducked];"
            f"[tts_ducked][tts_mix]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[{output_label}]")
