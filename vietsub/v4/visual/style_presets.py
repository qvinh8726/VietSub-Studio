"""Style Preset Manager (5 built-in presets, CRUD, JSON Import/Export, Windows font check)."""
from __future__ import annotations

import copy
import os
import re
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from vietsub.v4.contracts.common import ContractValidationError, require_id
from vietsub.v4.contracts.project import BlurZone, SafeZone, SubtitleStylePreset
from vietsub.v4.contracts.style_preset import StylePresetFileV4
from vietsub.v4.interfaces.storage import IStylePresetRepository
from vietsub.v4.visual.paths import (
    validate_input_file,
    validate_output_path,
    validate_safe_path,
)

BUILTIN_PRESET_IDS: tuple[str, ...] = (
    "anton_action_yellow",
    "capcut_viral_pop",
    "cinematic_clean",
    "donghua_gold_glow",
    "tiktok_9x16_safe",
)

_FONT_FALLBACK_CHAINS: dict[str, tuple[str, ...]] = {
    "anton": ("Impact", "Arial Black", "Be Vietnam Pro", "Segoe UI", "Arial"),
    "montserrat": ("Be Vietnam Pro", "Segoe UI", "Tahoma", "Arial"),
    "roboto": ("Segoe UI", "Calibri", "Tahoma", "Arial"),
    "roboto bold": ("Segoe UI", "Arial", "Tahoma"),
    "be vietnam pro": ("Segoe UI", "Tahoma", "Arial"),
}
_DEFAULT_FALLBACKS: tuple[str, ...] = ("Segoe UI", "Arial", "Tahoma")
_FONT_SUFFIXES: frozenset[str] = frozenset({".ttf", ".otf", ".ttc"})


@dataclass(frozen=True)
class FontCheckResult:
    """Result of probing whether a preset font is installed on Windows."""

    requested_font: str
    available: bool
    matched_path: str = ""
    fallback_suggestions: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PresetImportResult:
    """Result of importing a ``StylePresetFileV4`` JSON payload or file."""

    preset: StylePresetFileV4
    font_check: FontCheckResult
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _normalize_font_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


class WindowsFontChecker:
    """Checks Windows font folders (and optional custom directories) for preset fonts."""

    def __init__(
        self,
        *,
        font_dirs: Sequence[str | os.PathLike[str]] | None = None,
        extra_font_names: Sequence[str] = (),
    ) -> None:
        if font_dirs is None:
            self._font_dirs = _default_windows_font_dirs()
        else:
            self._font_dirs = tuple(Path(item) for item in font_dirs)
        self._extra_names = {
            _normalize_font_key(name): name for name in extra_font_names if name.strip()
        }
        self._lock = threading.Lock()
        self._index: dict[str, str] | None = None

    def refresh(self) -> None:
        with self._lock:
            self._index = None

    def is_font_available(self, font_name: str) -> bool:
        return self.check_font(font_name).available

    def check_font(self, font_name: str) -> FontCheckResult:
        """Verify if ``font_name`` is installed and suggest available Vietnamese-safe fallbacks."""
        index = self._get_index()
        matched_path = _lookup_font(index, font_name)
        if matched_path is not None:
            return FontCheckResult(
                requested_font=font_name,
                available=True,
                matched_path=matched_path,
                fallback_suggestions=(),
            )

        candidates = _FONT_FALLBACK_CHAINS.get(font_name.strip().casefold(), _DEFAULT_FALLBACKS)
        installed_fallbacks = [fb for fb in candidates if _lookup_font(index, fb) is not None]
        suggestions = tuple(installed_fallbacks or candidates)
        return FontCheckResult(
            requested_font=font_name,
            available=False,
            matched_path="",
            fallback_suggestions=suggestions,
        )

    def _get_index(self) -> dict[str, str]:
        with self._lock:
            if self._index is not None:
                return self._index
            built: dict[str, str] = {}
            for directory in self._font_dirs:
                if not directory.is_dir():
                    continue
                for entry in _iter_font_files(directory):
                    key = _normalize_font_key(entry.stem)
                    if key and key not in built:
                        built[key] = str(entry)
            for key, raw_name in self._extra_names.items():
                built.setdefault(key, raw_name)
            self._index = built
            return built


def _default_windows_font_dirs() -> tuple[Path, ...]:
    dirs: list[Path] = []
    win_dir = os.environ.get("WINDIR")
    if win_dir:
        dirs.append(Path(win_dir) / "Fonts")
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    return tuple(dirs)


def _iter_font_files(directory: Path) -> list[Path]:
    try:
        return [item for item in directory.iterdir() if item.is_file() and item.suffix.lower() in _FONT_SUFFIXES]
    except OSError:
        return []


