"""Validated editor preferences; no arbitrary FFmpeg command/filter input."""
import copy
import math
import re

from vietsub.manifest import crop_box

from .providers import tts_names

FONTS = ("Anton", "Be Vietnam Pro", "Noto Sans SC", "JetBrains Mono")
PRESETS = ("capcut", "standard", "anime", "social")
CASE_MODES = ("original", "upper", "lower", "sentence", "title")
BORDER_STYLES = ("auto", "outline", "box")
SUBTITLE_ANIMATIONS = ("static", "karaoke_highlight", "word_pop")
DEFAULTS = {
    "mask_mode": "boxblur", "crop_box": None, "blur_strength": 8, "padding_px": 8,
    "solid_color": "#111318", "solid_opacity": .75,
    "subtitle_enabled": True, "subtitle_preset": "capcut", "font": "Anton",
    "font_size": 48, "text_color": "#ffffff", "outline_color": "#000000",
    "outline": 3, "shadow": 1, "border_style": "auto", "case_mode": "original",
    "back_color": "#000000", "subtitle_position": "crop",
    "subtitle_animation": "static", "subtitle_highlight_color": "#ffd54a", "subtitle_max_words_per_chunk": 4,
    "banner_text": "", "banner_position": "top", "watermark_enabled": False,
    "watermark_path": "", "watermark_opacity": .7, "watermark_corner": "top_right",
    "reframe": "original", "output_height": 1280, "encoder": "auto",
    "audio_mode": "original", "audio_format": "wav", "bgm_volume": .35, "ducking_enabled": True,
    "tts_enabled": False, "tts_provider": "capcut_internal", "tts_voice": "",
    "speed": 1.0, "change_audio_pitch": False, "pitch_semitones": 0.0,
    "tts_speed": 1.0, "tts_pitch": 0.0, "tts_fallback": True,
}

# Presence of this alias selects TTS-only pitch. Old saved/requested options
# without it retain their global-audio contract; fresh projects use the new mode.
PITCH_ALIAS = "tts_change_pitch"
STYLE_ALIASES = {"primary_color": "text_color", "outline_width": "outline"}


class Choice:
    """One of a fixed set of strings."""

    def __init__(self, *choices):
        self.choices = choices

    def check(self, key, value):
        if not isinstance(value, str) or value not in self.choices:
            raise ValueError(f"{key}: giá trị không được hỗ trợ.")


class DynamicChoice:
    """One of a runtime-supplied set of strings (e.g. built-in + plugin TTS providers)."""

    def __init__(self, supplier):
        self.supplier = supplier

    def check(self, key, value):
        if not isinstance(value, str) or value not in self.supplier():
            raise ValueError(f"{key}: giá trị không được hỗ trợ.")


class Number:
    """A finite int or float inside a closed range."""

    def __init__(self, minimum, maximum):
        self.minimum, self.maximum = minimum, maximum

    def check(self, key, value):
        try:
            valid = type(value) in (int, float) and math.isfinite(value) and self.minimum <= value <= self.maximum
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError(f"{key} phải là số hữu hạn từ {self.minimum} đến {self.maximum}.")


class Boolean:
    def check(self, key, value):
        if type(value) is not bool:
            raise ValueError(f"{key} phải là boolean.")


class Whole:
    """An int from an explicit set of values; ``message`` is the complete error text."""

    def __init__(self, allowed, message):
        self.allowed, self.message = allowed, message

    def check(self, key, value):
        if type(value) is not int or value not in self.allowed:
            raise ValueError(self.message)


class Color:
    def check(self, key, value):
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"{key} phải là màu #RRGGBB.")


class Text:
    """A string up to ``limit`` characters without control characters other than newline and tab."""

    def __init__(self, limit):
        self.limit = limit

    def check(self, key, value):
        if (not isinstance(value, str) or len(value) > self.limit or "\x00" in value
                or any(ord(c) < 32 and c not in "\n\t" for c in value)):
            raise ValueError(f"{key}: chuỗi không hợp lệ hoặc quá dài.")


