"""Semantic Vietnamese subtitle line-breaker, glyph width estimator, and short-cue merger."""
from __future__ import annotations

import copy
import importlib
import os
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from vietsub.v4.contracts.project import CueV4, SubtitleStylePreset
from vietsub.v4.contracts.series import GlossaryTerm
from vietsub.v4.interfaces.visual import ISemanticLineBreaker
from vietsub.v4.visual.keyword_highlighter import KeywordHighlightExtractor

DEFAULT_SHORT_CUE_MAX_WORDS = 3
DEFAULT_SHORT_CUE_MAX_GAP_MS = 150
DEFAULT_MAX_MERGED_CHARS = 84
DEFAULT_MAX_MERGED_WORDS = 14

_STRONG_END_PUNCT = frozenset(".!?…;:")
_SOFT_END_PUNCT = frozenset(",—–")
_STRIP_PUNCT = "\"'“”‘’()[]{}<>«»「」『』【】《》.,!?;:…—–-"
_NUMBER_RE = re.compile(r"^\d+(?:[.,]\d+)?%?$")

_FONT_WIDTH_FACTORS: dict[str, float] = {
    "anton": 0.72,
    "impact": 0.78,
    "montserrat": 1.04,
    "roboto": 0.94,
    "roboto bold": 0.96,
    "be vietnam pro": 0.98,
    "arial": 0.96,
    "segoe ui": 0.94,
}

_CHAR_WIDTH_WEIGHTS: dict[str, float] = {
    " ": 0.34,
    "i": 0.30,
    "l": 0.30,
    "I": 0.36,
    "j": 0.34,
    "f": 0.38,
    "t": 0.40,
    "r": 0.42,
    "1": 0.50,
    ".": 0.30,
    ",": 0.30,
    ":": 0.32,
    ";": 0.32,
    "!": 0.34,
    "|": 0.30,
    "'": 0.28,
    '"': 0.44,
    "-": 0.40,
    "(": 0.38,
    ")": 0.38,
    "m": 0.88,
    "w": 0.84,
    "M": 0.96,
    "W": 1.02,
    "@": 0.98,
    "%": 0.90,
}

_HONORIFICS: frozenset[str] = frozenset({
    "anh", "chị", "em", "ông", "bà", "cô", "chú", "bác", "cậu", "mợ", "dì", "dượng",
    "thầy", "cụ", "lão", "tiểu", "đại", "sếp", "tổng", "chủ", "giám", "đội", "trưởng",
    "sư", "tiền", "vãn", "đạo", "công", "thiếu", "hoàng", "vương", "tướng", "tiến",
    "giáo", "ngài", "đức", "thánh", "ma", "thần", "tiên", "quỷ", "long",
})

_TWO_WORD_TITLES: frozenset[tuple[str, str]] = frozenset({
    ("sếp", "tổng"), ("tổng", "tài"), ("đại", "ca"), ("đại", "tỷ"), ("đại", "sư"),
    ("tiểu", "thư"), ("tiểu", "tử"), ("tiểu", "muội"), ("tiểu", "đệ"), ("công", "tử"),
    ("thiếu", "gia"), ("thiếu", "chủ"), ("sư", "phụ"), ("sư", "huynh"), ("sư", "tỷ"),
    ("sư", "muội"), ("sư", "đệ"), ("tiền", "bối"), ("vãn", "bối"), ("đạo", "hữu"),
    ("trưởng", "lão"), ("lão", "tổ"), ("tông", "chủ"), ("gia", "chủ"), ("bang", "chủ"),
    ("môn", "chủ"), ("điện", "chủ"), ("thành", "chủ"), ("hoàng", "thượng"),
    ("tướng", "quân"), ("bác", "sĩ"), ("tiến", "sĩ"), ("giáo", "sư"), ("giám", "đốc"),
    ("chủ", "tịch"), ("đội", "trưởng"),
})

_NEGATION_AND_AUX: frozenset[str] = frozenset({
    "không", "chẳng", "chả", "chưa", "đừng", "chớ", "đang", "đã", "sẽ", "vừa", "mới",
    "sắp", "từng", "vẫn", "còn", "cứ", "bị", "được", "phải", "cần", "muốn", "dám",
    "hãy", "cũng", "rất", "quá", "khá", "hơi", "cực", "siêu", "thật",
})

