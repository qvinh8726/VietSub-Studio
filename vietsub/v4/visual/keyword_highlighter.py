"""AI + offline rule-based Vietnamese keyword highlight extractor for v4 subtitles."""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, runtime_checkable

from vietsub.v4.contracts.project import CueV4, KeywordHighlight, SubtitleStylePreset
from vietsub.v4.contracts.series import GlossaryTerm

_LOG = logging.getLogger(__name__)

DEFAULT_LLM_BATCH_SIZE = 40
MIN_LLM_BATCH_SIZE = 1
MAX_LLM_BATCH_SIZE = 50
DEFAULT_MAX_KEYWORDS_PER_CUE = 2

_QUOTED_SKILL_RE = re.compile(
    r"[「『【《«\"]([^「」『』【】《》«»\"\n]{2,40})[」』】》»\"]"
)
_NUMBER_SHOCK_RE = re.compile(
    r"(?<!\w)(?:gấp\s+)?\d+(?:[.,]\d+)?(?:\s*(?:%|tỷ|tỉ|triệu|vạn|ngàn|nghìn|trăm|giây|phút|giờ|năm|lần|tầng|cấp|độ|đồng|tệ|USD|km/h|HP|MP))(?!\w)",
    re.IGNORECASE,
)
_ALL_CAPS_TERM_RE = re.compile(
    r"(?<!\w)(?:[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]{2,}(?:\s+[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ]{2,}){0,3})(?!\w)"
)
_TITLE_SKILL_RE = re.compile(
    r"(?<!^)(?<=\s)(?:[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ][a-zđàáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]{1,15}(?:\s+[A-ZĐÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ][a-zđàáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ]{1,15}){1,4})"
)

_PUNCHLINE_PHRASES: tuple[str, ...] = (
    "không thể nào",
    "chết chắc",
    "hủy diệt",
    "bùng nổ",
    "đột phá",
    "vô địch",
    "phản bội",
    "nghịch thiên",
    "tối thượng",
    "thức tỉnh",
    "huyền thoại",
    "kinh hoàng",
    "tuyệt đối",
    "sát chiêu",
    "phản công",
    "toàn diệt",
    "cảnh báo",
    "nguy hiểm",
    "bí mật",
    "sự thật",
    "lật kèo",
    "bất tử",
    "đỉnh cao",
    "cuối cùng",
)

_PUNCHLINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (phrase, re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)", re.IGNORECASE))
    for phrase in _PUNCHLINE_PHRASES
)

_EXCLAMATION_TAIL_RE = re.compile(r"([^,.;:!?]{4,28})[!?]+$")


@runtime_checkable
class KeywordLlmProvider(Protocol):
    """Protocol for injectable LLM batch keyword highlight providers."""

    def extract_batch(
        self,
        cues: Sequence[CueV4],
        *,
        max_per_cue: int = DEFAULT_MAX_KEYWORDS_PER_CUE,
    ) -> Mapping[str, Sequence[KeywordHighlight]]: ...


LlmBatchCallable = Callable[[Sequence[CueV4]], Mapping[str, Sequence[KeywordHighlight]]]


class _CandidateSpan:
    __slots__ = ("color", "end", "priority", "start", "style_tag", "word")

    def __init__(
        self,
        start: int,
        end: int,
        word: str,
        style_tag: str,
        priority: int,
        color: str | None = None,
    ) -> None:
        self.start = start
        self.end = end
        self.word = word
        self.style_tag = style_tag
        self.priority = priority
        self.color = color


