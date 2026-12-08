"""Stdlib-only, injection-safe UTF-8 SRT to ASS conversion for local libass.

Use source width/height and exactly the same options as build_video_graph.
PlayRes matches the graph's returned canvas, including vertical reframing. The
font size is in source pixels and follows the fitted foreground scale. Local
font fallback (notably CJK) is performed by libass from the supplied fonts_dir;
no fonts or optional AI runtimes are imported/downloaded by this module.

Supported SRT: positive numeric cue IDs, HH:MM:SS,mmm (or .mmm), multiline text,
UTF-8/BOM, LF/CRLF. Empty/malformed/reversed/out-of-order cues fail before any
output is replaced. Overlapping cues are retained. SRT HTML is displayed as
literal text, not executable ASS formatting. ASS has centisecond precision;
starts round down and ends round up so a short valid cue never disappears.

Subtitle animation modes:
- ``static``: classic static cues (100% legacy compatible).
- ``karaoke_highlight``: smooth ASS ``\\kf`` sweep from ``text_color``
  (SecondaryColour) to ``subtitle_highlight_color`` (PrimaryColour) paced by
  Vietnamese syllable/punctuation weights and optional fitted TTS durations.
- ``word_pop``: TikTok/CapCut-style chunked captions (``subtitle_max_words_per_chunk``)
  with inline ``\\1c&HBBGGRR&`` highlight and subtle scale pop animation on the
  active word, preserving full ASS injection escaping on every token.
"""
from collections.abc import Mapping
import math
import os
from pathlib import Path
import re

from vietsub import srt_utils
from vietsub.core import fsio, srt_review

from .filters import _canvas_crop, _decimal, _dimensions, _layout, _validated_options

__all__ = ["write_ass"]

_PRESETS = {
    "capcut": {"bold": 0, "border": 1, "spacing": 0.2},
    "standard": {"bold": 0, "border": 1, "spacing": 0},
    "anime": {"bold": -1, "border": 1, "spacing": 0.4},
    "social": {"bold": -1, "border": 3, "spacing": 0},
}
_STYLE_FORMAT = ("Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
                 "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, "
                 "Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding")
_STRONG_PUNCT = frozenset(".!?。！？…")
_SOFT_PUNCT = frozenset(",;:،、—–")


def _srt_error_message(error):
    cue = error.cue
    text = f"Invalid SRT text or missing cue separator in cue {cue}"
    return {
        "too_large": "SRT exceeds the 8 MiB limit",
        "empty": "SRT has no cues",
        "control_chars": "SRT contains control characters",
        "too_many_cues": "SRT exceeds the cue limit",
        "block_shape": "SRT cue requires a numeric ID, timing and nonempty text",
        "index_too_long": "SRT cue ID is too long",
        "index_invalid": "SRT cue IDs must be positive and unique",
        "timing_invalid": f"Invalid SRT timing in cue {cue}",
        "timing_order": f"Reversed or out-of-order SRT timing in cue {cue}",
        "missing_separator": text,
        "text_empty": text,
        "text_too_long": text,
    }[error.code]


def _parse_srt(path):
    """Read an SRT file with the app's single grammar as ``(id, start_ms, end_ms, text)`` tuples."""
    with open(path, "rb") as handle:
        raw = handle.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("SRT exceeds the 8 MiB limit")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("SRT must be UTF-8") from exc
    try:
        cues = srt_utils.parse_cues(text)
    except srt_utils.SrtSyntaxError as error:
        raise ValueError(_srt_error_message(error)) from None
    return [(cue["index"], cue["start_ms"], cue["end_ms"], cue["text"]) for cue in cues]


def _escape_text(text):
    # libass explicitly supports \{ and \}. It has no '\\' escape: blindly
    # doubling a backslash still lets the second slash in input '\N' create a
    # linebreak. A zero-width WORD JOINER after literal slashes prevents \N,
    # \n and \h interpretation while keeping the visible ASCII slash glyph.
    escaped = []
    for char in text.replace("\r\n", "\n").replace("\r", "\n"):
        if char == "\\":
            escaped.append("\\\u2060")
        elif char in "{}":
            escaped.append("\\" + char)
        elif char == "\n":
            escaped.append(r"\N")
        elif char == "\t":
            escaped.append("    ")
        elif ord(char) < 32 or ord(char) == 127:
            raise ValueError("Subtitle text contains control characters")
        else:
            escaped.append(char)
    return "".join(escaped)


