"""Atomic filesystem storage engines for VietSub Studio v4 contracts and batch checkpoints.

Implements ``IProjectV4Repository``, ``ISeriesProfileRepository`` and ``IStylePresetRepository``
using ``vietsub.v4.contracts.common`` atomic JSON I/O and symlink/junction refusal, with
transparent read-only migration of legacy v3 project manifests via ``migrate_v3_to_v4()``.
"""
from __future__ import annotations

import copy
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import SCHEMA_VERSION, ContractValidationError
from vietsub.v4.contracts.migration import (
    migrate_v3_channel_preset_to_series_profile,
    migrate_v3_editor_options_to_style_preset,
    migrate_v3_project_dir,
    migrate_v3_to_v4,
)
from vietsub.v4.contracts.project import ProjectV4
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.contracts.style_preset import STYLE_PRESET_FORMAT, StylePresetFileV4
from vietsub.v4.interfaces.storage import (
    IProjectV4Repository,
    ISeriesProfileRepository,
    IStylePresetRepository,
)
from vietsub.v4.qc_mcp.providers import now_iso

PROJECT_FILENAME = "project.vss.json"
SERIES_PROFILE_SUFFIX = ".series_profile.json"
STYLE_PRESET_SUFFIX = ".style_preset.json"
CHECKPOINT_SUFFIX = ".batch_checkpoint.json"


def _ensure_safe_dir(root: Path) -> Path:
    common.refuse_links(root)
    root.mkdir(parents=True, exist_ok=True)
    common.refuse_links(root)
    return root


def _safe_child(root: Path, *parts: str) -> Path:
    base = root.resolve()
    candidate = root.joinpath(*parts)
    common.refuse_links(candidate)
    resolved = candidate.resolve()
    try:
        resolved.relative_to(base)
    except ValueError:
        raise ContractValidationError("path escapes storage root", str(candidate)) from None
    return candidate


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return callable(isjunction) and bool(isjunction(path))


def _is_v3_manifest_dir(directory: Path) -> bool:
    if (directory / "project.json").is_file():
        return True
    return any(directory.glob("*.project.json"))


def project_summary(project: ProjectV4) -> dict[str, Any]:
    """Compact summary dictionary for fast project tab listings."""
    return {
        "project_id": project.project_id,
        "project_name": project.project_name,
        "version": project.version,
        "series_profile_id": project.series_profile_id,
        "episode_number": project.episode_number,
        "cue_count": len(project.cues),
        "qc_score": project.qc_report.score,
        "qc_passed": project.qc_report.passed,
        "render_status": project.render_state.status,
        "updated_at": project.updated_at,
    }


def series_profile_summary(profile: SeriesProfileV4) -> dict[str, Any]:
    """Compact summary dictionary for fast Series Profile listings."""
    return {
        "profile_id": profile.profile_id,
        "series_name": profile.series_name,
        "version": profile.version,
        "output_name_template": profile.output_name_template,
        "glossary_count": len(profile.glossary),
        "character_count": len(profile.continuity_memory.characters),
        "pronoun_rule_count": len(profile.continuity_memory.pronoun_matrix),
        "episode_summary_count": len(profile.continuity_memory.episode_summaries),
        "voice_cast_count": len(profile.voice_cast),
        "updated_at": profile.updated_at,
    }


