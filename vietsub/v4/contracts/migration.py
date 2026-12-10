"""``migrate_v3_to_v4``: lossless-as-possible upgrade of v3.3.0 data to the v4 contracts.

Nothing here writes to or changes v3 files: the functions read dictionaries (or, for the
``*_dir`` helper, read files) and return validated v4 objects. Feeding an already-v4
project is a no-op, so the migration is safe to run twice.
"""
from __future__ import annotations

import bisect
import glob
import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from vietsub.core import srt_utils
from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import SCHEMA_VERSION, ContractValidationError
from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    CueV4,
    OcrZone,
    ProjectV4,
    QcReport,
    RenderState,
    SubtitleStylePreset,
    VideoMeta,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import SeriesProfileV4, glossary_from_mapping_entries
from vietsub.v4.contracts.style_preset import StylePresetFileV4

V3_MANIFEST_SCHEMA = 1
_POSITION_TO_ALIGNMENT = {"bottom": 2, "top": 8, "crop": 5}
_ANIMATION_TO_POP_IN = {"static": "none", "karaoke_highlight": "karaoke_highlight", "word_pop": "word_pop"}
_RENDER_STATUS = {"not_started": "idle", "queued": "queued", "running": "running", "success": "success",
                  "error": "error", "cancelled": "cancelled"}
_MAX_SRT_BYTES = 8 * 1024 * 1024
_ID_UNSAFE = re.compile(r"[^A-Za-z0-9_.:-]+")


def _iso(value: object) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return datetime.fromtimestamp(float(value), tz=UTC).isoformat(timespec="seconds")
    return value if isinstance(value, str) and len(value) <= 64 else ""


def _mapping_or_empty(value: object, path: str) -> Mapping[str, Any]:
    return {} if value is None else common.require_mapping(value, path)


def _crop_box(value: object, path: str) -> tuple[float, float, float, float] | None:
    """A v3 crop in either spelling (``x,y,width,height`` or ``crop_x,...``), or None."""
    if value is None:
        return None
    raw = common.require_mapping(value, path)
    keys = ("x", "y", "width", "height") if all(key in raw for key in ("x", "y", "width", "height")) \
        else ("crop_x", "crop_y", "crop_width", "crop_height")
    numbers = [common.require_float(raw.get(key), f"{path}.{key}") for key in keys]
    common.require_normalized_box(numbers[0], numbers[1], numbers[2], numbers[3], path)
    return numbers[0], numbers[1], numbers[2], numbers[3]


def _resolution(value: object) -> tuple[int, int] | None:
    width: object
    height: object
    if isinstance(value, (list, tuple)):
        pair = cast("Sequence[object]", value)
        if len(pair) != 2:
            return None
        width, height = pair[0], pair[1]
    elif isinstance(value, Mapping):
        mapping = cast("Mapping[str, object]", value)
        width, height = mapping.get("width"), mapping.get("height")
    else:
        return None
    if type(width) is int and type(height) is int and width > 0 and height > 0:
        return width, height
    return None


def _ocr_zones(box: tuple[float, float, float, float] | None, lang: str) -> list[OcrZone]:
    if box is None:
        return []
    return [OcrZone(id="ocr_legacy_main", x=box[0], y=box[1], w=box[2], h=box[3], label="Migrated from v3",
                    lang=lang)]


def _blur_zones(options: Mapping[str, Any], box: tuple[float, float, float, float] | None) -> list[BlurZone]:
    mode = options.get("mask_mode", "boxblur")
    if box is None or mode == "none":
        return []
    zone = BlurZone(id="blur_legacy_main", x=box[0], y=box[1], w=box[2], h=box[3], label="Migrated from v3")
    zone.mask_type = mode if mode in ("boxblur", "delogo", "solid_bar") else "boxblur"
    if "padding_px" in options:
        zone.padding_px = options["padding_px"]
    if "blur_strength" in options:
        zone.blur_sigma = float(options["blur_strength"]) if type(options["blur_strength"]) in (int, float) \
            else options["blur_strength"]
    if "solid_color" in options:
        zone.solid_color = options["solid_color"]
    if "solid_opacity" in options:
        zone.solid_opacity = options["solid_opacity"]
    zone.validate("blur_zone")
    return [zone]