def _ass_color(color, alpha=0):
    """ASS Style color: &HAABBGGRR (alpha + BGR)."""
    return f"&H{alpha:02X}{color[5:7]}{color[3:5]}{color[1:3]}".upper()


def _ass_inline_color(color):
    """ASS inline override color for \\1c: &HBBGGRR& (6 BGR hex digits, no alpha)."""
    return f"&H{color[5:7]}{color[3:5]}{color[1:3]}&".upper()


def _timestamp_cs(centiseconds):
    centiseconds = max(0, int(centiseconds))
    hours, remainder = divmod(centiseconds, 360000)
    minutes, remainder = divmod(remainder, 6000)
    seconds, fraction = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{fraction:02d}"


def _timestamp(milliseconds, *, ceil=False):
    centiseconds = (milliseconds + 9) // 10 if ceil else milliseconds // 10
    return _timestamp_cs(centiseconds)


def _style(name, opts, font_size, scale, *, banner=False):
    preset = _PRESETS[opts["subtitle_preset"]]
    if banner or opts["border_style"] == "box":
        border_style = 3
    elif opts["border_style"] == "outline":
        border_style = 1
    else:
        border_style = preset["border"]
    # Opaque box (BorderStyle=3 or banner) draws BackColour at 75% opacity;
    # outline mode (BorderStyle=1) uses dedicated outline_color for stroke and back_color for shadow.
    if border_style == 3:
        outline_colour = _ass_color(opts["back_color"], 64)
        back_colour = _ass_color(opts["back_color"], 64)
    else:
        outline_colour = _ass_color(opts["outline_color"], 0)
        back_colour = _ass_color(opts["back_color"], 0)
    if not banner and opts["subtitle_animation"] == "karaoke_highlight":
        # In ASS \kf karaoke, libass sweeps from SecondaryColour (base text_color)
        # to PrimaryColour (subtitle_highlight_color).
        primary = _ass_color(opts["subtitle_highlight_color"])
        secondary = _ass_color(opts["text_color"])
    else:
        primary = _ass_color(opts["text_color"])
        secondary = _ass_color(opts["text_color"])
    # Anton is already an ultra-bold display face; faux-bold (-1) blurs Vietnamese diacritics.
    bold = -1 if banner else (0 if opts["font"] == "Anton" else preset["bold"])
    values = [name, opts["font"], _decimal(font_size), primary, secondary, outline_colour, back_colour,
              bold, 0, 0, 0, 100, 100,
              _decimal(preset["spacing"] * scale), 0, border_style,
              _decimal(opts["outline"] * scale), _decimal(opts["shadow"] * scale),
              5, 0, 0, 0, 1]
    return "Style: " + ",".join(map(str, values))


def _event(layer, start, end, style, tags, text, *, margins=(0, 0), pre_escaped=False):
    left, right = margins
    body = text if pre_escaped else _escape_text(text)
    return (f"Dialogue: {layer},{start},{end},{style},,{left},{right},0,,"
            f"{{{tags}}}{body}")


def _placement(opts, width, height, layout, font_size):
    out_w, out_h = layout["width"], layout["height"]
    position = opts["subtitle_position"]
    # Old projects without an OCR ROI still render with the normalized default
    # 'crop' preference. There is no region to follow: use a safe bottom anchor.
    if position == "crop" and opts["crop_box"] is None:
        position = "bottom"
    if position == "crop":
        box = _canvas_crop(opts["crop_box"], width, height, opts, layout)
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        left, right = math.floor(box["x"]), math.floor(out_w - box["x"] - box["width"])
        alignment = 5
    else:
        x = out_w / 2
        safe = min(out_h / 4, max(4, font_size * 0.6, out_h * 0.035))
        y = safe if position == "top" else out_h - safe
        alignment = 8 if position == "top" else 2
        left = right = round(out_w * 0.04)
    return f"\\an{alignment}\\pos({_decimal(x)},{_decimal(y)})", (max(0, left), max(0, right))