def _lookup_font(index: dict[str, str], font_name: str) -> str | None:
    target = _normalize_font_key(font_name)
    if not target:
        return None
    if target in index:
        return index[target]
    # Also match common Windows font file stems (e.g. "Segoe UI" -> "segoeui", "Roboto Bold" -> "robotobold").
    for key, path in index.items():
        if target in key or (len(key) >= 5 and key in target):
            return path
    return None


def builtin_style_presets() -> list[StylePresetFileV4]:
    """Return the 5 standard production ``StylePresetFileV4`` presets."""
    presets = [
        _preset_anton_action_yellow(),
        _preset_capcut_viral_pop(),
        _preset_cinematic_clean(),
        _preset_donghua_gold_glow(),
        _preset_tiktok_9x16_safe(),
    ]
    for preset in presets:
        preset.validate()
    return presets


def _preset_anton_action_yellow() -> StylePresetFileV4:
    return StylePresetFileV4(
        preset_id="anton_action_yellow",
        name="Anton Action Yellow",
        description="Phụ đề hành động mạnh mẽ dùng Anton, nhấn từ khóa vàng rực, viền đen dày.",
        author="VietSub Studio v4",
        tags=["action", "youtube", "16x9", "anton", "word-pop"],
        preview_sample_text="Ba mươi năm Hà Đông, ba mươi năm Hà Tây!",
        style=SubtitleStylePreset(
            preset_id="anton_action_yellow",
            name="Anton Action Yellow",
            font="Anton",
            size=56,
            primary_color="#ffffff",
            secondary_color="#ffd54a",
            outline_color="#0d0d0d",
            shadow_color="#000000",
            back_color="#000000",
            outline=4.0,
            shadow=1.5,
            border_style="outline",
            alignment=2,
            margin_l=64,
            margin_r=64,
            margin_v=76,
            highlight_color="#ffd54a",
            pop_in_animation="word_pop",
            safe_zone=SafeZone(top_pct=0.06, bottom_pct=0.10, left_pct=0.05, right_pct=0.05),
            case_mode="upper",
            max_chars_per_line=38,
            max_lines=2,
        ),
        blur_zone_template=[
            BlurZone(
                id="blur_main",
                x=0.06,
                y=0.78,
                w=0.88,
                h=0.16,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=12,
                padding_px=12,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=14.0,
                label="Vùng sub gốc chính",
            ),
        ],
    )


def _preset_capcut_viral_pop() -> StylePresetFileV4:
    return StylePresetFileV4(
        preset_id="capcut_viral_pop",
        name="CapCut Viral Pop",
        description="Phong cách CapCut hiện đại với Montserrat, pop-in nảy mượt và nhấn màu nổi.",
        author="VietSub Studio v4",
        tags=["capcut", "viral", "pop-in", "montserrat"],
        preview_sample_text="Không thể nào! Chỉ trong 3 giây đã lật kèo!",
        style=SubtitleStylePreset(
            preset_id="capcut_viral_pop",
            name="CapCut Viral Pop",
            font="Montserrat",
            size=50,
            primary_color="#ffffff",
            secondary_color="#00e5ff",
            outline_color="#111318",
            shadow_color="#000000",
            back_color="#111318",
            outline=3.5,
            shadow=2.0,
            border_style="outline",
            alignment=2,
            margin_l=56,
            margin_r=56,
            margin_v=84,
            highlight_color="#ffe033",
            pop_in_animation="word_pop",
            safe_zone=SafeZone(top_pct=0.08, bottom_pct=0.12, left_pct=0.05, right_pct=0.05),
            case_mode="original",
            max_chars_per_line=36,
            max_lines=2,
        ),
        blur_zone_template=[
            BlurZone(
                id="blur_main",
                x=0.08,
                y=0.77,
                w=0.84,
                h=0.17,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=10,
                padding_px=12,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=12.0,
                label="Vùng sub gốc động",
            ),
        ],
    )


def _preset_cinematic_clean() -> StylePresetFileV4:
    return StylePresetFileV4(
        preset_id="cinematic_clean",
        name="Cinematic Clean",
        description="Phụ đề điện ảnh tối giản dùng Roboto Bold, viền mảnh tinh tế, fade mượt.",
        author="VietSub Studio v4",
        tags=["cinematic", "clean", "youtube", "movie"],
        preview_sample_text="Anh Nam nói sự thật vẫn còn ở phía trước.",
        style=SubtitleStylePreset(
            preset_id="cinematic_clean",
            name="Cinematic Clean",
            font="Roboto Bold",
            size=44,
            primary_color="#f5f7fa",
            secondary_color="#dbe4ff",
            outline_color="#141820",
            shadow_color="#000000",
            back_color="#0b0e14",
            outline=2.0,
            shadow=1.5,
            border_style="outline",
            alignment=2,
            margin_l=80,
            margin_r=80,
            margin_v=64,
            highlight_color="#ffd166",
            pop_in_animation="fade",
            safe_zone=SafeZone(top_pct=0.06, bottom_pct=0.09, left_pct=0.06, right_pct=0.06),
            case_mode="original",
            max_chars_per_line=44,
            max_lines=2,
        ),
        blur_zone_template=[],
    )


