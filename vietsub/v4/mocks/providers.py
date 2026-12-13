"""Deterministic mock implementations of every frozen v4 interface.

Enables ``agent3-ui`` and ``agent4-qc-mcp`` to run and test independently without
waiting for ``agent1-visual`` or ``agent2-audio``.
"""
from __future__ import annotations

import copy
import re
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from threading import Event

from vietsub.v4.contracts.events import InMemoryEventBus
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
    SubtitleStylePreset,
    VideoMeta,
    VoiceCastEntry,
)
from vietsub.v4.contracts.series import (
    ContinuityMemory,
    EpisodeSummary,
    GlossaryTerm,
    SeriesProfileV4,
)
from vietsub.v4.contracts.style_preset import StylePresetFileV4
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
from vietsub.v4.mocks.fixtures import (
    sample_project_v4,
    sample_series_profile_v4,
    sample_style_preset_v4,
)

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def _notify(callback: ProgressFn | None, pct: float, message: str) -> None:
    if callback is not None:
        callback(pct, message)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


class MockMultiZoneOcrEngine(IMultiZoneOcrEngine):
    def extract_cues(
        self,
        video_path: str,
        zones: Sequence[OcrZone],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        _ = (video_path, cancel)
        enabled = [zone for zone in zones if zone.enabled]
        _notify(on_progress, 25.0, f"Mock OCR scanning {len(enabled)} zone(s)")
        cues = [
            CueV4(
                id=f"cue_{idx:04d}",
                index=idx,
                start_ms=idx * 3000 - 2000,
                end_ms=idx * 3000 + 500,
                raw_text=f"第{idx}句测试字幕",
                translated_text="",
                ocr_bboxes=[[int(zone.x * 1920), int(zone.y * 1080), max(1, int(zone.w * 1920)), max(1, int(zone.h * 1080))]],
            )
            for idx, zone in enumerate(enabled or [OcrZone(id="ocr_auto", x=0.1, y=0.8, w=0.8, h=0.14)], start=1)
        ]
        _notify(on_progress, 100.0, f"Mock OCR completed ({len(cues)} cues)")
        return cues


class MockDynamicMaskBuilder(IDynamicMaskBuilder):
    def build_mask_filtergraph(
        self,
        video_meta: VideoMeta,
        blur_zones: Sequence[BlurZone],
        cues: Sequence[CueV4],
    ) -> MaskPreviewResult:
        enabled = [zone for zone in blur_zones if zone.enabled]
        dynamic = [zone for zone in enabled if zone.mode == "dynamic"]
        width = video_meta.width or 1920
        height = video_meta.height or 1080
        segments: list[str] = []
        for idx, zone in enumerate(enabled):
            x = int(zone.x * width)
            y = int(zone.y * height)
            w = max(2, int(zone.w * width))
            h = max(2, int(zone.h * height))
            segments.append(
                f"crop={w}:{h}:{x}:{y},gblur=sigma={zone.blur_sigma:g}[mask_{idx}]"
            )
        warnings: list[str] = []
        if dynamic and not any(cue.ocr_bboxes for cue in cues):
            warnings.append("Dynamic blur zone configured without per-cue ocr_bboxes; falling back to static bounds.")
        return MaskPreviewResult(
            filtergraph=";".join(segments) if segments else "null",
            active_zone_count=len(enabled),
            dynamic_zone_count=len(dynamic),
            warnings=warnings,
        )


class MockSemanticLineBreaker(ISemanticLineBreaker):
    def format_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[CueV4]:
        limit = style.max_chars_per_line
        terms = [term.target for term in glossary if term.target]
        updated: list[CueV4] = []
        for cue in cues:
            cloned = copy.deepcopy(cue)
            words = cloned.translated_text.split()
            lines: list[str] = []
            current = ""
            for word in words:
                candidate = f"{current} {word}".strip()
                if current and len(candidate) > limit and len(lines) + 1 < style.max_lines:
                    lines.append(current)
                    current = word
                else:
                    current = candidate
            if current:
                lines.append(current)
            cloned.formatted_lines = lines
            keywords = list(cloned.keywords)
            existing_words = {kw.word.casefold() for kw in keywords}
            for target in terms:
                if target in cloned.translated_text and target.casefold() not in existing_words:
                    keywords.append(KeywordHighlight(word=target, style_tag="glossary", color=style.highlight_color))
                    existing_words.add(target.casefold())
            cloned.keywords = keywords
            updated.append(cloned)
        return updated


class MockSubtitleRendererV4(ISubtitleRendererV4):
    def generate_ass(self, project: ProjectV4, output_ass_path: str) -> str:
        project.validate()
        return output_ass_path

    def render_video(
        self,
        project: ProjectV4,
        output_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> RenderState:
        _ = cancel
        project.validate()
        _notify(on_progress, 10.0, "Mock render starting")
        _notify(on_progress, 60.0, "Mock encoding video")
        _notify(on_progress, 100.0, "Mock render finished")
        return RenderState(
            status="success",
            progress_pct=100.0,
            output_path=output_path,
            error="",
            phase="done",
            encoder="mock_x264",
        )


class MockSpeakerDiarizer(ISpeakerDiarizer):
    def diarize(
        self,
        audio_path: str,
        cues: Sequence[CueV4],
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        _ = (audio_path, cancel)
        _notify(on_progress, 30.0, "Mock diarization clustering speakers")
        result: list[CueV4] = []
        for pos, cue in enumerate(cues):
            cloned = copy.deepcopy(cue)
            if not cloned.speaker_id:
                cloned.speaker_id = f"SPK_{(pos % 2) + 1:02d}"
            result.append(cloned)
        _notify(on_progress, 100.0, f"Mock diarization assigned {len(result)} cues")
        return result


class MockVocalIsolator(IVocalIsolator):
    def isolate(
        self,
        audio_path: str,
        output_dir: str,
        config: AudioConfig,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> VocalIsolationResult:
        _ = (audio_path, cancel)
        _notify(on_progress, 50.0, f"Mock isolating vocals with {config.model_name}")
        _notify(on_progress, 100.0, "Mock vocal isolation completed")
        base = output_dir.rstrip("/\\")
        return VocalIsolationResult(
            vocals_path=f"{base}/vocals.wav",
            instrumental_path=f"{base}/instrumental.wav",
            model_name=config.model_name,
            duration_ms=180_000,
        )


class MockMultiVoiceTtsEngine(IMultiVoiceTtsEngine):
    def synthesize_cues(
        self,
        cues: Sequence[CueV4],
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
        *,
        shorten_callback: ShortenFn | None = None,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> list[CueV4]:
        _ = (voice_cast, cancel)
        base = output_dir.rstrip("/\\")
        result: list[CueV4] = []
        total = max(1, len(cues))
        for pos, cue in enumerate(cues, start=1):
            cloned = copy.deepcopy(cue)
            window_ms = max(1, cloned.end_ms - cloned.start_ms)
            est_ms = max(300, len(cloned.translated_text) * 70)
            ratio = round(min(2.0, max(1.0, est_ms / window_ms)), 2)
            shortened_count = cloned.tts.auto_shortened_count
            if ratio > audio_config.max_tts_speed and shorten_callback is not None:
                cloned.translated_text = shorten_callback(cloned, audio_config.max_tts_speed)
                shortened_count += 1
                ratio = round(min(audio_config.max_tts_speed, ratio), 2)
            cloned.tts = CueTtsState(
                audio_path=f"{base}/{cloned.id}.wav",
                duration_ms=min(window_ms, est_ms),
                speed_ratio=ratio,
                lane_index=pos % 2,
                pitch_shift=0.0,
                status="ready" if cloned.translated_text.strip() else "skipped",
                auto_shortened_count=shortened_count,
            )
            result.append(cloned)
            _notify(on_progress, round(pos / total * 100.0, 1), f"Mock TTS {pos}/{total}")
        return result


class MockHybridAudioMixer(IHybridAudioMixer):
    def mix_tracks(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        config: AudioConfig,
        output_wav_path: str,
        *,
        cancel: Event | None = None,
        on_progress: ProgressFn | None = None,
    ) -> AudioMixResult:
        _ = (source_audio_path, instrumental_path, cancel)
        _notify(on_progress, 50.0, "Mock hybrid gating & ducking")
        duration = max((cue.end_ms for cue in cues), default=0)
        _notify(on_progress, 100.0, "Mock loudness normalization done")
        return AudioMixResult(
            output_path=output_wav_path,
            measured_lufs=config.target_lufs,
            peak_dbfs=-1.0,
            duration_ms=duration,
        )


class MockQcAnalyzer(IQcAnalyzer):
    def analyze(
        self,
        project: ProjectV4,
        *,
        series_profile: SeriesProfileV4 | None = None,
    ) -> QcReport:
        _ = series_profile
        issues: list[QcIssue] = []
        seq = 1
        for cue in project.cues:
            if _CJK_RE.search(cue.translated_text):
                issues.append(QcIssue(
                    id=f"qc_{seq:03d}",
                    severity="error",
                    code="UNTRANSLATED_CJK",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    message="Phụ đề tiếng Việt vẫn còn sót ký tự Hán.",
                    auto_fixable=False,
                ))
                seq += 1
            if cue.tts.speed_ratio > project.audio_config.max_tts_speed:
                issues.append(QcIssue(
                    id=f"qc_{seq:03d}",
                    severity="warning",
                    code="TTS_SPEED_EXCEEDED",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    message=f"Tốc độ TTS ({cue.tts.speed_ratio}x) vượt ngưỡng {project.audio_config.max_tts_speed}x.",
                    auto_fixable=True,
                ))
                seq += 1
            if cue.translated_text.strip() and not cue.formatted_lines:
                issues.append(QcIssue(
                    id=f"qc_{seq:03d}",
                    severity="info",
                    code="MISSING_LINE_BREAKS",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    message="Cue chưa có formatted_lines.",
                    auto_fixable=True,
                ))
                seq += 1
        penalty = sum(15.0 if item.severity in ("error", "critical") else 5.0 if item.severity == "warning" else 1.0
                      for item in issues)
        score = max(0.0, round(100.0 - penalty, 1))
        has_blocking = any(item.severity in ("error", "critical") for item in issues)
        report = QcReport(
            score=score,
            passed=not has_blocking,
            measured_lufs=project.audio_config.target_lufs,
            issues=issues,
            checked_at=_now_iso(),
        )
        report.validate()
        return report


class MockQcAutoFixer(IQcAutoFixer):
    def auto_fix(
        self,
        project: ProjectV4,
        issue_ids: Sequence[str] | None = None,
        *,
        series_profile: SeriesProfileV4 | None = None,
    ) -> tuple[ProjectV4, list[str]]:
        _ = series_profile
        cloned = copy.deepcopy(project)
        target_ids = set(issue_ids) if issue_ids is not None else None
        fixed: list[str] = []
        remaining: list[QcIssue] = []
        for issue in cloned.qc_report.issues:
            wants_fix = target_ids is None or issue.id in target_ids
            if issue.auto_fixable and wants_fix and issue.cue_id:
                cue = cloned.find_cue(issue.cue_id)
                if cue is not None:
                    if issue.code == "MISSING_LINE_BREAKS":
                        cue.formatted_lines = [line.strip() for line in cue.translated_text.splitlines() if line.strip()]
                        fixed.append(issue.id)
                        continue
                    if issue.code == "TTS_SPEED_EXCEEDED":
                        cue.tts.speed_ratio = cloned.audio_config.max_tts_speed
                        cue.tts.auto_shortened_count += 1
                        fixed.append(issue.id)
                        continue
            remaining.append(issue)
        cloned.qc_report.issues = remaining
        cloned.qc_report.passed = not any(item.severity in ("error", "critical") for item in remaining)
        cloned.qc_report.score = min(100.0, round(cloned.qc_report.score + len(fixed) * 5.0, 1))
        cloned.validate()
        return cloned, fixed


class MockContinuityMemoryManager(IContinuityMemoryManager):
    def extract_memory_delta(
        self,
        project: ProjectV4,
        series_profile: SeriesProfileV4,
    ) -> ContinuityMemory:
        ep_num = project.episode_number if project.episode_number is not None else (
            max((ep.episode_number for ep in series_profile.continuity_memory.episode_summaries), default=0) + 1
        )
        snippet = " ".join(cue.translated_text for cue in project.cues[:3]).strip() or "Tóm tắt tự động."
        summary = EpisodeSummary(
            episode_number=ep_num,
            title=project.project_name or f"Tập {ep_num}",
            summary=snippet[:400],
            key_events=[f"Hoàn tất tập {ep_num}"],
            updated_at=_now_iso(),
        )
        return series_profile.continuity_memory.record_episode_summary(summary)

    def build_translation_context(
        self,
        series_profile: SeriesProfileV4,
        episode_number: int | None = None,
    ) -> str:
        header = f"Series: {series_profile.series_name}"
        if episode_number is not None:
            header += f" (Tập {episode_number})"
        lines = [header]
        for rule in series_profile.continuity_memory.pronoun_matrix:
            lines.append(f"- {rule.speaker} -> {rule.listener}: {rule.self_pronoun}/{rule.address_pronoun}")
        for ep in series_profile.continuity_memory.episode_summaries[-3:]:
            lines.append(f"- Tập {ep.episode_number}: {ep.summary}")
        return "\n".join(lines)


class InMemoryProjectRepository(IProjectV4Repository):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, ProjectV4] = {}

    def get(self, project_id: str) -> ProjectV4 | None:
        with self._lock:
            item = self._items.get(project_id)
            return copy.deepcopy(item) if item is not None else None

    def list_all(self) -> list[ProjectV4]:
        with self._lock:
            return [copy.deepcopy(item) for item in self._items.values()]

    def save(self, project: ProjectV4) -> ProjectV4:
        project.validate()
        with self._lock:
            stored = copy.deepcopy(project)
            self._items[stored.project_id] = stored
            return copy.deepcopy(stored)

    def delete(self, project_id: str) -> bool:
        with self._lock:
            return self._items.pop(project_id, None) is not None


class InMemorySeriesRepository(ISeriesProfileRepository):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, SeriesProfileV4] = {}

    def get(self, profile_id: str) -> SeriesProfileV4 | None:
        with self._lock:
            item = self._items.get(profile_id)
            return copy.deepcopy(item) if item is not None else None

    def list_all(self) -> list[SeriesProfileV4]:
        with self._lock:
            return [copy.deepcopy(item) for item in self._items.values()]

    def save(self, profile: SeriesProfileV4) -> SeriesProfileV4:
        profile.validate()
        with self._lock:
            stored = copy.deepcopy(profile)
            self._items[stored.profile_id] = stored
            return copy.deepcopy(stored)

    def delete(self, profile_id: str) -> bool:
        with self._lock:
            return self._items.pop(profile_id, None) is not None


class InMemoryStylePresetRepository(IStylePresetRepository):
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, StylePresetFileV4] = {}

    def get(self, preset_id: str) -> StylePresetFileV4 | None:
        with self._lock:
            item = self._items.get(preset_id)
            return copy.deepcopy(item) if item is not None else None

    def list_all(self) -> list[StylePresetFileV4]:
        with self._lock:
            return [copy.deepcopy(item) for item in self._items.values()]

    def save(self, preset: StylePresetFileV4) -> StylePresetFileV4:
        preset.validate()
        with self._lock:
            stored = copy.deepcopy(preset)
            self._items[stored.preset_id] = stored
            return copy.deepcopy(stored)

    def delete(self, preset_id: str) -> bool:
        with self._lock:
            return self._items.pop(preset_id, None) is not None


@dataclass
class V4ServiceRegistry:
    """Dependency container wiring repositories, pipeline interfaces and the event bus."""

    projects: IProjectV4Repository
    series_profiles: ISeriesProfileRepository
    style_presets: IStylePresetRepository
    event_bus: InMemoryEventBus
    ocr_engine: IMultiZoneOcrEngine
    mask_builder: IDynamicMaskBuilder
    line_breaker: ISemanticLineBreaker
    renderer: ISubtitleRendererV4
    diarizer: ISpeakerDiarizer
    vocal_isolator: IVocalIsolator
    tts_engine: IMultiVoiceTtsEngine
    audio_mixer: IHybridAudioMixer
    qc_analyzer: IQcAnalyzer
    qc_fixer: IQcAutoFixer
    continuity_manager: IContinuityMemoryManager


def create_mock_registry(*, seed_demo: bool = True) -> V4ServiceRegistry:
    """Build a self-contained mock registry pre-seeded with realistic demo data."""
    projects = InMemoryProjectRepository()
    series = InMemorySeriesRepository()
    styles = InMemoryStylePresetRepository()
    if seed_demo:
        projects.save(sample_project_v4())
        series.save(sample_series_profile_v4())
        styles.save(sample_style_preset_v4())
    return V4ServiceRegistry(
        projects=projects,
        series_profiles=series,
        style_presets=styles,
        event_bus=InMemoryEventBus(),
        ocr_engine=MockMultiZoneOcrEngine(),
        mask_builder=MockDynamicMaskBuilder(),
        line_breaker=MockSemanticLineBreaker(),
        renderer=MockSubtitleRendererV4(),
        diarizer=MockSpeakerDiarizer(),
        vocal_isolator=MockVocalIsolator(),
        tts_engine=MockMultiVoiceTtsEngine(),
        audio_mixer=MockHybridAudioMixer(),
        qc_analyzer=MockQcAnalyzer(),
        qc_fixer=MockQcAutoFixer(),
        continuity_manager=MockContinuityMemoryManager(),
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
]