_TWO_WORD_AUX: frozenset[tuple[str, str]] = frozenset({
    ("không", "thể"), ("chẳng", "thể"), ("chẳng", "hề"), ("không", "hề"),
    ("chưa", "từng"), ("chưa", "hề"), ("không", "dám"), ("không", "muốn"),
    ("không", "cần"), ("không", "nên"), ("không", "được"), ("không", "phải"),
    ("chẳng", "phải"), ("có", "thể"), ("đang", "bị"), ("đã", "bị"), ("sẽ", "bị"),
    ("vừa", "mới"), ("vẫn", "còn"), ("vẫn", "đang"), ("không", "còn"), ("chưa", "thể"),
    ("bao", "giờ"), ("nào", "có"),
})

_NUMBER_WORDS: frozenset[str] = frozenset({
    "một", "hai", "ba", "bốn", "tư", "năm", "lăm", "sáu", "bảy", "tám", "chín", "mười",
    "chục", "trăm", "nghìn", "ngàn", "vạn", "triệu", "tỷ", "tỉ", "ức", "mấy", "vài",
    "hàng", "nửa", "mươi", "song", "tam", "tứ", "ngũ", "lục", "thất", "bát", "cửu", "thập",
})

_UNITS_AND_CLASSIFIERS: frozenset[str] = frozenset({
    "giây", "phút", "giờ", "ngày", "đêm", "tuần", "tháng", "năm", "tuổi", "thế", "kỷ",
    "lần", "bước", "chiêu", "thức", "kiếm", "đao", "quyền", "chưởng", "mũi", "phát",
    "vạn", "ngàn", "nghìn", "trăm", "triệu", "tỷ", "tỉ", "mươi", "chục", "lẻ", "linh",
    "tầng", "cấp", "bậc", "phẩm", "trọng", "viên", "thanh", "lượng", "cân", "lạng",
    "người", "đứa", "tên", "kẻ", "vị", "con", "cái", "chiếc", "quyển", "cuốn", "tập",
    "trang", "phần", "đoạn", "câu", "chữ", "từ", "dòng", "bức", "tấm", "tờ", "lá",
    "m", "cm", "mm", "km", "kg", "g", "mg", "lít", "ml", "đồng", "tệ", "đô", "usd",
    "độ", "điểm", "mạng", "trận", "hiệp", "vòng", "giọt", "hạt", "bông", "cây",
    "tòa", "ngôi", "căn", "phòng", "xe", "tấn", "tạ", "yến", "km/h", "hp", "mp",
})

_CLAUSE_CONJUNCTIONS: frozenset[str] = frozenset({
    "nhưng", "mà", "thì", "nên", "vì", "bởi", "tuy", "dù", "mặc", "nếu", "khi",
    "để", "rằng", "hoặc", "hay",
})

_DANGLING_FUNCTION_WORDS: frozenset[str] = frozenset({
    "của", "cho", "với", "từ", "đến", "tới", "trong", "ngoài", "trên", "dưới",
    "bằng", "về", "tại", "ở", "theo", "như", "là", "và", "các", "những", "mỗi", "mọi",
})

_SUBJECT_PRONOUNS: frozenset[str] = frozenset({
    "tôi", "ta", "anh", "chị", "em", "ngươi", "hắn", "nó", "cô", "ông", "bà",
    "chúng", "họ", "mình", "người", "cậu", "tớ", "bạn", "đệ", "muội", "huynh", "tỷ",
})


class _PilFontProtocol(Protocol):
    def getlength(self, text: str) -> float: ...


