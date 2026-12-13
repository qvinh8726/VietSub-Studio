"""Pre-Publish QC Guard Engine implementing frozen ``IQcAnalyzer``."""
from __future__ import annotations

import os
from pathlib import Path

from vietsub.v4.contracts.project import ProjectV4, QcReport
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.interfaces.qc import IQcAnalyzer
from vietsub.v4.qc_mcp.loudness import FfmpegMediaProber, MediaMetrics, MediaProber
from vietsub.v4.qc_mcp.providers import now_iso
from vietsub.v4.qc_mcp.qc_rules import (
    RawQcFinding,
    assign_issue_ids,
    check_audio_sub_drift,
    check_cps,
    check_cue_too_short,
    check_glossary_mismatch,
    check_hanzi_and_cjk_punctuation,
    check_line_overflow,
    check_loudness_and_peak,
    check_missing_tts_audio,
    check_same_speaker_overlap,
    check_tts_speed,
    compute_qc_score,
)

QcReportV4 = QcReport


class QcGuardEngine(IQcAnalyzer):
    """Comprehensive pre-publish QC scanner producing validated ``QcReport`` snapshots."""

    def __init__(
        self,
        *,
        media_prober: MediaProber | None = None,
        verify_tts_files: bool = True,
        probe_output_media: bool = False,
    ) -> None:
        self._media_prober: MediaProber = media_prober if media_prober is not None else FfmpegMediaProber()
        self._verify_tts_files = verify_tts_files
        self._probe_output_media = probe_output_media

    def _probe_media_if_requested(
        self,
        project: ProjectV4,
        media_path: str | os.PathLike[str] | None,
    ) -> MediaMetrics:
        target: str | os.PathLike[str] | None = media_path
        if target is None and self._probe_output_media and project.render_state.output_path:
            candidate = Path(project.render_state.output_path)
            if candidate.is_file():
                target = candidate
        if target is None:
            return MediaMetrics()
        return self._media_prober.probe(target)

    def analyze(
        self,
        project: ProjectV4,
        *,
        series_profile: SeriesProfileV4 | None = None,
        media_path: str | os.PathLike[str] | None = None,
        measured_lufs: float | None = None,
        true_peak_dbtp: float | None = None,
        audio_duration_ms: int | None = None,
        video_duration_ms: int | None = None,
        verify_tts_files: bool | None = None,
    ) -> QcReport:
        """Scan ``project`` across all 6 QC rule groups without mutating files or input objects."""
        project.validate()
        if series_profile is not None:
            series_profile.validate()

        metrics = self._probe_media_if_requested(project, media_path)
        effective_lufs = (
            measured_lufs
            if measured_lufs is not None
            else (metrics.measured_lufs if metrics.measured_lufs is not None else project.qc_report.measured_lufs)
        )
        effective_peak = (
            true_peak_dbtp
            if true_peak_dbtp is not None
            else (metrics.true_peak_dbtp if metrics.true_peak_dbtp is not None else project.qc_report.true_peak_dbtp)
        )
        effective_audio_ms = audio_duration_ms if audio_duration_ms is not None else metrics.audio_duration_ms
        effective_video_ms = video_duration_ms if video_duration_ms is not None else metrics.video_duration_ms
        check_disk = self._verify_tts_files if verify_tts_files is None else verify_tts_files

        findings: list[RawQcFinding] = []
        findings.extend(check_hanzi_and_cjk_punctuation(project))
        findings.extend(check_tts_speed(project))
        findings.extend(check_loudness_and_peak(effective_lufs, effective_peak))
        findings.extend(check_cps(project))
        findings.extend(check_line_overflow(project))
        findings.extend(check_cue_too_short(project))
        findings.extend(check_same_speaker_overlap(project))
        findings.extend(check_glossary_mismatch(project, series_profile))
        findings.extend(check_missing_tts_audio(project, verify_disk=check_disk))
        findings.extend(
            check_audio_sub_drift(
                project,
                audio_duration_ms=effective_audio_ms,
                video_duration_ms=effective_video_ms,
            )
        )

        issues = assign_issue_ids(findings)
        score, passed = compute_qc_score(issues)
        report = QcReport(
            score=score,
            passed=passed,
            measured_lufs=effective_lufs,
            true_peak_dbtp=effective_peak,
            issues=issues,
            checked_at=now_iso(),
        )
        report.validate()
        return report


__all__ = [
    "QcGuardEngine",
    "QcReportV4",
]
