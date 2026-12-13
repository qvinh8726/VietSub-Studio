"""Frozen v4 deterministic mocks and standalone loopback mock API server."""
from __future__ import annotations

from vietsub.v4.mocks.fixtures import (
    sample_project_v4,
    sample_series_profile_v4,
    sample_style_preset_v4,
    sample_v3_manifest,
)
from vietsub.v4.mocks.providers import (
    InMemoryProjectRepository,
    InMemorySeriesRepository,
    InMemoryStylePresetRepository,
    MockContinuityMemoryManager,
    MockDynamicMaskBuilder,
    MockHybridAudioMixer,
    MockMultiVoiceTtsEngine,
    MockMultiZoneOcrEngine,
    MockQcAnalyzer,
    MockQcAutoFixer,
    MockSemanticLineBreaker,
    MockSpeakerDiarizer,
    MockSubtitleRendererV4,
    MockVocalIsolator,
    V4ServiceRegistry,
    create_mock_registry,
)

__all__ = [
    "InMemoryProjectRepository",
    "InMemorySeriesRepository",
    "InMemoryStylePresetRepository",
    "MockContinuityMemoryManager",
    "MockDynamicMaskBuilder",
    "MockHybridAudioMixer",
    "MockMultiVoiceTtsEngine",
    "MockMultiZoneOcrEngine",
    "MockQcAnalyzer",
    "MockQcAutoFixer",
    "MockSemanticLineBreaker",
    "MockSpeakerDiarizer",
    "MockSubtitleRendererV4",
    "MockVocalIsolator",
    "V4ServiceRegistry",
    "create_mock_registry",
    "sample_project_v4",
    "sample_series_profile_v4",
    "sample_style_preset_v4",
    "sample_v3_manifest",
]