class V4ProjectStore(IProjectV4Repository):
    """Atomic filesystem repository for ``project.vss.json`` documents with v3 auto-migration."""

    def __init__(self, root_dir: str | os.PathLike[str]) -> None:
        self._root = _ensure_safe_dir(Path(root_dir))
        self._lock = threading.RLock()
        self._cache: dict[str, ProjectV4] = {}
        self._open_ids: list[str] = []

    @property
    def root_dir(self) -> Path:
        return self._root

    def project_path(self, project_id: str) -> Path:
        safe_id = common.require_id(project_id, "project_id")
        return _safe_child(self._root, safe_id, PROJECT_FILENAME)

    def _read_dir(self, directory: Path) -> ProjectV4 | None:
        if _is_link_or_junction(directory) or not directory.is_dir():
            return None
        v4_file = directory / PROJECT_FILENAME
        if v4_file.is_file():
            common.refuse_links(v4_file)
            payload = common.read_json_file(v4_file)
            if payload.get("version") == SCHEMA_VERSION:
                return ProjectV4.from_dict(payload)
            return migrate_v3_to_v4(payload, legacy_manifest_path=str(v4_file))
        if _is_v3_manifest_dir(directory):
            return migrate_v3_project_dir(directory)
        return None

    def load_from_path(self, path: str | os.PathLike[str], *, register_open: bool = True) -> ProjectV4:
        """Load a v4 ``project.vss.json`` or transparently migrate a v3 file/folder (non-destructively)."""
        target = Path(path)
        common.refuse_links(target)
        if target.is_dir():
            project = self._read_dir(target)
            if project is None:
                raise ContractValidationError("no v4 project.vss.json or v3 manifest found", str(target))
        else:
            payload = common.read_json_file(target)
            if payload.get("version") == SCHEMA_VERSION:
                project = ProjectV4.from_dict(payload)
            elif target.name.endswith(".project.json") or target.name == "project.json":
                project = migrate_v3_project_dir(target.parent, manifest_path=target)
            else:
                project = migrate_v3_to_v4(payload, legacy_manifest_path=str(target))
        with self._lock:
            self._cache[project.project_id] = copy.deepcopy(project)
            if register_open and project.project_id not in self._open_ids:
                self._open_ids.append(project.project_id)
        return copy.deepcopy(project)

    def get(self, project_id: str) -> ProjectV4 | None:
        safe_id = common.require_id(project_id, "project_id")
        with self._lock:
            proj_dir = _safe_child(self._root, safe_id)
            loaded = self._read_dir(proj_dir)
            if loaded is not None:
                self._cache[safe_id] = copy.deepcopy(loaded)
                return copy.deepcopy(loaded)
            cached = self._cache.get(safe_id)
            return copy.deepcopy(cached) if cached is not None else None

    def list_all(self) -> list[ProjectV4]:
        with self._lock:
            found: dict[str, ProjectV4] = {}
            common.refuse_links(self._root)
            for entry in sorted(self._root.iterdir(), key=lambda item: item.name):
                if _is_link_or_junction(entry) or not entry.is_dir():
                    continue
                project = self._read_dir(entry)
                if project is not None:
                    found[project.project_id] = project
                    self._cache[project.project_id] = copy.deepcopy(project)
            for open_id in self._open_ids:
                if open_id not in found and open_id in self._cache:
                    found[open_id] = copy.deepcopy(self._cache[open_id])
            items = list(found.values())
            items.sort(key=lambda item: (item.updated_at, item.project_id), reverse=True)
            return [copy.deepcopy(item) for item in items]

    def list_summaries(self) -> list[dict[str, Any]]:
        return [project_summary(item) for item in self.list_all()]

    def list_open_projects(self) -> list[ProjectV4]:
        with self._lock:
            if not self._open_ids:
                return self.list_all()
            result: list[ProjectV4] = []
            for project_id in list(self._open_ids):
                loaded = self.get(project_id)
                if loaded is not None:
                    result.append(loaded)
            return result

    def mark_open(self, project_id: str) -> None:
        safe_id = common.require_id(project_id, "project_id")
        with self._lock:
            if safe_id not in self._open_ids:
                self._open_ids.append(safe_id)

    def close_tab(self, project_id: str) -> bool:
        safe_id = common.require_id(project_id, "project_id")
        with self._lock:
            if safe_id in self._open_ids:
                self._open_ids.remove(safe_id)
                return True
            return False

    def save(self, project: ProjectV4) -> ProjectV4:
        stored = copy.deepcopy(project)
        stamp = now_iso()
        if not stored.created_at:
            stored.created_at = stamp
        if not stored.updated_at:
            stored.updated_at = stamp
        stored.validate()
        with self._lock:
            target = self.project_path(stored.project_id)
            common.write_json_file_atomic(target, stored.to_dict())
            self._cache[stored.project_id] = copy.deepcopy(stored)
            if stored.project_id not in self._open_ids:
                self._open_ids.append(stored.project_id)
            return copy.deepcopy(stored)

    def delete(self, project_id: str) -> bool:
        safe_id = common.require_id(project_id, "project_id")
        with self._lock:
            target = self.project_path(safe_id)
            removed = False
            if target.exists():
                common.refuse_links(target)
                target.unlink()
                removed = True
                try:
                    target.parent.rmdir()
                except OSError:
                    pass
            if safe_id in self._cache:
                del self._cache[safe_id]
                removed = True
            if safe_id in self._open_ids:
                self._open_ids.remove(safe_id)
            return removed


