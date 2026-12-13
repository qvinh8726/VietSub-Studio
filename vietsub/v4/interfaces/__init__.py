"""Frozen v4 abstract base classes (read-only for Agents 1-4; see INTEGRATION_RULES.md)."""
from __future__ import annotations

from vietsub.v4.interfaces.audio import (
    AudioMixResult,
    IHybridAudioMixer,
    IMultiVoiceTtsEngine,
    ISpeakerDiarizer,
    IVocalIsolator,
    ShortenFn,
    VocalIsolationResult,
)
from vietsub.v4.interfaces.qc import (
    IContinuityMemoryManager,
    IQcAnalyzer,
    IQcAutoFixer,
)
from vietsub.v4.interfaces.storage import (
    IProjectV4Repository,
    ISeriesProfileRepository,
    IStylePresetRepository,
)
from vietsub.v4.interfaces.visual import (
    IDynamicMaskBuilder,
    IMultiZoneOcrEngine,
    ISemanticLineBreaker,
    ISubtitleRendererV4,
    MaskPreviewResult,
    ProgressFn,
)

__all__ = [
    "AudioMixResult",
    "IContinuityMemoryManager",
    "IDynamicMaskBuilder",
    "IHybridAudioMixer",
    "IMultiVoiceTtsEngine",
    "IMultiZoneOcrEngine",
    "IProjectV4Repository",
    "IQcAnalyzer",
    "IQcAutoFixer",
    "ISemanticLineBreaker",
    "ISeriesProfileRepository",
    "ISpeakerDiarizer",
    "IStylePresetRepository",
    "ISubtitleRendererV4",
    "IVocalIsolator",
    "MaskPreviewResult",
    "ProgressFn",
    "ShortenFn",
    "VocalIsolationResult",
]