class KeywordHighlightExtractor:
    """Extracts 1-2 emphasized keyword phrases per cue using injectable LLM + offline rules."""

    def __init__(
        self,
        *,
        llm_provider: KeywordLlmProvider | LlmBatchCallable | None = None,
        batch_size: int = DEFAULT_LLM_BATCH_SIZE,
        max_keywords_per_cue: int = DEFAULT_MAX_KEYWORDS_PER_CUE,
        warning_color: str = "#ff5e5e",
        skill_color: str | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self.batch_size = max(MIN_LLM_BATCH_SIZE, min(MAX_LLM_BATCH_SIZE, int(batch_size)))
        self.max_keywords_per_cue = max(1, min(2, int(max_keywords_per_cue)))
        self.warning_color = warning_color.lower()
        self.skill_color = skill_color.lower() if skill_color else None

    def extract_for_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> dict[str, list[KeywordHighlight]]:
        """Extract validated highlights for every cue, batching LLM calls with offline fallback."""
        results: dict[str, list[KeywordHighlight]] = {}
        if not cues:
            return results

        if self._llm_provider is not None:
            for offset in range(0, len(cues), self.batch_size):
                batch = cues[offset : offset + self.batch_size]
                llm_hits = self._invoke_llm_batch(batch)
                for cue in batch:
                    raw_items = llm_hits.get(cue.id)
                    validated = _validate_against_cue(
                        cue.translated_text,
                        raw_items or (),
                        default_color=style.highlight_color,
                        max_count=self.max_keywords_per_cue,
                    )
                    if validated:
                        results[cue.id] = validated
                    else:
                        results[cue.id] = self.extract_offline(cue.translated_text, style, glossary=glossary)
            return results

        for cue in cues:
            results[cue.id] = self.extract_offline(cue.translated_text, style, glossary=glossary)
        return results

    def extract_offline(
        self,
        text: str,
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[KeywordHighlight]:
        """Deterministic offline rule-based extractor (skills, shocking numbers, punchlines)."""
        if not text or not text.strip():
            return []

        candidates: list[_CandidateSpan] = []
        skill_color = self.skill_color or style.highlight_color

        _collect_quoted_skills(text, candidates, skill_color)
        _collect_glossary_terms(text, glossary, candidates, style.highlight_color)
        _collect_shocking_numbers(text, candidates, style.highlight_color)
        _collect_caps_and_title_skills(text, candidates, skill_color)
        _collect_punchlines(text, candidates, self.warning_color, style.highlight_color)

        selected = _select_non_overlapping(candidates, self.max_keywords_per_cue)
        highlights: list[KeywordHighlight] = []
        for cand in selected:
            item = KeywordHighlight(
                word=cand.word,
                style_tag=cand.style_tag,
                color=cand.color or style.highlight_color,
                start_char=cand.start,
                end_char=cand.end,
            )
            item.validate()
            highlights.append(item)
        return highlights

    def _invoke_llm_batch(self, batch: Sequence[CueV4]) -> Mapping[str, Sequence[KeywordHighlight]]:
        provider = self._llm_provider
        if provider is None:
            return {}
        try:
            if isinstance(provider, KeywordLlmProvider):
                return provider.extract_batch(batch, max_per_cue=self.max_keywords_per_cue)
            return provider(batch)
        except Exception:  # noqa: BLE001 — fallback to offline extraction on any provider error
            _LOG.warning("LLM keyword highlight batch failed; falling back to offline rules.", exc_info=True)
            return {}


def _collect_quoted_skills(text: str, out: list[_CandidateSpan], color: str) -> None:
    for match in _QUOTED_SKILL_RE.finditer(text):
        word = match.group(1).strip()
        if len(word) < 2:
            continue
        start = match.start(1)
        end = start + len(word)
        out.append(_CandidateSpan(start, end, text[start:end], "skill", priority=100, color=color))


def _collect_glossary_terms(
    text: str,
    glossary: Sequence[GlossaryTerm],
    out: list[_CandidateSpan],
    color: str,
) -> None:
    ordered = sorted((term for term in glossary if term.target.strip()), key=lambda t: len(t.target), reverse=True)
    for term in ordered:
        pattern = re.compile(rf"(?<!\w){re.escape(term.target.strip())}(?!\w)", re.IGNORECASE)
        match = pattern.search(text)
        if match is None:
            continue
        priority = 92 if term.category in ("skill", "technique") else 84
        tag = "skill" if term.category in ("skill", "technique") else "glossary"
        out.append(_CandidateSpan(match.start(), match.end(), match.group(0), tag, priority=priority, color=color))


def _collect_shocking_numbers(text: str, out: list[_CandidateSpan], color: str) -> None:
    for match in _NUMBER_SHOCK_RE.finditer(text):
        out.append(_CandidateSpan(match.start(), match.end(), match.group(0), "number", priority=90, color=color))


def _collect_caps_and_title_skills(text: str, out: list[_CandidateSpan], color: str) -> None:
    if text != text.upper():
        for match in _ALL_CAPS_TERM_RE.finditer(text):
            word = match.group(0).strip()
            if len(word) >= 3:
                out.append(_CandidateSpan(match.start(), match.end(), word, "emphasis", priority=86, color=color))
    for match in _TITLE_SKILL_RE.finditer(text):
        word = match.group(0).strip()
        if len(word.split()) >= 2:
            out.append(_CandidateSpan(match.start(), match.end(), word, "skill", priority=82, color=color))


def _collect_punchlines(
    text: str,
    out: list[_CandidateSpan],
    warning_color: str,
    default_color: str,
) -> None:
    has_exclaim = "!" in text or "?" in text
    for _phrase, pattern in _PUNCHLINE_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            out.append(
                _CandidateSpan(
                    match.start(),
                    match.end(),
                    match.group(0),
                    "punchline",
                    priority=88 if has_exclaim else 76,
                    color=warning_color if has_exclaim else default_color,
                )
            )
    if has_exclaim and not out:
        tail = _EXCLAMATION_TAIL_RE.search(text.strip())
        if tail is not None:
            raw_phrase = tail.group(1).strip()
            words = raw_phrase.split()
            snippet = " ".join(words[-3:]) if len(words) > 3 else raw_phrase
            idx = text.rfind(snippet)
            if idx >= 0 and len(snippet) >= 3:
                out.append(
                    _CandidateSpan(
                        idx,
                        idx + len(snippet),
                        snippet,
                        "punchline",
                        priority=70,
                        color=default_color,
                    )
                )


def _select_non_overlapping(candidates: Sequence[_CandidateSpan], max_count: int) -> list[_CandidateSpan]:
    ranked = sorted(candidates, key=lambda c: (-c.priority, -(c.end - c.start), c.start))
    chosen: list[_CandidateSpan] = []
    for cand in ranked:
        if len(chosen) >= max_count:
            break
        if any(not (cand.end <= prev.start or cand.start >= prev.end) for prev in chosen):
            continue
        chosen.append(cand)
    chosen.sort(key=lambda c: c.start)
    return chosen


def _validate_against_cue(
    text: str,
    raw_items: Sequence[KeywordHighlight],
    *,
    default_color: str,
    max_count: int,
) -> list[KeywordHighlight]:
    if not text.strip():
        return []
    candidates: list[_CandidateSpan] = []
    for order, item in enumerate(raw_items):
        span = _resolve_span(text, item)
        if span is None:
            continue
        start, end = span
        candidates.append(
            _CandidateSpan(
                start=start,
                end=end,
                word=text[start:end],
                style_tag=item.style_tag or "emphasis",
                priority=100 - order,
                color=item.color or default_color,
            )
        )
    selected = _select_non_overlapping(candidates, max_count)
    validated: list[KeywordHighlight] = []
    for cand in selected:
        kw = KeywordHighlight(
            word=cand.word,
            style_tag=cand.style_tag,
            color=cand.color or default_color,
            start_char=cand.start,
            end_char=cand.end,
        )
        kw.validate()
        validated.append(kw)
    return validated


def _resolve_span(text: str, item: KeywordHighlight) -> tuple[int, int] | None:
    if item.start_char is not None and item.end_char is not None and 0 <= item.start_char < item.end_char <= len(text):
        return (item.start_char, item.end_char)
    word = item.word.strip()
    if not word:
        return None
    pos = text.find(word)
    if pos >= 0:
        return (pos, pos + len(word))
    ci_pos = text.casefold().find(word.casefold())
    if ci_pos >= 0:
        return (ci_pos, ci_pos + len(word))
    return None


__all__ = [
    "DEFAULT_LLM_BATCH_SIZE",
    "DEFAULT_MAX_KEYWORDS_PER_CUE",
    "KeywordHighlightExtractor",
    "KeywordLlmProvider",
    "LlmBatchCallable",
]
