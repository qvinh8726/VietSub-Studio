"""CapCut-style ASS subtitle engine with UTF-8 BOM, BGR conversion, pop-in, safe-zone, and anti-overlap."""
from __future__ import annotations

import math
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from vietsub.v4.contracts.project import (
    CaseMode,
    CueV4,
    KeywordHighlight,
    ProjectV4,
    SafeZone,
    SubtitleStylePreset,
    VideoMeta,
)
from vietsub.v4.visual.paths import atomic_write_bytes

AspectProfile = Literal["landscape_16x9", "portrait_9x16", "square"]

CAPCUT_POP_IN_TAG = r"\fscx92\fscy92\t(0,90,\fscx103\fscy103)\t(90,150,\fscx100\fscy100)"
FADE_ANIMATION_TAG = r"\fad(120,100)"

_HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})\Z")
_STYLE_FORMAT = (
    "Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
    "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
_EVENTS_FORMAT = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"

# Subtle dark outline tints for differentiating overlapping concurrent speakers without visual clash.
_SPEAKER_OUTLINE_PALETTE: tuple[str, ...] = (
    "#102b4c",  # deep navy
    "#3d1424",  # deep burgundy
    "#103326",  # deep emerald
    "#2f1d47",  # deep plum
)

_DISPLAY_BOLD_FONTS: frozenset[str] = frozenset({"anton", "impact", "bangers"})


@dataclass(frozen=True)
class SafeZoneLayout:
    """Resolved ASS canvas dimensions and safe margins for 16:9 or 9:16 delivery."""

    play_res_x: int
    play_res_y: int
    aspect_profile: AspectProfile
    margin_l: int
    margin_r: int
    margin_v: int
    safe_top_px: int
    safe_bottom_px: int


@dataclass(frozen=True)
class ScheduledCueSlot:
    """Anti-overlap layout slot assigned to one cue."""

    cue: CueV4
    lines: tuple[str, ...]
    slot_index: int
    margin_v: int
    speaker_outline_hex: str | None
    pos_override: tuple[float, float] | None = None


def hex_to_ass_bgr(hex_color: str) -> str:
    """Convert ``#RRGGBB`` to ASS inline color ``&H00BBGGRR&``."""
    match = _HEX_COLOR_RE.fullmatch(hex_color.strip())
    if match is None:
        raise ValueError(f"Invalid #RRGGBB color: {hex_color!r}")
    rr, gg, bb = match.group(1), match.group(2), match.group(3)
    return f"&H00{bb}{gg}{rr}&".upper()


def hex_to_ass_style_color(hex_color: str, alpha: int = 0) -> str:
    """Convert ``#RRGGBB`` + alpha (``0`` opaque .. ``255`` transparent) to ASS Style ``&HAABBGGRR``."""
    match = _HEX_COLOR_RE.fullmatch(hex_color.strip())
    if match is None:
        raise ValueError(f"Invalid #RRGGBB color: {hex_color!r}")
    clamped_alpha = max(0, min(255, int(alpha)))
    rr, gg, bb = match.group(1), match.group(2), match.group(3)
    return f"&H{clamped_alpha:02X}{bb}{gg}{rr}".upper()


def escape_ass_text(text: str) -> str:
    """Escape text for libass preventing override tag or line-break injection."""
    out: list[str] = []
    for ch in text.replace("\r\n", "\n").replace("\r", "\n"):
        if ch == "\\":
            out.append("\\\u2060")
        elif ch in "{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append(r"\N")
        elif ch == "\t":
            out.append("    ")
        elif ord(ch) < 32 or ord(ch) == 127:
            raise ValueError("ASS subtitle text contains unsupported control characters")
        else:
            out.append(ch)
    return "".join(out)


def format_ass_timestamp(ms: int, *, ceil_cs: bool = False) -> str:
    """Format milliseconds as ASS ``H:MM:SS.cc`` centisecond timestamp."""
    safe_ms = max(0, int(ms))
    cs = (safe_ms + 9) // 10 if ceil_cs else safe_ms // 10
    hours, rem = divmod(cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    seconds, centi = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centi:02d}"


def apply_case_mode(text: str, case_mode: CaseMode) -> str:
    """Apply ``SubtitleStylePreset.case_mode`` transformation safely."""
    if case_mode == "upper":
        return text.upper()
    if case_mode == "lower":
        return text.lower()
    if case_mode == "title":
        return text.title()
    if case_mode == "sentence":
        stripped = text.lstrip()
        if not stripped:
            return text
        lead = text[: len(text) - len(stripped)]
        return lead + stripped[0].upper() + stripped[1:].lower()
    return text


def compute_safe_zone_layout(video_meta: VideoMeta, style: SubtitleStylePreset) -> SafeZoneLayout:
    """Compute automatic safe-zone margins for 16:9 (YouTube) and 9:16 (TikTok/Reels/Shorts)."""
    play_x = video_meta.width if video_meta.width > 0 else 1920
    play_y = video_meta.height if video_meta.height > 0 else 1080
    sz: SafeZone = style.safe_zone

    if play_y > play_x:
        profile: AspectProfile = "portrait_9x16"
        top_pct = max(sz.top_pct, 0.12)
        bottom_pct = max(sz.bottom_pct, 0.20)
        left_pct = max(sz.left_pct, 0.05)
        right_pct = max(sz.right_pct, 0.14)
    elif play_x > play_y:
        profile = "landscape_16x9"
        top_pct = max(sz.top_pct, 0.06)
        bottom_pct = max(sz.bottom_pct, 0.10)
        left_pct = max(sz.left_pct, 0.05)
        right_pct = max(sz.right_pct, 0.05)
    else:
        profile = "square"
        top_pct = max(sz.top_pct, 0.08)
        bottom_pct = max(sz.bottom_pct, 0.12)
        left_pct = max(sz.left_pct, 0.05)
        right_pct = max(sz.right_pct, 0.05)

    safe_left = max(style.margin_l, round(play_x * left_pct))
    safe_right = max(style.margin_r, round(play_x * right_pct))
    safe_top = round(play_y * top_pct)
    safe_bottom = round(play_y * bottom_pct)

    if style.alignment in (7, 8, 9):
        margin_v = max(style.margin_v, safe_top)
    elif style.alignment in (1, 2, 3):
        margin_v = max(style.margin_v, safe_bottom)
    else:
        margin_v = style.margin_v

    return SafeZoneLayout(
        play_res_x=play_x,
        play_res_y=play_y,
        aspect_profile=profile,
        margin_l=safe_left,
        margin_r=safe_right,
        margin_v=margin_v,
        safe_top_px=safe_top,
        safe_bottom_px=safe_bottom,
    )


class AssSubtitleEngine:
    """Generates CapCut-style UTF-8-BOM ASS subtitle scripts from ``ProjectV4``."""

    def __init__(self, *, enable_rounded_box_bg: bool = False) -> None:
        self.enable_rounded_box_bg = bool(enable_rounded_box_bg)

    def render_ass_content(self, project: ProjectV4) -> str:
        """Compile a validated ``ProjectV4`` into a complete ASS script string."""
        project.validate()
        style = project.subtitle_style_preset
        layout = compute_safe_zone_layout(project.video_meta, style)

        header = _build_script_info(project, layout)
        styles_section = _build_styles_section(style, layout)
        scheduled = _schedule_anti_overlap_slots(project.cues, style, layout)
        events_section = self._build_events_section(scheduled, style, layout)
        return f"{header}\n\n{styles_section}\n\n{events_section}\n"

    def write_ass_file(self, project: ProjectV4, output_ass_path: str | os.PathLike[str]) -> str:
        """Write UTF-8 with BOM (``utf-8-sig``) ASS file atomically and return its path."""
        content = self.render_ass_content(project)
        encoded = content.encode("utf-8-sig")
        written = atomic_write_bytes(output_ass_path, encoded, prefix=".v4-ass-")
        return str(written)

    def _build_events_section(
        self,
        scheduled: Sequence[ScheduledCueSlot],
        style: SubtitleStylePreset,
        layout: SafeZoneLayout,
    ) -> str:
        lines: list[str] = ["[Events]", f"Format: {_EVENTS_FORMAT}"]
        use_vector_box = (self.enable_rounded_box_bg or style.rounded_box_bg) and style.border_style == "box"
        for slot in scheduled:
            start_ts = format_ass_timestamp(slot.cue.start_ms, ceil_cs=False)
            end_ts = format_ass_timestamp(max(slot.cue.start_ms + 10, slot.cue.end_ms), ceil_cs=True)
            speaker_name = _sanitize_actor(slot.cue.character_name or slot.cue.speaker_id or "")

            if use_vector_box:
                bg_event = _build_rounded_box_event(slot, style, layout, start_ts, end_ts, speaker_name)
                if bg_event:
                    lines.append(bg_event)

            tags = _build_dialogue_tags(slot, style)
            body = _format_dialogue_body(slot, style)
            tag_prefix = f"{{{tags}}}" if tags else ""
            lines.append(
                f"Dialogue: 1,{start_ts},{end_ts},Default,{speaker_name},"
                f"{layout.margin_l},{layout.margin_r},{slot.margin_v},,{tag_prefix}{body}"
            )
        return "\n".join(lines)


def _build_script_info(project: ProjectV4, layout: SafeZoneLayout) -> str:
    title = (project.project_name or project.project_id).replace("\n", " ").strip()
    return "\n".join([
        "[Script Info]",
        f"Title: {title}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        f"PlayResX: {layout.play_res_x}",
        f"PlayResY: {layout.play_res_y}",
    ])


def _build_styles_section(style: SubtitleStylePreset, layout: SafeZoneLayout) -> str:
    font_lower = style.font.strip().casefold()
    bold = 0 if font_lower in _DISPLAY_BOLD_FONTS else -1
    border_style_num = 3 if style.border_style == "box" else 1

    if style.pop_in_animation == "karaoke_highlight":
        primary = hex_to_ass_style_color(style.highlight_color, 0)
        secondary = hex_to_ass_style_color(style.primary_color, 0)
    else:
        primary = hex_to_ass_style_color(style.primary_color, 0)
        secondary = hex_to_ass_style_color(style.secondary_color, 0)

    if border_style_num == 3:
        outline_col = hex_to_ass_style_color(style.back_color, 0x55)
        back_col = hex_to_ass_style_color(style.back_color, 0x55)
    else:
        outline_col = hex_to_ass_style_color(style.outline_color, 0)
        back_col = hex_to_ass_style_color(style.shadow_color, 0x50)

    style_row = ",".join([
        "Default",
        style.font,
        str(style.size),
        primary,
        secondary,
        outline_col,
        back_col,
        str(bold),
        "0",
        "0",
        "0",
        "100",
        "100",
        "0.2",
        "0",
        str(border_style_num),
        _fmt_num(style.outline),
        _fmt_num(style.shadow),
        str(style.alignment),
        str(layout.margin_l),
        str(layout.margin_r),
        str(layout.margin_v),
        "1",
    ])
    return "\n".join([
        "[V4+ Styles]",
        f"Format: {_STYLE_FORMAT}",
        f"Style: {style_row}",
    ])


def _schedule_anti_overlap_slots(
    cues: Sequence[CueV4],
    style: SubtitleStylePreset,
    layout: SafeZoneLayout,
) -> list[ScheduledCueSlot]:
    """Assign non-overlapping vertical tracks and subtle speaker outline tints."""
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.index))
    active_slots: dict[int, tuple[int, int, str]] = {}  # slot -> (end_ms, height_px, speaker_key)
    speaker_tint_map: dict[str, str] = {}
    scheduled: list[ScheduledCueSlot] = []

    line_step = max(20, round(style.size * 1.24))
    gap_pad = max(14, round(style.size * 0.35))
    max_margin_v = max(layout.margin_v, layout.play_res_y - layout.safe_top_px - line_step)

    for cue in ordered:
        lines = _resolve_cue_lines(cue, style.case_mode)
        if not lines:
            continue

        # Release finished tracks.
        expired = [slot for slot, (end_ms, _, _) in active_slots.items() if end_ms <= cue.start_ms]
        for slot in expired:
            del active_slots[slot]

        slot_idx = 0
        while slot_idx in active_slots:
            slot_idx += 1

        speaker_key = _speaker_key(cue, slot_idx)
        overlap_speakers = {spk for _, _, spk in active_slots.values()}
        outline_tint = _pick_speaker_outline_tint(
            slot_idx=slot_idx,
            speaker_key=speaker_key,
            overlap_speakers=overlap_speakers,
            speaker_tint_map=speaker_tint_map,
        )

        # Stack cleanly above lower active tracks so two speakers never collide.
        offset_px = sum(active_slots[s][1] for s in range(slot_idx) if s in active_slots)
        if slot_idx > 0 and offset_px == 0:
            offset_px = slot_idx * (line_step + gap_pad)
        margin_v = min(max_margin_v, layout.margin_v + offset_px)

        pos_override: tuple[float, float] | None = None
        if style.alignment in (4, 5, 6) and slot_idx > 0:
            cx = layout.play_res_x * 0.5
            cy = max(float(layout.safe_top_px + line_step), layout.play_res_y * 0.5 - offset_px)
            pos_override = (cx, cy)

        cue_height = len(lines) * line_step + gap_pad
        active_slots[slot_idx] = (cue.end_ms, cue_height, speaker_key)
        scheduled.append(
            ScheduledCueSlot(
                cue=cue,
                lines=lines,
                slot_index=slot_idx,
                margin_v=margin_v,
                speaker_outline_hex=outline_tint,
                pos_override=pos_override,
            )
        )
    return scheduled


