"""``series_profile.json``: everything a series keeps between episodes (schema 4.0)."""
from __future__ import annotations

import os
import re
import string
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import SCHEMA_VERSION, ContractValidationError
from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    OcrZone,
    SubtitleStylePreset,
    VoiceCastEntry,
    blur_zones_from_list,
    check_mapping,
    ocr_zones_from_list,
    required_field,
    validate_blur_zones,
    validate_ocr_zones,
    validate_voice_cast,
    voice_cast_from_dict,
)

DEFAULT_OUTPUT_NAME_TEMPLATE = "{series}_Tap{ep}_{title}.mp4"
MAX_EPISODE_SUMMARIES = 10
Gender = Literal["male", "female", "unknown"]
GENDERS: tuple[str, ...] = ("male", "female", "unknown")
_TEMPLATE_FIELDS = frozenset({"series", "ep", "title", "date", "preset"})
_VIDEO_SUFFIXES = (".mp4", ".mkv", ".mov")
_WINDOWS_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)),
                               *(f"LPT{n}" for n in range(1, 10))})


@dataclass
class GlossaryTerm:
    source: str
    target: str
    note: str = ""
    category: str = "term"

    def validate(self, path: str = "glossary_term") -> None:
        common.require_str(self.source, f"{path}.source", allow_empty=False, max_len=120)
        common.require_str(self.target, f"{path}.target", allow_empty=False, max_len=120)
        common.require_str(self.note, f"{path}.note", max_len=240)
        common.require_id(self.category, f"{path}.category", max_len=40)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "glossary_term") -> GlossaryTerm:
        raw = check_mapping(data, path, ("source", "target", "note", "category"))
        value = cls(source=required_field(raw, "source", path), target=required_field(raw, "target", path),
                    note=raw.get("note", ""), category=raw.get("category", "term"))
        value.validate(path)
        return value


@dataclass
class CharacterProfile:
    character_id: str
    name: str
    aliases: list[str] = field(default_factory=list[str])
    gender: Gender = "unknown"
    speaker_id: str | None = None
    role_note: str = ""

    def validate(self, path: str = "character") -> None:
        common.require_id(self.character_id, f"{path}.character_id")
        common.require_str(self.name, f"{path}.name", allow_empty=False, max_len=128)
        common.string_list(self.aliases, f"{path}.aliases", max_len=50, item_max=128)
        common.require_choice(self.gender, f"{path}.gender", GENDERS)
        common.optional_id(self.speaker_id, f"{path}.speaker_id")
        common.require_str(self.role_note, f"{path}.role_note", max_len=500, allow_newlines=True)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "character") -> CharacterProfile:
        raw = check_mapping(data, path, ("character_id", "name", "aliases", "gender", "speaker_id", "role_note"))
        value = cls(character_id=required_field(raw, "character_id", path), name=required_field(raw, "name", path),
                    aliases=list(common.require_list(raw.get("aliases", []), f"{path}.aliases")),
                    gender=raw.get("gender", "unknown"), speaker_id=raw.get("speaker_id"),
                    role_note=raw.get("role_note", ""))
        value.validate(path)
        return value


@dataclass
class PronounRule:
    """How ``speaker`` refers to themselves and addresses ``listener`` (e.g. A calls B "huynh")."""

    speaker: str
    listener: str
    self_pronoun: str
    address_pronoun: str
    tone_note: str = ""

    def validate(self, path: str = "pronoun_rule") -> None:
        for name in ("speaker", "listener", "self_pronoun", "address_pronoun"):
            common.require_str(getattr(self, name), f"{path}.{name}", allow_empty=False, max_len=64)
        common.require_str(self.tone_note, f"{path}.tone_note", max_len=240)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "pronoun_rule") -> PronounRule:
        raw = check_mapping(data, path, ("speaker", "listener", "self_pronoun", "address_pronoun", "tone_note"))
        value = cls(speaker=required_field(raw, "speaker", path), listener=required_field(raw, "listener", path),
                    self_pronoun=required_field(raw, "self_pronoun", path),
                    address_pronoun=required_field(raw, "address_pronoun", path), tone_note=raw.get("tone_note", ""))
        value.validate(path)
        return value


