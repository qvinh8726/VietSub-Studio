"""``style_preset.json``: a subtitle style that can be exported and imported between machines."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from typing import Any, cast

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import SCHEMA_VERSION, ContractValidationError
from vietsub.v4.contracts.project import (
    BlurZone,
    SubtitleStylePreset,
    blur_zones_from_list,
    check_mapping,
    required_field,
    validate_blur_zones,
)

STYLE_PRESET_FORMAT = "vietsub-style-preset"

_KEYS = (
    "format", "version", "preset_id", "name", "description", "author", "tags", "style", "preview_sample_text",
    "blur_zone_template", "exported_at",
)


@dataclass
class StylePresetFileV4:
    preset_id: str
    name: str
    style: SubtitleStylePreset
    format: str = STYLE_PRESET_FORMAT
    version: str = SCHEMA_VERSION
    description: str = ""
    author: str = ""
    tags: list[str] = field(default_factory=list[str])
    preview_sample_text: str = "Xin chào VietSub Studio v4.0!"
    blur_zone_template: list[BlurZone] = field(default_factory=list[BlurZone])
    exported_at: str = ""

    def validate(self) -> None:
        if self.format != STYLE_PRESET_FORMAT:
            raise ContractValidationError(f"must be exactly {STYLE_PRESET_FORMAT!r}", "format")
        if self.version != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        common.require_id(self.preset_id, "preset_id")
        common.require_str(self.name, "name", allow_empty=False, max_len=120)
        common.require_str(self.description, "description", max_len=1000, allow_newlines=True)
        common.require_str(self.author, "author", max_len=120)
        common.string_list(self.tags, "tags", max_len=30, item_max=40)
        common.require_str(self.preview_sample_text, "preview_sample_text", max_len=300, allow_newlines=True)
        if not isinstance(cast("object", self.style), SubtitleStylePreset):
            raise ContractValidationError("must be a SubtitleStylePreset", "style")
        self.style.validate("style")
        validate_blur_zones(self.blur_zone_template, "blur_zone_template")
        common.require_str(self.exported_at, "exported_at", max_len=64)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: object) -> StylePresetFileV4:
        raw = check_mapping(data, "style_preset", _KEYS)
        if raw.get("format") != STYLE_PRESET_FORMAT:
            raise ContractValidationError(f"must be exactly {STYLE_PRESET_FORMAT!r}", "format")
        if raw.get("version") != SCHEMA_VERSION:
            raise ContractValidationError(f"must be exactly {SCHEMA_VERSION!r}", "version")
        value = cls(
            preset_id=required_field(raw, "preset_id", "style_preset"), name=required_field(raw, "name", "style_preset"),
            style=SubtitleStylePreset.from_dict(required_field(raw, "style", "style_preset"), "style"),
            description=raw.get("description", ""), author=raw.get("author", ""),
            tags=list(common.require_list(raw.get("tags", []), "tags")),
            preview_sample_text=raw.get("preview_sample_text", "Xin chào VietSub Studio v4.0!"),
            blur_zone_template=blur_zones_from_list(raw.get("blur_zone_template", []), "blur_zone_template"),
            exported_at=raw.get("exported_at", ""),
        )
        value.validate()
        return value

    def to_json(self) -> str:
        self.validate()
        return common.dump_json_strict(self.to_dict())

    @classmethod
    def from_json(cls, text: str) -> StylePresetFileV4:
        return cls.from_dict(common.parse_json_strict(text, field="style_preset.json"))

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> StylePresetFileV4:
        return cls.from_dict(common.read_json_file(path))

    def save(self, path: str | os.PathLike[str]) -> str:
        self.validate()
        return str(common.write_json_file_atomic(path, self.to_dict()))
