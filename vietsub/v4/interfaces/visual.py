"""Frozen visual pipeline interfaces owned for implementation by ``agent1-visual``."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from threading import Event

from vietsub.v4.contracts.project import (
    BlurZone,
    CueV4,
    OcrZone,
    ProjectV4,
    RenderState,
    SubtitleStylePreset,
    VideoMeta,
)
from vietsub.v4.contracts.series import GlossaryTerm

ProgressFn = Callable[[float, str], None]


@dataclass(frozen=True)
class MaskPreviewResult:
    """Output of dynamic/multi-zone mask compilation before FFmpeg runs."""

    filtergraph: str
    active_zone_count: int
    dynamic_zone_count: int
    warnings: list[str] = field(default_factory=list[str])


class IMultiZoneOcrEngine(ABC):
    """Multi-zone OCR extraction producing cues with source-pixel ``ocr_bboxes``."""

    @abstractmethod
    def extract_cues(
        self,
        video_path: str,
        zones: Sequence[OcrZone],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        """Scan every enabled ``OcrZone`` and return ordered, deduplicated cues."""


class IDynamicMaskBuilder(ABC):
    """Compiles static and cue-driven dynamic ``BlurZone`` entries into an FFmpeg graph."""

    @abstractmethod
    def build_mask_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
    ) -> MaskPreviewResult:
        """Build a pure FFmpeg filtergraph segment respecting feather, padding, hysteresis and fade."""


class ISemanticLineBreaker(ABC):
    """Formats Vietnamese cues into balanced lines and extracts emphasis keywords."""

    @abstractmethod
    def format_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[CueV4]:
        """Populate ``formatted_lines`` and ``keywords`` without altering timing or IDs."""


class ISubtitleRendererV4(ABC):
    """Generates v4 ASS scripts and renders the final subtitled/masked video."""

    @abstractmethod
    def generate_ass(self, project: ProjectV4, output_ass_path: str) -> str:
        """Write an injection-safe UTF-8 ASS file using ``formatted_lines``, ``keywords`` and ``safe_zone``."""

    @abstractmethod
    def render_video(
        self,
        project: ProjectV4,
        output_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> RenderState:
        """Execute full v4 video+audio render and return the terminal ``RenderState``."""


__all__ = [
    "IDynamicMaskBuilder",
    "IMultiZoneOcrEngine",
    "ISemanticLineBreaker",
    "ISubtitleRendererV4",
    "MaskPreviewResult",
    "ProgressFn",
]
