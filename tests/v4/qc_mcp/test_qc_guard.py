"""Tests covering all 6 Pre-Publish QC Guard rule groups, scoring, and FFmpeg loudness parsing."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from vietsub.v4.contracts.project import CueTtsState, CueV4, ProjectV4
from vietsub.v4.interfaces.qc import IQcAnalyzer
from vietsub.v4.mocks.fixtures import sample_project_v4, sample_series_profile_v4
from vietsub.v4.qc_mcp.loudness import (
    FfmpegMediaProber,
    MediaMetrics,
    parse_ebur128_stderr,
    parse_ffprobe_durations,
    parse_loudnorm_stderr,
)
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine
from vietsub.v4.qc_mcp.qc_rules import compute_qc_score


def _write_dummy_wav(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Minimal non-empty RIFF/WAVE header bytes for disk presence verification.
    path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00\x80\xbb\x00\x00\x00\x77\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00")
    return str(path)


class _StubProber:
    def __init__(self, metrics: MediaMetrics) -> None:
        self._metrics = metrics

    def probe(self, media_path: str | Path) -> MediaMetrics:
        _ = media_path
        return self._metrics


class QcGuardEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _clean_project_with_wavs(self) -> ProjectV4:
        project = sample_project_v4("proj_clean")
        project.qc_report.measured_lufs = -14.0
        for cue in project.cues:
            cue.tts.audio_path = _write_dummy_wav(self.root / "tts" / f"{cue.id}.wav")
            cue.tts.status = "ready"
            cue.tts.speed_ratio = 1.05
        return project

    def test_clean_project_scores_100_and_passes(self) -> None:
        project = self._clean_project_with_wavs()
        profile = sample_series_profile_v4()
        engine = QcGuardEngine(verify_tts_files=True)
        self.assertIsInstance(engine, IQcAnalyzer)

        report = engine.analyze(project, series_profile=profile, measured_lufs=-14.0, true_peak_dbtp=-1.2)
        self.assertEqual(report.score, 100.0)
        self.assertTrue(report.passed)
        self.assertEqual(report.measured_lufs, -14.0)
        self.assertEqual(report.issues, [])

    def test_all_six_rule_groups_exact_codes_timestamps_and_scoring(self) -> None:
        project = self._clean_project_with_wavs()
        profile = sample_series_profile_v4()
        wav_ok = _write_dummy_wav(self.root / "tts" / "ok.wav")

        # Build a deterministic multi-defect cue set covering all 6 rule groups:
        project.video_meta.duration_ms = 20_000
        project.cues = [
            # Rule 1: HANZI_LEAK (error, -15) + CJK_PUNCTUATION (warning, -3) at 1000ms
            CueV4(
                id="cue_0001",
                index=1,
                start_ms=1000,
                end_ms=4000,
                raw_text="三十年河东",
                translated_text="Ba mươi năm 河东，đừng xem thường！",
                formatted_lines=["Ba mươi năm 河东，đừng xem thường！"],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path=wav_ok, duration_ms=2500, speed_ratio=1.0, status="ready"),
            ),
            # Rule 2: TTS_SPEED_HIGH (warning, -3) at 4200ms
            CueV4(
                id="cue_0002",
                index=2,
                start_ms=4200,
                end_ms=7200,
                raw_text="别冲动",
                translated_text="Bình tĩnh lại đi.",
                formatted_lines=["Bình tĩnh lại đi."],
                speaker_id="SPK_02",
                tts=CueTtsState(audio_path=wav_ok, duration_ms=2500, speed_ratio=1.55, status="ready"),
            ),
            # Rule 2: TTS_SPEED_CRITICAL (error, -15) + Rule 4d overlap with cue_0004 (same SPK_01!)
            CueV4(
                id="cue_0003",
                index=3,
                start_ms=7500,
                end_ms=11000,
                raw_text="快走",
                translated_text="Đi mau lên thôi.",
                formatted_lines=["Đi mau lên thôi."],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path=wav_ok, duration_ms=3000, speed_ratio=1.78, status="ready"),
            ),
            # Rule 4d: TIMING_OVERLAP_SAME_SPEAKER (error, -15) overlap at 10200ms + Rule 4c CUE_TOO_SHORT (warning, -3)
            CueV4(
                id="cue_0004",
                index=4,
                start_ms=10200,
                end_ms=10500,
                raw_text="嗯",
                translated_text="Ừ.",
                formatted_lines=["Ừ."],
                speaker_id="SPK_01",
                tts=CueTtsState(audio_path=wav_ok, duration_ms=250, speed_ratio=1.0, status="ready"),
            ),
            # Rule 4a: CPS_TOO_HIGH (warning, -3) + Rule 4b: LINE_OVERFLOW (warning, -3) at 11200ms
            CueV4(
                id="cue_0005",
                index=5,
                start_ms=11200,
                end_ms=12200,
                raw_text="长句子测试",
                translated_text="Một câu phụ đề cực kỳ dài chạy quá nhanh cho người xem đọc kịp",
                formatted_lines=["Dòng một rất dài", "Dòng hai rất dài", "Dòng ba bị tràn"],
                speaker_id="SPK_02",
                tts=CueTtsState(audio_path=wav_ok, duration_ms=900, speed_ratio=1.1, status="ready"),
            ),
            # Rule 5: GLOSSARY_MISMATCH (warning, -3) + Rule 6a: MISSING_TTS_AUDIO (error, -15) at 13000ms
            CueV4(
                id="cue_0006",
                index=6,
                start_ms=13000,
                end_ms=16000,
                raw_text="萧炎运转斗气！",
                translated_text="Tiêu Viêm vận chuyển nội lực!",
                formatted_lines=["Tiêu Viêm vận chuyển nội lực!"],
                speaker_id="SPK_02",
                tts=CueTtsState(audio_path=str(self.root / "tts" / "missing.wav"), duration_ms=2000, speed_ratio=1.0, status="ready"),
            ),
        ]

        # Rule 3: LOUDNESS_OUT_OF_RANGE (-18.5 LUFS) + TRUE_PEAK_CLIPPING (-0.2 dBTP)
        # Rule 6b: AUDIO_SUB_DRIFT (audio 21_200ms vs video 20_000ms -> 1200ms drift > 500ms)
        prober = _StubProber(
            MediaMetrics(
                measured_lufs=-18.5,
                true_peak_dbtp=-0.2,
                audio_duration_ms=21_200,
                video_duration_ms=20_000,
            )
        )
        engine = QcGuardEngine(media_prober=prober, verify_tts_files=True)
        fake_media = self.root / "out.mp4"
        fake_media.write_bytes(b"mp4")

        report = engine.analyze(project, series_profile=profile, media_path=fake_media)
        by_code = {issue.code: issue for issue in report.issues}

        expected_codes = {
            "HANZI_LEAK",
            "CJK_PUNCTUATION",
            "TTS_SPEED_HIGH",
            "TTS_SPEED_CRITICAL",
            "LOUDNESS_OUT_OF_RANGE",
            "TRUE_PEAK_CLIPPING",
            "CPS_TOO_HIGH",
            "LINE_OVERFLOW",
            "CUE_TOO_SHORT",
            "TIMING_OVERLAP_SAME_SPEAKER",
            "GLOSSARY_MISMATCH",
            "MISSING_TTS_AUDIO",
            "AUDIO_SUB_DRIFT",
        }
        self.assertEqual(set(by_code), expected_codes)

        # Verify exact timestamps & cue_ids & auto_fixable flags
        self.assertEqual((by_code["HANZI_LEAK"].cue_id, by_code["HANZI_LEAK"].timestamp_ms, by_code["HANZI_LEAK"].severity), ("cue_0001", 1000, "error"))
        self.assertTrue(by_code["HANZI_LEAK"].auto_fixable)
        self.assertEqual((by_code["CJK_PUNCTUATION"].cue_id, by_code["CJK_PUNCTUATION"].timestamp_ms, by_code["CJK_PUNCTUATION"].severity), ("cue_0001", 1000, "warning"))
        self.assertTrue(by_code["CJK_PUNCTUATION"].auto_fixable)
        self.assertEqual((by_code["TTS_SPEED_HIGH"].cue_id, by_code["TTS_SPEED_HIGH"].timestamp_ms, by_code["TTS_SPEED_HIGH"].severity), ("cue_0002", 4200, "warning"))
        self.assertEqual((by_code["TTS_SPEED_CRITICAL"].cue_id, by_code["TTS_SPEED_CRITICAL"].timestamp_ms, by_code["TTS_SPEED_CRITICAL"].severity), ("cue_0003", 7500, "error"))
        self.assertEqual((by_code["TIMING_OVERLAP_SAME_SPEAKER"].cue_id, by_code["TIMING_OVERLAP_SAME_SPEAKER"].timestamp_ms, by_code["TIMING_OVERLAP_SAME_SPEAKER"].severity), ("cue_0003", 10200, "error"))
        self.assertEqual((by_code["CUE_TOO_SHORT"].cue_id, by_code["CUE_TOO_SHORT"].timestamp_ms), ("cue_0004", 10200))
        self.assertEqual((by_code["CPS_TOO_HIGH"].cue_id, by_code["CPS_TOO_HIGH"].timestamp_ms), ("cue_0005", 11200))
        self.assertEqual((by_code["LINE_OVERFLOW"].cue_id, by_code["LINE_OVERFLOW"].timestamp_ms), ("cue_0005", 11200))
        self.assertEqual((by_code["GLOSSARY_MISMATCH"].cue_id, by_code["GLOSSARY_MISMATCH"].timestamp_ms, by_code["GLOSSARY_MISMATCH"].severity), ("cue_0006", 13000, "warning"))
        self.assertEqual((by_code["MISSING_TTS_AUDIO"].cue_id, by_code["MISSING_TTS_AUDIO"].timestamp_ms, by_code["MISSING_TTS_AUDIO"].severity), ("cue_0006", 13000, "error"))
        self.assertEqual((by_code["LOUDNESS_OUT_OF_RANGE"].severity, by_code["LOUDNESS_OUT_OF_RANGE"].auto_fixable), ("error", True))
        self.assertEqual((by_code["TRUE_PEAK_CLIPPING"].severity, by_code["TRUE_PEAK_CLIPPING"].auto_fixable), ("error", True))
        self.assertEqual(by_code["AUDIO_SUB_DRIFT"].severity, "error")

        # 7 errors (-105) + 6 warnings (-18) => floor 0.0, passed=False
        self.assertEqual(report.score, 0.0)
        self.assertFalse(report.passed)
        self.assertEqual(report.measured_lufs, -18.5)

    def test_exact_score_formula_and_pass_threshold(self) -> None:
        project = self._clean_project_with_wavs()
        # 1 warning (TTS_SPEED_HIGH) -> 100 - 3 = 97 -> passed=True
        project.cues[0].tts.speed_ratio = 1.50
        engine = QcGuardEngine(verify_tts_files=True)
        r1 = engine.analyze(project, measured_lufs=-14.0, true_peak_dbtp=-1.0)
        self.assertEqual(r1.score, 97.0)
        self.assertTrue(r1.passed)

        # 1 error (TTS_SPEED_CRITICAL) -> 100 - 15 = 85 -> passed=False because error_count > 0
        project.cues[0].tts.speed_ratio = 1.70
        r2 = engine.analyze(project, measured_lufs=-14.0, true_peak_dbtp=-1.0)
        self.assertEqual(r2.score, 85.0)
        self.assertFalse(r2.passed)

        # Different speakers overlapping must NOT trigger TIMING_OVERLAP_SAME_SPEAKER
        project.cues[0].tts.speed_ratio = 1.0
        project.cues[0].speaker_id = "SPK_01"
        project.cues[0].end_ms = 5000
        project.cues[1].speaker_id = "SPK_02"
        project.cues[1].start_ms = 4500
        r3 = engine.analyze(project, measured_lufs=-14.0, true_peak_dbtp=-1.0)
        self.assertEqual(r3.score, 100.0)
        self.assertTrue(r3.passed)

        # 7 warnings -> 100 - 21 = 79 -> passed=False because score < 80
        from vietsub.v4.contracts.project import QcIssue

        seven_warnings = [
            QcIssue(id=f"w_{i}", severity="warning", code="CPS_TOO_HIGH", message="fast")
            for i in range(7)
        ]
        score, passed = compute_qc_score(seven_warnings)
        self.assertEqual(score, 79.0)
        self.assertFalse(passed)

    def test_ffmpeg_loudnorm_ebur128_and_ffprobe_parsers(self) -> None:
        loudnorm_stderr = (
            "[Parsed_loudnorm_0 @ 000001] {\n"
            '  "input_i" : "-14.25",\n'
            '  "input_tp" : "-1.10",\n'
            '  "input_lra" : "5.40"\n'
            "}\n"
        )
        self.assertEqual(parse_loudnorm_stderr(loudnorm_stderr), (-14.25, -1.1))

        ebur_stderr = "  Summary:\n    Integrated loudness:\n      I:         -16.4 LUFS\n    True peak:\n      Peak:       -0.3 dBFS\n"
        self.assertEqual(parse_ebur128_stderr(ebur_stderr), (-16.4, -0.3))

        ffprobe_json = (
            '{"streams":[{"codec_type":"video","duration":"12.000"},{"codec_type":"audio","duration":"12.800"}],'
            '"format":{"duration":"12.800"}}'
        )
        self.assertEqual(parse_ffprobe_durations(ffprobe_json), (12800, 12000))

        media_file = self.root / "clip.mp4"
        media_file.write_bytes(b"fake-media")

        def fake_runner(argv: object, timeout: float) -> subprocess.CompletedProcess[str]:
            _ = timeout
            cmd = list(argv) if isinstance(argv, (list, tuple)) else []
            if "ffprobe" in str(cmd[0]):
                return subprocess.CompletedProcess(cmd, 0, stdout=ffprobe_json, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr=loudnorm_stderr)

        prober = FfmpegMediaProber(ffmpeg_bin="ffmpeg", ffprobe_bin="ffprobe", runner=fake_runner)
        metrics = prober.probe(media_file)
        self.assertEqual(metrics.measured_lufs, -14.25)
        self.assertEqual(metrics.true_peak_dbtp, -1.1)
        self.assertEqual(metrics.audio_duration_ms, 12800)
        self.assertEqual(metrics.video_duration_ms, 12000)


if __name__ == "__main__":
    unittest.main()
