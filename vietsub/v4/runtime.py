"""Unified live v4.0 runtime wiring Agent 1 (Visual), Agent 2 (Audio), Agent 4 (QC/MCP) and v3 host hooks."""
from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vietsub.v4.audio import (
    AudioPipelineServices,
    create_default_audio_services,
)
from vietsub.v4.contracts.events import InMemoryEventBus
from vietsub.v4.mocks.providers import V4ServiceRegistry
from vietsub.v4.qc_mcp import (
    BatchCheckpointStore,
    ContinuityMemoryService,
    LlmProvider,
    QcAutoFixer,
    QcGuardEngine,
    SeriesProfileStore,
    V4McpRuntime,
    V4ProjectStore,
    build_v4_runtime,
)
from vietsub.v4.visual import (
    AssSubtitleEngine,
    DynamicMaskGenerator,
    FfmpegVisualFilterBuilder,
    HardwareEncoderDetector,
    KeywordHighlightExtractor,
    MultiZoneOcrEngine,
    StylePresetManager,
    SubtitleRendererV4,
    VietnameseLineBreaker,
    probe_video_meta,
)
from vietsub.v4.visual.ocr_tracker import ZoneOcrRunner

_LOG = logging.getLogger(__name__)


class V3HostLlmProvider:
    """Adapter delegating v4 ``LlmProvider.complete()`` to v3's configured translation API."""

    def __init__(self, context: Any) -> None:
        self._context = context

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        config = self._context.load_config()
        runtime_config = self._context.translation_runtime_config(config, require_ready=True)
        if runtime_config.get("provider") == "notebook":
            raise RuntimeError("Notebook browser translation is not supported for synchronous v4 JSON tasks.")
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        response = self._context.request_translation_completion(runtime_config, messages, stream=False)
        return str(response)


@dataclass
class V4LiveRuntime:
    """Complete live v4.0 service container backed by real Agent 1, 2, and 4 engines."""

    v4_root: Path
    registry: V4ServiceRegistry
    audio_services: AudioPipelineServices
    mcp_runtime: V4McpRuntime
    style_presets: StylePresetManager
    encoder_detector: HardwareEncoderDetector
    llm_provider: LlmProvider | None
    fonts_dir: Path | None
    ffmpeg_path: str | None
    ffprobe_path: str | None