def _tokenize_cue(text):
    """Split cue text into word tokens while recording explicit line breaks."""
    tokens = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    has_prior_token = False
    for line in lines:
        words = re.findall(r"\S+", line)
        if not words:
            continue
        for idx, word in enumerate(words):
            tokens.append({
                "text": word,
                "escaped": _escape_text(word),
                "newline_before": has_prior_token and idx == 0,
            })
        has_prior_token = True
    return tokens


def _token_weight(word):
    """Vietnamese syllable/character + trailing punctuation pause weight."""
    core_len = sum(1 for ch in word if ch.isalnum())
    weight = 1.0 + 0.35 * min(max(1, core_len), 12)
    stripped = word.rstrip("\"'”’)]}》」")
    if stripped.endswith("...") or stripped.endswith("…"):
        weight += 1.6
    elif stripped and stripped[-1] in _STRONG_PUNCT:
        weight += 1.3
    elif stripped and stripped[-1] in _SOFT_PUNCT:
        weight += 0.75
    return weight


def _allocate_centiseconds(weights, total_cs):
    """Distribute ``total_cs`` across tokens via Largest Remainder without drift."""
    count = len(weights)
    if count == 0:
        return []
    total_cs = max(1, int(total_cs))
    if total_cs < count:
        return [1 if idx < total_cs else 0 for idx in range(count)]

    # Guarantee at least 1 cs per token, then apportion the remainder proportionally.
    alloc = [1] * count
    remaining = total_cs - count
    if remaining == 0:
        return alloc
    weight_sum = sum(weights) or float(count)
    exact = [remaining * (w / weight_sum) for w in weights]
    floors = [math.floor(val) for val in exact]
    for idx in range(count):
        alloc[idx] += floors[idx]
    leftover = remaining - sum(floors)
    order = sorted(range(count), key=lambda i: (exact[i] - floors[i], weights[i]), reverse=True)
    for idx in order[:leftover]:
        alloc[idx] += 1
    return alloc


def _chunk_tokens(tokens, max_words):
    """Group tokens into balanced visual chunks for ``word_pop`` captions."""
    if not tokens:
        return []
    chunks = []
    current = []
    min_soft_break = max(2, max_words - 1)
    for tok in tokens:
        if current and (len(current) >= max_words or tok["newline_before"]):
            chunks.append(current)
            current = []
        current.append(tok)
        stripped = tok["text"].rstrip("\"'”’)]}》」")
        ends_clause = bool(stripped) and (
            stripped.endswith("...") or stripped[-1] in _STRONG_PUNCT or stripped[-1] in _SOFT_PUNCT
        )
        if ends_clause and len(current) >= min_soft_break:
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)

    # Avoid an orphan single word at the end if the preceding chunk has >= 3 words
    # and shares no explicit forced newline break.
    if len(chunks) >= 2 and len(chunks[-1]) == 1 and len(chunks[-2]) >= 3 and not chunks[-1][0]["newline_before"]:
        moved = chunks[-2].pop()
        chunks[-1].insert(0, moved)
    return chunks