def _preset_donghua_gold_glow() -> StylePresetFileV4:
    return StylePresetFileV4(
        preset_id="donghua_gold_glow",
        name="Donghua Gold Glow",
        description="Preset tiên hiệp/đồng nhân vàng kim ánh hào quang, che đồng thời sub và góc logo.",
        author="VietSub Studio v4",
        tags=["donghua", "tien-hiep", "gold", "glow"],
        preview_sample_text="Phật Nộ Hỏa Liên! Đừng khinh thiếu niên nghèo!",
        style=SubtitleStylePreset(
            preset_id="donghua_gold_glow",
            name="Donghua Gold Glow",
            font="Anton",
            size=52,
            primary_color="#fff9e6",
            secondary_color="#ffd54a",
            outline_color="#2a1600",
            shadow_color="#000000",
            back_color="#1a0e00",
            outline=3.5,
            shadow=2.5,
            border_style="outline",
            alignment=2,
            margin_l=56,
            margin_r=56,
            margin_v=72,
            highlight_color="#ffd54a",
            pop_in_animation="word_pop",
            safe_zone=SafeZone(top_pct=0.08, bottom_pct=0.12, left_pct=0.05, right_pct=0.05),
            case_mode="original",
            max_chars_per_line=40,
            max_lines=2,
        ),
        blur_zone_template=[
            BlurZone(
                id="blur_main",
                x=0.06,
                y=0.77,
                w=0.88,
                h=0.18,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=14,
                padding_px=12,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=14.0,
                label="Che sub gốc dưới",
            ),
            BlurZone(
                id="blur_top_note",
                x=0.15,
                y=0.05,
                w=0.70,
                h=0.11,
                mode="dynamic",
                mask_type="boxblur",
                feather_px=10,
                padding_px=10,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=10.0,
                label="Che chú thích chiêu thức góc trên",
            ),
        ],
    )


def _preset_tiktok_9x16_safe() -> StylePresetFileV4:
    return StylePresetFileV4(
        preset_id="tiktok_9x16_safe",
        name="TikTok 9:16 Safe",
        description="Tối ưu khung dọc 9:16 TikTok/Reels/Shorts, né thanh icon bên phải và vùng mô tả dưới.",
        author="VietSub Studio v4",
        tags=["tiktok", "reels", "shorts", "9x16", "safe-zone"],
        preview_sample_text="Bí mật 500 vạn năm cuối cùng cũng hé lộ!",
        style=SubtitleStylePreset(
            preset_id="tiktok_9x16_safe",
            name="TikTok 9:16 Safe",
            font="Montserrat",
            size=54,
            primary_color="#ffffff",
            secondary_color="#ffde59",
            outline_color="#111111",
            shadow_color="#000000",
            back_color="#111318",
            outline=3.5,
            shadow=1.5,
            border_style="box",
            alignment=2,
            margin_l=64,
            margin_r=152,
            margin_v=420,
            highlight_color="#ffde59",
            pop_in_animation="word_pop",
            safe_zone=SafeZone(top_pct=0.12, bottom_pct=0.22, left_pct=0.06, right_pct=0.14),
            case_mode="original",
            max_chars_per_line=26,
            max_lines=2,
        ),
        blur_zone_template=[
            BlurZone(
                id="blur_vertical_main",
                x=0.08,
                y=0.68,
                w=0.80,
                h=0.12,
                mode="dynamic",
                mask_type="gaussian",
                feather_px=10,
                padding_px=12,
                hysteresis_ms=350,
                fade_ms=100,
                blur_sigma=12.0,
                label="Che sub gốc khung dọc",
            ),
        ],
    )


