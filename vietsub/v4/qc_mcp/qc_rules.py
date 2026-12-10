"""Independent, low-complexity Pre-Publish QC validators for VietSub Studio v4.

Each rule group is isolated into a small pure function so cyclomatic complexity stays
minimal and every rule can be unit-tested independently.
"""
from __future__ import annotations

import itertools
import os
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from vietsub.v4.contracts import common
from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.contracts.project import CueV4, ProjectV4, QcIssue, QcSeverity
from vietsub.v4.contracts.series import SeriesProfileV4

HANZI_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
CJK_PUNCTUATION_RE = re.compile(r"[，。！？【】《》；：、（）「」『』]")
_TAG_RE = re.compile(r"<[^>]*>|\{\\[^}]*\}")

TTS_SPEED_WARN_THRESHOLD = 1.45
TTS_SPEED_CRITICAL_THRESHOLD = 1.65
LOUDNESS_MIN_LUFS = -15.0
LOUDNESS_MAX_LUFS = -13.0
TRUE_PEAK_MAX_DBTP = -0.8
MAX_CPS_THRESHOLD = 22.0
MAX_QC_SUBTITLE_LINES = 2
MIN_CUE_DURATION_MS = 400
MAX_AUDIO_SUB_DRIFT_MS = 500

ERROR_PENALTY = 15.0
WARNING_PENALTY = 3.0
PASSING_SCORE_MIN = 80.0


@dataclass(frozen=True)
class RawQcFinding:
    """Intermediate finding emitted by an individual validator before ID assignment."""

    severity: QcSeverity
    code: str
    message: str
    cue_id: str | None = None
    timestamp_ms: int | None = None
    auto_fixable: bool = False


def strip_display_tags(text: str) -> str:
    """Remove HTML/ASS inline override tags from display text."""
    return _TAG_RE.sub("", text)


def cue_display_text(cue: CueV4) -> str:
    """Return the active Vietnamese text shown for ``cue``."""
    if cue.translated_text:
        return cue.translated_text
    return "\n".join(cue.formatted_lines)


def cue_visible_lines(cue: CueV4) -> list[str]:
    """Return non-empty display lines for ``cue``."""
    if cue.formatted_lines:
        return [line.strip() for line in cue.formatted_lines if line.strip()]
    return [line.strip() for line in cue.translated_text.splitlines() if line.strip()]


def cue_cps(cue: CueV4) -> float:
    """Calculate reading speed (characters per second) for ``cue``."""
    plain = " ".join(strip_display_tags(cue_display_text(cue)).split())
    if not plain:
        return 0.0
    duration_sec = max(1, cue.end_ms - cue.start_ms) / 1000.0
    return len(plain) / duration_sec