def _style(options: Mapping[str, Any], preset_id: str, name: str) -> SubtitleStylePreset:
    primary = options.get("text_color", options.get("primary_color"))
    mapped: dict[str, Any] = {
        "font": options.get("font"), "primary_color": primary,
        "outline_color": options.get("outline_color", options.get("back_color")),
        "back_color": options.get("back_color"), "shadow_color": options.get("back_color"),
        "highlight_color": options.get("subtitle_highlight_color"),
        "secondary_color": options.get("subtitle_highlight_color"),
        "outline": options.get("outline", options.get("outline_width")), "shadow": options.get("shadow"),
        "border_style": options.get("border_style"), "case_mode": options.get("case_mode"),
    }
    size = options.get("font_size")
    if isinstance(size, (int, float)) and not isinstance(size, bool):
        mapped["size"] = round(float(size))
    animation = options.get("subtitle_animation")
    if animation is not None:
        mapped["pop_in_animation"] = _ANIMATION_TO_POP_IN.get(animation, animation)
    position = options.get("subtitle_position")
    if position is not None:
        mapped["alignment"] = _POSITION_TO_ALIGNMENT.get(position, 2)
    style = SubtitleStylePreset(preset_id=preset_id, name=name)
    for key, value in mapped.items():
        if value is not None:
            setattr(style, key, value)
    style.validate("subtitle_style_preset")
    return style


def _audio(options: Mapping[str, Any]) -> AudioConfig:
    config = AudioConfig()
    mode = options.get("audio_mode")
    if mode is not None:
        config.audio_mode = mode
        config.vocal_isolation_enabled = mode == "instrumental"
    if "bgm_volume" in options:
        config.bgm_volume = options["bgm_volume"]
    if "tts_enabled" in options:
        config.tts_enabled = options["tts_enabled"]
    if options.get("ducking_enabled") is False:
        config.ducking_db = 0.0
    config.validate("audio_config")
    return config


def _voice_cast(options: Mapping[str, Any]) -> dict[str, VoiceCastEntry]:
    voice = options.get("tts_voice")
    if not isinstance(voice, str) or not voice.strip():
        return {}
    pitch = options.get("pitch_semitones", options.get("tts_pitch", 0.0))
    entry = VoiceCastEntry(voice_id=voice, provider=options.get("tts_provider", "capcut_internal"),
                           pitch=pitch if type(pitch) in (int, float) else 0.0,
                           rate=options.get("tts_speed", 1.0))
    entry.validate("voice_cast[DEFAULT]")
    return {"DEFAULT": entry}


def _render_state(payload: Mapping[str, Any], assets: Mapping[str, Any]) -> RenderState:
    stages = _mapping_or_empty(payload.get("stages"), "stages")
    editor = _mapping_or_empty(stages.get("editor"), "stages.editor")
    status = _RENDER_STATUS.get(str(editor.get("status", "not_started")), "idle")
    percent = editor.get("percent")
    state = RenderState()
    state.status = status  # type: ignore[assignment]
    if status == "success":
        state.progress_pct = 100.0
    elif isinstance(percent, (int, float)) and not isinstance(percent, bool):
        state.progress_pct = float(percent)
    else:
        state.progress_pct = 0.0
    state.output_path = str(editor.get("output_path") or assets.get("edited_video") or "")
    state.error = str(editor.get("error") or "")
    state.phase = str(editor.get("action") or "")
    state.task_id = str(editor.get("task_id") or "")
    state.validate("render_state")
    return state


def _text_of(cue: Mapping[str, Any], *names: str) -> str:
    for name in names:
        value = cue.get(name)
        if isinstance(value, str):
            return value
    return ""


def _overlap_text(start: int, end: int, raw: Sequence[Mapping[str, Any]], starts: list[int],
                  prefix_end: list[int]) -> str:
    """The raw cue that overlaps ``[start, end)`` the most ('' when none does)."""
    best_text, best = "", 0
    for position in range(bisect.bisect_right(prefix_end, start), len(raw)):
        if starts[position] >= end:
            break
        cue = raw[position]
        overlap = min(end, int(cue["end_ms"])) - max(start, int(cue["start_ms"]))
        if overlap > best:
            best, best_text = overlap, _text_of(cue, "text", "raw_text")
    return best_text


