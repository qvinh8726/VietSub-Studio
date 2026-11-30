"""Pure operations on subtitle cues: export formats, editing operations and readability checks.

A cue is ``{"index", "start_ms", "end_ms", "text"}`` with integer milliseconds, as
produced by ``srt_utils.parse_cues``. Every function returns new cues and never
changes its input; indices are renumbered 1..N whenever the number of cues changes.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

CueInput = Mapping[str, Any]

_TAG = re.compile(r"<[^>]*>|\{\\[^}]*\}")       # HTML-style and ASS override tags


class Cue(TypedDict):
    index: int
    start_ms: int
    end_ms: int
    text: str


class Readability(TypedDict):
    position: int          # 0-based position in the list
    index: int
    cps: float
    issues: list[str]


def _copy(cue: CueInput, index: int) -> Cue:
    return {"index": index, "start_ms": int(cue["start_ms"]), "end_ms": int(cue["end_ms"]), "text": str(cue["text"])}


def _renumbered(cues: Sequence[CueInput]) -> list[Cue]:
    return [_copy(cue, position) for position, cue in enumerate(cues, 1)]


def _position(cues: Sequence[CueInput], position: int) -> int:
    if isinstance(position, bool) or not 0 <= position < len(cues):
        raise ValueError("Vị trí câu phụ đề không hợp lệ.")
    return position


# -- export formats -----------------------------------------------------------
def _vtt_time(milliseconds: int) -> str:
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def to_webvtt(cues: Sequence[CueInput]) -> str:
    """Serialize cues as WebVTT. ``&``, ``<`` and ``>`` are escaped, so text is shown literally."""
    blocks = ["WEBVTT"]
    for cue in cues:
        text = str(cue["text"]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        blocks.append(f"{int(cue['index'])}\n{_vtt_time(int(cue['start_ms']))} --> {_vtt_time(int(cue['end_ms']))}\n{text}")
    return "\n\n".join(blocks) + "\n"


def to_bilingual(cues: Sequence[CueInput], other_texts: Sequence[str], *, other_first: bool = False) -> list[Cue]:
    """Cues that show a second language under (or above) each line.

    ``other_texts[i]`` belongs to ``cues[i]``; an empty string leaves that cue monolingual.
    """
    if len(other_texts) != len(cues):
        raise ValueError("Số dòng của hai ngôn ngữ không khớp.")
    merged: list[Cue] = []
    for position, (cue, other) in enumerate(zip(cues, other_texts, strict=True), 1):
        other = " ".join(str(other).split())           # the second language always stays on one line
        parts = [other, str(cue["text"])] if other_first else [str(cue["text"]), other]
        merged.append({**_copy(cue, position), "text": "\n".join(part for part in parts if part)})
    return merged


# -- editing operations -------------------------------------------------------
def shift(cues: Sequence[CueInput], offset_ms: int, *, first: int = 0, last: int | None = None) -> list[Cue]:
    """Move the cues at positions ``first``..``last`` (inclusive) by ``offset_ms``.

    Refused when a cue would start before zero or the cues would no longer be in order.
    """
    if isinstance(offset_ms, bool):
        raise TypeError("Độ lệch thời gian phải là số nguyên mili-giây.")
    result = _renumbered(cues)
    if not result:
        return result
    end = len(result) - 1 if last is None else _position(result, last)
    start = _position(result, first)
    if start > end:
        raise ValueError("Khoảng câu phụ đề không hợp lệ.")
    for cue in result[start:end + 1]:
        cue["start_ms"] += offset_ms
        cue["end_ms"] += offset_ms
    if result[start]["start_ms"] < 0:
        raise ValueError("Không thể dời phụ đề về trước mốc 0.")
    before, after = result[start - 1] if start else None, result[end + 1] if end + 1 < len(result) else None
    if (before and result[start]["start_ms"] < before["start_ms"]) or (after and after["start_ms"] < result[end]["start_ms"]):
        raise ValueError("Dời như vậy làm đảo thứ tự các câu phụ đề.")
    return result


def split_cue(cues: Sequence[CueInput], position: int, text_offset: int, *, at_ms: int | None = None) -> list[Cue]:
    """Split one cue in two at ``text_offset`` characters.

    Without ``at_ms`` the time is divided in proportion to the length of the two texts.
    """
    result = _renumbered(cues)
    cue = result[_position(result, position)]
    head, tail = cue["text"][:text_offset].strip(), cue["text"][text_offset:].strip()
    if isinstance(text_offset, bool) or not head or not tail:
        raise ValueError("Vị trí tách phải nằm giữa nội dung, để cả hai câu đều có chữ.")
    duration = cue["end_ms"] - cue["start_ms"]
    if duration < 2:
        raise ValueError("Câu quá ngắn để tách.")
    if at_ms is None:
        at_ms = cue["start_ms"] + round(duration * len(head) / (len(head) + len(tail)))
        at_ms = min(max(at_ms, cue["start_ms"] + 1), cue["end_ms"] - 1)
    if isinstance(at_ms, bool) or not cue["start_ms"] < at_ms < cue["end_ms"]:
        raise ValueError("Mốc tách phải nằm trong khoảng thời gian của câu.")
    first: Cue = {"index": 0, "start_ms": cue["start_ms"], "end_ms": at_ms, "text": head}
    second: Cue = {"index": 0, "start_ms": at_ms, "end_ms": cue["end_ms"], "text": tail}
    return _renumbered([*result[:position], first, second, *result[position + 1:]])


def merge_cues(cues: Sequence[CueInput], position: int, count: int = 2, *, separator: str = " ") -> list[Cue]:
    """Merge ``count`` consecutive cues starting at ``position`` into one."""
    result = _renumbered(cues)
    _position(result, position)
    if isinstance(count, bool) or count < 2 or position + count > len(result):
        raise ValueError("Cần ít nhất hai câu liền nhau để gộp.")
    if separator not in (" ", "\n"):
        raise ValueError("Chỉ gộp bằng dấu cách hoặc xuống dòng.")
    group = result[position:position + count]
    merged: Cue = {"index": 0, "start_ms": group[0]["start_ms"], "end_ms": max(cue["end_ms"] for cue in group),
                   "text": separator.join(cue["text"] for cue in group)}
    return _renumbered([*result[:position], merged, *result[position + count:]])


# -- readability ----------------------------------------------------------------
def visible_length(text: str) -> int:
    """Characters a viewer has to read: tags removed, a line break counted as one space."""
    return len(" ".join(_TAG.sub("", text).split()))


def reading_speed(cue: CueInput) -> float:
    """Characters per second the viewer must read to finish the cue."""
    duration_ms = int(cue["end_ms"]) - int(cue["start_ms"])
    if duration_ms <= 0:
        raise ValueError("Câu phụ đề phải kết thúc sau khi bắt đầu.")
    return visible_length(str(cue["text"])) * 1000 / duration_ms


def analyze(cues: Sequence[CueInput], *, max_cps: float = 20.0, max_line_chars: int = 42, max_lines: int = 2,
            min_duration_ms: int = 700, max_duration_ms: int = 7000) -> list[Readability]:
    """Cues that are hard to read, with the reasons. An empty list means none.

    The defaults are common subtitling limits; pass other values for another style guide.
    Issue codes: ``cps`` (too fast), ``line_length``, ``line_count``, ``too_short``,
    ``too_long`` and ``overlap`` (still on screen when the next cue starts).
    """
    report: list[Readability] = []
    for position, cue in enumerate(cues):
        text = str(cue["text"])
        start, end = int(cue["start_ms"]), int(cue["end_ms"])
        lines = [line for line in _TAG.sub("", text).split("\n") if line.strip()]
        cps = reading_speed(cue)
        issues: list[str] = []
        if cps > max_cps:
            issues.append("cps")
        if any(len(line.strip()) > max_line_chars for line in lines):
            issues.append("line_length")
        if len(lines) > max_lines:
            issues.append("line_count")
        if end - start < min_duration_ms:
            issues.append("too_short")
        if end - start > max_duration_ms:
            issues.append("too_long")
        if position + 1 < len(cues) and end > int(cues[position + 1]["start_ms"]):
            issues.append("overlap")
        if issues:
            report.append({"position": position, "index": int(cue["index"]), "cps": round(cps, 1), "issues": issues})
    return report


def extend_for_reading_speed(cues: Sequence[CueInput], *, max_cps: float = 20.0, min_gap_ms: int = 80,
                             max_duration_ms: int = 7000) -> list[Cue]:
    """Lengthen cues that are too fast to read, using only the silence before the next cue.

    A cue is never shortened, never moved, and never reaches closer than ``min_gap_ms``
    to the next cue, so a cue with no silence after it stays as it is.
    """
    if max_cps <= 0:
        raise ValueError("Tốc độ đọc tối đa phải lớn hơn 0.")
    result = [_copy(cue, int(cue["index"])) for cue in cues]
    for position, cue in enumerate(result):
        needed_ms = -(-visible_length(cue["text"]) * 1000 // max_cps)          # ceiling division
        wanted_end = cue["start_ms"] + min(int(needed_ms), max_duration_ms)
        if position + 1 < len(result):
            wanted_end = min(wanted_end, result[position + 1]["start_ms"] - min_gap_ms)
        cue["end_ms"] = max(cue["end_ms"], wanted_end)
    return result
