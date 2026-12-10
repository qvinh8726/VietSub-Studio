"""Tests for Self-Healing QcAutoFixer proving score rises from < 60 to >= 90 in 1 round."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from threading import Event

from vietsub.v4.contracts.project import (
    AudioConfig,
    CueTtsState,
    CueV4,
    ProjectV4,
    VoiceCastEntry,
)
from vietsub.v4.interfaces.audio import AudioMixResult, ShortenFn, VocalIsolationResult
from vietsub.v4.interfaces.qc import IQcAutoFixer
from vietsub.v4.mocks.fixtures import sample_project_v4, sample_series_profile_v4
from vietsub.v4.mocks.providers import (
    MockDynamicMaskBuilder,
    MockMultiZoneOcrEngine,
    MockSemanticLineBreaker,
    MockSpeakerDiarizer,
    MockSubtitleRendererV4,
    MockVocalIsolator,
)
from vietsub.v4.qc_mcp.auto_fixer import QcAutoFixer, normalize_cjk_punctuation
from vietsub.v4.qc_mcp.providers import CallableLlmProvider, RegistryVisualProvider
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine


class _DiskWritingMockAudioProvider:
    """Mock AudioProvider that writes real WAV files on disk and normalizes loudness."""

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = out_dir
        self.single_cue_calls: list[str] = []
        self.mix_calls: int = 0
        self._diarizer = MockSpeakerDiarizer()
        self._isolator = MockVocalIsolator()

    def _write_wav(self, cue_id: str) -> str:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        path = self.out_dir / f"{cue_id}.wav"
        path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        return str(path)

    def diarize(self, audio_path: str, cues: Sequence[CueV4], *, cancel: Event | None = None, on_progress: object = None) -> list[CueV4]:
        _ = on_progress
        return self._diarizer.diarize(audio_path, cues, cancel=cancel)

    def isolate(self, audio_path: str, output_dir: str, config: AudioConfig, *, cancel: Event | None = None, on_progress: object = None) -> VocalIsolationResult:
        _ = on_progress
        return self._isolator.isolate(audio_path, output_dir, config, cancel=cancel)

    def synthesize_cues(
        self,
        cues: Sequence[CueV4],
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
        *,
        shorten_callback: ShortenFn | None = None,
        cancel: Event | None = None,
        on_progress: object = None,
    ) -> list[CueV4]:
        _ = (voice_cast, audio_config, output_dir, shorten_callback, cancel, on_progress)
        return [self.synthesize_single_cue(cue, voice_cast, audio_config, output_dir) for cue in cues]

    def synthesize_single_cue(
        self,
        cue: CueV4,
        voice_cast: Mapping[str, VoiceCastEntry],
        audio_config: AudioConfig,
        output_dir: str,
    ) -> CueV4:
        _ = (voice_cast, output_dir)
        self.single_cue_calls.append(cue.id)
        cloned = copy.deepcopy(cue)
        window_ms = max(400, cloned.end_ms - cloned.start_ms)
        est_ms = max(300, len(cloned.translated_text) * 55)
        ratio = round(min(audio_config.max_tts_speed, max(1.0, est_ms / window_ms)), 2)
        cloned.tts = CueTtsState(
            audio_path=self._write_wav(cloned.id),
            duration_ms=min(window_ms, est_ms),
            speed_ratio=ratio,
            lane_index=0,
            pitch_shift=0.0,
            status="ready",
            auto_shortened_count=cloned.tts.auto_shortened_count,
        )
        return cloned

    def mix_tracks(
        self,
        source_audio_path: str,
        instrumental_path: str | None,
        cues: Sequence[CueV4],
        config: AudioConfig,
        output_wav_path: str,
        *,
        cancel: Event | None = None,
        on_progress: object = None,
    ) -> AudioMixResult:
        _ = (source_audio_path, instrumental_path, cues, cancel, on_progress)
        self.mix_calls += 1
        return AudioMixResult(
            output_path=output_wav_path,
            measured_lufs=config.target_lufs,
            peak_dbfs=-1.1,
            duration_ms=20_000,
        )


class QcAutoFixerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _broken_project(self) -> ProjectV4:
        project = sample_project_v4("proj_broken")
        project.qc_report.measured_lufs = -19.0
        wav_ok = self.root / "tts" / "ok.wav"
        wav_ok.parent.mkdir(parents=True, exist_ok=True)
        wav_ok.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt ")
        ok_path = str(wav_ok)

        project.cues = [
            # HANZI_LEAK + CJK_PUNCTUATION
            CueV4(
                id="cue_0001",
                index=1,
                start_ms=1000,
                end_ms=4200,
                raw_text="三十年河东，三十年河西！",
                translated_text="Ba mươi năm 河东，ba mươi năm Hà Tây！",
                formatted_lines=["Ba mươi năm 河东，ba mươi năm Hà Tây！"],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path=ok_path, duration_ms=2500, speed_ratio=1.0, status="ready"),
            ),
            # GLOSSARY_MISMATCH + TTS_SPEED_CRITICAL + TIMING_OVERLAP_SAME_SPEAKER with cue_0003
            CueV4(
                id="cue_0002",
                index=2,
                start_ms=4500,
                end_ms=7600,
                raw_text="萧炎运转斗气！",
                translated_text="Tiêu Viêm đang vận chuyển một nguồn nội lực vô cùng mạnh mẽ khắp toàn thân ngay lúc này!",
                formatted_lines=["Dòng 1", "Dòng 2", "Dòng 3 bị tràn"],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path=ok_path, duration_ms=3000, speed_ratio=1.82, status="ready"),
            ),
            # Overlapped by cue_0002 + MISSING_TTS_AUDIO
            CueV4(
                id="cue_0003",
                index=3,
                start_ms=7000,
                end_ms=10200,
                raw_text="药老说别冲动。",
                translated_text="Dược Lão bảo đừng nóng nảy.",
                formatted_lines=["Dòng 1", "Dòng 2", "Dòng 3"],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path="", duration_ms=0, speed_ratio=1.0, status="pending"),
            ),
        ]
        return project

    def test_autofix_raises_score_from_below_60_to_above_90_in_one_round(self) -> None:
        project = self._broken_project()
        profile = sample_series_profile_v4()
        llm_calls: list[str] = []

        def fake_llm(_system: str, user_prompt: str) -> str:
            llm_calls.append(user_prompt)
            return json.dumps(
                {
                    "repairs": [
                        {"cue_id": "cue_0001", "translated_text": "Ba mươi năm Hà Đông, ba mươi năm Hà Tây!"},
                        {"cue_id": "cue_0002", "translated_text": "Tiêu Viêm vận chuyển Đấu Khí!"},
                    ]
                },
                ensure_ascii=False,
            )

        audio = _DiskWritingMockAudioProvider(self.root / "tts_fixed")
        visual = RegistryVisualProvider(
            ocr_engine=MockMultiZoneOcrEngine(),
            mask_builder=MockDynamicMaskBuilder(),
            line_breaker=MockSemanticLineBreaker(),
            renderer=MockSubtitleRendererV4(),
        )
        analyzer = QcGuardEngine(verify_tts_files=True)
        fixer = QcAutoFixer(
            analyzer=analyzer,
            llm_provider=CallableLlmProvider(fake_llm),
            audio_provider=audio,
            visual_provider=visual,
            tts_output_dir=str(self.root / "tts_fixed"),
        )
        self.assertIsInstance(fixer, IQcAutoFixer)

        report = fixer.auto_fix_qc(
            project,
            series_profile=profile,
            max_rounds=1,
            measured_lufs=-19.0,
            true_peak_dbtp=-0.3,
        )

        # Must start well below 60 and reach >= 90 (here 100.0) in a single round!
        self.assertLess(report.before_score, 60.0)
        self.assertGreaterEqual(report.after_score, 90.0)
        self.assertEqual(report.after_score, 100.0)
        self.assertTrue(report.passed)
        self.assertEqual(report.rounds_run, 1)
        self.assertEqual(len(report.remaining_issues), 0)
        self.assertGreaterEqual(len(report.fixed_issues), 7)

        # Single batch LLM call for all text-defect cues + audio resynth + loudness mix!
        self.assertEqual(len(llm_calls), 1)
        self.assertIn("cue_0001", audio.single_cue_calls)
        self.assertIn("cue_0002", audio.single_cue_calls)
        self.assertIn("cue_0003", audio.single_cue_calls)
        self.assertEqual(audio.mix_calls, 1)

        # Verify timing overlap repaired cleanly
        c2 = report.project.find_cue("cue_0002")
        c3 = report.project.find_cue("cue_0003")
        self.assertIsNotNone(c2)
        self.assertIsNotNone(c3)
        if c2 is not None and c3 is not None:
            self.assertLessEqual(c2.end_ms, c3.start_ms)
            self.assertLessEqual(len(c2.formatted_lines), 2)
            self.assertLessEqual(len(c3.formatted_lines), 2)

    def test_deterministic_fallback_without_llm_and_abc_auto_fix(self) -> None:
        self.assertEqual(
            normalize_cjk_punctuation("Xin chào，thế giới！【Cảnh báo】《Tuyệt》"),
            'Xin chào, thế giới! [Cảnh báo] "Tuyệt"',
        )
        project = self._broken_project()
        project.qc_report.measured_lufs = -14.0
        profile = sample_series_profile_v4()
        audio = _DiskWritingMockAudioProvider(self.root / "tts_fallback")
        fixer = QcAutoFixer(
            analyzer=QcGuardEngine(verify_tts_files=True),
            llm_provider=None,
            audio_provider=audio,
            tts_output_dir=str(self.root / "tts_fallback"),
        )
        updated, fixed_ids = fixer.auto_fix(project, series_profile=profile)
        self.assertGreaterEqual(len(fixed_ids), 4)
        self.assertGreaterEqual(updated.qc_report.score, 90.0)
        self.assertTrue(updated.qc_report.passed)


if __name__ == "__main__":
    unittest.main()
