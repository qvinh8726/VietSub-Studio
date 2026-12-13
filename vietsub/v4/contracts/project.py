"""``project.vss.json``: the single source of truth of one Project Tab (schema 4.0).

Every dataclass validates itself with ``validate()`` (strict types and ranges),
serializes with ``to_dict()`` and parses with ``from_dict()``, which refuses unknown
keys. ``ProjectV4`` adds JSON and atomic file round trips.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, cast

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import (
    MAX_TIMELINE_MS,
    OCR_LANGS,
    SCHEMA_VERSION,
    ContractValidationError,
)

BlurMode = Literal["static", "dynamic", "time_gated"]
MaskType = Literal["boxblur", "gaussian", "delogo", "solid_bar"]
TtsStatus = Literal["pending", "synthesizing", "ready", "skipped", "error"]
BorderStyle = Literal["auto", "outline", "box"]
PopInAnimation = Literal["none", "fade", "word_pop", "karaoke_highlight", "bounce"]
CaseMode = Literal["original", "upper", "lower", "sentence", "title"]
AudioMode = Literal["original", "mute", "instrumental"]
QcSeverity = Literal["info", "warning", "error", "critical"]
RenderStatus = Literal["idle", "queued", "running", "success", "error", "cancelled"]

BLUR_MODES: tuple[str, ...] = ("static", "dynamic", "time_gated")
MASK_TYPES: tuple[str, ...] = ("boxblur", "gaussian", "delogo", "solid_bar")
TTS_STATUSES: tuple[str, ...] = ("pending", "synthesizing", "ready", "skipped", "error")
BORDER_STYLES: tuple[str, ...] = ("auto", "outline", "box")
POP_IN_ANIMATIONS: tuple[str, ...] = ("none", "fade", "word_pop", "karaoke_highlight", "bounce")
CASE_MODES: tuple[str, ...] = ("original", "upper", "lower", "sentence", "title")
AUDIO_MODES: tuple[str, ...] = ("original", "mute", "instrumental")
QC_SEVERITIES: tuple[str, ...] = ("info", "warning", "error", "critical")
RENDER_STATUSES: tuple[str, ...] = ("idle", "queued", "running", "success", "error", "cancelled")

MAX_CUES = 100_000
MAX_ZONES = 64


def required_field(raw: Mapping[str, Any], key: str, path: str) -> Any:
    if key not in raw:
        raise ContractValidationError("missing required field", f"{path}.{key}")
    return raw[key]


def json_number(value: object) -> Any:
    """JSON has one number type: an int is welcome where a float is declared."""
    return float(value) if type(value) is int else value


def check_mapping(data: object, path: str, allowed: tuple[str, ...]) -> Mapping[str, Any]:
    raw = common.require_mapping(data, path)
    common.reject_unknown_keys(raw, allowed, path)
    return raw


@dataclass
class VideoMeta:
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration_ms: int = 0
    audio_sample_rate: int = 48000

    def validate(self, path: str = "video_meta") -> None:
        common.require_int(self.width, f"{path}.width", min_val=0, max_val=16384)
        common.require_int(self.height, f"{path}.height", min_val=0, max_val=16384)
        common.require_float(self.fps, f"{path}.fps", min_val=0, max_val=240)
        common.require_int(self.duration_ms, f"{path}.duration_ms", min_val=0, max_val=MAX_TIMELINE_MS)
        rate = common.require_int(self.audio_sample_rate, f"{path}.audio_sample_rate", min_val=0, max_val=192000)
        if rate != 0 and rate < 8000:
            raise ContractValidationError("must be 0 or between 8000 and 192000", f"{path}.audio_sample_rate")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "video_meta") -> VideoMeta:
        raw = check_mapping(data, path, ("width", "height", "fps", "duration_ms", "audio_sample_rate"))
        value = cls(
            width=raw.get("width", 0), height=raw.get("height", 0), fps=json_number(raw.get("fps", 0.0)),
            duration_ms=raw.get("duration_ms", 0), audio_sample_rate=raw.get("audio_sample_rate", 48000),
        )
        value.validate(path)
        return value


@dataclass
class OcrZone:
    id: str
    x: float
    y: float
    w: float
    h: float
    label: str = ""
    lang: str = "ch"
    enabled: bool = True
    priority: int = 0

    def validate(self, path: str = "ocr_zone") -> None:
        common.require_id(self.id, f"{path}.id")
        x = common.require_float(self.x, f"{path}.x")
        y = common.require_float(self.y, f"{path}.y")
        w = common.require_float(self.w, f"{path}.w")
        h = common.require_float(self.h, f"{path}.h")
        common.require_normalized_box(x, y, w, h, path)
        common.require_str(self.label, f"{path}.label", max_len=120)
        common.require_choice(self.lang, f"{path}.lang", OCR_LANGS)
        common.require_bool(self.enabled, f"{path}.enabled")
        common.require_int(self.priority, f"{path}.priority", min_val=-1000, max_val=1000)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "ocr_zone") -> OcrZone:
        raw = check_mapping(data, path, ("id", "x", "y", "w", "h", "label", "lang", "enabled", "priority"))
        value = cls(
            id=required_field(raw, "id", path), x=json_number(required_field(raw, "x", path)), y=json_number(required_field(raw, "y", path)),
            w=json_number(required_field(raw, "w", path)), h=json_number(required_field(raw, "h", path)),
            label=raw.get("label", ""), lang=raw.get("lang", "ch"), enabled=raw.get("enabled", True),
            priority=raw.get("priority", 0),
        )
        value.validate(path)
        return value


@dataclass
class BlurZone:
    id: str
    x: float
    y: float
    w: float
    h: float
    mode: BlurMode = "static"
    mask_type: MaskType = "boxblur"
    feather_px: int = 12
    padding_px: int = 8
    hysteresis_ms: int = 250
    fade_ms: int = 120
    blur_sigma: float = 12.0
    label: str = ""
    enabled: bool = True
    solid_color: str = "#111318"
    solid_opacity: float = 0.75

    def validate(self, path: str = "blur_zone") -> None:
        common.require_id(self.id, f"{path}.id")
        x = common.require_float(self.x, f"{path}.x")
        y = common.require_float(self.y, f"{path}.y")
        w = common.require_float(self.w, f"{path}.w")
        h = common.require_float(self.h, f"{path}.h")
        common.require_normalized_box(x, y, w, h, path)
        common.require_choice(self.mode, f"{path}.mode", BLUR_MODES)
        common.require_choice(self.mask_type, f"{path}.mask_type", MASK_TYPES)
        common.require_int(self.feather_px, f"{path}.feather_px", min_val=0, max_val=200)
        common.require_int(self.padding_px, f"{path}.padding_px", min_val=0, max_val=200)
        common.require_int(self.hysteresis_ms, f"{path}.hysteresis_ms", min_val=0, max_val=10_000)
        common.require_int(self.fade_ms, f"{path}.fade_ms", min_val=0, max_val=5_000)
        common.require_float(self.blur_sigma, f"{path}.blur_sigma", min_val=0.1, max_val=100)
        common.require_str(self.label, f"{path}.label", max_len=120)
        common.require_bool(self.enabled, f"{path}.enabled")
        self.solid_color = common.require_hex_color(self.solid_color, f"{path}.solid_color")
        common.require_float(self.solid_opacity, f"{path}.solid_opacity", min_val=0, max_val=1)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "blur_zone") -> BlurZone:
        raw = check_mapping(data, path, (
            "id", "x", "y", "w", "h", "mode", "mask_type", "feather_px", "padding_px", "hysteresis_ms", "fade_ms",
            "blur_sigma", "label", "enabled", "solid_color", "solid_opacity"))
        value = cls(
            id=required_field(raw, "id", path), x=json_number(required_field(raw, "x", path)), y=json_number(required_field(raw, "y", path)),
            w=json_number(required_field(raw, "w", path)), h=json_number(required_field(raw, "h", path)),
            mode=raw.get("mode", "static"), mask_type=raw.get("mask_type", "boxblur"),
            feather_px=raw.get("feather_px", 12), padding_px=raw.get("padding_px", 8),
            hysteresis_ms=raw.get("hysteresis_ms", 250), fade_ms=raw.get("fade_ms", 120),
            blur_sigma=json_number(raw.get("blur_sigma", 12.0)), label=raw.get("label", ""),
            enabled=raw.get("enabled", True), solid_color=raw.get("solid_color", "#111318"),
            solid_opacity=json_number(raw.get("solid_opacity", 0.75)),
        )
        value.validate(path)
        return value


@dataclass
class KeywordHighlight:
    word: str
    style_tag: str = "emphasis"
    color: str | None = None
    start_char: int | None = None
    end_char: int | None = None

    def validate(self, path: str = "keyword") -> None:
        common.require_str(self.word, f"{path}.word", allow_empty=False, max_len=200)
        common.require_id(self.style_tag, f"{path}.style_tag", max_len=64)
        if self.color is not None:
            self.color = common.require_hex_color(self.color, f"{path}.color")
        if (self.start_char is None) != (self.end_char is None):
            raise ContractValidationError("start_char and end_char go together", path)
        if self.start_char is not None and self.end_char is not None:
            start = common.require_int(self.start_char, f"{path}.start_char", min_val=0, max_val=100_000)
            end = common.require_int(self.end_char, f"{path}.end_char", min_val=0, max_val=100_000)
            if end <= start:
                raise ContractValidationError("end_char must be greater than start_char", path)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "keyword") -> KeywordHighlight:
        raw = check_mapping(data, path, ("word", "style_tag", "color", "start_char", "end_char"))
        value = cls(word=required_field(raw, "word", path), style_tag=raw.get("style_tag", "emphasis"),
                    color=raw.get("color"), start_char=raw.get("start_char"), end_char=raw.get("end_char"))
        value.validate(path)
        return value


@dataclass
class CueTtsState:
    audio_path: str = ""
    duration_ms: int = 0
    speed_ratio: float = 1.0
    lane_index: int = 0
    pitch_shift: float = 0.0
    status: TtsStatus = "pending"
    auto_shortened_count: int = 0

    def validate(self, path: str = "tts") -> None:
        common.require_str(self.audio_path, f"{path}.audio_path", max_len=4096)
        common.require_int(self.duration_ms, f"{path}.duration_ms", min_val=0, max_val=MAX_TIMELINE_MS)
        common.require_float(self.speed_ratio, f"{path}.speed_ratio", min_val=0.25, max_val=4.0)
        common.require_int(self.lane_index, f"{path}.lane_index", min_val=0, max_val=63)
        common.require_float(self.pitch_shift, f"{path}.pitch_shift", min_val=-12, max_val=12)
        common.require_choice(self.status, f"{path}.status", TTS_STATUSES)
        common.require_int(self.auto_shortened_count, f"{path}.auto_shortened_count", min_val=0, max_val=100)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "tts") -> CueTtsState:
        raw = check_mapping(data, path, (
            "audio_path", "duration_ms", "speed_ratio", "lane_index", "pitch_shift", "status", "auto_shortened_count"))
        value = cls(
            audio_path=raw.get("audio_path", ""), duration_ms=raw.get("duration_ms", 0),
            speed_ratio=json_number(raw.get("speed_ratio", 1.0)), lane_index=raw.get("lane_index", 0),
            pitch_shift=json_number(raw.get("pitch_shift", 0.0)), status=raw.get("status", "pending"),
            auto_shortened_count=raw.get("auto_shortened_count", 0),
        )
        value.validate(path)
        return value


@dataclass
class CueV4:
    id: str
    index: int
    start_ms: int
    end_ms: int
    raw_text: str = ""
    translated_text: str = ""
    formatted_lines: list[str] = field(default_factory=list[str])
    keywords: list[KeywordHighlight] = field(default_factory=list[KeywordHighlight])
    ocr_bboxes: list[list[int]] = field(default_factory=list[list[int]])
    speaker_id: str | None = None
    character_name: str | None = None
    tts: CueTtsState = field(default_factory=CueTtsState)
    qc_flags: list[str] = field(default_factory=list[str])

    def validate(self, path: str = "cue") -> None:
        common.require_id(self.id, f"{path}.id")
        common.require_int(self.index, f"{path}.index", min_val=1, max_val=MAX_CUES)
        start = common.require_int(self.start_ms, f"{path}.start_ms", min_val=0, max_val=MAX_TIMELINE_MS)
        end = common.require_int(self.end_ms, f"{path}.end_ms", min_val=1, max_val=MAX_TIMELINE_MS)
        if end <= start:
            raise ContractValidationError("end_ms must be greater than start_ms", path)
        common.require_str(self.raw_text, f"{path}.raw_text", max_len=10_000, allow_newlines=True)
        common.require_str(self.translated_text, f"{path}.translated_text", max_len=10_000, allow_newlines=True)
        common.string_list(self.formatted_lines, f"{path}.formatted_lines", max_len=8, item_max=1000)
        for number, keyword in enumerate(common.require_list(self.keywords, f"{path}.keywords", max_len=200)):
            if not isinstance(keyword, KeywordHighlight):
                raise ContractValidationError("must be a KeywordHighlight", f"{path}.keywords[{number}]")
            keyword.validate(f"{path}.keywords[{number}]")
        for number, box in enumerate(common.require_list(self.ocr_bboxes, f"{path}.ocr_bboxes", max_len=200)):
            common.require_pixel_bbox(box, f"{path}.ocr_bboxes[{number}]")
        common.optional_id(self.speaker_id, f"{path}.speaker_id")
        common.optional_text(self.character_name, f"{path}.character_name", max_len=128)
        if not isinstance(cast("object", self.tts), CueTtsState):
            raise ContractValidationError("must be a CueTtsState", f"{path}.tts")
        self.tts.validate(f"{path}.tts")
        for number, flag in enumerate(common.require_list(self.qc_flags, f"{path}.qc_flags", max_len=100)):
            common.require_id(flag, f"{path}.qc_flags[{number}]", max_len=64)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "cue") -> CueV4:
        raw = check_mapping(data, path, (
            "id", "index", "start_ms", "end_ms", "raw_text", "translated_text", "formatted_lines", "keywords",
            "ocr_bboxes", "speaker_id", "character_name", "tts", "qc_flags"))
        keywords = common.require_list(raw.get("keywords", []), f"{path}.keywords", max_len=200)
        value = cls(
            id=required_field(raw, "id", path), index=required_field(raw, "index", path),
            start_ms=required_field(raw, "start_ms", path), end_ms=required_field(raw, "end_ms", path),
            raw_text=raw.get("raw_text", ""), translated_text=raw.get("translated_text", ""),
            formatted_lines=list(common.require_list(raw.get("formatted_lines", []), f"{path}.formatted_lines")),
            keywords=[KeywordHighlight.from_dict(item, f"{path}.keywords[{n}]") for n, item in enumerate(keywords)],
            ocr_bboxes=[list(common.require_list(box, f"{path}.ocr_bboxes[{n}]"))
                        for n, box in enumerate(common.require_list(raw.get("ocr_bboxes", []), f"{path}.ocr_bboxes"))],
            speaker_id=raw.get("speaker_id"), character_name=raw.get("character_name"),
            tts=CueTtsState.from_dict(raw.get("tts", {}), f"{path}.tts"),
            qc_flags=list(common.require_list(raw.get("qc_flags", []), f"{path}.qc_flags")),
        )
        value.validate(path)
        return value


@dataclass
class VoiceCastEntry:
    voice_id: str
    provider: str
    pitch: float = 0.0
    rate: float = 1.0
    volume_db: float = 0.0
    clone_ref_audio_path: str = ""

    def validate(self, path: str = "voice") -> None:
        common.require_str(self.voice_id, f"{path}.voice_id", allow_empty=False, max_len=200)
        common.require_str(self.provider, f"{path}.provider", allow_empty=False, max_len=40)
        common.require_float(self.pitch, f"{path}.pitch", min_val=-12, max_val=12)
        common.require_float(self.rate, f"{path}.rate", min_val=0.5, max_val=2.0)
        common.require_float(self.volume_db, f"{path}.volume_db", min_val=-40, max_val=20)
        common.require_str(self.clone_ref_audio_path, f"{path}.clone_ref_audio_path", max_len=4096)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "voice") -> VoiceCastEntry:
        raw = check_mapping(data, path, ("voice_id", "provider", "pitch", "rate", "volume_db", "clone_ref_audio_path"))
        value = cls(
            voice_id=required_field(raw, "voice_id", path), provider=required_field(raw, "provider", path),
            pitch=json_number(raw.get("pitch", 0.0)), rate=json_number(raw.get("rate", 1.0)),
            volume_db=json_number(raw.get("volume_db", 0.0)),
            clone_ref_audio_path=raw.get("clone_ref_audio_path", ""),
        )
        value.validate(path)
        return value


def voice_cast_from_dict(data: object, path: str = "voice_cast") -> dict[str, VoiceCastEntry]:
    raw = common.require_mapping(data, path)
    if len(raw) > 256:
        raise ContractValidationError("has more than 256 voices", path)
    result: dict[str, VoiceCastEntry] = {}
    for key, entry in raw.items():
        common.require_str(key, f"{path} key", allow_empty=False, max_len=128)
        result[key] = VoiceCastEntry.from_dict(entry, f"{path}[{key}]")
    return result


def validate_voice_cast(cast_map: Mapping[str, VoiceCastEntry], path: str = "voice_cast") -> None:
    for key, entry in cast_map.items():
        common.require_str(key, f"{path} key", allow_empty=False, max_len=128)
        if not isinstance(cast("object", entry), VoiceCastEntry):
            raise ContractValidationError("must be a VoiceCastEntry", f"{path}[{key}]")
        entry.validate(f"{path}[{key}]")


@dataclass
class SafeZone:
    top_pct: float = 0.08
    bottom_pct: float = 0.14
    left_pct: float = 0.05
    right_pct: float = 0.05

    def validate(self, path: str = "safe_zone") -> None:
        top = common.require_float(self.top_pct, f"{path}.top_pct", min_val=0, max_val=0.45)
        bottom = common.require_float(self.bottom_pct, f"{path}.bottom_pct", min_val=0, max_val=0.45)
        left = common.require_float(self.left_pct, f"{path}.left_pct", min_val=0, max_val=0.45)
        right = common.require_float(self.right_pct, f"{path}.right_pct", min_val=0, max_val=0.45)
        if top + bottom >= 1.0 or left + right >= 1.0:
            raise ContractValidationError("opposite margins must leave room for content", path)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "safe_zone") -> SafeZone:
        raw = check_mapping(data, path, ("top_pct", "bottom_pct", "left_pct", "right_pct"))
        value = cls(
            top_pct=json_number(raw.get("top_pct", 0.08)), bottom_pct=json_number(raw.get("bottom_pct", 0.14)),
            left_pct=json_number(raw.get("left_pct", 0.05)), right_pct=json_number(raw.get("right_pct", 0.05)),
        )
        value.validate(path)
        return value


@dataclass
class SubtitleStylePreset:
    preset_id: str = "default"
    name: str = "Default V4"
    font: str = "Anton"
    size: int = 48
    primary_color: str = "#ffffff"
    secondary_color: str = "#ffd54a"
    outline_color: str = "#000000"
    shadow_color: str = "#000000"
    back_color: str = "#000000"
    outline: float = 3.0
    shadow: float = 1.0
    border_style: BorderStyle = "outline"
    alignment: int = 2
    margin_l: int = 40
    margin_r: int = 40
    margin_v: int = 60
    highlight_color: str = "#ffd54a"
    pop_in_animation: PopInAnimation = "word_pop"
    safe_zone: SafeZone = field(default_factory=SafeZone)
    case_mode: CaseMode = "original"
    max_chars_per_line: int = 42
    max_lines: int = 2
    rounded_box_bg: bool = False

    _COLORS = ("primary_color", "secondary_color", "outline_color", "shadow_color", "back_color", "highlight_color")

    def validate(self, path: str = "subtitle_style_preset") -> None:
        common.require_id(self.preset_id, f"{path}.preset_id")
        common.require_str(self.name, f"{path}.name", allow_empty=False, max_len=120)
        common.require_str(self.font, f"{path}.font", allow_empty=False, max_len=128)
        common.require_int(self.size, f"{path}.size", min_val=8, max_val=300)
        for name in self._COLORS:
            setattr(self, name, common.require_hex_color(getattr(self, name), f"{path}.{name}"))
        common.require_float(self.outline, f"{path}.outline", min_val=0, max_val=32)
        common.require_float(self.shadow, f"{path}.shadow", min_val=0, max_val=32)
        common.require_choice(self.border_style, f"{path}.border_style", BORDER_STYLES)
        common.require_int(self.alignment, f"{path}.alignment", min_val=1, max_val=9)
        common.require_int(self.margin_l, f"{path}.margin_l", min_val=0, max_val=2000)
        common.require_int(self.margin_r, f"{path}.margin_r", min_val=0, max_val=2000)
        common.require_int(self.margin_v, f"{path}.margin_v", min_val=0, max_val=2000)
        common.require_choice(self.pop_in_animation, f"{path}.pop_in_animation", POP_IN_ANIMATIONS)
        if not isinstance(cast("object", self.safe_zone), SafeZone):
            raise ContractValidationError("must be a SafeZone", f"{path}.safe_zone")
        self.safe_zone.validate(f"{path}.safe_zone")
        common.require_choice(self.case_mode, f"{path}.case_mode", CASE_MODES)
        common.require_int(self.max_chars_per_line, f"{path}.max_chars_per_line", min_val=10, max_val=120)
        common.require_int(self.max_lines, f"{path}.max_lines", min_val=1, max_val=4)
        common.require_bool(self.rounded_box_bg, f"{path}.rounded_box_bg")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "subtitle_style_preset") -> SubtitleStylePreset:
        defaults = cls()
        raw = check_mapping(data, path, tuple(asdict(defaults)))
        values: dict[str, Any] = {key: raw.get(key, default) for key, default in asdict(defaults).items()}
        values["safe_zone"] = SafeZone.from_dict(raw.get("safe_zone", {}), f"{path}.safe_zone")
        for key in ("outline", "shadow"):
            values[key] = json_number(values[key])
        value = cls(**values)
        value.validate(path)
        return value


@dataclass
class AudioConfig:
    vocal_isolation_enabled: bool = False
    model_name: str = "UVR-MDX-NET-Inst_HQ_3.onnx"
    hybrid_gating_enabled: bool = True
    gating_crossfade_ms: int = 80
    ducking_db: float = -12.0
    target_lufs: float = -14.0
    max_tts_speed: float = 1.35
    audio_mode: AudioMode = "original"
    bgm_volume: float = 0.35
    tts_enabled: bool = False
    diarization_enabled: bool = False
    auto_shorten_enabled: bool = True

    def validate(self, path: str = "audio_config") -> None:
        common.require_bool(self.vocal_isolation_enabled, f"{path}.vocal_isolation_enabled")
        name = common.require_str(self.model_name, f"{path}.model_name", allow_empty=False, max_len=200)
        if any(char in name for char in "/\\:"):
            raise ContractValidationError("must be a plain model file name", f"{path}.model_name")
        common.require_bool(self.hybrid_gating_enabled, f"{path}.hybrid_gating_enabled")
        common.require_int(self.gating_crossfade_ms, f"{path}.gating_crossfade_ms", min_val=0, max_val=2000)
        common.require_float(self.ducking_db, f"{path}.ducking_db", min_val=-60, max_val=0)
        common.require_float(self.target_lufs, f"{path}.target_lufs", min_val=-40, max_val=-5)
        common.require_float(self.max_tts_speed, f"{path}.max_tts_speed", min_val=1.0, max_val=2.0)
        common.require_choice(self.audio_mode, f"{path}.audio_mode", AUDIO_MODES)
        common.require_float(self.bgm_volume, f"{path}.bgm_volume", min_val=0, max_val=2)
        common.require_bool(self.tts_enabled, f"{path}.tts_enabled")
        common.require_bool(self.diarization_enabled, f"{path}.diarization_enabled")
        common.require_bool(self.auto_shorten_enabled, f"{path}.auto_shorten_enabled")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "audio_config") -> AudioConfig:
        defaults = asdict(cls())
        raw = check_mapping(data, path, tuple(defaults))
        values: dict[str, Any] = {key: raw.get(key, default) for key, default in defaults.items()}
        for key in ("ducking_db", "target_lufs", "max_tts_speed", "bgm_volume"):
            values[key] = json_number(values[key])
        value = cls(**values)
        value.validate(path)
        return value


@dataclass
class QcIssue:
    id: str
    severity: QcSeverity
    code: str
    message: str
    cue_id: str | None = None
    timestamp_ms: int | None = None
    auto_fixable: bool = False

    def validate(self, path: str = "qc_issue") -> None:
        common.require_id(self.id, f"{path}.id")
        common.require_choice(self.severity, f"{path}.severity", QC_SEVERITIES)
        common.require_id(self.code, f"{path}.code", max_len=64)
        common.require_str(self.message, f"{path}.message", max_len=1000, allow_newlines=True)
        common.optional_id(self.cue_id, f"{path}.cue_id")
        if self.timestamp_ms is not None:
            common.require_int(self.timestamp_ms, f"{path}.timestamp_ms", min_val=0, max_val=MAX_TIMELINE_MS)
        common.require_bool(self.auto_fixable, f"{path}.auto_fixable")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "qc_issue") -> QcIssue:
        raw = check_mapping(data, path, ("id", "severity", "code", "message", "cue_id", "timestamp_ms", "auto_fixable"))
        value = cls(
            id=required_field(raw, "id", path), severity=required_field(raw, "severity", path), code=required_field(raw, "code", path),
            message=required_field(raw, "message", path), cue_id=raw.get("cue_id"), timestamp_ms=raw.get("timestamp_ms"),
            auto_fixable=raw.get("auto_fixable", False),
        )
        value.validate(path)
        return value


@dataclass
class QcReport:
    score: float = 100.0
    passed: bool = True
    measured_lufs: float | None = None
    true_peak_dbtp: float | None = None
    issues: list[QcIssue] = field(default_factory=list[QcIssue])
    checked_at: str = ""

    def validate(self, path: str = "qc_report") -> None:
        common.require_float(self.score, f"{path}.score", min_val=0, max_val=100)
        common.require_bool(self.passed, f"{path}.passed")
        if self.measured_lufs is not None:
            common.require_float(self.measured_lufs, f"{path}.measured_lufs", min_val=-100, max_val=20)
        if self.true_peak_dbtp is not None:
            common.require_float(self.true_peak_dbtp, f"{path}.true_peak_dbtp", min_val=-100, max_val=20)
        common.require_str(self.checked_at, f"{path}.checked_at", max_len=64)
        for number, issue in enumerate(common.require_list(self.issues, f"{path}.issues", max_len=10_000)):
            if not isinstance(issue, QcIssue):
                raise ContractValidationError("must be a QcIssue", f"{path}.issues[{number}]")
            issue.validate(f"{path}.issues[{number}]")
        common.unique((issue.id for issue in self.issues), f"{path}.issues", "issue id")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "qc_report") -> QcReport:
        raw = check_mapping(data, path, ("score", "passed", "measured_lufs", "true_peak_dbtp", "issues", "checked_at"))
        issues = common.require_list(raw.get("issues", []), f"{path}.issues", max_len=10_000)
        lufs = raw.get("measured_lufs")
        peak = raw.get("true_peak_dbtp")
        value = cls(
            score=json_number(raw.get("score", 100.0)), passed=raw.get("passed", True),
            measured_lufs=None if lufs is None else json_number(lufs),
            true_peak_dbtp=None if peak is None else json_number(peak),
            issues=[QcIssue.from_dict(item, f"{path}.issues[{n}]") for n, item in enumerate(issues)],
            checked_at=raw.get("checked_at", ""),
        )
        value.validate(path)
        return value


@dataclass
class RenderState:
    status: RenderStatus = "idle"
    progress_pct: float = 0.0
    output_path: str = ""
    error: str = ""
    phase: str = ""
    task_id: str = ""
    encoder: str = ""

    def validate(self, path: str = "render_state") -> None:
        common.require_choice(self.status, f"{path}.status", RENDER_STATUSES)
        common.require_float(self.progress_pct, f"{path}.progress_pct", min_val=0, max_val=100)
        common.require_str(self.output_path, f"{path}.output_path", max_len=4096)
        common.require_str(self.error, f"{path}.error", max_len=4000, allow_newlines=True)
        common.require_str(self.phase, f"{path}.phase", max_len=100)
        common.require_str(self.task_id, f"{path}.task_id", max_len=128)
        common.require_str(self.encoder, f"{path}.encoder", max_len=64)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "render_state") -> RenderState:
        defaults = asdict(cls())
        raw = check_mapping(data, path, tuple(defaults))
        values: dict[str, Any] = {key: raw.get(key, default) for key, default in defaults.items()}
        values["progress_pct"] = json_number(values["progress_pct"])
        value = cls(**values)
        value.validate(path)
        return value


def _validate_zone_list(zones: object, path: str, kind: type[OcrZone | BlurZone]) -> None:
    items = common.require_list(zones, path, max_len=MAX_ZONES)
    for number, zone in enumerate(items):
        if not isinstance(zone, kind):
            raise ContractValidationError(f"must be a {kind.__name__}", f"{path}[{number}]")
        zone.validate(f"{path}[{number}]")
    common.unique((zone.id for zone in items), path, "zone id")


def validate_ocr_zones(zones: object, path: str = "ocr_zones") -> None:
    _validate_zone_list(zones, path, OcrZone)


def validate_blur_zones(zones: object, path: str = "blur_zones") -> None:
    _validate_zone_list(zones, path, BlurZone)


def ocr_zones_from_list(data: object, path: str = "ocr_zones") -> list[OcrZone]:
    return [OcrZone.from_dict(item, f"{path}[{n}]") for n, item in enumerate(common.require_list(data, path, max_len=MAX_ZONES))]


def blur_zones_from_list(data: object, path: str = "blur_zones") -> list[BlurZone]:
    return [BlurZone.from_dict(item, f"{path}[{n}]") for n, item in enumerate(common.require_list(data, path, max_len=MAX_ZONES))]


_PROJECT_KEYS = (
    "project_id", "version", "series_profile_id", "episode_number", "source_video_path", "video_meta", "ocr_zones",
    "blur_zones", "cues", "voice_cast", "subtitle_style_preset", "audio_config", "qc_report", "render_state",
    "project_name", "source_url", "legacy_v3_manifest_path", "created_at", "updated_at",
)


@dataclass
class ProjectV4:
    project_id: str
    version: str = SCHEMA_VERSION
    series_profile_id: str | None = None
    episode_number: int | None = None
    source_video_path: str = ""
    video_meta: VideoMeta = field(default_factory=VideoMeta)
    ocr_zones: list[OcrZone] = field(default_factory=list[OcrZone])
    blur_zones: list[BlurZone] = field(default_factory=list[BlurZone])
    cues: list[CueV4] = field(default_factory=list[CueV4])
    voice_cast: dict[str, VoiceCastEntry] = field(default_factory=dict[str, VoiceCastEntry])
    subtitle_style_preset: SubtitleStylePreset = field(default_factory=SubtitleStylePreset)
    audio_config: AudioConfig = field(default_factory=AudioConfig)
    qc_report: QcReport = field(default_factory=QcReport)
    render_state: RenderState = field(default_factory=RenderState)
    project_name: str = ""
    source_url: str = ""
    legacy_v3_manifest_path: str = ""
    created_at: str = ""
    updated_at: str = ""

    def validate(self) -> None:
        common.require_id(self.project_id, "project_id")
        if self.version != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        common.optional_id(self.series_profile_id, "series_profile_id")
        if self.episode_number is not None:
            common.require_int(self.episode_number, "episode_number", min_val=0, max_val=100_000)
        common.require_str(self.source_video_path, "source_video_path", max_len=4096)
        self.video_meta.validate("video_meta")
        validate_ocr_zones(self.ocr_zones, "ocr_zones")
        validate_blur_zones(self.blur_zones, "blur_zones")
        cues = common.require_list(self.cues, "cues", max_len=MAX_CUES)
        for number, cue in enumerate(cues):
            if not isinstance(cue, CueV4):
                raise ContractValidationError("must be a CueV4", f"cues[{number}]")
            cue.validate(f"cues[{number}]")
        common.unique((cue.id for cue in self.cues), "cues", "cue id")
        common.unique((cue.index for cue in self.cues), "cues", "cue index")
        validate_voice_cast(self.voice_cast, "voice_cast")
        self.subtitle_style_preset.validate("subtitle_style_preset")
        self.audio_config.validate("audio_config")
        self.qc_report.validate("qc_report")
        self.render_state.validate("render_state")
        common.require_str(self.project_name, "project_name", max_len=200)
        common.require_str(self.source_url, "source_url", max_len=4096)
        common.require_str(self.legacy_v3_manifest_path, "legacy_v3_manifest_path", max_len=4096)
        common.require_str(self.created_at, "created_at", max_len=64)
        common.require_str(self.updated_at, "updated_at", max_len=64)

    def find_cue(self, cue_id: str) -> CueV4 | None:
        return next((cue for cue in self.cues if cue.id == cue_id), None)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> ProjectV4:
        raw = check_mapping(data, "project", _PROJECT_KEYS)
        if raw.get("version") != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        cues = common.require_list(raw.get("cues", []), "cues", max_len=MAX_CUES)
        value = cls(
            project_id=required_field(raw, "project_id", "project"), version=SCHEMA_VERSION,
            series_profile_id=raw.get("series_profile_id"), episode_number=raw.get("episode_number"),
            source_video_path=raw.get("source_video_path", ""),
            video_meta=VideoMeta.from_dict(raw.get("video_meta", {}), "video_meta"),
            ocr_zones=ocr_zones_from_list(raw.get("ocr_zones", []), "ocr_zones"),
            blur_zones=blur_zones_from_list(raw.get("blur_zones", []), "blur_zones"),
            cues=[CueV4.from_dict(item, f"cues[{n}]") for n, item in enumerate(cues)],
            voice_cast=voice_cast_from_dict(raw.get("voice_cast", {}), "voice_cast"),
            subtitle_style_preset=SubtitleStylePreset.from_dict(raw.get("subtitle_style_preset", {})),
            audio_config=AudioConfig.from_dict(raw.get("audio_config", {})),
            qc_report=QcReport.from_dict(raw.get("qc_report", {})),
            render_state=RenderState.from_dict(raw.get("render_state", {})),
            project_name=raw.get("project_name", ""), source_url=raw.get("source_url", ""),
            legacy_v3_manifest_path=raw.get("legacy_v3_manifest_path", ""),
            created_at=raw.get("created_at", ""), updated_at=raw.get("updated_at", ""),
        )
        value.validate()
        return value

    def to_json(self) -> str:
        self.validate()
        return common.dump_json_strict(self.to_dict())

    @classmethod
    def from_json(cls, text: str) -> ProjectV4:
        return cls.from_dict(common.parse_json_strict(text, field="project.vss.json"))

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> ProjectV4:
        return cls.from_dict(common.read_json_file(path))

    def save(self, path: str | os.PathLike[str]) -> str:
        self.validate()
        return str(common.write_json_file_atomic(path, self.to_dict()))