def _speech_end_cs(vis_start, vis_end, speed, tts_duration_ms, *, max_end_cs=None, start_cs=None, end_cs=None):
    vis_start_cs = int(start_cs) if start_cs is not None else (vis_start // 10)
    vis_end_cs = int(end_cs) if end_cs is not None else max(vis_start_cs + 1, (vis_end + 9) // 10)
    if max_end_cs is not None:
        vis_end_cs = min(vis_end_cs, max(vis_start_cs + 1, int(max_end_cs)))
    vis_end_cs = max(vis_start_cs + 1, vis_end_cs)
    if tts_duration_ms is not None and not isinstance(tts_duration_ms, bool):
        try:
            dur = float(tts_duration_ms)
        except (TypeError, ValueError):
            dur = 0.0
        if math.isfinite(dur) and dur > 0:
            speech_end_ms = min(vis_end, vis_start + max(10, round(dur / speed)))
            speech_cs = max(vis_start_cs + 1, min(vis_end_cs, (speech_end_ms + 9) // 10))
            return vis_start_cs, vis_end_cs, speech_cs
    return vis_start_cs, vis_end_cs, vis_end_cs


def _resolve_cue_centiseconds(cues, speed):
    """Compute (start_cs, end_cs) for every cue with strict non-overlap on sequential cues.

    Enforces ``prev_end_cs <= next_start_cs`` AFTER centisecond rounding for every
    consecutive pair where ``cues[i+1].start > cues[i].start`` (including ms-non-overlapping
    cues that would otherwise collide after rounding into the same centisecond boundary).
    Simultaneous cues sharing identical ``start`` timestamps are preserved.
    """
    if not cues:
        return []
    spans = []
    for _cue_id, start, end, _text in cues:
        s_cs = math.floor(start / speed) // 10
        e_cs = max(s_cs + 1, (math.ceil(end / speed) + 9) // 10)
        spans.append([s_cs, e_cs])

    # Group consecutive cues sharing identical start_ms (simultaneous cues).
    groups = []
    start_idx = 0
    while start_idx < len(cues):
        group_start_ms = cues[start_idx][1]
        end_idx = start_idx + 1
        while end_idx < len(cues) and cues[end_idx][1] == group_start_ms:
            end_idx += 1
        groups.append((start_idx, end_idx))
        start_idx = end_idx

    for g_idx in range(len(groups) - 1):
        cur_lo, cur_hi = groups[g_idx]
        nxt_lo, nxt_hi = groups[g_idx + 1]
        cur_s = spans[cur_lo][0]
        nxt_s = spans[nxt_lo][0]
        if nxt_s <= cur_s:
            boundary = cur_s + 1
            for i in range(cur_lo, cur_hi):
                spans[i][1] = boundary
            for j in range(nxt_lo, nxt_hi):
                spans[j][0] = boundary
                if spans[j][1] <= boundary:
                    spans[j][1] = boundary + 1
        else:
            for i in range(cur_lo, cur_hi):
                spans[i][1] = min(spans[i][1], nxt_s)
    return [(s, e) for s, e in spans]


def _karaoke_events(start_ms, end_ms, text, tags, margins, speed, tts_duration_ms, *, max_end_cs=None, start_cs=None, end_cs=None):
    vis_start = math.floor(start_ms / speed)
    vis_end = math.ceil(end_ms / speed)
    vis_start_cs, vis_end_cs, speech_cs = _speech_end_cs(
        vis_start, vis_end, speed, tts_duration_ms, max_end_cs=max_end_cs, start_cs=start_cs, end_cs=end_cs,
    )
    tokens = _tokenize_cue(text)
    if not tokens:
        return [_event(1, _timestamp_cs(vis_start_cs), _timestamp_cs(vis_end_cs), "Subtitle", tags, text, margins=margins)]
    weights = [_token_weight(tok["text"]) for tok in tokens]
    durations = _allocate_centiseconds(weights, speech_cs - vis_start_cs)
    parts = []
    for idx, (tok, dur_cs) in enumerate(zip(tokens, durations)):
        if idx > 0:
            parts.append(r"\N" if tok["newline_before"] else " ")
        parts.append(f"{{\\kf{dur_cs}}}{tok['escaped']}")
    body = "".join(parts)
    return [_event(1, _timestamp_cs(vis_start_cs), _timestamp_cs(vis_end_cs), "Subtitle", tags, body,
                   margins=margins, pre_escaped=True)]


def _join_chunk_tokens(chunk):
    parts = []
    for idx, tok in enumerate(chunk):
        if idx > 0:
            parts.append(r"\N" if tok["newline_before"] else " ")
        parts.append(tok["escaped"])
    return "".join(parts)


def _word_pop_events(start_ms, end_ms, text, tags, margins, opts, tts_duration_ms, *, max_end_cs=None, start_cs=None, end_cs=None):
    speed = opts["speed"]
    vis_start = math.floor(start_ms / speed)
    vis_end = math.ceil(end_ms / speed)
    vis_start_cs, vis_end_cs, speech_cs = _speech_end_cs(
        vis_start, vis_end, speed, tts_duration_ms, max_end_cs=max_end_cs, start_cs=start_cs, end_cs=end_cs,
    )
    tokens = _tokenize_cue(text)
    if not tokens:
        return [_event(1, _timestamp_cs(vis_start_cs), _timestamp_cs(vis_end_cs), "Subtitle", tags, text, margins=margins)]

    chunks = _chunk_tokens(tokens, opts["subtitle_max_words_per_chunk"])
    base_col = _ass_inline_color(opts["text_color"])
    hi_col = _ass_inline_color(opts["subtitle_highlight_color"])
    speech_span = max(1, speech_cs - vis_start_cs)
    vis_span = max(1, vis_end_cs - vis_start_cs)

    # Normal path: enough centiseconds for every word to get >= 1 cs.
    if speech_span >= len(tokens):
        weights = [_token_weight(tok["text"]) for tok in tokens]
        durations = _allocate_centiseconds(weights, speech_span)
        cursor = vis_start_cs
        slots = []
        for dur_cs in durations:
            slots.append([cursor, cursor + dur_cs])
            cursor += dur_cs
        if slots and slots[-1][1] < vis_end_cs:
            slots[-1][1] = vis_end_cs
        events = []
        tok_offset = 0
        for chunk in chunks:
            chunk_len = len(chunk)
            for local_idx in range(chunk_len):
                s_cs, e_cs = slots[tok_offset + local_idx]
                pop_ms = min(80, max(20, (e_cs - s_cs) * 10))
                parts = []
                for idx, tok in enumerate(chunk):
                    if idx > 0:
                        parts.append(r"\N" if tok["newline_before"] else " ")
                    if idx == local_idx:
                        parts.append(
                            f"{{\\1c{hi_col}\\fscx114\\fscy114\\t(0,{pop_ms},\\fscx106\\fscy106)}}"
                            f"{tok['escaped']}"
                            f"{{\\1c{base_col}\\fscx100\\fscy100}}"
                        )
                    else:
                        parts.append(tok["escaped"])
                events.append(_event(
                    1, _timestamp_cs(s_cs), _timestamp_cs(e_cs), "Subtitle",
                    tags, "".join(parts), margins=margins, pre_escaped=True,
                ))
            tok_offset += chunk_len
        return events

    # Compressed path (short cue, high speed, or short TTS): guarantee EVERY chunk
    # gets >= 1 cs so trailing chunks/words are never dropped.
    window_cs = speech_span if speech_span >= len(chunks) else vis_span
    if window_cs < len(chunks):
        # Fewer centiseconds than chunks (e.g. 20ms cue with 4 chunks): display all text cleanly in one event.
        body = _join_chunk_tokens(tokens)
        return [_event(
            1, _timestamp_cs(vis_start_cs), _timestamp_cs(vis_end_cs), "Subtitle", tags,
            f"{{\\1c{hi_col}}}{body}{{\\1c{base_col}}}", margins=margins, pre_escaped=True,
        )]

    chunk_weights = [sum(_token_weight(tok["text"]) for tok in ch) for ch in chunks]
    chunk_durs = _allocate_centiseconds(chunk_weights, window_cs)
    events = []
    cursor = vis_start_cs
    for chunk_idx, (chunk, ch_cs) in enumerate(zip(chunks, chunk_durs)):
        ch_start = cursor
        ch_end = cursor + ch_cs
        cursor = ch_end
        if chunk_idx == len(chunks) - 1 and ch_end < vis_end_cs:
            ch_end = vis_end_cs
        effective_ch_cs = ch_end - ch_start
        if effective_ch_cs >= len(chunk):
            w_sub = [_token_weight(tok["text"]) for tok in chunk]
            d_sub = _allocate_centiseconds(w_sub, effective_ch_cs)
            sub_cur = ch_start
            for local_idx, dur_cs in enumerate(d_sub):
                s_cs, e_cs = sub_cur, sub_cur + dur_cs
                sub_cur = e_cs
                pop_ms = min(80, max(20, (e_cs - s_cs) * 10))
                parts = []
                for idx, tok in enumerate(chunk):
                    if idx > 0:
                        parts.append(r"\N" if tok["newline_before"] else " ")
                    if idx == local_idx:
                        parts.append(
                            f"{{\\1c{hi_col}\\fscx114\\fscy114\\t(0,{pop_ms},\\fscx106\\fscy106)}}"
                            f"{tok['escaped']}"
                            f"{{\\1c{base_col}\\fscx100\\fscy100}}"
                        )
                    else:
                        parts.append(tok["escaped"])
                events.append(_event(
                    1, _timestamp_cs(s_cs), _timestamp_cs(e_cs), "Subtitle",
                    tags, "".join(parts), margins=margins, pre_escaped=True,
                ))
        else:
            # Show the full chunk highlighted for its allocated >= 1 cs window.
            body = _join_chunk_tokens(chunk)
            pop_ms = min(80, max(20, effective_ch_cs * 10))
            events.append(_event(
                1, _timestamp_cs(ch_start), _timestamp_cs(ch_end), "Subtitle", tags,
                f"{{\\1c{hi_col}\\fscx110\\fscy110\\t(0,{pop_ms},\\fscx104\\fscy104)}}{body}{{\\1c{base_col}\\fscx100\\fscy100}}",
                margins=margins, pre_escaped=True,
            ))
    return events


def write_ass(srt_path, output_path, width, height, options, *, cue_timings=None):
    """Atomically write an ASS sidecar and return ``str(output_path)``.

    ``width``/``height`` are SOURCE pixels, not the graph's output size. crop
    coordinates remain normalized source geometry. ``font_size``, ``outline``
    and ``shadow`` scale with the fitted source in vertical mode; subtitle top/
    bottom and fixed banners are positioned on the final canvas. Crop placement
    centers captions in the padded ROI after the source-to-output transform;
    projects without a crop fall back to bottom placement, never a fake ROI.

    ``cue_timings`` optionally maps ``cue_index -> duration_ms`` (e.g. from TTS
    alignment) to pace ``karaoke_highlight`` / ``word_pop`` word timing accurately.
    """
    width, height = _dimensions(width, height)
    opts = _validated_options(options)
    layout = _layout(width, height, opts)
    if srt_path is None:
        if opts["subtitle_enabled"]:
            raise ValueError("Enabled subtitles require srt_path")
        cues = []
    else:
        if os.path.normcase(os.path.abspath(srt_path)) == os.path.normcase(os.path.abspath(output_path)):
            raise ValueError("ASS output cannot replace the input SRT")
        cues = _parse_srt(srt_path)
    timings = cue_timings if isinstance(cue_timings, Mapping) else {}
    scale = min(layout["foreground_width"] / width, layout["foreground_height"] / height)
    font_size = max(1, opts["font_size"] * scale)
    tags, margins = _placement(opts, width, height, layout, font_size) if opts["subtitle_enabled"] else ("", (0, 0))
    rows = ["[Script Info]", "ScriptType: v4.00+", "WrapStyle: 0", "ScaledBorderAndShadow: yes",
            "YCbCr Matrix: TV.709", f"PlayResX: {layout['width']}", f"PlayResY: {layout['height']}",
            "", "[V4+ Styles]", "Format: " + _STYLE_FORMAT,
            _style("Subtitle", opts, font_size, scale), _style("Banner", opts, font_size, scale, banner=True),
            "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    if opts["subtitle_enabled"]:
        animation = opts["subtitle_animation"]
        speed = opts["speed"]
        case_mode = opts["case_mode"]
        resolved_spans = _resolve_cue_centiseconds(cues, speed)
        for (cue_id, start, end, raw_text), (start_cs, end_cs) in zip(cues, resolved_spans):
            text = srt_review.apply_case_mode(raw_text, case_mode)
            tts_dur = timings.get(cue_id)
            if animation == "karaoke_highlight":
                rows.extend(_karaoke_events(
                    start, end, text, tags, margins, speed, tts_dur, start_cs=start_cs, end_cs=end_cs,
                ))
            elif animation == "word_pop":
                rows.extend(_word_pop_events(
                    start, end, text, tags, margins, opts, tts_dur, start_cs=start_cs, end_cs=end_cs,
                ))
            else:
                rows.append(_event(1, _timestamp_cs(start_cs), _timestamp_cs(end_cs),
                                   "Subtitle", tags, text, margins=margins))
    if opts["banner_text"].strip():
        top = opts["banner_position"] == "top"
        margin = min(layout["height"] / 4, max(4, layout["height"] * 0.035, font_size * 0.6))
        banner_tags = (f"\\an{8 if top else 2}\\pos({_decimal(layout['width'] / 2)},"
                       f"{_decimal(margin if top else layout['height'] - margin)})")
        rows.append(_event(2, "0:00:00.00", "999:59:59.99", "Banner", banner_tags,
                           opts["banner_text"], margins=(round(layout["width"] * 0.04),) * 2))
    payload = "\n".join(rows) + "\n"
    # Everything is validated before creating a temporary file in the target
    # directory; replace is atomic and a failed replace preserves old output.
    destination = Path(output_path)
    fsio.write_text_atomic(destination, payload, prefix=".ass-", make_parents=False)
    return str(output_path)