def _resolve_cue_lines(cue: CueV4, case_mode: CaseMode) -> tuple[str, ...]:
    raw_lines = [line.strip() for line in cue.formatted_lines if line.strip()]
    if not raw_lines and cue.translated_text.strip():
        raw_lines = [line.strip() for line in cue.translated_text.splitlines() if line.strip()]
    return tuple(apply_case_mode(line, case_mode) for line in raw_lines)


def _speaker_key(cue: CueV4, slot_idx: int) -> str:
    if cue.speaker_id:
        return cue.speaker_id
    if cue.character_name:
        return cue.character_name
    return f"__slot_{slot_idx}"


def _pick_speaker_outline_tint(
    *,
    slot_idx: int,
    speaker_key: str,
    overlap_speakers: set[str],
    speaker_tint_map: dict[str, str],
) -> str | None:
    if slot_idx == 0 and not overlap_speakers:
        return None
    if speaker_key in speaker_tint_map:
        return speaker_tint_map[speaker_key]
    if slot_idx == 0:
        return None
    tint = _SPEAKER_OUTLINE_PALETTE[len(speaker_tint_map) % len(_SPEAKER_OUTLINE_PALETTE)]
    speaker_tint_map[speaker_key] = tint
    return tint


def _build_dialogue_tags(slot: ScheduledCueSlot, style: SubtitleStylePreset) -> str:
    tags: list[str] = []
    if style.pop_in_animation in ("word_pop", "bounce"):
        tags.append(CAPCUT_POP_IN_TAG)
    elif style.pop_in_animation == "fade":
        tags.append(FADE_ANIMATION_TAG)

    if style.shadow > 0 and style.border_style != "box":
        tags.append(r"\blur0.8")
    if slot.speaker_outline_hex is not None:
        tags.append(rf"\3c{hex_to_ass_bgr(slot.speaker_outline_hex)}")
    if slot.pos_override is not None:
        px, py = slot.pos_override
        tags.append(rf"\pos({_fmt_num(px)},{_fmt_num(py)})")
    return "".join(tags)