class SeriesProfileStore(ISeriesProfileRepository):
    """Atomic filesystem repository for ``series_profile.json`` documents."""

    def __init__(self, root_dir: str | os.PathLike[str]) -> None:
        self._root = _ensure_safe_dir(Path(root_dir))
        self._lock = threading.RLock()
        self._cache: dict[str, SeriesProfileV4] = {}

    @property
    def root_dir(self) -> Path:
        return self._root

    def profile_path(self, profile_id: str) -> Path:
        safe_id = common.require_id(profile_id, "profile_id")
        return _safe_child(self._root, f"{safe_id}{SERIES_PROFILE_SUFFIX}")

    def _parse_file(self, path: Path) -> SeriesProfileV4:
        payload = common.read_json_file(path)
        if payload.get("version") == SCHEMA_VERSION:
            return SeriesProfileV4.from_dict(payload)
        return migrate_v3_channel_preset_to_series_profile(payload)

    def load_or_migrate_v3_preset(
        self,
        v3_preset: Mapping[str, Any],
        *,
        v3_glossary: Mapping[str, Any] | None = None,
        persist: bool = False,
    ) -> SeriesProfileV4:
        profile = migrate_v3_channel_preset_to_series_profile(v3_preset, v3_glossary=v3_glossary)
        return self.save(profile) if persist else profile

    def get(self, profile_id: str) -> SeriesProfileV4 | None:
        safe_id = common.require_id(profile_id, "profile_id")
        with self._lock:
            path = self.profile_path(safe_id)
            if not path.is_file():
                self._cache.pop(safe_id, None)
                return None
            profile = self._parse_file(path)
            self._cache[safe_id] = copy.deepcopy(profile)
            return copy.deepcopy(profile)

    def list_all(self) -> list[SeriesProfileV4]:
        with self._lock:
            common.refuse_links(self._root)
            profiles: list[SeriesProfileV4] = []
            seen: set[str] = set()
            for entry in sorted(self._root.iterdir(), key=lambda item: item.name):
                if _is_link_or_junction(entry) or not entry.is_file():
                    continue
                if not entry.name.endswith(SERIES_PROFILE_SUFFIX):
                    continue
                profile = self._parse_file(entry)
                profiles.append(profile)
                seen.add(profile.profile_id)
                self._cache[profile.profile_id] = copy.deepcopy(profile)
            for stale_id in list(self._cache):
                if stale_id not in seen:
                    del self._cache[stale_id]
            profiles.sort(key=lambda item: (item.series_name.casefold(), item.profile_id))
            return [copy.deepcopy(item) for item in profiles]

    def list_summaries(self) -> list[dict[str, Any]]:
        return [series_profile_summary(item) for item in self.list_all()]

    def find_by_name(self, series_name: str) -> SeriesProfileV4 | None:
        needle = series_name.strip().casefold()
        if not needle:
            return None
        for profile in self.list_all():
            if profile.series_name.strip().casefold() == needle:
                return profile
        return None

    def save(self, profile: SeriesProfileV4) -> SeriesProfileV4:
        stored = copy.deepcopy(profile)
        stamp = now_iso()
        if not stored.created_at:
            stored.created_at = stamp
        if not stored.updated_at:
            stored.updated_at = stamp
        stored.validate()
        with self._lock:
            target = self.profile_path(stored.profile_id)
            common.write_json_file_atomic(target, stored.to_dict())
            self._cache[stored.profile_id] = copy.deepcopy(stored)
            return copy.deepcopy(stored)

    def delete(self, profile_id: str) -> bool:
        safe_id = common.require_id(profile_id, "profile_id")
        with self._lock:
            path = self.profile_path(safe_id)
            self._cache.pop(safe_id, None)
            if not path.exists():
                return False
            common.refuse_links(path)
            path.unlink()
            return True