# Every option except crop_box (normalized by the manifest module) and the pitch alias, with the
# rule its merged value must satisfy. The order is the order in which problems are reported.
SCHEMA = (
    ("mask_mode", Choice("none", "boxblur", "delogo", "solid_bar")),
    ("subtitle_preset", Choice(*PRESETS)),
    ("font", Choice(*FONTS)),
    ("case_mode", Choice(*CASE_MODES)),
    ("border_style", Choice(*BORDER_STYLES)),
    ("subtitle_position", Choice("crop", "bottom", "top")),
    ("subtitle_animation", Choice(*SUBTITLE_ANIMATIONS)),
    ("banner_position", Choice("top", "bottom")),
    ("watermark_corner", Choice("top_right", "top_left", "bottom_right", "bottom_left")),
    ("reframe", Choice("original", "vertical")),
    ("encoder", Choice("auto", "libx264", "h264_nvenc")),
    ("audio_mode", Choice("original", "mute", "instrumental")),
    ("audio_format", Choice("wav", "mp3")),
    ("tts_provider", DynamicChoice(tts_names)),
    ("blur_strength", Number(1, 40)),
    ("padding_px", Number(0, 100)),
    ("solid_opacity", Number(0, 1)),
    ("font_size", Number(12, 120)),
    ("outline", Number(0, 10)),
    ("shadow", Number(0, 10)),
    ("watermark_opacity", Number(0, 1)),
    ("bgm_volume", Number(0, 2)),
    ("tts_speed", Number(.5, 2)),
    ("tts_pitch", Number(-12, 12)),
    ("speed", Number(.5, 2)),
    ("pitch_semitones", Number(-12, 12)),
    ("subtitle_enabled", Boolean()),
    ("watermark_enabled", Boolean()),
    ("tts_enabled", Boolean()),
    ("tts_fallback", Boolean()),
    ("change_audio_pitch", Boolean()),
    ("ducking_enabled", Boolean()),
    ("output_height", Whole((720, 1280, 1920), "Chiều cao khung dọc phải là 720, 1280 hoặc 1920.")),
    ("subtitle_max_words_per_chunk", Whole(range(2, 9), "subtitle_max_words_per_chunk phải là số nguyên từ 2 đến 8.")),
    ("solid_color", Color()),
    ("text_color", Color()),
    ("outline_color", Color()),
    ("back_color", Color()),
    ("subtitle_highlight_color", Color()),
    ("banner_text", Text(200)),
    ("tts_voice", Text(200)),
    ("watermark_path", Text(2048)),
)


def _check_pitch_alias(source):
    if PITCH_ALIAS not in source:
        return
    if type(source[PITCH_ALIAS]) is not bool:
        raise ValueError(f"{PITCH_ALIAS} phải là boolean.")
    if "change_audio_pitch" in source and source["change_audio_pitch"] is not source[PITCH_ALIAS]:
        raise ValueError("tts_change_pitch và change_audio_pitch phải khớp nhau.")


def _link_pitch_alias(result, saved, value):
    if PITCH_ALIAS in result:
        # A partial update may use either spelling. Keep both aliases in sync.
        linked = value.get(PITCH_ALIAS, value.get("change_audio_pitch", result[PITCH_ALIAS]))
        result[PITCH_ALIAS] = result["change_audio_pitch"] = linked
    elif not ({"change_audio_pitch", "pitch_semitones"} & (set(saved) | set(value))):
        result[PITCH_ALIAS] = False


def _apply_dependent_rules(result, value):
    """Rules that involve more than one option."""
    if result["crop_box"] is None and result["mask_mode"] != "none":
        # An old full-frame OCR export may have no crop; do not blur the whole video.
        if "mask_mode" in value:
            raise ValueError("Hãy chọn vùng chữ nguồn trước khi bật che/làm mờ.")
        result["mask_mode"] = "none"
    if result["tts_enabled"] and not result["tts_voice"].strip():
        raise ValueError("Hãy chọn giọng đọc trước khi bật TTS.")
    if result["watermark_enabled"] and not result["watermark_path"]:
        raise ValueError("Hãy chọn ảnh PNG trước khi bật watermark.")