def create_v4_live_runtime(
    config_dir: str | os.PathLike[str],
    *,
    ffmpeg_path: str | None = None,
    ffprobe_path: str | None = None,
    fonts_dir: str | os.PathLike[str] | None = None,
    llm_provider: LlmProvider | None = None,
    videocr_zone_runner: ZoneOcrRunner | None = None,
    verify_tts_files: bool = True,
    probe_output_media: bool = True,
) -> V4LiveRuntime:
    """Instantiate the production v4.0 runtime rooted under ``<config_dir>/v4``."""
    v4_root = Path(config_dir).resolve() / "v4"
    v4_root.mkdir(parents=True, exist_ok=True)
    resolved_fonts = Path(fonts_dir).resolve() if fonts_dir is not None else None

    event_bus = InMemoryEventBus()
    project_store = V4ProjectStore(v4_root / "projects")
    series_store = SeriesProfileStore(v4_root / "series_profiles")
    style_manager = StylePresetManager(storage_dir=v4_root / "style_presets", seed_builtins=True)
    checkpoint_store = BatchCheckpointStore(v4_root / "batch_checkpoints")

    # Agent 1 — Visual Engine
    mask_generator = DynamicMaskGenerator(mask_fps=12.0, default_hysteresis_ms=350, default_fade_ms=100)
    encoder_detector = HardwareEncoderDetector()
    mask_builder = FfmpegVisualFilterBuilder(mask_generator=mask_generator, encoder_detector=encoder_detector)
    ass_engine = AssSubtitleEngine()
    keyword_extractor = KeywordHighlightExtractor(llm_provider=None, batch_size=40, max_keywords_per_cue=2)
    line_breaker = VietnameseLineBreaker(keyword_extractor=keyword_extractor, enable_short_cue_merge=False)
    ocr_engine = MultiZoneOcrEngine(
        zone_runner=videocr_zone_runner,
        video_meta_provider=lambda path: probe_video_meta(path, ffprobe_path=ffprobe_path),
    )
    renderer = SubtitleRendererV4(
        ass_engine=ass_engine,
        mask_generator=mask_generator,
        filter_builder=mask_builder,
        encoder_detector=encoder_detector,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
        fonts_dir=resolved_fonts,
    )

    # Agent 2 — Audio & TTS Engine
    audio_services = create_default_audio_services(
        projects=project_store,
        event_bus=event_bus,
        work_root=v4_root / "audio",
        series_profiles=series_store,
        ffmpeg_path=ffmpeg_path,
    )

    # Agent 4 — QC Guard, Auto-Fixer, Continuity Memory & Batch Orchestrator
    qc_analyzer = QcGuardEngine(verify_tts_files=verify_tts_files, probe_output_media=probe_output_media)
    continuity = ContinuityMemoryService(llm_provider=llm_provider)

    placeholder_fixer = QcAutoFixer(
        analyzer=qc_analyzer,
        llm_provider=llm_provider,
        continuity_service=continuity,
    )
    registry = V4ServiceRegistry(
        projects=project_store,
        series_profiles=series_store,
        style_presets=style_manager,
        event_bus=event_bus,
        ocr_engine=ocr_engine,
        mask_builder=mask_builder,
        line_breaker=line_breaker,
        renderer=renderer,
        diarizer=audio_services.diarizer,
        vocal_isolator=audio_services.vocal_isolator,
        tts_engine=audio_services.tts_engine,
        audio_mixer=audio_services.audio_mixer,
        qc_analyzer=qc_analyzer,
        qc_fixer=placeholder_fixer,
        continuity_manager=continuity,
    )
    wired_fixer = QcAutoFixer.from_registry(
        registry,
        analyzer=qc_analyzer,
        llm_provider=llm_provider,
        continuity_service=continuity,
    )
    registry.qc_fixer = wired_fixer
    mcp_runtime = build_v4_runtime(
        registry,
        llm_provider=llm_provider,
        qc_analyzer=qc_analyzer,
        qc_fixer=wired_fixer,
        continuity_service=continuity,
        checkpoint_store=checkpoint_store,
        verify_tts_files=verify_tts_files,
    )

    return V4LiveRuntime(
        v4_root=v4_root,
        registry=registry,
        audio_services=audio_services,
        mcp_runtime=mcp_runtime,
        style_presets=style_manager,
        encoder_detector=encoder_detector,
        llm_provider=llm_provider,
        fonts_dir=resolved_fonts,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
    )


class V4RuntimeManager:
    """Thread-safe lazy holder that re-roots cleanly whenever ``CONFIG_DIR`` changes (e.g. in tests)."""

    def __init__(
        self,
        config_dir_getter: Callable[[], str],
        *,
        ffmpeg_getter: Callable[[], str | None] | None = None,
        ffprobe_getter: Callable[[], str | None] | None = None,
        fonts_dir_getter: Callable[[], str | None] | None = None,
        llm_provider: LlmProvider | None = None,
    ) -> None:
        self._config_dir_getter = config_dir_getter
        self._ffmpeg_getter = ffmpeg_getter
        self._ffprobe_getter = ffprobe_getter
        self._fonts_dir_getter = fonts_dir_getter
        self._llm_provider = llm_provider
        self._lock = threading.RLock()
        self._cached_dir: Path | None = None
        self._runtime: V4LiveRuntime | None = None

    def get(self) -> V4LiveRuntime:
        target = Path(self._config_dir_getter()).resolve()
        with self._lock:
            if self._runtime is not None and self._cached_dir == target:
                return self._runtime
            ffmpeg = self._ffmpeg_getter() if self._ffmpeg_getter is not None else None
            ffprobe = self._ffprobe_getter() if self._ffprobe_getter is not None else None
            fonts_raw = self._fonts_dir_getter() if self._fonts_dir_getter is not None else None
            fonts = fonts_raw if fonts_raw and os.path.isdir(fonts_raw) else None
            self._runtime = create_v4_live_runtime(
                target,
                ffmpeg_path=ffmpeg or None,
                ffprobe_path=ffprobe or None,
                fonts_dir=fonts,
                llm_provider=self._llm_provider,
            )
            self._cached_dir = target
            return self._runtime

    def reset(self) -> None:
        with self._lock:
            self._runtime = None
            self._cached_dir = None


__all__ = [
    "V3HostLlmProvider",
    "V4LiveRuntime",
    "V4RuntimeManager",
    "create_v4_live_runtime",
]