@dataclass
class EpisodeSummary:
    episode_number: int
    title: str
    summary: str
    key_events: list[str] = field(default_factory=list[str])
    updated_at: str = ""

    def validate(self, path: str = "episode_summary") -> None:
        common.require_int(self.episode_number, f"{path}.episode_number", min_val=0, max_val=100_000)
        common.require_str(self.title, f"{path}.title", max_len=200)
        common.require_str(self.summary, f"{path}.summary", max_len=4000, allow_newlines=True)
        common.string_list(self.key_events, f"{path}.key_events", max_len=50, item_max=400)
        common.require_str(self.updated_at, f"{path}.updated_at", max_len=64)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "episode_summary") -> EpisodeSummary:
        raw = check_mapping(data, path, ("episode_number", "title", "summary", "key_events", "updated_at"))
        value = cls(episode_number=required_field(raw, "episode_number", path), title=raw.get("title", ""),
                    summary=required_field(raw, "summary", path),
                    key_events=list(common.require_list(raw.get("key_events", []), f"{path}.key_events")),
                    updated_at=raw.get("updated_at", ""))
        value.validate(path)
        return value


@dataclass
class ContinuityMemory:
    characters: list[CharacterProfile] = field(default_factory=list[CharacterProfile])
    pronoun_matrix: list[PronounRule] = field(default_factory=list[PronounRule])
    episode_summaries: list[EpisodeSummary] = field(default_factory=list[EpisodeSummary])

    def validate(self, path: str = "continuity_memory") -> None:
        for number, person in enumerate(common.require_list(self.characters, f"{path}.characters", max_len=500)):
            if not isinstance(person, CharacterProfile):
                raise ContractValidationError("must be a CharacterProfile", f"{path}.characters[{number}]")
            person.validate(f"{path}.characters[{number}]")
        common.unique((person.character_id for person in self.characters), f"{path}.characters", "character id")
        for number, rule in enumerate(common.require_list(self.pronoun_matrix, f"{path}.pronoun_matrix", max_len=5000)):
            if not isinstance(rule, PronounRule):
                raise ContractValidationError("must be a PronounRule", f"{path}.pronoun_matrix[{number}]")
            rule.validate(f"{path}.pronoun_matrix[{number}]")
        items = common.require_list(self.episode_summaries, f"{path}.episode_summaries", max_len=MAX_EPISODE_SUMMARIES)
        for number, summary in enumerate(items):
            if not isinstance(summary, EpisodeSummary):
                raise ContractValidationError("must be an EpisodeSummary", f"{path}.episode_summaries[{number}]")
            summary.validate(f"{path}.episode_summaries[{number}]")
        common.unique((summary.episode_number for summary in self.episode_summaries),
                      f"{path}.episode_summaries", "episode number")

    def record_episode_summary(self, summary: EpisodeSummary) -> ContinuityMemory:
        """A copy with ``summary`` added or replaced; only the latest 10 episodes are kept."""
        summary.validate()
        kept = [item for item in self.episode_summaries if item.episode_number != summary.episode_number]
        kept.append(summary)
        kept.sort(key=lambda item: item.episode_number)
        return ContinuityMemory(characters=list(self.characters), pronoun_matrix=list(self.pronoun_matrix),
                                episode_summaries=kept[-MAX_EPISODE_SUMMARIES:])

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object, path: str = "continuity_memory") -> ContinuityMemory:
        raw = check_mapping(data, path, ("characters", "pronoun_matrix", "episode_summaries"))
        chars = common.require_list(raw.get("characters", []), f"{path}.characters", max_len=500)
        rules = common.require_list(raw.get("pronoun_matrix", []), f"{path}.pronoun_matrix", max_len=5000)
        eps = common.require_list(raw.get("episode_summaries", []), f"{path}.episode_summaries",
                                  max_len=MAX_EPISODE_SUMMARIES)
        value = cls(
            characters=[CharacterProfile.from_dict(item, f"{path}.characters[{n}]") for n, item in enumerate(chars)],
            pronoun_matrix=[PronounRule.from_dict(item, f"{path}.pronoun_matrix[{n}]") for n, item in enumerate(rules)],
            episode_summaries=[EpisodeSummary.from_dict(item, f"{path}.episode_summaries[{n}]")
                               for n, item in enumerate(eps)],
        )
        value.validate(path)
        return value


