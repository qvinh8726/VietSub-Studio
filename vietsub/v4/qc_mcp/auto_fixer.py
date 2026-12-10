"""Self-Healing QC Auto-Fix Engine implementing frozen ``IQcAutoFixer``.

Repairs CJK punctuation and same-speaker timing overlaps deterministically, batches
``HANZI_LEAK`` / ``GLOSSARY_MISMATCH`` / ``TTS_SPEED_*`` cues into a single LLM repair
call (with deterministic fallback), re-synthesizes affected cues via ``AudioProvider``,
reformats lines via ``VisualProvider``, and re-verifies with ``QcGuardEngine``.
"""
from __future__ import annotations

import copy
import itertools
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from vietsub.v4.contracts.project import CueV4, ProjectV4, QcIssue, QcReport
from vietsub.v4.contracts.series import GlossaryTerm, SeriesProfileV4
from vietsub.v4.interfaces.qc import IQcAutoFixer
from vietsub.v4.mocks.providers import V4ServiceRegistry
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService
from vietsub.v4.qc_mcp.providers import (
    AudioProvider,
    LlmProvider,
    RegistryAudioProvider,
    RegistryVisualProvider,
    VisualProvider,
    extract_json_object,
    now_iso,
)
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine
from vietsub.v4.qc_mcp.qc_rules import (
    CJK_PUNCTUATION_RE,
    HANZI_RE,
    MAX_QC_SUBTITLE_LINES,
    MIN_CUE_DURATION_MS,
)

SAFE_SPEAKER_GAP_MS = 20
_LLM_REPAIR_CODES = frozenset({
    "HANZI_LEAK",
    "GLOSSARY_MISMATCH",
    "TTS_SPEED_CRITICAL",
    "TTS_SPEED_HIGH",
    "CPS_TOO_HIGH",
})
_TTS_RESYNTH_CODES = frozenset({
    "MISSING_TTS_AUDIO",
    "TTS_SPEED_CRITICAL",
    "TTS_SPEED_HIGH",
})
_LOUDNESS_CODES = frozenset({
    "LOUDNESS_OUT_OF_RANGE",
    "TRUE_PEAK_CLIPPING",
})

_CJK_PUNCT_MAP: dict[str, str] = {
    "，": ", ",
    "。": ". ",
    "！": "! ",
    "？": "? ",
    "；": "; ",
    "：": ": ",
    "、": ", ",
    "【": " [",
    "】": "] ",
    "《": ' "',
    "》": '" ',
    "「": ' "',
    "」": '" ',
    "『": ' "',
    "』": '" ',
    "（": " (",
    "）": ") ",
}

_FILLER_RE = re.compile(
    r"\b(?:thật\s+sự\s+là|một\s+cách\s+vô\s+cùng|quả\s+thực\s+là|rất\s+chi\s+là|đang\s+rất\s+là|"
    r"có\s+thể\s+nói\s+là|trên\s+thực\s+tế\s+thì|vốn\s+dĩ\s+là|bây\s+giờ\s+đây)\b",
    flags=re.IGNORECASE | re.UNICODE,
)


@dataclass(frozen=True)
class AutoFixReport:
    """Detailed before/after diff produced by ``QcAutoFixer.auto_fix_qc``."""

    before_score: float
    after_score: float
    rounds_run: int
    passed: bool
    fixed_issues: list[QcIssue]
    remaining_issues: list[QcIssue]
    before_report: QcReport
    after_report: QcReport
    project: ProjectV4

    @property
    def fixed_issue_ids(self) -> list[str]:
        return [issue.id for issue in self.fixed_issues]

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project.project_id,
            "before_score": self.before_score,
            "after_score": self.after_score,
            "rounds_run": self.rounds_run,
            "passed": self.passed,
            "fixed_issue_ids": self.fixed_issue_ids,
            "fixed_issues": [issue.to_dict() for issue in self.fixed_issues],
            "remaining_issues": [issue.to_dict() for issue in self.remaining_issues],
            "after_report": self.after_report.to_dict(),
        }


