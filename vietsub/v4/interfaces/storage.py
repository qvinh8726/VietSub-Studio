"""Frozen persistence repository interfaces for v4 contracts."""
from __future__ import annotations

from abc import ABC, abstractmethod

from vietsub.v4.contracts.project import ProjectV4
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.contracts.style_preset import StylePresetFileV4


class IProjectV4Repository(ABC):
    """Persistence boundary for ``project.vss.json`` documents."""

    @abstractmethod
    def get(self, project_id: str) -> ProjectV4 | None: ...

    @abstractmethod
    def list_all(self) -> list[ProjectV4]: ...

    @abstractmethod
    def save(self, project: ProjectV4) -> ProjectV4: ...

    @abstractmethod
    def delete(self, project_id: str) -> bool: ...


class ISeriesProfileRepository(ABC):
    """Persistence boundary for ``series_profile.json`` documents."""

    @abstractmethod
    def get(self, profile_id: str) -> SeriesProfileV4 | None: ...

    @abstractmethod
    def list_all(self) -> list[SeriesProfileV4]: ...

    @abstractmethod
    def save(self, profile: SeriesProfileV4) -> SeriesProfileV4: ...

    @abstractmethod
    def delete(self, profile_id: str) -> bool: ...


class IStylePresetRepository(ABC):
    """Persistence boundary for shareable ``style_preset.json`` documents."""

    @abstractmethod
    def get(self, preset_id: str) -> StylePresetFileV4 | None: ...

    @abstractmethod
    def list_all(self) -> list[StylePresetFileV4]: ...

    @abstractmethod
    def save(self, preset: StylePresetFileV4) -> StylePresetFileV4: ...

    @abstractmethod
    def delete(self, preset_id: str) -> bool: ...


__all__ = [
    "IProjectV4Repository",
    "ISeriesProfileRepository",
    "IStylePresetRepository",
]