def _build_cues(raw_cues: Sequence[Mapping[str, Any]] | None,
                translated: Sequence[Mapping[str, Any]] | None) -> list[CueV4]:
    in_order = list(raw_cues or ())
    raw = sorted(in_order, key=lambda cue: (int(cue["start_ms"]), int(cue["end_ms"])))
    starts = [int(cue["start_ms"]) for cue in raw]
    prefix_end: list[int] = []
    for cue in raw:
        prefix_end.append(max(prefix_end[-1] if prefix_end else 0, int(cue["end_ms"])))
    source = translated if translated is not None else raw
    same_length = translated is not None and len(translated) == len(in_order)
    cues: list[CueV4] = []
    for number, item in enumerate(source):
        raw_index = item.get("index")
        index = raw_index if isinstance(raw_index, int) and not isinstance(raw_index, bool) else number + 1
        start, end = item.get("start_ms"), item.get("end_ms")
        if type(start) is not int or type(end) is not int:
            raise ContractValidationError("cue needs integer start_ms and end_ms", f"cues[{number}]")
        text = _text_of(item, "text", "translated_text")
        if translated is None:
            raw_text, vi_text = text, ""
        else:
            raw_text = _overlap_text(start, end, raw, starts, prefix_end)
            if not raw_text and same_length:
                raw_text = _text_of(in_order[number], "text", "raw_text")
            vi_text = text
        lines = [line.strip() for line in vi_text.splitlines() if line.strip()][:8]
        cue = CueV4(id=f"cue_{index:04d}", index=index, start_ms=start, end_ms=end, raw_text=raw_text,
                    translated_text=vi_text, formatted_lines=lines)
        cue.validate(f"cues[{number}]")
        cues.append(cue)
    return cues


def _project_id(payload: Mapping[str, Any]) -> str:
    existing = payload.get("project_id")
    if isinstance(existing, str) and existing:
        return common.require_id(_ID_UNSAFE.sub("_", existing).strip("_.:-") or "project", "project_id")
    seed = f"{payload.get('project_name', '')}|{payload.get('video', '')}"
    return "legacy_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _video_meta(payload: Mapping[str, Any], override: Mapping[str, Any] | None) -> VideoMeta:
    if override is not None:
        return VideoMeta.from_dict(override, "video_meta")
    size = _resolution(payload.get("source_resolution", payload.get("video_resolution")))
    return VideoMeta(width=size[0], height=size[1]) if size else VideoMeta()


def _apply_overrides(project: ProjectV4, series_profile_id: str | None, episode_number: int | None,
                     manifest_path: str) -> ProjectV4:
    if series_profile_id is not None:
        project.series_profile_id = series_profile_id
    if episode_number is not None:
        project.episode_number = episode_number
    if manifest_path:
        project.legacy_v3_manifest_path = manifest_path
    project.validate()
    return project


def migrate_v3_to_v4(v3_payload: Mapping[str, Any], *, raw_cues: Sequence[Mapping[str, Any]] | None = None,
                     translated_cues: Sequence[Mapping[str, Any]] | None = None,
                     video_meta: Mapping[str, Any] | None = None, series_profile_id: str | None = None,
                     episode_number: int | None = None, legacy_manifest_path: str = "") -> ProjectV4:
    """Upgrade a v3 ``<stem>.project.json`` (or a v2 ``project.json``) to a ``ProjectV4``.

    ``raw_cues`` / ``translated_cues`` are the parsed ``.raw.srt`` / ``.vi.srt`` cues
    (``index, start_ms, end_ms, text``). An already-v4 payload is returned unchanged
    (plus any explicit overrides), which makes the call idempotent.
    """
    payload = common.require_mapping(v3_payload, "project")
    if payload.get("version") is not None:
        return _apply_overrides(ProjectV4.from_dict(payload), series_profile_id, episode_number, legacy_manifest_path)
    schema = payload.get("schema_version")
    if schema is not None and schema != V3_MANIFEST_SCHEMA:
        raise ContractValidationError(f"unsupported manifest schema_version {schema!r}", "schema_version")
    assets = _mapping_or_empty(payload.get("assets"), "assets")
    source = _mapping_or_empty(payload.get("source"), "source")
    options = _mapping_or_empty(payload.get("editor_options"), "editor_options")
    crop = _crop_box(options.get("crop_box") or payload.get("crop_box") or payload.get("crop_coords"), "crop_box")
    lang = payload.get("ocr_lang") if payload.get("ocr_lang") in common.OCR_LANGS else "ch"
    stamp = _iso(payload.get("updated_at"))
    project = ProjectV4(
        project_id=_project_id(payload), series_profile_id=series_profile_id, episode_number=episode_number,
        source_video_path=str(assets.get("video") or assets.get("source_video") or payload.get("video") or ""),
        video_meta=_video_meta(payload, video_meta), ocr_zones=_ocr_zones(crop, str(lang)),
        blur_zones=_blur_zones(options, crop), cues=_build_cues(raw_cues, translated_cues),
        voice_cast=_voice_cast(options), subtitle_style_preset=_style(options, "v3_migrated", "Migrated from v3"),
        audio_config=_audio(options), qc_report=QcReport(), render_state=_render_state(payload, assets),
        project_name=str(payload.get("project_name") or ""), source_url=str(source.get("url") or payload.get("source_url") or ""),
        legacy_v3_manifest_path=legacy_manifest_path, created_at=stamp, updated_at=stamp,
    )
    project.validate()
    return project


