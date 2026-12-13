"""Frozen v4 data contracts. Read-only for every agent; see INTEGRATION_RULES.md."""
from __future__ import annotations

from vietsub.v4.contracts.common import (
    MAX_CONTRACT_BYTES,
    MAX_TIMELINE_MS,
    OCR_LANGS,
    SCHEMA_VERSION,
    ContractValidationError,
)
from vietsub.v4.contracts.events import (
    EVENT_TYPES,
    InMemoryEventBus,
    V4Event,
    V4EventBus,
)
from vietsub.v4.contracts.migration import (
    migrate_v3_channel_preset_to_series_profile,
    migrate_v3_editor_options_to_style_preset,
    migrate_v3_project_dir,
    migrate_v3_to_v4,
)
from vietsub.v4.contracts.project import (
    AudioConfig,
    BlurZone,
    CueTtsState,
    CueV4,
    KeywordHighlight,
    OcrZone,
    ProjectV4,
    QcIssue,
    QcReport,
    RenderState,
    SafeZone,
    SubtitleStylePreset,
    VideoMeta,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import (
    DEFAULT_OUTPUT_NAME_TEMPLATE,
    MAX_EPISODE_SUMMARIES,
    CharacterProfile,
    ContinuityMemory,
    EpisodeSummary,
    GlossaryTerm,
    PronounRule,
    SeriesProfileV4,
)
from vietsub.v4.contracts.style_preset import STYLE_PRESET_FORMAT, StylePresetFileV4

__all__ = [
    "DEFAULT_OUTPUT_NAME_TEMPLATE", "EVENT_TYPES", "MAX_CONTRACT_BYTES", "MAX_EPISODE_SUMMARIES", "MAX_TIMELINE_MS",
    "OCR_LANGS", "SCHEMA_VERSION", "STYLE_PRESET_FORMAT", "AudioConfig", "BlurZone", "CharacterProfile",
    "ContinuityMemory", "ContractValidationError", "CueTtsState", "CueV4", "EpisodeSummary", "GlossaryTerm",
    "InMemoryEventBus", "KeywordHighlight", "OcrZone", "ProjectV4", "PronounRule", "QcIssue", "QcReport",
    "RenderState", "SafeZone", "SeriesProfileV4", "StylePresetFileV4", "SubtitleStylePreset", "V4Event",
    "V4EventBus", "VideoMeta", "VoiceCastEntry", "migrate_v3_channel_preset_to_series_profile",
    "migrate_v3_editor_options_to_style_preset", "migrate_v3_project_dir", "migrate_v3_to_v4",
]