def _format_dialogue_body(slot: ScheduledCueSlot, style: SubtitleStylePreset) -> str:
    if style.pop_in_animation == "karaoke_highlight":
        return _format_karaoke_body(slot)
    joined = "\n".join(slot.lines)
    if not slot.cue.keywords:
        return escape_ass_text(joined)
    return _apply_inline_keyword_colors(joined, slot.cue.keywords, style)


def _apply_inline_keyword_colors(
    display_text: str,
    keywords: Sequence[KeywordHighlight],
    style: SubtitleStylePreset,
) -> str:
    spans = _locate_keyword_spans(display_text, keywords, style.highlight_color, style.case_mode)
    if not spans:
        return escape_ass_text(display_text)

    base_bgr = hex_to_ass_bgr(style.primary_color)
    pieces: list[str] = []
    cursor = 0
    for start, end, color_hex in spans:
        if start > cursor:
            pieces.append(escape_ass_text(display_text[cursor:start]))
        accent_bgr = hex_to_ass_bgr(color_hex)
        pieces.append(f"{{\\c{accent_bgr}}}{escape_ass_text(display_text[start:end])}{{\\c{base_bgr}}}")
        cursor = end
    if cursor < len(display_text):
        pieces.append(escape_ass_text(display_text[cursor:]))
    return "".join(pieces)


