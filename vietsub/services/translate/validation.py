"""Checks and repairs applied to a translated SRT before the app accepts it.

Moved verbatim from app.py: the language heuristics are tuned on real model output
and are covered by the regression tests in tests/test_app.py, so change them only
together with a test that shows the case.
"""
import re

from vietsub.core import srt_utils

SRT_TIMECODE_LINE_PATTERN = srt_utils.TIMECODE_LINE_PATTERN
SRT_TIMECODE_PATTERN = srt_utils.TIMECODE_PATTERN
parse_srt_blocks = srt_utils.parse_blocks
srt_block_times = srt_utils.block_times
validate_srt_structure = srt_utils.validate_blocks


def extract_api_translated_srt(content, source_srt, source_lang=None):
    fenced_blocks = re.findall(
        r"```(?:srt)?\s*\n?(.*?)```",
        content,
        flags=re.IGNORECASE | re.DOTALL,
    )
    candidates = fenced_blocks or [content]
    translated_srt = max(candidates, key=lambda value: len(SRT_TIMECODE_PATTERN.findall(value)))
    return normalize_translated_srt(source_srt, translated_srt.strip(), source_lang=source_lang)


def validate_translated_srt(source_srt, translated_srt, source_lang=None):
    validate_srt_structure(source_srt, "SRT gốc")
    validate_srt_structure(translated_srt, "SRT dịch")
    source_timecodes = SRT_TIMECODE_PATTERN.findall(source_srt)
    translated_timecodes = SRT_TIMECODE_PATTERN.findall(translated_srt)
    if not source_timecodes:
        raise ValueError("SRT gốc không có mốc thời gian hợp lệ.")
    if source_timecodes != translated_timecodes:
        raise ValueError(
            "Phản hồi Gemini không phải SRT đầy đủ hoặc đã thay đổi mốc thời gian; không lưu file."
        )
    validate_translation_language(source_srt, translated_srt, source_lang=source_lang)
    return translated_srt

CJK_CHAR_PATTERN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

KANA_CHAR_PATTERN = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff]")

HANGUL_CHAR_PATTERN = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")

VIETNAMESE_DIACRITIC_PATTERN = re.compile(
    r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ"
    r"ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴÈÉẸẺẼÊỀẾỆỂỄÌÍỊỈĨÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠÙÚỤỦŨƯỪỨỰỬỮỲÝỴỶỸĐ]"
)


def translation_language_stats(srt_content):
    """Return CJK/word counts used to catch an API echoing the Chinese source."""
    blocks = parse_srt_blocks(srt_content)
    texts = [text for _, _, text in blocks]
    joined = "\n".join(texts)
    cjk_count = len(CJK_CHAR_PATTERN.findall(joined))
    word_count = sum(character.isalnum() for character in joined)
    cjk_lines = sum(bool(CJK_CHAR_PATTERN.search(text)) for text in texts)
    return cjk_count, word_count, cjk_lines, len(texts)


class _CueTexts:
    """The cue texts of one SRT with the counts the language checks share."""

    def __init__(self, srt_content):
        self.texts = [text for _, _, text in parse_srt_blocks(srt_content)]
        self.joined = "\n".join(self.texts)
        self.cjk, self.words, _, self.lines = translation_language_stats(srt_content)

    def count(self, pattern):
        return len(pattern.findall(self.joined))

    def lines_with(self, pattern):
        return sum(bool(pattern.search(text)) for text in self.texts)


def _keeps_source_script(translated, pattern, *, source_count, minimum, bilingual_ratio, echo_ratio):
    """Whether a translation is still mostly in the source script, or mixes it in line after line."""
    count = translated.count(pattern)
    ratio = count / max(1, translated.words)
    line_ratio = translated.lines_with(pattern) / max(1, translated.lines)
    bilingual = count >= max(minimum, int(source_count * 0.2)) and (ratio >= bilingual_ratio or line_ratio >= 0.30)
    return ratio >= echo_ratio or bilingual


def _is_english_source(source, source_lang, other_script_counts):
    if source_lang == "en":
        return True
    return (source_lang is None
            and source.count(VIETNAMESE_DIACRITIC_PATTERN) == 0
            and not any(other_script_counts)
            and len(re.findall(r"[A-Za-z]{2,}", source.joined)) >= 4)


def _echoes_english(source, translated):
    """Whether most comparable lines came back word for word, or a long text has no Vietnamese at all."""
    comparable = [
        (" ".join(src.lower().split()), " ".join(dst.lower().split()))
        for src, dst in zip(source.texts, translated.texts)
        if len(re.findall(r"[A-Za-z]", src)) >= 4
    ]
    if not comparable:
        return False
    identical = sum(1 for src, dst in comparable if src == dst)
    translated_vi = translated.count(VIETNAMESE_DIACRITIC_PATTERN)
    translated_alpha = len(re.findall(r"[A-Za-zÀ-ỹ]", translated.joined))
    too_much_echo = (
        (len(comparable) >= 2 and identical / len(comparable) >= 0.75)
        or (
            len(comparable) == 1
            and identical == 1
            and len(re.findall(r"[A-Za-z]{2,}", comparable[0][0])) >= 4
        )
    )
    long_without_vietnamese = (
        len(comparable) >= 6 and translated_alpha >= 120 and translated_vi == 0
    )
    return too_much_echo or long_without_vietnamese