def _read_srt_cues(path: str) -> list[Mapping[str, Any]]:
    common.refuse_links(path)
    with open(path, "rb") as handle:
        data = handle.read(_MAX_SRT_BYTES + 1)
    if len(data) > _MAX_SRT_BYTES:
        raise ContractValidationError("SRT is larger than 8 MiB", path)
    try:
        parser: Any = cast("Any", srt_utils).parse_cues
        parsed: list[Mapping[str, Any]] = list(parser(data.decode("utf-8-sig")))
    except (UnicodeDecodeError, ValueError) as error:
        raise ContractValidationError(f"unreadable SRT ({error})", path) from None
    return parsed


def _find_manifest(directory: str) -> str:
    candidates = sorted(glob.glob(os.path.join(glob.escape(directory), "*.project.json")))
    legacy = os.path.join(directory, "project.json")
    if candidates:
        return candidates[0]
    if os.path.isfile(legacy):
        return legacy
    raise ContractValidationError("no *.project.json or project.json found", directory)


def _srt_candidates(directory: str, stem: str, asset: object, suffix: str) -> list[str]:
    paths: list[str] = []
    if isinstance(asset, str) and asset:
        paths.append(asset if os.path.isabs(asset) else os.path.join(directory, asset))
    paths.append(os.path.join(directory, f"{stem}.{suffix}.srt"))
    return paths


def _first_srt(candidates: list[str]) -> list[Mapping[str, Any]] | None:
    for path in candidates:
        if os.path.isfile(path):
            return _read_srt_cues(path)
    return None


def migrate_v3_project_dir(project_dir: str | Path, *, manifest_path: str | Path | None = None) -> ProjectV4:
    """Read-only upgrade of a v3 project folder (manifest plus ``.raw.srt`` and ``.vi.srt``)."""
    directory = os.path.abspath(project_dir)
    common.refuse_links(directory)
    manifest = os.path.abspath(manifest_path) if manifest_path else _find_manifest(directory)
    payload = common.read_json_file(manifest)
    name = os.path.basename(manifest)
    stem = name[: -len(".project.json")] if name.endswith(".project.json") else str(payload.get("project_name") or "project")
    assets = _mapping_or_empty(payload.get("assets"), "assets")
    raw = _first_srt(_srt_candidates(directory, stem, assets.get("raw_srt"), "raw"))
    translated = _first_srt(_srt_candidates(directory, stem, assets.get("translated_srt"), "vi"))
    return migrate_v3_to_v4(payload, raw_cues=raw, translated_cues=translated, legacy_manifest_path=manifest)


def migrate_v3_channel_preset_to_series_profile(v3_preset: Mapping[str, Any], *,
                                                v3_glossary: Mapping[str, Any] | None = None) -> SeriesProfileV4:
    """A v3 ``channel_presets.json`` entry (plus its ``glossaries.json`` profile) as a series profile."""
    preset = common.require_mapping(v3_preset, "preset")
    options = _mapping_or_empty(preset.get("editor_options"), "editor_options")
    crop = _crop_box(options.get("crop_box"), "crop_box")
    glossary = _mapping_or_empty(v3_glossary, "glossary")
    stamp = _iso(preset.get("updated_at"))
    profile = SeriesProfileV4(
        profile_id=common.require_id(preset.get("id"), "preset.id"),
        series_name=common.require_str(preset.get("name"), "preset.name", allow_empty=False, max_len=200),
        ocr_zones=_ocr_zones(crop, "ch"), blur_zones=_blur_zones(options, crop),
        subtitle_style_preset=_style(options, "v3_migrated", "Migrated from v3"),
        glossary=glossary_from_mapping_entries(glossary.get("entries", [])), voice_cast=_voice_cast(options),
        audio_config=_audio(options), style_note=str(glossary.get("style_note") or ""),
        created_at=stamp, updated_at=stamp,
    )
    profile.validate()
    return profile


def migrate_v3_editor_options_to_style_preset(v3_options: Mapping[str, Any], *, name: str = "Migrated v3 Style",
                                              preset_id: str = "v3_migrated") -> StylePresetFileV4:
    """v3 Auto Edit options as a shareable ``style_preset.json``."""
    options = common.require_mapping(v3_options, "editor_options")
    crop = _crop_box(options.get("crop_box"), "crop_box")
    preset = StylePresetFileV4(preset_id=preset_id, name=name, style=_style(options, preset_id, name),
                               blur_zone_template=_blur_zones(options, crop))
    preset.validate()
    return preset


__all__ = [
    "SCHEMA_VERSION", "migrate_v3_channel_preset_to_series_profile", "migrate_v3_editor_options_to_style_preset",
    "migrate_v3_project_dir", "migrate_v3_to_v4",
]