def _locate_keyword_spans(
    display_text: str,
    keywords: Sequence[KeywordHighlight],
    default_color: str,
    case_mode: CaseMode,
) -> list[tuple[int, int, str]]:
    """Find non-overlapping keyword spans inside ``display_text`` (accounting for line breaks)."""
    found: list[tuple[int, int, str]] = []
    for kw in keywords:
        target = apply_case_mode(kw.word.strip(), case_mode)
        if not target:
            continue
        color = kw.color or default_color
        span = _find_phrase_allowing_newline(display_text, target)
        if span is None:
            continue
        start, end = span
        if any(not (end <= prev_s or start >= prev_e) for prev_s, prev_e, _ in found):
            continue
        found.append((start, end, color))
    found.sort(key=lambda item: item[0])
    return found


def _find_phrase_allowing_newline(display_text: str, phrase: str) -> tuple[int, int] | None:
    direct = display_text.find(phrase)
    if direct >= 0:
        return (direct, direct + len(phrase))
    tokens = phrase.split()
    if not tokens:
        return None
    pattern = r"\s+".join(re.escape(tok) for tok in tokens)
    match = re.search(pattern, display_text, re.IGNORECASE)
    if match is None:
        return None
    return (match.start(), match.end())


def _format_karaoke_body(slot: ScheduledCueSlot) -> str:
    total_cs = max(1, math.ceil((slot.cue.end_ms - slot.cue.start_ms) / 10.0))
    line_words: list[list[str]] = [line.split() for line in slot.lines if line.split()]
    flat_words = [word for words in line_words for word in words]
    if not flat_words:
        return ""
    weights = [max(1.0, float(len(w))) for w in flat_words]
    weight_sum = sum(weights)
    alloc = [max(1, round(total_cs * (w / weight_sum))) for w in weights]

    out_lines: list[str] = []
    idx = 0
    for words in line_words:
        parts: list[str] = []
        for word in words:
            dur = alloc[idx]
            idx += 1
            parts.append(f"{{\\kf{dur}}}{escape_ass_text(word)}")
        out_lines.append(" ".join(parts))
    return r"\N".join(out_lines)