class GlyphWidthEstimator:
    """Measures line width via Pillow ``ImageFont`` when available, or calibrated stdlib table."""

    def __init__(
        self,
        *,
        use_pillow: bool = True,
        fonts_dirs: Sequence[str | os.PathLike[str]] = (),
    ) -> None:
        self._use_pillow = use_pillow
        self._fonts_dirs = tuple(Path(d) for d in fonts_dirs)
        self._font_cache: dict[tuple[str, int], _PilFontProtocol | None] = {}

    def measure(self, text: str, font_name: str, font_size: int) -> float:
        """Return estimated pixel width of ``text`` at ``font_size``."""
        if not text:
            return 0.0
        pil_font = self._load_pil_font(font_name, font_size) if self._use_pillow else None
        if pil_font is not None:
            return float(pil_font.getlength(text))
        return self.measure_stdlib(text, font_name, font_size)

    def measure_stdlib(self, text: str, font_name: str, font_size: int) -> float:
        """Pure-stdlib calibrated Latin/Vietnamese/CJK glyph width estimate."""
        factor = _FONT_WIDTH_FACTORS.get(font_name.strip().casefold(), 1.0)
        total = 0.0
        for ch in text:
            total += _char_width_unit(ch)
        return total * float(font_size) * 0.56 * factor

    def _load_pil_font(self, font_name: str, font_size: int) -> _PilFontProtocol | None:
        key = (font_name.casefold(), int(font_size))
        if key in self._font_cache:
            return self._font_cache[key]
        loaded = _try_load_truetype(font_name, int(font_size), self._fonts_dirs)
        self._font_cache[key] = loaded
        return loaded


def _char_width_unit(ch: str) -> float:
    if ch in _CHAR_WIDTH_WEIGHTS:
        return _CHAR_WIDTH_WEIGHTS[ch]
    code = ord(ch)
    if 0x2E80 <= code <= 0x9FFF or 0xAC00 <= code <= 0xD7AF or 0xFF00 <= code <= 0xFFEF:
        return 1.35
    if ch in ("đ", "Đ"):
        return 0.72 if ch == "Đ" else 0.58
    decomposed = unicodedata.normalize("NFD", ch)
    base = decomposed[0] if decomposed else ch
    if base in _CHAR_WIDTH_WEIGHTS:
        return _CHAR_WIDTH_WEIGHTS[base]
    if base.isupper():
        return 0.70
    if base.isdigit():
        return 0.58
    return 0.56


def _try_load_truetype(
    font_name: str,
    font_size: int,
    extra_dirs: Sequence[Path],
) -> _PilFontProtocol | None:
    try:
        image_font = importlib.import_module("PIL.ImageFont")
    except ImportError:
        return None

    candidate_path = _find_font_file(font_name, extra_dirs)
    if candidate_path is None:
        return None
    try:
        loaded: _PilFontProtocol = image_font.truetype(str(candidate_path), size=max(8, font_size))
        return loaded
    except OSError:
        return None


def _find_font_file(font_name: str, extra_dirs: Sequence[Path]) -> Path | None:
    normalized = re.sub(r"[^a-z0-9]", "", font_name.casefold())
    if not normalized:
        return None
    search_dirs: list[Path] = list(extra_dirs)
    win_dir = os.environ.get("WINDIR")
    if win_dir:
        search_dirs.append(Path(win_dir) / "Fonts")
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        search_dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")

    for directory in search_dirs:
        if not directory.is_dir():
            continue
        entries = _safe_list_dir(directory)
        for entry in entries:
            if entry.suffix.lower() not in (".ttf", ".otf"):
                continue
            stem_norm = re.sub(r"[^a-z0-9]", "", entry.stem.casefold())
            if normalized in stem_norm:
                return entry
    return None


def _safe_list_dir(directory: Path) -> list[Path]:
    try:
        return list(directory.iterdir())
    except OSError:
        return []


@dataclass(frozen=True)
class _Token:
    raw: str
    clean: str
    lower: str
    is_title: bool
    is_number: bool
    ends_strong: bool
    ends_soft: bool