def check_hanzi_and_cjk_punctuation(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 1: Detect leaked CJK ideographs (``HANZI_LEAK``) and Chinese punctuation (``CJK_PUNCTUATION``)."""
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        combined = cue.translated_text
        if cue.formatted_lines:
            joined = "\n".join(cue.formatted_lines)
            if joined and joined != combined:
                combined = f"{combined}\n{joined}" if combined else joined
        hanzi_matches = HANZI_RE.findall(combined)
        if hanzi_matches:
            sample = "".join(dict.fromkeys(hanzi_matches))[:12]
            findings.append(
                RawQcFinding(
                    severity="error",
                    code="HANZI_LEAK",
                    message=f"Phát hiện ký tự Hán chưa dịch trong phụ đề: '{sample}'.",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
        punct_matches = CJK_PUNCTUATION_RE.findall(combined)
        if punct_matches:
            sample = "".join(dict.fromkeys(punct_matches))[:12]
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="CJK_PUNCTUATION",
                    message=f"Phát hiện dấu câu tiếng Trung cần chuẩn hóa: '{sample}'.",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_tts_speed(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 2: Flag cues with ``1.45 < speed_ratio <= 1.65`` (warning) or ``> 1.65`` (error)."""
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        if cue.tts.status == "skipped":
            continue
        ratio = cue.tts.speed_ratio
        if ratio > TTS_SPEED_CRITICAL_THRESHOLD:
            findings.append(
                RawQcFinding(
                    severity="error",
                    code="TTS_SPEED_CRITICAL",
                    message=(
                        f"Tốc độ TTS quá nhanh ({ratio:.2f}x > {TTS_SPEED_CRITICAL_THRESHOLD:.2f}x); "
                        "cần rút gọn lời thoại."
                    ),
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
        elif ratio > TTS_SPEED_WARN_THRESHOLD:
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="TTS_SPEED_HIGH",
                    message=(
                        f"Tốc độ TTS cao ({ratio:.2f}x > {TTS_SPEED_WARN_THRESHOLD:.2f}x); "
                        "nên rút gọn để nghe tự nhiên hơn."
                    ),
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_loudness_and_peak(
    measured_lufs: float | None,
    true_peak_dbtp: float | None,
) -> list[RawQcFinding]:
    """Rule 3: Verify integrated loudness in ``[-15.0, -13.0]`` LUFS and true peak ``<= -0.8`` dBTP."""
    findings: list[RawQcFinding] = []
    if measured_lufs is not None and not (LOUDNESS_MIN_LUFS <= measured_lufs <= LOUDNESS_MAX_LUFS):
        findings.append(
            RawQcFinding(
                severity="error",
                code="LOUDNESS_OUT_OF_RANGE",
                message=(
                    f"Độ lớn âm thanh ({measured_lufs:.2f} LUFS) nằm ngoài chuẩn "
                    f"[{LOUDNESS_MIN_LUFS:.1f}, {LOUDNESS_MAX_LUFS:.1f}] LUFS."
                ),
                cue_id=None,
                timestamp_ms=0,
                auto_fixable=True,
            )
        )
    if true_peak_dbtp is not None and true_peak_dbtp > TRUE_PEAK_MAX_DBTP:
        findings.append(
            RawQcFinding(
                severity="error",
                code="TRUE_PEAK_CLIPPING",
                message=(
                    f"Đỉnh âm thanh ({true_peak_dbtp:.2f} dBTP) vượt ngưỡng an toàn "
                    f"{TRUE_PEAK_MAX_DBTP:.1f} dBTP (nguy cơ méo tiếng)."
                ),
                cue_id=None,
                timestamp_ms=0,
                auto_fixable=True,
            )
        )
    return findings


def check_cps(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 4a: Detect reading speed above 22 characters per second."""
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        cps = cue_cps(cue)
        if cps > MAX_CPS_THRESHOLD:
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="CPS_TOO_HIGH",
                    message=f"Tốc độ đọc quá nhanh ({cps:.1f} ký tự/giây > {MAX_CPS_THRESHOLD:.0f} CPS).",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_line_overflow(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 4b: Detect cues overflowing more than 2 lines (or configured ``max_lines``)."""
    findings: list[RawQcFinding] = []
    max_lines = min(MAX_QC_SUBTITLE_LINES, project.subtitle_style_preset.max_lines)
    max_chars_total = max_lines * project.subtitle_style_preset.max_chars_per_line
    for cue in project.cues:
        lines = cue_visible_lines(cue)
        plain_len = len(" ".join(strip_display_tags(cue_display_text(cue)).split()))
        if len(lines) > max_lines:
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="LINE_OVERFLOW",
                    message=f"Phụ đề tràn {len(lines)} dòng (vượt giới hạn {max_lines} dòng).",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
        elif plain_len > max_chars_total:
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="LINE_OVERFLOW",
                    message=(
                        f"Phụ đề dài {plain_len} ký tự, vượt sức chứa {max_lines} dòng "
                        f"(tối đa {max_chars_total} ký tự)."
                    ),
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_cue_too_short(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 4c: Detect cues shorter than 400ms."""
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        duration_ms = cue.end_ms - cue.start_ms
        if duration_ms < MIN_CUE_DURATION_MS:
            findings.append(
                RawQcFinding(
                    severity="warning",
                    code="CUE_TOO_SHORT",
                    message=f"Thời lượng cue quá ngắn ({duration_ms}ms < {MIN_CUE_DURATION_MS}ms).",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_same_speaker_overlap(project: ProjectV4) -> list[RawQcFinding]:
    """Rule 4d: Detect overlapping cues belonging to the same ``speaker_id``."""
    by_speaker: dict[str, list[CueV4]] = defaultdict(list)
    for cue in project.cues:
        if cue.speaker_id:
            by_speaker[cue.speaker_id].append(cue)

    findings: list[RawQcFinding] = []
    for speaker_id, group in sorted(by_speaker.items()):
        ordered = sorted(group, key=lambda item: (item.start_ms, item.end_ms, item.index))
        for prev_cue, next_cue in itertools.pairwise(ordered):
            if prev_cue.end_ms > next_cue.start_ms:
                overlap_ms = prev_cue.end_ms - next_cue.start_ms
                findings.append(
                    RawQcFinding(
                        severity="error",
                        code="TIMING_OVERLAP_SAME_SPEAKER",
                        message=(
                            f"Nhân vật {speaker_id} bị đè thời gian {overlap_ms}ms giữa "
                            f"{prev_cue.id} (kết thúc {prev_cue.end_ms}ms) và "
                            f"{next_cue.id} (bắt đầu {next_cue.start_ms}ms)."
                        ),
                        cue_id=prev_cue.id,
                        timestamp_ms=next_cue.start_ms,
                        auto_fixable=True,
                    )
                )
    return findings


def check_glossary_mismatch(
    project: ProjectV4,
    series_profile: SeriesProfileV4 | None,
) -> list[RawQcFinding]:
    """Rule 5: Ensure terms matched in ``raw_text`` use the prescribed ``target`` in ``translated_text``."""
    if series_profile is None or not series_profile.glossary:
        return []
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        if not cue.raw_text.strip() or not cue.translated_text.strip():
            continue
        raw_folded = cue.raw_text.casefold()
        trans_folded = cue.translated_text.casefold()
        for term in series_profile.glossary:
            if term.source.casefold() in raw_folded and term.target.casefold() not in trans_folded:
                findings.append(
                    RawQcFinding(
                        severity="warning",
                        code="GLOSSARY_MISMATCH",
                        message=(
                            f"Sai quy ước glossary: '{term.source}' trong bản gốc "
                            f"cần dịch thống nhất thành '{term.target}'."
                        ),
                        cue_id=cue.id,
                        timestamp_ms=cue.start_ms,
                        auto_fixable=True,
                    )
                )
    return findings


def _is_valid_audio_file(audio_path: str) -> bool:
    target = Path(audio_path)
    try:
        common.refuse_links(target)
    except ContractValidationError:
        return False
    if not target.is_file():
        return False
    try:
        return os.path.getsize(target) > 0
    except OSError:
        return False


def check_missing_tts_audio(
    project: ProjectV4,
    *,
    verify_disk: bool = True,
) -> list[RawQcFinding]:
    """Rule 6a: Detect missing WAV TTS audio for spoken cues when TTS is enabled."""
    if not project.audio_config.tts_enabled:
        return []
    findings: list[RawQcFinding] = []
    for cue in project.cues:
        if not cue.translated_text.strip() or cue.tts.status == "skipped":
            continue
        audio_path = cue.tts.audio_path.strip()
        missing_path = not audio_path or cue.tts.status in ("error", "pending")
        missing_file = bool(audio_path) and verify_disk and not _is_valid_audio_file(audio_path)
        if missing_path or missing_file:
            reason = "chưa có đường dẫn WAV" if not audio_path else f"không tìm thấy file WAV hợp lệ ({audio_path})"
            findings.append(
                RawQcFinding(
                    severity="error",
                    code="MISSING_TTS_AUDIO",
                    message=f"Thiếu âm thanh TTS cho cue có lời thoại: {reason}.",
                    cue_id=cue.id,
                    timestamp_ms=cue.start_ms,
                    auto_fixable=True,
                )
            )
    return findings


def check_audio_sub_drift(
    project: ProjectV4,
    *,
    audio_duration_ms: int | None = None,
    video_duration_ms: int | None = None,
) -> list[RawQcFinding]:
    """Rule 6b: Detect audio/video duration drift or subtitle overrun > 500ms."""
    findings: list[RawQcFinding] = []
    effective_video_ms = video_duration_ms if video_duration_ms is not None else project.video_meta.duration_ms
    if audio_duration_ms is not None and effective_video_ms > 0:
        drift_ms = abs(audio_duration_ms - effective_video_ms)
        if drift_ms > MAX_AUDIO_SUB_DRIFT_MS:
            findings.append(
                RawQcFinding(
                    severity="error",
                    code="AUDIO_SUB_DRIFT",
                    message=(
                        f"Lệch tổng thời lượng audio/video {drift_ms}ms "
                        f"(audio={audio_duration_ms}ms, video={effective_video_ms}ms, "
                        f"ngưỡng {MAX_AUDIO_SUB_DRIFT_MS}ms)."
                    ),
                    cue_id=None,
                    timestamp_ms=min(audio_duration_ms, effective_video_ms),
                    auto_fixable=False,
                )
            )
    if effective_video_ms > 0 and project.cues:
        overrunning = max(project.cues, key=lambda item: item.end_ms)
        overrun_ms = overrunning.end_ms - effective_video_ms
        if overrun_ms > MAX_AUDIO_SUB_DRIFT_MS:
            findings.append(
                RawQcFinding(
                    severity="error",
                    code="AUDIO_SUB_DRIFT",
                    message=(
                        f"Phụ đề cue {overrunning.id} vượt quá thời lượng video {overrun_ms}ms "
                        f"(end={overrunning.end_ms}ms > video={effective_video_ms}ms)."
                    ),
                    cue_id=overrunning.id,
                    timestamp_ms=overrunning.start_ms,
                    auto_fixable=False,
                )
            )
    return findings


def assign_issue_ids(findings: Sequence[RawQcFinding]) -> list[QcIssue]:
    """Convert raw findings into validated, uniquely identified ``QcIssue`` objects."""
    issues: list[QcIssue] = []
    for index, finding in enumerate(findings, start=1):
        issue = QcIssue(
            id=f"qc_{index:03d}",
            severity=finding.severity,
            code=finding.code,
            message=finding.message,
            cue_id=finding.cue_id,
            timestamp_ms=finding.timestamp_ms,
            auto_fixable=finding.auto_fixable,
        )
        issue.validate(f"qc_report.issues[{index - 1}]")
        issues.append(issue)
    return issues


def compute_qc_score(issues: Sequence[QcIssue]) -> tuple[float, bool]:
    """Score formula: start 100, -15/error, -3/warning (floor 0); passed iff errors == 0 and score >= 80."""
    error_count = sum(1 for item in issues if item.severity in ("error", "critical"))
    warning_count = sum(1 for item in issues if item.severity == "warning")
    score = max(0.0, round(100.0 - ERROR_PENALTY * error_count - WARNING_PENALTY * warning_count, 2))
    passed = error_count == 0 and score >= PASSING_SCORE_MIN
    return score, passed


__all__ = [
    "CJK_PUNCTUATION_RE",
    "ERROR_PENALTY",
    "HANZI_RE",
    "LOUDNESS_MAX_LUFS",
    "LOUDNESS_MIN_LUFS",
    "MAX_AUDIO_SUB_DRIFT_MS",
    "MAX_CPS_THRESHOLD",
    "MAX_QC_SUBTITLE_LINES",
    "MIN_CUE_DURATION_MS",
    "PASSING_SCORE_MIN",
    "TRUE_PEAK_MAX_DBTP",
    "TTS_SPEED_CRITICAL_THRESHOLD",
    "TTS_SPEED_WARN_THRESHOLD",
    "WARNING_PENALTY",
    "RawQcFinding",
    "assign_issue_ids",
    "check_audio_sub_drift",
    "check_cps",
    "check_cue_too_short",
    "check_glossary_mismatch",
    "check_hanzi_and_cjk_punctuation",
    "check_line_overflow",
    "check_loudness_and_peak",
    "check_missing_tts_audio",
    "check_same_speaker_overlap",
    "check_tts_speed",
    "compute_qc_score",
    "cue_cps",
    "cue_display_text",
    "cue_visible_lines",
    "strip_display_tags",
]