def _build_rounded_box_event(
    slot: ScheduledCueSlot,
    style: SubtitleStylePreset,
    layout: SafeZoneLayout,
    start_ts: str,
    end_ts: str,
    speaker_name: str,
) -> str:
    """Optional Layer-0 vector rounded pill background behind subtitle text."""
    longest = max((len(line) for line in slot.lines), default=1)
    pad_x = max(18, round(style.size * 0.55))
    pad_y = max(10, round(style.size * 0.30))
    box_w = min(layout.play_res_x - layout.margin_l - layout.margin_r, round(longest * style.size * 0.56) + 2 * pad_x)
    box_h = round(len(slot.lines) * style.size * 1.24) + 2 * pad_y
    rad = min(16, box_w // 4, box_h // 4)
    drawing = _rounded_rect_ass_path(box_w, box_h, rad)
    bg_color = hex_to_ass_bgr(style.back_color)
    cx = layout.play_res_x * 0.5
    if style.alignment in (7, 8, 9):
        cy = float(slot.margin_v) + box_h * 0.5
    else:
        cy = float(layout.play_res_y - slot.margin_v) - box_h * 0.5
    tags = rf"\an5\pos({_fmt_num(cx)},{_fmt_num(cy)})\bord0\shad0\1c{bg_color}\1a&H55&\p1"
    return (
        f"Dialogue: 0,{start_ts},{end_ts},Default,{speaker_name},"
        f"0,0,0,,{{{tags}}}{drawing}{{\\p0}}"
    )


def _rounded_rect_ass_path(w: int, h: int, r: int) -> str:
    return (
        f"m {r} 0 l {w - r} 0 b {w} 0 {w} 0 {w} {r} "
        f"l {w} {h - r} b {w} {h} {w} {h} {w - r} {h} "
        f"l {r} {h} b 0 {h} 0 {h} 0 {h - r} "
        f"l 0 {r} b 0 0 0 0 {r} 0"
    )


def _sanitize_actor(name: str) -> str:
    return re.sub(r"[\r\n,]", " ", name).strip()[:64]


def _fmt_num(value: float) -> str:
    return format(value, ".2f").rstrip("0").rstrip(".") or "0"


__all__ = [
    "CAPCUT_POP_IN_TAG",
    "FADE_ANIMATION_TAG",
    "AspectProfile",
    "AssSubtitleEngine",
    "SafeZoneLayout",
    "ScheduledCueSlot",
    "apply_case_mode",
    "compute_safe_zone_layout",
    "escape_ass_text",
    "format_ass_timestamp",
    "hex_to_ass_bgr",
    "hex_to_ass_style_color",
]