def _tokenize_words(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    for raw in re.findall(r"\S+", text):
        stripped_right = raw.rstrip("\"'”’)]}》」")
        ends_strong = bool(stripped_right) and stripped_right[-1] in _STRONG_END_PUNCT
        ends_soft = bool(stripped_right) and stripped_right[-1] in _SOFT_END_PUNCT
        clean = raw.strip(_STRIP_PUNCT)
        lower = clean.casefold()
        is_title = _is_title_case_token(clean)
        is_number = bool(_NUMBER_RE.match(clean)) or lower in _NUMBER_WORDS
        tokens.append(
            _Token(
                raw=raw,
                clean=clean,
                lower=lower,
                is_title=is_title,
                is_number=is_number,
                ends_strong=ends_strong,
                ends_soft=ends_soft,
            )
        )
    return tokens


def _is_title_case_token(word: str) -> bool:
    if len(word) < 2:
        return False
    first = word[0]
    return first.isalpha() and first.isupper() and any(ch.islower() for ch in word[1:])


class VietnameseLineBreaker(ISemanticLineBreaker):
    """Semantic Vietnamese subtitle line-breaker implementing ``ISemanticLineBreaker``."""

    def __init__(
        self,
        *,
        width_estimator: GlyphWidthEstimator | None = None,
        keyword_extractor: KeywordHighlightExtractor | None = None,
        enable_short_cue_merge: bool = False,
        short_cue_max_words: int = DEFAULT_SHORT_CUE_MAX_WORDS,
        short_cue_max_gap_ms: int = DEFAULT_SHORT_CUE_MAX_GAP_MS,
        max_merged_chars: int = DEFAULT_MAX_MERGED_CHARS,
    ) -> None:
        self.width_estimator = width_estimator or GlyphWidthEstimator()
        self.keyword_extractor = keyword_extractor or KeywordHighlightExtractor()
        self.enable_short_cue_merge = bool(enable_short_cue_merge)
        self.short_cue_max_words = max(1, int(short_cue_max_words))
        self.short_cue_max_gap_ms = max(0, int(short_cue_max_gap_ms))
        self.max_merged_chars = max(20, int(max_merged_chars))

    def merge_short_cues(
        self,
        cues: Sequence[CueV4],
        *,
        max_words: int | None = None,
        max_gap_ms: int | None = None,
        max_merged_chars: int | None = None,
    ) -> list[CueV4]:
        """Merge fragmented short cues (2-3 words, same ``speaker_id``, gap < 150ms)."""
        if not cues:
            return []
        word_limit = self.short_cue_max_words if max_words is None else max(1, int(max_words))
        gap_limit = self.short_cue_max_gap_ms if max_gap_ms is None else max(0, int(max_gap_ms))
        char_limit = self.max_merged_chars if max_merged_chars is None else max(20, int(max_merged_chars))

        merged: list[CueV4] = [copy.deepcopy(cues[0])]
        for cue in cues[1:]:
            prev = merged[-1]
            if _can_merge_cues(prev, cue, word_limit=word_limit, gap_limit=gap_limit, char_limit=char_limit):
                _merge_into_previous(prev, cue)
            else:
                merged.append(copy.deepcopy(cue))

        for idx, cue in enumerate(merged, start=1):
            cue.index = idx
        return merged

    def format_cues(
        self,
        cues: Sequence[CueV4],
        style: SubtitleStylePreset,
        *,
        glossary: Sequence[GlossaryTerm] = (),
    ) -> list[CueV4]:
        """Populate ``formatted_lines`` and ``keywords`` for every cue.

        When ``enable_short_cue_merge`` is ``False`` (default), strictly preserves cue
        timing, IDs, and count 1:1 per ``ISemanticLineBreaker``.
        """
        working = self.merge_short_cues(cues) if self.enable_short_cue_merge else [copy.deepcopy(c) for c in cues]
        extracted_map = self.keyword_extractor.extract_for_cues(working, style, glossary=glossary)
        glossary_phrases = [term.target.strip() for term in glossary if term.target.strip()]

        for cue in working:
            source_text = cue.translated_text.strip()
            cue.formatted_lines = (
                self.break_text(source_text, style, glossary_phrases=glossary_phrases)
                if source_text
                else []
            )
            if not cue.keywords:
                cue.keywords = extracted_map.get(cue.id, [])
        return working

    def break_text(
        self,
        text: str,
        style: SubtitleStylePreset,
        *,
        glossary_phrases: Sequence[str] = (),
        max_line_width_px: float | None = None,
    ) -> list[str]:
        """Balance Vietnamese subtitle text across up to ``style.max_lines`` lines semantically."""
        cleaned = re.sub(r"[ \t]+", " ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()
        if not cleaned:
            return []

        max_lines = max(1, min(4, style.max_lines))
        max_chars = max(10, style.max_chars_per_line)
        target_width = (
            max_line_width_px
            if max_line_width_px is not None
            else self.width_estimator.measure_stdlib("n" * max_chars, style.font, style.size)
        )

        # Preserve intentional explicit line breaks if they already fit.
        if "\n" in cleaned:
            explicit = [part.strip() for part in cleaned.split("\n") if part.strip()]
            if len(explicit) <= max_lines and all(len(line) <= max_chars for line in explicit):
                return explicit
            cleaned = " ".join(explicit)

        tokens = _tokenize_words(cleaned)
        if not tokens:
            return []
        if max_lines == 1 or len(tokens) == 1:
            return [cleaned]

        full_width = self.width_estimator.measure(cleaned, style.font, style.size)
        if len(cleaned) <= max_chars and full_width <= target_width * 1.02:
            return [cleaned]

        bonds = _compute_break_costs(tokens, glossary_phrases)
        if max_lines == 2 or (len(cleaned) <= max_chars * 2 + 6 and full_width <= target_width * 2.15):
            return _best_two_line_split(
                tokens,
                bonds=bonds,
                estimator=self.width_estimator,
                style=style,
                max_chars=max_chars,
                target_width=target_width,
            )

        return _best_multi_line_split(
            tokens,
            bonds=bonds,
            estimator=self.width_estimator,
            style=style,
            max_lines=max_lines,
            max_chars=max_chars,
            target_width=target_width,
        )


def _can_merge_cues(
    prev: CueV4,
    curr: CueV4,
    *,
    word_limit: int,
    gap_limit: int,
    char_limit: int,
) -> bool:
    if prev.speaker_id != curr.speaker_id:
        return False
    gap_ms = curr.start_ms - prev.end_ms
    if gap_ms < 0 or gap_ms >= gap_limit:
        return False
    prev_text = prev.translated_text.strip()
    curr_text = curr.translated_text.strip()
    if not prev_text or not curr_text:
        return False
    prev_words = prev_text.split()
    curr_words = curr_text.split()
    if min(len(prev_words), len(curr_words)) > word_limit:
        return False
    if len(prev_words) + len(curr_words) > DEFAULT_MAX_MERGED_WORDS:
        return False
    return len(prev_text) + 1 + len(curr_text) <= char_limit


def _merge_into_previous(prev: CueV4, curr: CueV4) -> None:
    prev.end_ms = max(prev.end_ms, curr.end_ms)
    if curr.raw_text.strip():
        prev.raw_text = f"{prev.raw_text.strip()} {curr.raw_text.strip()}".strip()
    prev.translated_text = f"{prev.translated_text.strip()} {curr.translated_text.strip()}".strip()
    for box in curr.ocr_bboxes:
        if box not in prev.ocr_bboxes:
            prev.ocr_bboxes.append(list(box))
    prev.formatted_lines = []
    prev.keywords = []


def _compute_break_costs(tokens: Sequence[_Token], glossary_phrases: Sequence[str]) -> list[float]:
    """Return cost of breaking *after* token ``i`` (between ``i`` and ``i + 1``).

    Positive values penalize breaking protected Vietnamese phrases; negative values reward
    breaking at punctuation and natural clause boundaries.
    """
    count = len(tokens)
    costs = [0.0] * max(0, count - 1)
    glossary_locked = _glossary_protected_boundaries(tokens, glossary_phrases)

    for idx in range(count - 1):
        left = tokens[idx]
        right = tokens[idx + 1]
        prev_lower = tokens[idx - 1].lower if idx > 0 else ""
        next_lower = tokens[idx + 2].lower if idx + 2 < count else ""
        costs[idx] = _boundary_cost(
            left,
            right,
            prev_lower=prev_lower,
            next_lower=next_lower,
            is_sentence_start=(idx == 0 or tokens[idx - 1].ends_strong),
            in_glossary=(idx in glossary_locked),
        )
    return costs


def _glossary_protected_boundaries(tokens: Sequence[_Token], glossary_phrases: Sequence[str]) -> set[int]:
    locked: set[int] = set()
    lowers = [tok.lower for tok in tokens]
    for phrase in glossary_phrases:
        parts = [p.strip(_STRIP_PUNCT).casefold() for p in phrase.split() if p.strip(_STRIP_PUNCT)]
        if len(parts) < 2:
            continue
        span = len(parts)
        for start in range(len(lowers) - span + 1):
            if lowers[start : start + span] == parts:
                for pos in range(start, start + span - 1):
                    locked.add(pos)
    return locked


def _boundary_cost(
    left: _Token,
    right: _Token,
    *,
    prev_lower: str,
    next_lower: str,
    is_sentence_start: bool,
    in_glossary: bool,
) -> float:
    cost = 0.0
    if in_glossary:
        cost += 120.0

    # 1. Punctuation bonuses (never blocked by phrase rules after terminal punctuation).
    if left.ends_strong:
        return cost - 58.0
    if left.ends_soft:
        return cost - 42.0

    # 2. Protected Vietnamese phrases.
    if _is_proper_name_pair(left, right, is_sentence_start=is_sentence_start):
        cost += 92.0
    if _is_honorific_name_pair(left, right):
        cost += 96.0
    if _is_negation_or_aux_pair(left, right, prev_lower=prev_lower):
        cost += 84.0
    if _is_number_unit_pair(left, right, prev_lower=prev_lower):
        cost += 92.0
    if left.lower in _DANGLING_FUNCTION_WORDS:
        cost += 30.0

    # 3. Natural clause boundary bonuses before conjunctions (when not bound by negation/modal).
    if _is_clause_conjunction_break(left, right, prev_lower=prev_lower, next_lower=next_lower):
        cost -= 34.0
    return cost


def _is_proper_name_pair(left: _Token, right: _Token, *, is_sentence_start: bool) -> bool:
    if not (left.is_title and right.is_title):
        return False
    return not (is_sentence_start and left.lower in _CLAUSE_CONJUNCTIONS)


def _is_honorific_name_pair(left: _Token, right: _Token) -> bool:
    if (left.lower, right.lower) in _TWO_WORD_TITLES:
        return True
    return left.lower in _HONORIFICS and right.is_title


def _is_negation_or_aux_pair(left: _Token, right: _Token, *, prev_lower: str) -> bool:
    if (left.lower, right.lower) in _TWO_WORD_AUX:
        return True
    if (prev_lower, left.lower) in _TWO_WORD_AUX and right.lower not in _CLAUSE_CONJUNCTIONS:
        return True
    return left.lower in _NEGATION_AND_AUX and right.lower not in _CLAUSE_CONJUNCTIONS


def _is_number_unit_pair(left: _Token, right: _Token, *, prev_lower: str) -> bool:
    if left.is_number and (right.lower in _UNITS_AND_CLASSIFIERS or right.is_number):
        return True
    return (
        prev_lower in _NUMBER_WORDS
        and left.lower in ("mươi", "trăm", "nghìn", "ngàn", "vạn", "triệu")
        and (right.lower in _UNITS_AND_CLASSIFIERS or right.is_number)
    )


def _is_clause_conjunction_break(
    left: _Token,
    right: _Token,
    *,
    prev_lower: str,
    next_lower: str,
) -> bool:
    if right.lower not in _CLAUSE_CONJUNCTIONS:
        return False
    # Guard modal "nên" ("anh nên đi", "không nên nói") vs causal conjunction ("mưa nên ở nhà").
    if right.lower == "nên" and (left.lower in _NEGATION_AND_AUX or left.lower in _SUBJECT_PRONOUNS):
        return False
    # Guard two-word conjunctions ("cho nên", "bởi vì", "mặc dù", "nhưng mà", "vậy nên"): break before first word.
    if (left.lower, right.lower) in {
        ("cho", "nên"), ("vậy", "nên"), ("bởi", "vì"), ("mặc", "dù"),
        ("nhưng", "mà"), ("thế", "nhưng"), ("hay", "là"), ("trước", "khi"), ("sau", "khi"),
    }:
        return False
    _ = (prev_lower, next_lower)
    return True


def _best_two_line_split(
    tokens: Sequence[_Token],
    *,
    bonds: Sequence[float],
    estimator: GlyphWidthEstimator,
    style: SubtitleStylePreset,
    max_chars: int,
    target_width: float,
) -> list[str]:
    raws = [tok.raw for tok in tokens]
    best_idx = 1
    best_score = float("inf")

    for split_idx in range(1, len(raws)):
        line1 = " ".join(raws[:split_idx])
        line2 = " ".join(raws[split_idx:])
        w1 = estimator.measure(line1, style.font, style.size)
        w2 = estimator.measure(line2, style.font, style.size)
        score = _evaluate_two_line_score(
            line1=line1,
            line2=line2,
            w1=w1,
            w2=w2,
            line2_word_count=len(raws) - split_idx,
            boundary_cost=bonds[split_idx - 1],
            max_chars=max_chars,
            target_width=target_width,
        )
        if score < best_score:
            best_score = score
            best_idx = split_idx

    return [" ".join(raws[:best_idx]), " ".join(raws[best_idx:])]


def _evaluate_two_line_score(
    *,
    line1: str,
    line2: str,
    w1: float,
    w2: float,
    line2_word_count: int,
    boundary_cost: float,
    max_chars: int,
    target_width: float,
) -> float:
    max_w = max(w1, w2, 1.0)
    imbalance = abs(w1 - w2) / max_w
    # Slight bottom-heavy preference looks cleanest in centered subtitles.
    top_heavy_bias = 3.0 if w1 > w2 * 1.15 else 0.0
    overflow = 0.0
    for line, width in ((line1, w1), (line2, w2)):
        if len(line) > max_chars:
            overflow += (len(line) - max_chars) * 14.0
        if width > target_width:
            overflow += ((width - target_width) / max(1.0, target_width)) * 90.0
    orphan = 34.0 if (line2_word_count == 1 and len(line2) <= 8 and boundary_cost >= -20.0) else 0.0
    return boundary_cost + imbalance * 38.0 + top_heavy_bias + overflow + orphan


def _best_multi_line_split(
    tokens: Sequence[_Token],
    *,
    bonds: Sequence[float],
    estimator: GlyphWidthEstimator,
    style: SubtitleStylePreset,
    max_lines: int,
    max_chars: int,
    target_width: float,
) -> list[str]:
    """Dynamic programming splitter for 3-4 line captions respecting semantic bonds."""
    raws = [tok.raw for tok in tokens]
    n = len(raws)
    inf = float("inf")
    dp: list[list[float]] = [[inf] * (n + 1) for _ in range(max_lines + 1)]
    parent: list[list[int]] = [[-1] * (n + 1) for _ in range(max_lines + 1)]
    dp[0][0] = 0.0

    for line_no in range(1, max_lines + 1):
        for end in range(line_no, n + 1):
            for start in range(line_no - 1, end):
                prev_cost = dp[line_no - 1][start]
                if prev_cost == inf:
                    continue
                line = " ".join(raws[start:end])
                width = estimator.measure(line, style.font, style.size)
                seg_cost = _segment_cost(
                    line, width, target_width, max_chars, is_last=(end == n), word_count=(end - start)
                )
                brk_cost = bonds[start - 1] if start > 0 else 0.0
                total = prev_cost + seg_cost + brk_cost
                if total < dp[line_no][end]:
                    dp[line_no][end] = total
                    parent[line_no][end] = start

    best_k = min(range(2, max_lines + 1), key=lambda k: dp[k][n] + (k - 2) * 20.0)
    lines: list[str] = []
    pos = n
    for k in range(best_k, 0, -1):
        start = parent[k][pos]
        if start < 0:
            break
        lines.append(" ".join(raws[start:pos]))
        pos = start
    lines.reverse()
    return lines or [" ".join(raws)]


def _segment_cost(
    line: str,
    width: float,
    target_width: float,
    max_chars: int,
    *,
    is_last: bool,
    word_count: int,
) -> float:
    overflow = 0.0
    if len(line) > max_chars:
        overflow += (len(line) - max_chars) * 16.0
    if width > target_width:
        overflow += ((width - target_width) / max(1.0, target_width)) * 95.0
    underfill = max(0.0, 1.0 - (width / max(1.0, target_width))) * (12.0 if is_last else 22.0)
    orphan = 30.0 if (is_last and word_count == 1 and len(line) <= 8) else 0.0
    return overflow + underfill + orphan


__all__ = [
    "DEFAULT_MAX_MERGED_CHARS",
    "DEFAULT_SHORT_CUE_MAX_GAP_MS",
    "DEFAULT_SHORT_CUE_MAX_WORDS",
    "GlyphWidthEstimator",
    "VietnameseLineBreaker",
]