def normalize_cjk_punctuation(text: str) -> str:
    """Deterministically normalize Chinese/fullwidth punctuation to clean Vietnamese punctuation."""
    if not text or not CJK_PUNCTUATION_RE.search(text):
        return text
    replaced = "".join(_CJK_PUNCT_MAP.get(ch, ch) for ch in text)
    lines: list[str] = []
    for raw_line in replaced.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = re.sub(r"[ \t]{2,}", " ", raw_line).strip()
        cleaned = re.sub(r"\s+([,.!?;:\])])", r"\1", cleaned)
        cleaned = re.sub(r"([(\[])\s+", r"\1", cleaned)
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _repair_same_speaker_overlaps(project: ProjectV4, target_cue_ids: set[str] | None = None) -> set[str]:
    """Clamp overlapping same-speaker cue boundaries safely while preserving ``end_ms > start_ms``."""
    by_speaker: dict[str, list[CueV4]] = defaultdict(list)
    for cue in project.cues:
        if cue.speaker_id:
            by_speaker[cue.speaker_id].append(cue)

    changed: set[str] = set()
    for group in by_speaker.values():
        ordered = sorted(group, key=lambda item: (item.start_ms, item.end_ms, item.index))
        for prev_cue, next_cue in itertools.pairwise(ordered):
            if prev_cue.end_ms <= next_cue.start_ms:
                continue
            if target_cue_ids is not None and prev_cue.id not in target_cue_ids and next_cue.id not in target_cue_ids:
                continue
            desired_end = next_cue.start_ms - SAFE_SPEAKER_GAP_MS
            if desired_end > prev_cue.start_ms:
                prev_cue.end_ms = desired_end
                changed.add(prev_cue.id)
            elif next_cue.start_ms > prev_cue.start_ms:
                prev_cue.end_ms = next_cue.start_ms
                changed.add(prev_cue.id)
            else:
                midpoint = max(prev_cue.start_ms + 1, (prev_cue.start_ms + next_cue.end_ms) // 2)
                if midpoint < next_cue.end_ms:
                    prev_cue.end_ms = midpoint
                    next_cue.start_ms = midpoint
                    changed.add(prev_cue.id)
                    changed.add(next_cue.id)
    return changed


def _pad_short_cues(project: ProjectV4, target_cue_ids: set[str]) -> set[str]:
    """Extend cues shorter than 400ms into safe trailing headroom without creating overlaps."""
    if not target_cue_ids:
        return set()
    by_speaker: dict[str, list[CueV4]] = defaultdict(list)
    for cue in project.cues:
        if cue.speaker_id:
            by_speaker[cue.speaker_id].append(cue)
    next_start_map: dict[str, int] = {}
    for group in by_speaker.values():
        ordered = sorted(group, key=lambda item: (item.start_ms, item.end_ms, item.index))
        for prev_cue, next_cue in itertools.pairwise(ordered):
            next_start_map[prev_cue.id] = next_cue.start_ms

    max_timeline = project.video_meta.duration_ms if project.video_meta.duration_ms > 0 else 86_400_000
    changed: set[str] = set()
    for cue in project.cues:
        if cue.id not in target_cue_ids:
            continue
        if cue.end_ms - cue.start_ms >= MIN_CUE_DURATION_MS:
            continue
        ceiling = max_timeline
        if cue.id in next_start_map:
            ceiling = min(ceiling, next_start_map[cue.id] - SAFE_SPEAKER_GAP_MS)
        new_end = min(cue.start_ms + MIN_CUE_DURATION_MS, ceiling)
        if new_end > cue.end_ms:
            cue.end_ms = new_end
            changed.add(cue.id)
    return changed


def _deterministic_repair_cue_text(
    cue: CueV4,
    codes: set[str],
    series_profile: SeriesProfileV4 | None,
) -> str:
    text = normalize_cjk_punctuation(cue.translated_text)
    glossary = series_profile.glossary if series_profile is not None else ()

    if "GLOSSARY_MISMATCH" in codes or "HANZI_LEAK" in codes:
        for term in glossary:
            if term.source in text:
                text = text.replace(term.source, term.target)
        text = _apply_glossary_fallback(cue.raw_text, text, series_profile)

    if "HANZI_LEAK" in codes and HANZI_RE.search(text):
        stripped = re.sub(r"[ \t]{2,}", " ", HANZI_RE.sub("", text)).strip()
        text = normalize_cjk_punctuation(stripped) or "[...]"

    if codes & {"TTS_SPEED_CRITICAL", "TTS_SPEED_HIGH", "CPS_TOO_HIGH"}:
        duration_sec = max(0.4, (cue.end_ms - cue.start_ms) / 1000.0)
        target_chars = max(16, int(duration_sec * 17.5))
        text = _compress_vietnamese_line(text, target_chars=target_chars)

    return text.strip() or cue.translated_text


def _apply_glossary_fallback(
    raw_text: str,
    text: str,
    series_profile: SeriesProfileV4 | None,
) -> str:
    if series_profile is None:
        return text
    updated = text
    raw_folded = raw_text.casefold()
    char_aliases: dict[str, list[str]] = {
        person.name.casefold(): list(person.aliases)
        for person in series_profile.continuity_memory.characters
    }
    for term in series_profile.glossary:
        if term.source.casefold() not in raw_folded:
            continue
        if term.target.casefold() in updated.casefold():
            continue
        replaced = False
        for alias in char_aliases.get(term.target.casefold(), []):
            if alias and alias.casefold() in updated.casefold():
                updated = re.sub(re.escape(alias), term.target, updated, flags=re.IGNORECASE)
                replaced = True
                break
        if replaced:
            continue
        target_plain = _strip_accents(term.target)
        words = updated.split()
        target_words = term.target.split()
        if len(target_words) <= len(words) and target_plain:
            for idx in range(len(words) - len(target_words) + 1):
                window = " ".join(words[idx : idx + len(target_words)])
                if _strip_accents(window.strip(".,!?;:\"'()[]")) == target_plain:
                    updated = updated.replace(window.strip(".,!?;:\"'()[]"), term.target, 1)
                    break
    return updated


def _compress_vietnamese_line(text: str, *, target_chars: int) -> str:
    compact = _FILLER_RE.sub("", text)
    compact = re.sub(r"[ \t]{2,}", " ", compact).strip()
    compact = re.sub(r"\s+([,.!?;:])", r"\1", compact)
    if len(compact) <= target_chars:
        return compact
    words = compact.split()
    kept: list[str] = []
    for word in words:
        trial = " ".join([*kept, word])
        if kept and len(trial) > target_chars:
            break
        kept.append(word)
    result = " ".join(kept).rstrip(" ,;:-")
    if result and result[-1] not in ".!?…" and text and text[-1] in ".!?…":
        result += text[-1]
    return result or compact[:target_chars].rstrip()


def _fallback_wrap_lines(text: str, *, max_chars: int, max_lines: int) -> list[str]:
    clean = " ".join(text.split())
    if not clean:
        return []
    if max_lines <= 1 or len(clean) <= max_chars:
        return [clean]
    words = clean.split()
    if len(words) <= 1:
        return [clean]
    best_split = 1
    best_score = 10_000
    for idx in range(1, len(words)):
        left = " ".join(words[:idx])
        right = " ".join(words[idx:])
        overflow = max(0, len(left) - max_chars) + max(0, len(right) - max_chars)
        imbalance = abs(len(left) - len(right))
        score = overflow * 100 + imbalance
        if score < best_score:
            best_score = score
            best_split = idx
    return [" ".join(words[:best_split]), " ".join(words[best_split:])]


def _build_batch_llm_prompt(
    project: ProjectV4,
    cue_codes: Mapping[str, set[str]],
    series_profile: SeriesProfileV4 | None,
    continuity_context: str,
) -> tuple[str, str]:
    system_prompt = (
        "Bạn là biên tập viên QC phụ đề & lồng tiếng tiếng Việt cho VietSub Studio v4. "
        "Sửa các cue bị lỗi HANZI_LEAK, GLOSSARY_MISMATCH, TTS_SPEED_CRITICAL/HIGH, CPS_TOO_HIGH. "
        "Tuyệt đối không để sót chữ Hán hay dấu câu tiếng Trung. Chỉ trả về đúng một JSON object."
    )
    items: list[dict[str, Any]] = []
    for cue in project.cues:
        codes = cue_codes.get(cue.id)
        if not codes:
            continue
        duration_ms = max(1, cue.end_ms - cue.start_ms)
        items.append({
            "cue_id": cue.id,
            "raw_text": cue.raw_text,
            "translated_text": cue.translated_text,
            "issues": sorted(codes),
            "duration_ms": duration_ms,
            "tts_speed_ratio": cue.tts.speed_ratio,
            "target_max_chars": max(16, int((duration_ms / 1000.0) * 18.0)),
        })
    payload: dict[str, Any] = {
        "project_id": project.project_id,
        "max_tts_speed": project.audio_config.max_tts_speed,
        "glossary": (
            [{"source": t.source, "target": t.target, "note": t.note} for t in series_profile.glossary]
            if series_profile is not None
            else []
        ),
        "continuity_context": continuity_context,
        "cues": items,
        "output_schema": {"repairs": [{"cue_id": "cue_0001", "translated_text": "Câu tiếng Việt đã sửa"}]},
    }
    return system_prompt, json.dumps(payload, ensure_ascii=False)


def _is_valid_repaired_text(text: object) -> str | None:
    if not isinstance(text, str):
        return None
    normalized = normalize_cjk_punctuation(text).strip()
    if not normalized or len(normalized) > 10_000:
        return None
    if HANZI_RE.search(normalized):
        return None
    if any((ord(ch) < 32 and ch not in "\n\t") or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in normalized):
        return None
    return normalized


def _parse_batch_llm_repairs(raw_response: str) -> dict[str, str]:
    parsed = extract_json_object(raw_response, field="qc_autofix_llm")
    repairs = parsed.get("repairs")
    result: dict[str, str] = {}
    if isinstance(repairs, list):
        for item in cast("list[object]", repairs):
            if not isinstance(item, Mapping):
                continue
            mapping = cast("Mapping[str, Any]", item)
            cue_id = mapping.get("cue_id")
            clean = _is_valid_repaired_text(mapping.get("translated_text"))
            if isinstance(cue_id, str) and cue_id and clean is not None:
                result[cue_id] = clean
    elif isinstance(repairs, Mapping):
        for cue_id, value in cast("Mapping[object, object]", repairs).items():
            clean = _is_valid_repaired_text(value)
            if isinstance(cue_id, str) and cue_id and clean is not None:
                result[cue_id] = clean
    return result


def _diff_fixed_issues(before_issues: Sequence[QcIssue], after_issues: Sequence[QcIssue]) -> list[QcIssue]:
    after_counts: Counter[tuple[str, str | None]] = Counter((item.code, item.cue_id) for item in after_issues)
    fixed: list[QcIssue] = []
    for issue in before_issues:
        key = (issue.code, issue.cue_id)
        if after_counts[key] > 0:
            after_counts[key] -= 1
        else:
            fixed.append(issue)
    return fixed


def _sync_cue_qc_flags(project: ProjectV4, report: QcReport) -> None:
    flags_by_cue: dict[str, list[str]] = defaultdict(list)
    for issue in report.issues:
        if issue.cue_id and issue.code not in flags_by_cue[issue.cue_id]:
            flags_by_cue[issue.cue_id].append(issue.code)
    for cue in project.cues:
        cue.qc_flags = flags_by_cue.get(cue.id, [])


class QcAutoFixer(IQcAutoFixer):
    """Multi-round Self-Healing QC repair engine implementing ``IQcAutoFixer``."""

    def __init__(
        self,
        *,
        analyzer: QcGuardEngine | None = None,
        llm_provider: LlmProvider | None = None,
        audio_provider: AudioProvider | None = None,
        visual_provider: VisualProvider | None = None,
        continuity_service: ContinuityMemoryService | None = None,
        tts_output_dir: str | None = None,
    ) -> None:
        self._analyzer = analyzer if analyzer is not None else QcGuardEngine()
        self._llm = llm_provider
        self._audio = audio_provider
        self._visual = visual_provider
        self._continuity = continuity_service if continuity_service is not None else ContinuityMemoryService()
        self._tts_output_dir = tts_output_dir

    @classmethod
    def from_registry(
        cls,
        registry: V4ServiceRegistry,
        *,
        analyzer: QcGuardEngine | None = None,
        llm_provider: LlmProvider | None = None,
        continuity_service: ContinuityMemoryService | None = None,
        tts_output_dir: str | None = None,
    ) -> QcAutoFixer:
        return cls(
            analyzer=analyzer,
            llm_provider=llm_provider,
            audio_provider=RegistryAudioProvider.from_registry(registry),
            visual_provider=RegistryVisualProvider.from_registry(registry),
            continuity_service=continuity_service,
            tts_output_dir=tts_output_dir,
        )

    def _run_batch_llm_repair(
        self,
        project: ProjectV4,
        cue_codes: Mapping[str, set[str]],
        series_profile: SeriesProfileV4 | None,
    ) -> dict[str, str]:
        if self._llm is None or not cue_codes:
            return {}
        context = (
            self._continuity.build_translation_context(series_profile, project.episode_number, max_tokens=800)
            if series_profile is not None
            else ""
        )
        system_prompt, user_prompt = _build_batch_llm_prompt(project, cue_codes, series_profile, context)
        try:
            raw = self._llm.complete(system_prompt, user_prompt)
            return _parse_batch_llm_repairs(raw)
        except Exception:  # noqa: BLE001 — fallback deterministically when LLM fails
            return {}

    def _resynthesize_cues(
        self,
        project: ProjectV4,
        cue_ids: set[str],
        shortened_ids: set[str],
        tts_output_dir: str,
    ) -> bool:
        if not cue_ids:
            return False
        changed = False
        for idx, cue in enumerate(project.cues):
            if cue.id not in cue_ids:
                continue
            was_shortened = cue.id in shortened_ids
            if self._audio is not None and project.audio_config.tts_enabled:
                updated = self._audio.synthesize_single_cue(cue, project.voice_cast, project.audio_config, tts_output_dir)
                if was_shortened:
                    updated.tts.auto_shortened_count = max(
                        updated.tts.auto_shortened_count,
                        cue.tts.auto_shortened_count + 1,
                    )
                project.cues[idx] = updated
                changed = True
            elif was_shortened and cue.tts.speed_ratio > project.audio_config.max_tts_speed:
                cue.tts.speed_ratio = round(min(project.audio_config.max_tts_speed, cue.tts.speed_ratio), 2)
                cue.tts.auto_shortened_count += 1
                changed = True
        return changed

    def _reformat_cues(
        self,
        project: ProjectV4,
        cue_ids: set[str],
        glossary: Sequence[GlossaryTerm],
    ) -> bool:
        if not cue_ids:
            return False
        max_lines = min(MAX_QC_SUBTITLE_LINES, project.subtitle_style_preset.max_lines)
        max_chars = project.subtitle_style_preset.max_chars_per_line
        subset_indices = [idx for idx, cue in enumerate(project.cues) if cue.id in cue_ids]
        if not subset_indices:
            return False

        subset = [project.cues[idx] for idx in subset_indices]
        if self._visual is not None:
            formatted = self._visual.format_cues(subset, project.subtitle_style_preset, glossary=glossary)
        else:
            formatted = [copy.deepcopy(cue) for cue in subset]
            for cue in formatted:
                cue.formatted_lines = _fallback_wrap_lines(
                    cue.translated_text,
                    max_chars=max_chars,
                    max_lines=max_lines,
                )
        changed = False
        for pos, proj_idx in enumerate(subset_indices):
            cue = formatted[pos]
            lines = [ln.strip() for ln in cue.formatted_lines if ln.strip()]
            if not lines or len(lines) > max_lines:
                lines = _fallback_wrap_lines(cue.translated_text, max_chars=max_chars, max_lines=max_lines)
            if lines != project.cues[proj_idx].formatted_lines or cue.keywords != project.cues[proj_idx].keywords:
                changed = True
            cue.formatted_lines = lines[:max_lines]
            project.cues[proj_idx] = cue
        return changed

    def _repair_loudness(
        self,
        project: ProjectV4,
        issues: Sequence[QcIssue],
        tts_output_dir: str,
    ) -> tuple[float | None, float | None, bool]:
        if not any(issue.code in _LOUDNESS_CODES for issue in issues):
            return None, None, False
        if self._audio is None:
            return None, None, False
        mix_path = os.path.join(tts_output_dir, f"{project.project_id}.normalized.wav")
        result = self._audio.mix_tracks(
            project.source_video_path,
            None,
            project.cues,
            project.audio_config,
            mix_path,
        )
        project.qc_report.measured_lufs = result.measured_lufs
        return result.measured_lufs, result.peak_dbfs, True

    def _apply_one_round(
        self,
        project: ProjectV4,
        target_issues: Sequence[QcIssue],
        series_profile: SeriesProfileV4 | None,
        tts_output_dir: str,
    ) -> tuple[bool, float | None, float | None]:
        changed = False
        text_modified_ids: set[str] = set()
        shortened_ids: set[str] = set()
        reformat_ids: set[str] = set()
        resynth_ids: set[str] = set()
        llm_cue_codes: dict[str, set[str]] = defaultdict(set)
        overlap_cue_ids: set[str] = set()
        short_cue_ids: set[str] = set()

        for issue in target_issues:
            if issue.cue_id is None:
                continue
            if issue.code == "CJK_PUNCTUATION":
                cue = project.find_cue(issue.cue_id)
                if cue is not None:
                    normalized = normalize_cjk_punctuation(cue.translated_text)
                    if normalized != cue.translated_text:
                        cue.translated_text = normalized
                        text_modified_ids.add(cue.id)
                        reformat_ids.add(cue.id)
                        changed = True
            elif issue.code == "TIMING_OVERLAP_SAME_SPEAKER":
                overlap_cue_ids.add(issue.cue_id)
            elif issue.code == "CUE_TOO_SHORT":
                short_cue_ids.add(issue.cue_id)
            elif issue.code == "LINE_OVERFLOW":
                reformat_ids.add(issue.cue_id)
            if issue.code in _LLM_REPAIR_CODES:
                llm_cue_codes[issue.cue_id].add(issue.code)
            if issue.code in _TTS_RESYNTH_CODES:
                resynth_ids.add(issue.cue_id)

        if overlap_cue_ids and _repair_same_speaker_overlaps(project, overlap_cue_ids):
            changed = True
        if short_cue_ids and _pad_short_cues(project, short_cue_ids):
            changed = True

        llm_repairs = self._run_batch_llm_repair(project, llm_cue_codes, series_profile)
        for cue_id, codes in llm_cue_codes.items():
            cue = project.find_cue(cue_id)
            if cue is None:
                continue
            candidate = llm_repairs.get(cue_id)
            if candidate is None:
                candidate = _deterministic_repair_cue_text(cue, codes, series_profile)
            if candidate != cue.translated_text:
                cue.translated_text = candidate
                text_modified_ids.add(cue_id)
                reformat_ids.add(cue_id)
                resynth_ids.add(cue_id)
                changed = True
            if codes & {"TTS_SPEED_CRITICAL", "TTS_SPEED_HIGH", "CPS_TOO_HIGH"}:
                shortened_ids.add(cue_id)

        if self._resynthesize_cues(project, resynth_ids | text_modified_ids, shortened_ids, tts_output_dir):
            changed = True

        glossary = series_profile.glossary if series_profile is not None else ()
        if self._reformat_cues(project, reformat_ids | text_modified_ids, glossary):
            changed = True

        new_lufs, new_peak, loudness_fixed = self._repair_loudness(project, target_issues, tts_output_dir)
        changed = changed or loudness_fixed
        return changed, new_lufs, new_peak

    def auto_fix_qc(
        self,
        project: ProjectV4,
        series_profile: SeriesProfileV4 | None = None,
        max_rounds: int = 2,
        *,
        issue_ids: Sequence[str] | None = None,
        media_path: str | None = None,
        measured_lufs: float | None = None,
        true_peak_dbtp: float | None = None,
        audio_duration_ms: int | None = None,
        video_duration_ms: int | None = None,
        verify_tts_files: bool | None = None,
        tts_output_dir: str | None = None,
    ) -> AutoFixReport:
        """Run up to ``max_rounds`` of self-healing QC fixes and return a detailed diff report."""
        working = copy.deepcopy(project)
        working.validate()
        rounds_cap = max(1, min(5, int(max_rounds)))
        resolved_tts_dir = tts_output_dir or self._tts_output_dir or f".v4_tts/{working.project_id}"

        eff_lufs = measured_lufs
        eff_peak = true_peak_dbtp
        before_report = self._analyzer.analyze(
            working,
            series_profile=series_profile,
            media_path=media_path,
            measured_lufs=eff_lufs,
            true_peak_dbtp=eff_peak,
            audio_duration_ms=audio_duration_ms,
            video_duration_ms=video_duration_ms,
            verify_tts_files=verify_tts_files,
        )
        current_report = before_report
        allowed_ids = set(issue_ids) if issue_ids is not None else None
        rounds_run = 0

        for round_index in range(rounds_cap):
            target_issues = [
                issue
                for issue in current_report.issues
                if issue.auto_fixable and (allowed_ids is None or round_index > 0 or issue.id in allowed_ids)
            ]
            if not target_issues:
                break
            rounds_run += 1
            changed, new_lufs, new_peak = self._apply_one_round(
                working,
                target_issues,
                series_profile,
                resolved_tts_dir,
            )
            if new_lufs is not None:
                eff_lufs = new_lufs
            if new_peak is not None:
                eff_peak = new_peak
            current_report = self._analyzer.analyze(
                working,
                series_profile=series_profile,
                media_path=None if new_lufs is not None else media_path,
                measured_lufs=eff_lufs,
                true_peak_dbtp=eff_peak,
                audio_duration_ms=audio_duration_ms,
                video_duration_ms=video_duration_ms,
                verify_tts_files=verify_tts_files,
            )
            if not changed:
                break

        working.qc_report = current_report
        _sync_cue_qc_flags(working, current_report)
        working.updated_at = now_iso()
        working.validate()

        fixed_issues = _diff_fixed_issues(before_report.issues, current_report.issues)
        return AutoFixReport(
            before_score=before_report.score,
            after_score=current_report.score,
            rounds_run=rounds_run,
            passed=current_report.passed,
            fixed_issues=fixed_issues,
            remaining_issues=list(current_report.issues),
            before_report=before_report,
            after_report=current_report,
            project=working,
        )

    def auto_fix(
        self,
        project: ProjectV4,
        issue_ids: Sequence[str] | None = None,
        *,
        series_profile: SeriesProfileV4 | None = None,
    ) -> tuple[ProjectV4, list[str]]:
        """Frozen ``IQcAutoFixer`` contract implementation."""
        report = self.auto_fix_qc(project, series_profile=series_profile, issue_ids=issue_ids)
        return report.project, report.fixed_issue_ids


__all__ = [
    "SAFE_SPEAKER_GAP_MS",
    "AutoFixReport",
    "QcAutoFixer",
    "normalize_cjk_punctuation",
]