class StylePresetStore(IStylePresetRepository):
    """Atomic filesystem repository for shareable ``style_preset.json`` documents."""

    def __init__(self, root_dir: str | os.PathLike[str]) -> None:
        self._root = _ensure_safe_dir(Path(root_dir))
        self._lock = threading.RLock()

    @property
    def root_dir(self) -> Path:
        return self._root

    def preset_path(self, preset_id: str) -> Path:
        safe_id = common.require_id(preset_id, "preset_id")
        return _safe_child(self._root, f"{safe_id}{STYLE_PRESET_SUFFIX}")

    def _parse_file(self, path: Path) -> StylePresetFileV4:
        payload = common.read_json_file(path)
        if payload.get("format") == STYLE_PRESET_FORMAT and payload.get("version") == SCHEMA_VERSION:
            return StylePresetFileV4.from_dict(payload)
        stem = path.name[: -len(STYLE_PRESET_SUFFIX)] if path.name.endswith(STYLE_PRESET_SUFFIX) else path.stem
        return migrate_v3_editor_options_to_style_preset(payload, name=stem, preset_id=stem)

    def get(self, preset_id: str) -> StylePresetFileV4 | None:
        safe_id = common.require_id(preset_id, "preset_id")
        with self._lock:
            path = self.preset_path(safe_id)
            if not path.is_file():
                return None
            return self._parse_file(path)

    def list_all(self) -> list[StylePresetFileV4]:
        with self._lock:
            common.refuse_links(self._root)
            presets: list[StylePresetFileV4] = []
            for entry in sorted(self._root.iterdir(), key=lambda item: item.name):
                if _is_link_or_junction(entry) or not entry.is_file():
                    continue
                if not entry.name.endswith(STYLE_PRESET_SUFFIX):
                    continue
                presets.append(self._parse_file(entry))
            presets.sort(key=lambda item: (item.name.casefold(), item.preset_id))
            return presets

    def save(self, preset: StylePresetFileV4) -> StylePresetFileV4:
        stored = copy.deepcopy(preset)
        if not stored.exported_at:
            stored.exported_at = now_iso()
        stored.validate()
        with self._lock:
            target = self.preset_path(stored.preset_id)
            common.write_json_file_atomic(target, stored.to_dict())
            return copy.deepcopy(stored)

    def delete(self, preset_id: str) -> bool:
        safe_id = common.require_id(preset_id, "preset_id")
        with self._lock:
            path = self.preset_path(safe_id)
            if not path.exists():
                return False
            common.refuse_links(path)
            path.unlink()
            return True


class BatchCheckpointStore:
    """Atomic JSON persistence for crash-resilient batch render checkpoints."""

    def __init__(self, root_dir: str | os.PathLike[str]) -> None:
        self._root = _ensure_safe_dir(Path(root_dir))
        self._lock = threading.RLock()

    @property
    def root_dir(self) -> Path:
        return self._root

    def checkpoint_path(self, job_id: str) -> Path:
        safe_id = common.require_id(job_id, "job_id")
        return _safe_child(self._root, f"{safe_id}{CHECKPOINT_SUFFIX}")

    def save(self, job_id: str, payload: Mapping[str, Any]) -> Path:
        safe_id = common.require_id(job_id, "job_id")
        with self._lock:
            target = self.checkpoint_path(safe_id)
            return common.write_json_file_atomic(target, dict(payload))

    def load(self, job_id: str) -> dict[str, Any] | None:
        safe_id = common.require_id(job_id, "job_id")
        with self._lock:
            path = self.checkpoint_path(safe_id)
            if not path.is_file():
                return None
            return common.read_json_file(path)

    def list_all(self) -> list[dict[str, Any]]:
        with self._lock:
            common.refuse_links(self._root)
            records: list[dict[str, Any]] = []
            for entry in sorted(self._root.iterdir(), key=lambda item: item.name):
                if _is_link_or_junction(entry) or not entry.is_file():
                    continue
                if not entry.name.endswith(CHECKPOINT_SUFFIX):
                    continue
                records.append(common.read_json_file(entry))
            records.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
            return records

    def delete(self, job_id: str) -> bool:
        safe_id = common.require_id(job_id, "job_id")
        with self._lock:
            path = self.checkpoint_path(safe_id)
            if not path.exists():
                return False
            common.refuse_links(path)
            path.unlink()
            return True


__all__ = [
    "CHECKPOINT_SUFFIX",
    "PROJECT_FILENAME",
    "SERIES_PROFILE_SUFFIX",
    "STYLE_PRESET_SUFFIX",
    "BatchCheckpointStore",
    "SeriesProfileStore",
    "StylePresetStore",
    "V4ProjectStore",
    "project_summary",
    "series_profile_summary",
]
