"""Frozen QC & continuity memory interfaces owned for implementation by ``agent4-qc-mcp``."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from vietsub.v4.contracts.project import ProjectV4, QcReport
from vietsub.v4.contracts.series import ContinuityMemory, SeriesProfileV4


class IQcAnalyzer(ABC):
    """Audits subtitles, timing, loudness, TTS speed and continuity rules."""

    @abstractmethod
    def analyze(
        self,
        project: ProjectV4,
        *,
        series_profile: SeriesProfileV4 | None = None,
    ) -> QcReport:
        """Inspect ``project`` and return a validated ``QcReport`` without mutating disk files."""


class IQcAutoFixer(ABC):
    """Repairs ``auto_fixable`` issues reported by ``IQcAnalyzer``."""

    @abstractmethod
    def auto_fix(
        self,
        project: ProjectV4,
        issue_ids: Sequence[str] | None = None,
        *,
        series_profile: SeriesProfileV4 | None = None,
    ) -> tuple[ProjectV4, list[str]]:
        """Apply fixes for the requested ``issue_ids`` (or all auto-fixable issues) and return ``(project, fixed_ids)``."""


class IContinuityMemoryManager(ABC):
    """Maintains cross-episode characters, pronoun matrices and rolling 10-episode summaries."""

    @abstractmethod
    def extract_memory_delta(
        self,
        project: ProjectV4,
        series_profile: SeriesProfileV4,
    ) -> ContinuityMemory:
        """Derive updated ``ContinuityMemory`` (capped at 10 episode summaries) from a completed episode."""

    @abstractmethod
    def build_translation_context(
        self,
        series_profile: SeriesProfileV4,
        episode_number: int | None = None,
    ) -> str:
        """Build a bounded prompt block with character profiles, pronoun rules and recent summaries."""


__all__ = [
    "IContinuityMemoryManager",
    "IQcAnalyzer",
    "IQcAutoFixer",
]
