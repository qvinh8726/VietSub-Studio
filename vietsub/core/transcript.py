"""Speech-recognition segments turned into subtitle cues (pure: no model, no FFmpeg).

A recognizer gives timed segments of text. Subtitles need more: no empty cues, a minimum
time on screen, no cue running into the next one and no wall of text. A long segment is
split at sentence ends, then at clause marks, then at spaces, and its time is shared out
by length. CJK text has no spaces and fits fewer characters on a line, so its limit is lower.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from vietsub.core.subtitle_ops import Cue

MAX_CHARS = 84
MAX_CJK_CHARS = 32
MIN_CUE_MS = 400
MERGE_GAP_MS = 1000
_BREAKS = (re.compile(r"(?<=[.!?…])\s+|(?<=[。！？])\s*"), re.compile(r"(?<=[,;:])\s+|(?<=[，、；：])\s*"),
           re.compile(r"\s+"))
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Segment:
    """``start`` and ``end`` in seconds from the start of the audio."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcript:
    segments: tuple[Segment, ...]
    language: str = ""
    language_probability: float | None = None
    duration: float | None = None
    device: str = ""
    warnings: tuple[str, ...] = field(default_factory=lambda: ())


def clean_text(text: str) -> str:
    """NFC, one line, single spaces, no control or unassigned characters."""
    kept: list[str] = []
    for char in unicodedata.normalize("NFC", text):
        category = unicodedata.category(char)
        if category in ("Cc", "Zl", "Zp", "Zs"):
            kept.append(" ")
        elif category not in ("Cs", "Co", "Cn"):
            kept.append(char)
    return _SPACES.sub(" ", "".join(kept)).strip()


def _wide(char: str) -> bool:
    return unicodedata.east_asian_width(char) in ("W", "F")


def _is_cjk(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and sum(_wide(char) for char in letters) * 2 > len(letters)


def _join(left: str, right: str) -> str:
    return left + right if _wide(left[-1]) or _wide(right[0]) else f"{left} {right}"


def _pieces(text: str, limit: int) -> list[str]:
    """``text`` cut into parts of at most ``limit`` characters, at the most natural breaks."""
    if len(text) <= limit:
        return [text]
    for pattern in _BREAKS:
        parts = [part for part in pattern.split(text) if part]
        if len(parts) > 1:
            pieces: list[str] = []
            for part in parts:
                if pieces and len(_join(pieces[-1], part)) <= limit:
                    pieces[-1] = _join(pieces[-1], part)
                else:
                    pieces.append(part)
            return [small for piece in pieces for small in _pieces(piece, limit)]
    return [text[index:index + limit] for index in range(0, len(text), limit)]


def _split(start_ms: int, end_ms: int, text: str) -> list[tuple[int, int, str]]:
    pieces = _pieces(text, MAX_CJK_CHARS if _is_cjk(text) else MAX_CHARS)
    total = sum(len(piece) for piece in pieces)
    result: list[tuple[int, int, str]] = []
    cursor, used = start_ms, 0
    for piece in pieces:
        used += len(piece)
        stop = max(cursor + 1, start_ms + round((end_ms - start_ms) * used / total))
        result.append((cursor, stop, piece))
        cursor = stop
    return result


def to_cues(segments: Iterable[Segment], *, duration_ms: int | None = None) -> list[Cue]:
    """Cues ``{index, start_ms, end_ms, text}`` in time order, ready for ``srt_utils.write_srt_atomic``."""
    timed: list[tuple[int, int, str]] = []
    for segment in segments:
        text = clean_text(segment.text)
        if not text or not math.isfinite(segment.start) or not math.isfinite(segment.end):
            continue
        start = max(0, round(segment.start * 1000))
        end = max(start + 1, round(segment.end * 1000))
        if duration_ms is not None:
            if start >= duration_ms:
                continue
            end = min(end, duration_ms)
        if timed and text == timed[-1][2] and start - timed[-1][1] <= MERGE_GAP_MS:
            timed[-1] = (timed[-1][0], max(end, timed[-1][1]), text)
            continue
        timed.extend(_split(start, end, text))
    timed.sort(key=lambda cue: cue[0])
    cues: list[Cue] = []
    for position, (start, end, text) in enumerate(timed):
        if position + 1 < len(timed):
            limit = timed[position + 1][0]
        else:
            limit = duration_ms if duration_ms is not None else end + MIN_CUE_MS
        end = min(max(end, start + MIN_CUE_MS), max(limit, start + 1))
        cues.append({"index": position + 1, "start_ms": start, "end_ms": end, "text": text})
    return cues
