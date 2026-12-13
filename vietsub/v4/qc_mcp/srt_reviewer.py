"""Contextual SRT review & deterministic normalization helper for MCP ``v4_review_srt``."""
from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, Literal

from vietsub.core import srt_review
from vietsub.v4.contracts.project import ProjectV4
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.qc_mcp.auto_fixer import normalize_cjk_punctuation
from vietsub.v4.qc_mcp.providers import VisualProvider, now_iso
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine

ReviewMode = Literal["report_only", "apply_fixes"]


def _project_cues_to_srt_dicts(project: ProjectV4) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    vi_cues: list[dict[str, Any]] = []
    raw_cues: list[dict[str, Any]] = []
    for cue in project.cues:
        vi_cues.append({
            "index": cue.index,
            "start_ms": cue.start_ms,
            "end_ms": cue.end_ms,
            "text": cue.translated_text,
        })
        if cue.raw_text.strip():
            raw_cues.append({
                "index": cue.index,
                "start_ms": cue.start_ms,
                "end_ms": cue.end_ms,
                "text": cue.raw_text,
            })
    return vi_cues, raw_cues


def _apply_glossary_replacements(text: str, raw_text: str, profile: SeriesProfileV4 | None) -> str:
    if profile is None or not profile.glossary:
        return text
    updated = text
    for term in profile.glossary:
        if term.source in updated or (
            term.source.casefold() in raw_text.casefold() and term.source.casefold() in updated.casefold()
        ):
            updated = updated.replace(term.source, term.target)
    return updated


def review_project_srt(
    project: ProjectV4,
    *,
    mode: ReviewMode = "report_only",
    series_profile: SeriesProfileV4 | None = None,
    qc_analyzer: QcGuardEngine | None = None,
    visual_provider: VisualProvider | None = None,
    capitalize_start: bool = True,
    fix_spacing: bool = True,
    normalize_cjk: bool = True,
    apply_glossary: bool = True,
    pronoun_map: Mapping[str, str] | None = None,
) -> tuple[ProjectV4, dict[str, Any]]:
    """Audit SRT cues and optionally apply clean deterministic fixes without losing timing/IDs."""
    working = copy.deepcopy(project)
    working.validate()
    analyzer = qc_analyzer if qc_analyzer is not None else QcGuardEngine(verify_tts_files=False)

    vi_dicts, raw_dicts = _project_cues_to_srt_dicts(working)
    diagnostics = srt_review.analyze_dialogue(
        vi_dicts,
        video_duration_ms=working.video_meta.duration_ms or None,
        raw_cues=raw_dicts or None,
        max_line_chars=working.subtitle_style_preset.max_chars_per_line,
    )
    qc_before = analyzer.analyze(working, series_profile=series_profile)

    normalized_dicts, norm_changes = srt_review.normalize_cues(
        vi_dicts,
        capitalize_start=capitalize_start,
        fix_spacing=fix_spacing,
        pronoun_map=pronoun_map,
    )
    reasons_by_index: dict[int, list[str]] = {
        int(change["index"]): list(change.get("reasons") or []) for change in norm_changes
    }

    proposed_changes: list[dict[str, Any]] = []
    changed_cue_ids: set[str] = set()
    for idx, cue in enumerate(working.cues):
        original = cue.translated_text
        candidate = str(normalized_dicts[idx]["text"]) if idx < len(normalized_dicts) else original
        reasons = list(reasons_by_index.get(cue.index, []))
        if normalize_cjk:
            cleaned = normalize_cjk_punctuation(candidate)
            if cleaned != candidate:
                candidate = cleaned
                reasons.append("cjk_punctuation")
        if apply_glossary:
            glossed = _apply_glossary_replacements(candidate, cue.raw_text, series_profile)
            if glossed != candidate:
                candidate = glossed
                reasons.append("glossary")
        if candidate != original:
            proposed_changes.append({
                "cue_id": cue.id,
                "index": cue.index,
                "timestamp_ms": cue.start_ms,
                "before": original,
                "after": candidate,
                "reasons": reasons or ["normalized"],
            })
            if mode == "apply_fixes":
                cue.translated_text = candidate
                changed_cue_ids.add(cue.id)

    applied = False
    qc_after = qc_before
    if mode == "apply_fixes" and changed_cue_ids:
        glossary = series_profile.glossary if series_profile is not None else ()
        if visual_provider is not None:
            working.cues = visual_provider.format_cues(
                working.cues,
                working.subtitle_style_preset,
                glossary=glossary,
            )
        else:
            for cue in working.cues:
                if cue.id in changed_cue_ids:
                    cue.formatted_lines = [ln.strip() for ln in cue.translated_text.splitlines() if ln.strip()][:2]
        qc_after = analyzer.analyze(working, series_profile=series_profile)
        working.qc_report = qc_after
        working.updated_at = now_iso()
        working.validate()
        applied = True

    result: dict[str, Any] = {
        "project_id": working.project_id,
        "mode": mode,
        "applied": applied,
        "total_cues": len(working.cues),
        "change_count": len(proposed_changes),
        "changes": proposed_changes,
        "diagnostics": diagnostics,
        "qc_before": {"score": qc_before.score, "passed": qc_before.passed, "issue_count": len(qc_before.issues)},
        "qc_after": {"score": qc_after.score, "passed": qc_after.passed, "issue_count": len(qc_after.issues)},
    }
    return working, result


__all__ = [
    "ReviewMode",
    "review_project_srt",
]