def _resolve_style_aliases(source):
    resolved = dict(source)
    for alias, canonical in STYLE_ALIASES.items():
        if alias not in resolved:
            continue
        alias_val = resolved.pop(alias)
        if canonical in resolved:
            existing = resolved[canonical]
            same = (
                existing.lower() == alias_val.lower()
                if isinstance(existing, str) and isinstance(alias_val, str)
                else existing == alias_val and type(existing) is not bool and type(alias_val) is not bool
            )
            if not same:
                raise ValueError(f"{alias} và {canonical} phải khớp nhau.")
        else:
            resolved[canonical] = alias_val
    return resolved


def _reconcile_saved_pitch(saved):
    """Reconcile legacy saved manifests where pitch_semitones and tts_pitch diverged."""
    resolved = dict(saved)
    has_pitch = "pitch_semitones" in resolved
    has_tts = "tts_pitch" in resolved
    if not has_pitch and not has_tts:
        return resolved
    if has_pitch and not has_tts:
        resolved["tts_pitch"] = resolved["pitch_semitones"]
        return resolved
    if has_tts and not has_pitch:
        resolved["pitch_semitones"] = resolved["tts_pitch"]
        return resolved
    pitch_val, tts_val = resolved["pitch_semitones"], resolved["tts_pitch"]
    if (type(pitch_val) in (int, float) and math.isfinite(pitch_val)
            and type(tts_val) in (int, float) and math.isfinite(tts_val)
            and not math.isclose(pitch_val, tts_val, abs_tol=1e-9)):
        # Preserve an active legacy tts_pitch when pitch_semitones was left at 0;
        # otherwise pitch_semitones is the single canonical voice pitch.
        canonical = tts_val if math.isclose(pitch_val, 0.0, abs_tol=1e-9) else pitch_val
        resolved["pitch_semitones"] = canonical
        resolved["tts_pitch"] = canonical
    return resolved


def _resolve_incoming_pitch(incoming):
    """Validate and synchronize pitch_semitones / tts_pitch in an incoming update."""
    resolved = dict(incoming)
    has_pitch = "pitch_semitones" in resolved
    has_tts = "tts_pitch" in resolved
    if has_pitch and has_tts:
        pitch_val, tts_val = resolved["pitch_semitones"], resolved["tts_pitch"]
        if (type(pitch_val) in (int, float) and math.isfinite(pitch_val)
                and type(tts_val) in (int, float) and math.isfinite(tts_val)
                and not math.isclose(pitch_val, tts_val, abs_tol=1e-9)):
            raise ValueError("tts_pitch và pitch_semitones phải khớp nhau.")
    elif has_pitch:
        resolved["tts_pitch"] = resolved["pitch_semitones"]
    elif has_tts:
        resolved["pitch_semitones"] = resolved["tts_pitch"]
    return resolved


def normalize(value=None, *, inherited_crop=None, base=None):
    """``value`` over the saved ``base`` over the defaults, checked against SCHEMA."""
    if value is None:
        value = {}
    supported = set(DEFAULTS) | {PITCH_ALIAS} | set(STYLE_ALIASES)
    if not isinstance(value, dict) or set(value) - supported:
        raise ValueError("Tuỳ chọn Auto Edit không hợp lệ hoặc chứa trường không hỗ trợ.")
    if base is not None and not isinstance(base, dict):
        raise ValueError("Cấu hình editor đã lưu không phải object; giữ nguyên manifest để khôi phục.")
    raw_saved = {key: val for key, val in (base or {}).items() if key in supported}
    saved_styles = _resolve_style_aliases(raw_saved)
    incoming_styles = _resolve_style_aliases(value)
    saved = _reconcile_saved_pitch(saved_styles)
    incoming = _resolve_incoming_pitch(incoming_styles)
    for source in (saved, incoming):
        _check_pitch_alias(source)
    result = {**copy.deepcopy(DEFAULTS), "crop_box": inherited_crop, **saved, **incoming}
    # Legacy manifests/callers that set back_color without outline_color keep matching outlines.
    if "outline_color" not in saved and "outline_color" not in incoming and ("back_color" in saved or "back_color" in incoming):
        result["outline_color"] = result["back_color"]
    _link_pitch_alias(result, saved_styles, incoming_styles)
    result["crop_box"] = crop_box(result["crop_box"])
    for key, rule in SCHEMA:
        rule.check(key, result[key])
    _apply_dependent_rules(result, incoming)
    return result