def validate_output_template(template: object, path: str = "output_name_template") -> str:
    text = common.require_str(template, path, allow_empty=False, max_len=200)
    if any(char in text for char in '/\\:*?"<>|'):
        raise ContractValidationError("must be a file name, not a path", path)
    try:
        names = {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}
    except ValueError as error:
        raise ContractValidationError(f"invalid template ({error})", path) from None
    if not names <= _TEMPLATE_FIELDS:
        raise ContractValidationError("only {series}, {ep}, {title}, {date} and {preset} are allowed", path)
    if not text.lower().endswith(_VIDEO_SUFFIXES):
        raise ContractValidationError("must end with .mp4, .mkv or .mov", path)
    return text


def sanitize_filename_part(text: str, *, limit: int = 80) -> str:
    cleaned = _WINDOWS_FORBIDDEN.sub("_", text).strip(" .")
    cleaned = re.sub(r"\s+", " ", cleaned)[:limit].rstrip(" .")
    return cleaned or "untitled"


_SERIES_KEYS = (
    "profile_id", "series_name", "version", "output_name_template", "ocr_zones", "blur_zones",
    "subtitle_style_preset", "glossary", "voice_cast", "audio_config", "continuity_memory", "style_note",
    "created_at", "updated_at",
)


@dataclass
class SeriesProfileV4:
    profile_id: str
    series_name: str
    version: str = SCHEMA_VERSION
    output_name_template: str = DEFAULT_OUTPUT_NAME_TEMPLATE
    ocr_zones: list[OcrZone] = field(default_factory=list[OcrZone])
    blur_zones: list[BlurZone] = field(default_factory=list[BlurZone])
    subtitle_style_preset: SubtitleStylePreset = field(default_factory=SubtitleStylePreset)
    glossary: list[GlossaryTerm] = field(default_factory=list[GlossaryTerm])
    voice_cast: dict[str, VoiceCastEntry] = field(default_factory=dict[str, VoiceCastEntry])
    audio_config: AudioConfig = field(default_factory=AudioConfig)
    continuity_memory: ContinuityMemory = field(default_factory=ContinuityMemory)
    style_note: str = ""
    created_at: str = ""
    updated_at: str = ""

    def validate(self) -> None:
        common.require_id(self.profile_id, "profile_id")
        common.require_str(self.series_name, "series_name", allow_empty=False, max_len=200)
        if self.version != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        validate_output_template(self.output_name_template)
        validate_ocr_zones(self.ocr_zones, "ocr_zones")
        validate_blur_zones(self.blur_zones, "blur_zones")
        self.subtitle_style_preset.validate("subtitle_style_preset")
        for number, term in enumerate(common.require_list(self.glossary, "glossary", max_len=2000)):
            if not isinstance(term, GlossaryTerm):
                raise ContractValidationError("must be a GlossaryTerm", f"glossary[{number}]")
            term.validate(f"glossary[{number}]")
        common.unique((term.source.casefold() for term in self.glossary), "glossary", "source term")
        validate_voice_cast(self.voice_cast, "voice_cast")
        self.audio_config.validate("audio_config")
        self.continuity_memory.validate("continuity_memory")
        common.require_str(self.style_note, "style_note", max_len=1000, allow_newlines=True)
        common.require_str(self.created_at, "created_at", max_len=64)
        common.require_str(self.updated_at, "updated_at", max_len=64)

    def render_output_filename(
        self,
        episode_number: int | None,
        title: str,
        *,
        date: str = "",
        preset: str = "",
    ) -> str:
        """The output file name for one episode, safe on Windows."""
        template = validate_output_template(self.output_name_template)
        suffix = template[template.rfind("."):]
        resolved_date = date.strip() if date.strip() else time.strftime("%Y%m%d")
        resolved_preset = preset.strip() if preset.strip() else self.subtitle_style_preset.preset_id
        stem = template[: -len(suffix)].format(
            series=sanitize_filename_part(self.series_name, limit=60),
            ep="" if episode_number is None else str(episode_number),
            title=sanitize_filename_part(title, limit=80),
            date=sanitize_filename_part(resolved_date, limit=24),
            preset=sanitize_filename_part(resolved_preset, limit=40),
        )
        stem = sanitize_filename_part(stem, limit=150)
        if stem.split(".")[0].upper() in _WINDOWS_RESERVED:
            stem = f"_{stem}"
        return stem + suffix

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> SeriesProfileV4:
        raw = check_mapping(data, "series_profile", _SERIES_KEYS)
        if raw.get("version") != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        terms = common.require_list(raw.get("glossary", []), "glossary", max_len=2000)
        value = cls(
            profile_id=required_field(raw, "profile_id", "series_profile"),
            series_name=required_field(raw, "series_name", "series_profile"), version=SCHEMA_VERSION,
            output_name_template=raw.get("output_name_template", DEFAULT_OUTPUT_NAME_TEMPLATE),
            ocr_zones=ocr_zones_from_list(raw.get("ocr_zones", []), "ocr_zones"),
            blur_zones=blur_zones_from_list(raw.get("blur_zones", []), "blur_zones"),
            subtitle_style_preset=SubtitleStylePreset.from_dict(raw.get("subtitle_style_preset", {})),
            glossary=[GlossaryTerm.from_dict(item, f"glossary[{n}]") for n, item in enumerate(terms)],
            voice_cast=voice_cast_from_dict(raw.get("voice_cast", {}), "voice_cast"),
            audio_config=AudioConfig.from_dict(raw.get("audio_config", {})),
            continuity_memory=ContinuityMemory.from_dict(raw.get("continuity_memory", {})),
            style_note=raw.get("style_note", ""), created_at=raw.get("created_at", ""),
            updated_at=raw.get("updated_at", ""),
        )
        value.validate()
        return value

    def to_json(self) -> str:
        self.validate()
        return common.dump_json_strict(self.to_dict())

    @classmethod
    def from_json(cls, text: str) -> SeriesProfileV4:
        return cls.from_dict(common.parse_json_strict(text, field="series_profile.json"))

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> SeriesProfileV4:
        return cls.from_dict(common.read_json_file(path))

    def save(self, path: str | os.PathLike[str]) -> str:
        self.validate()
        return str(common.write_json_file_atomic(path, self.to_dict()))


def glossary_from_mapping_entries(entries: object, path: str = "glossary") -> list[GlossaryTerm]:
    """v3 ``glossaries.json`` entries (``source``/``target``/``note``) as v4 terms."""
    result: list[GlossaryTerm] = []
    for number, item in enumerate(common.require_list(entries, path, max_len=2000)):
        mapping: Mapping[str, Any] = common.require_mapping(item, f"{path}[{number}]")
        term = GlossaryTerm(source=mapping.get("source", ""), target=mapping.get("target", ""),
                            note=mapping.get("note", "") or "")
        term.validate(f"{path}[{number}]")
        result.append(term)
    return result


__all__ = [
    "DEFAULT_OUTPUT_NAME_TEMPLATE", "MAX_EPISODE_SUMMARIES", "CharacterProfile", "ContinuityMemory", "EpisodeSummary",
    "GlossaryTerm", "PronounRule", "SeriesProfileV4", "glossary_from_mapping_entries", "sanitize_filename_part",
    "validate_output_template",
]