class StylePresetManager(IStylePresetRepository):
    """CRUD + JSON Import/Export + Windows font validation implementing ``IStylePresetRepository``."""

    def __init__(
        self,
        *,
        storage_dir: str | os.PathLike[str] | None = None,
        font_checker: WindowsFontChecker | None = None,
        seed_builtins: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self._storage_dir = validate_safe_path(storage_dir, field="storage_dir") if storage_dir is not None else None
        self.font_checker = font_checker or WindowsFontChecker()
        self._presets: dict[str, StylePresetFileV4] = {}
        if seed_builtins:
            for item in builtin_style_presets():
                self._presets[item.preset_id] = item
        if self._storage_dir is not None:
            self._storage_dir.mkdir(parents=True, exist_ok=True)
            self._load_existing_from_disk()

    def get(self, preset_id: str) -> StylePresetFileV4 | None:
        require_id(preset_id, "preset_id")
        with self._lock:
            item = self._presets.get(preset_id)
            return copy.deepcopy(item) if item is not None else None

    def list_all(self) -> list[StylePresetFileV4]:
        with self._lock:
            return [copy.deepcopy(self._presets[key]) for key in sorted(self._presets)]

    def save(self, preset: StylePresetFileV4) -> StylePresetFileV4:
        preset.validate()
        stored = copy.deepcopy(preset)
        with self._lock:
            if self._storage_dir is not None:
                target = self._preset_file_path(stored.preset_id)
                stored.save(target)
            self._presets[stored.preset_id] = stored
            return copy.deepcopy(stored)

    def create(self, preset: StylePresetFileV4) -> StylePresetFileV4:
        preset.validate()
        with self._lock:
            if preset.preset_id in self._presets:
                raise ContractValidationError(f"preset already exists: {preset.preset_id!r}", "preset_id")
            return self.save(preset)

    def update(self, preset: StylePresetFileV4) -> StylePresetFileV4:
        preset.validate()
        with self._lock:
            if preset.preset_id not in self._presets:
                raise KeyError(f"Style preset not found: {preset.preset_id}")
            return self.save(preset)

    def delete(self, preset_id: str) -> bool:
        require_id(preset_id, "preset_id")
        with self._lock:
            removed = self._presets.pop(preset_id, None) is not None
            if removed and self._storage_dir is not None:
                path = self._preset_file_path(preset_id)
                if path.exists():
                    path.unlink()
            return removed

    def check_preset_font(self, preset: StylePresetFileV4 | SubtitleStylePreset) -> FontCheckResult:
        font_name = preset.style.font if isinstance(preset, StylePresetFileV4) else preset.font
        return self.font_checker.check_font(font_name)

    def export_json(self, preset_id: str) -> str:
        """Serialize a stored preset to strict ``style_preset.json`` with ``exported_at`` timestamp."""
        preset = self.get(preset_id)
        if preset is None:
            raise KeyError(f"Style preset not found: {preset_id}")
        preset.exported_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        return preset.to_json()

    def export_to_file(self, preset_id: str, dest_path: str | os.PathLike[str]) -> str:
        """Atomically export a stored preset to ``dest_path`` (symlink/traversal guarded)."""
        preset = self.get(preset_id)
        if preset is None:
            raise KeyError(f"Style preset not found: {preset_id}")
        target = validate_output_path(dest_path, field="dest_path")
        preset.exported_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        return preset.save(target)

    def import_json(self, raw_json: str, *, overwrite: bool = True) -> PresetImportResult:
        """Strictly validate and store a ``StylePresetFileV4`` JSON string, checking Windows fonts."""
        preset = StylePresetFileV4.from_json(raw_json)
        return self._store_imported(preset, overwrite=overwrite)

    def import_from_file(self, src_path: str | os.PathLike[str], *, overwrite: bool = True) -> PresetImportResult:
        """Strictly validate and import a ``style_preset.json`` file from disk."""
        resolved = validate_input_file(src_path, field="src_path")
        preset = StylePresetFileV4.load(resolved)
        return self._store_imported(preset, overwrite=overwrite)

    def _store_imported(self, preset: StylePresetFileV4, *, overwrite: bool) -> PresetImportResult:
        with self._lock:
            if not overwrite and preset.preset_id in self._presets:
                raise ContractValidationError(f"preset already exists: {preset.preset_id!r}", "preset_id")
            saved = self.save(preset)
        font_check = self.font_checker.check_font(saved.style.font)
        warnings: list[str] = []
        if not font_check.available:
            suggested = ", ".join(font_check.fallback_suggestions)
            warnings.append(
                f"Font '{saved.style.font}' is not installed on Windows; suggested fallback(s): {suggested}."
            )
        return PresetImportResult(preset=saved, font_check=font_check, warnings=tuple(warnings))

    def _preset_file_path(self, preset_id: str) -> Path:
        if self._storage_dir is None:
            raise RuntimeError("No storage_dir configured for StylePresetManager.")
        safe_id = require_id(preset_id, "preset_id")
        return validate_output_path(
            self._storage_dir / f"{safe_id}.style_preset.json",
            field="preset_path",
            base_dir=self._storage_dir,
        )

    def _load_existing_from_disk(self) -> None:
        if self._storage_dir is None:
            return
        for path in sorted(self._storage_dir.glob("*.style_preset.json")):
            if not path.is_file():
                continue
            loaded = StylePresetFileV4.load(path)
            self._presets[loaded.preset_id] = loaded


__all__ = [
    "BUILTIN_PRESET_IDS",
    "FontCheckResult",
    "PresetImportResult",
    "StylePresetManager",
    "WindowsFontChecker",
    "builtin_style_presets",
]