def validate_translation_language(source_srt, translated_srt, source_lang=None):
    """Reject unchanged or bilingual source output before it reaches the result file."""
    if source_lang == "vi":
        return translated_srt

    source, translated = _CueTexts(source_srt), _CueTexts(translated_srt)
    source_text = re.sub(r"\s+", "", source.joined)
    unchanged = bool(source_text) and source_text == re.sub(r"\s+", "", translated.joined)

    # Japanese (Kana; may also include Kanji)
    source_kana = source.count(KANA_CHAR_PATTERN)
    japanese_source = source_kana >= 4 and (source_kana / max(1, source.words) >= 0.15 or source_lang == "ja")
    if japanese_source and (unchanged or _keeps_source_script(
            translated, KANA_CHAR_PATTERN, source_count=source_kana, minimum=6, bilingual_ratio=0.08, echo_ratio=0.15)):
        raise ValueError(
            "Model vẫn trả về tiếng Nhật hoặc song ngữ Nhật-Việt; "
            "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
        )

    # Korean (Hangul)
    source_hangul = source.count(HANGUL_CHAR_PATTERN)
    korean_source = source_hangul >= 4 and (source_hangul / max(1, source.words) >= 0.25 or source_lang == "ko")
    if korean_source and (unchanged or _keeps_source_script(
            translated, HANGUL_CHAR_PATTERN, source_count=source_hangul, minimum=6, bilingual_ratio=0.10,
            echo_ratio=0.25)):
        raise ValueError(
            "Model vẫn trả về tiếng Hàn hoặc song ngữ Hàn-Việt; "
            "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
        )

    # Chinese (CJK)
    if source.cjk >= 4 and source.cjk / max(1, source.words) >= 0.25:
        if unchanged or _keeps_source_script(translated, CJK_CHAR_PATTERN, source_count=source.cjk,
                                             minimum=8, bilingual_ratio=0.12, echo_ratio=0.35):
            raise ValueError(
                "Model vẫn trả về tiếng Trung hoặc song ngữ Trung-Việt; "
                "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
            )
        return translated_srt

    # English (or Latin-script untranslated echo when source has no CJK/Kana/Hangul/Vietnamese diacritics)
    if (_is_english_source(source, source_lang, (source.cjk, source_kana, source_hangul))
            and _echoes_english(source, translated)):
        raise ValueError(
            "Model vẫn trả về nguyên văn tiếng Anh hoặc chưa dịch sang tiếng Việt; "
            "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
        )

    return translated_srt


def normalize_translated_srt(source_srt, translated_srt, source_lang=None):
    """Rebuild a translation on the source indexes and timecodes, block by block.

    Models sometimes renumber a chunk from 1 or rewrite timecodes. When the block
    count matches and either the indexes or the times still line up, the source
    values are restored. Glued blocks (a missing blank line) and missing blocks
    are rejected, so a bad chunk is never cached as a resumable part.
    """
    source_blocks = parse_srt_blocks(source_srt)
    translated_blocks = parse_srt_blocks(translated_srt)
    if not source_blocks:
        validate_srt_structure(source_srt, "SRT gốc")
    if not translated_blocks:
        raise ValueError("Phản hồi dịch không phải SRT đầy đủ; không lưu file.")
    for _, _, text in translated_blocks:
        if any(SRT_TIMECODE_LINE_PATTERN.fullmatch(line) for line in text.splitlines()):
            raise ValueError("Bản dịch có block bị dính nhau (thiếu dòng trống giữa hai block).")
    if len(translated_blocks) != len(source_blocks):
        raise ValueError(
            f"Bản dịch có {len(translated_blocks)}/{len(source_blocks)} block so với SRT gốc."
        )
    same_indexes = [block[0] for block in source_blocks] == [block[0] for block in translated_blocks]
    same_times = srt_block_times(source_blocks) == srt_block_times(translated_blocks)
    if not same_indexes and not same_times:
        raise ValueError("Bản dịch lệch cả số thứ tự lẫn mốc thời gian so với SRT gốc.")
    rebuilt = "\n\n".join(
        f"{source_index}\n{source_timecode}\n{translated_text}"
        for (source_index, source_timecode, _), (_, _, translated_text) in zip(
            source_blocks, translated_blocks
        )
    )
    return validate_translated_srt(source_srt, rebuilt, source_lang=source_lang)


def extract_gemini_translated_srt(response, source_srt, source_lang=None):
    if not response:
        raise RuntimeError("Không tìm thấy câu trả lời của AI để trích xuất phụ đề.")
    code_blocks = response.locator("pre")
    if code_blocks.count() == 0:
        code_blocks = response.locator("code")
    # Keep only code blocks that contain subtitles (a term list is ignored) and join
    # them with a blank line so a reply split over two blocks stays valid SRT.
    subtitle_blocks = [
        text.strip()
        for text in (code_blocks.all_inner_texts() if code_blocks.count() > 0 else [])
        if SRT_TIMECODE_PATTERN.search(text)
    ]
    if subtitle_blocks:
        translated_srt = "\n\n".join(subtitle_blocks) + "\n"
    else:
        translated_srt = response.inner_text()
    translated_srt = re.sub(r'^```[a-zA-Z0-9]*\n', '', translated_srt, flags=re.MULTILINE)
    translated_srt = re.sub(r'\n```$', '', translated_srt)
    return normalize_translated_srt(source_srt, translated_srt.strip(), source_lang=source_lang)
