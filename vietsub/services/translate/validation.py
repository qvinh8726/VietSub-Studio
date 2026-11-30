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


def validate_translation_language(source_srt, translated_srt, source_lang=None):
    """Reject unchanged or bilingual source output before it reaches the result file."""
    if source_lang == "vi":
        return translated_srt

    source_blocks = parse_srt_blocks(source_srt)
    translated_blocks = parse_srt_blocks(translated_srt)
    source_texts = [text for _, _, text in source_blocks]
    translated_texts = [text for _, _, text in translated_blocks]
    source_joined = "\n".join(source_texts)
    translated_joined = "\n".join(translated_texts)
    source_text = re.sub(r"\s+", "", source_joined)
    translated_text = re.sub(r"\s+", "", translated_joined)
    unchanged = bool(source_text) and source_text == translated_text

    source_cjk, source_words, _, _ = translation_language_stats(source_srt)
    translated_cjk, translated_words, translated_cjk_lines, translated_lines = (
        translation_language_stats(translated_srt)
    )

    # Japanese (Kana; may also include Kanji)
    source_kana = len(KANA_CHAR_PATTERN.findall(source_joined))
    if source_kana >= 4 and (source_kana / max(1, source_words) >= 0.15 or source_lang == "ja"):
        translated_kana = len(KANA_CHAR_PATTERN.findall(translated_joined))
        translated_kana_lines = sum(bool(KANA_CHAR_PATTERN.search(text)) for text in translated_texts)
        kana_ratio = translated_kana / max(1, translated_words)
        kana_line_ratio = translated_kana_lines / max(1, translated_lines)
        kana_bilingual = (
            translated_kana >= max(6, int(source_kana * 0.2))
            and (kana_ratio >= 0.08 or kana_line_ratio >= 0.30)
        )
        if unchanged or kana_ratio >= 0.15 or kana_bilingual:
            raise ValueError(
                "Model vẫn trả về tiếng Nhật hoặc song ngữ Nhật-Việt; "
                "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
            )

    # Korean (Hangul)
    source_hangul = len(HANGUL_CHAR_PATTERN.findall(source_joined))
    if source_hangul >= 4 and (source_hangul / max(1, source_words) >= 0.25 or source_lang == "ko"):
        translated_hangul = len(HANGUL_CHAR_PATTERN.findall(translated_joined))
        translated_hangul_lines = sum(bool(HANGUL_CHAR_PATTERN.search(text)) for text in translated_texts)
        hangul_ratio = translated_hangul / max(1, translated_words)
        hangul_line_ratio = translated_hangul_lines / max(1, translated_lines)
        hangul_bilingual = (
            translated_hangul >= max(6, int(source_hangul * 0.2))
            and (hangul_ratio >= 0.10 or hangul_line_ratio >= 0.30)
        )
        if unchanged or hangul_ratio >= 0.25 or hangul_bilingual:
            raise ValueError(
                "Model vẫn trả về tiếng Hàn hoặc song ngữ Hàn-Việt; "
                "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
            )

    # Chinese (CJK)
    if source_cjk >= 4 and source_cjk / max(1, source_words) >= 0.25:
        translated_ratio = translated_cjk / max(1, translated_words)
        translated_line_ratio = translated_cjk_lines / max(1, translated_lines)
        bilingual = (
            translated_cjk >= max(8, int(source_cjk * 0.2))
            and (translated_ratio >= 0.12 or translated_line_ratio >= 0.30)
        )
        if unchanged or translated_ratio >= 0.35 or bilingual:
            raise ValueError(
                "Model vẫn trả về tiếng Trung hoặc song ngữ Trung-Việt; "
                "hãy chạy lại bước dịch hoặc chọn model dịch mạnh hơn."
            )
        return translated_srt

    # English (or Latin-script untranslated echo when source has no CJK/Kana/Hangul/Vietnamese diacritics)
    source_vi = len(VIETNAMESE_DIACRITIC_PATTERN.findall(source_joined))
    source_latin_words = len(re.findall(r"[A-Za-z]{2,}", source_joined))
    is_english_source = (
        source_lang == "en"
        or (
            source_lang is None
            and source_vi == 0
            and source_cjk == 0
            and source_kana == 0
            and source_hangul == 0
            and source_latin_words >= 4
        )
    )
    if is_english_source:
        comparable = [
            (" ".join(src.lower().split()), " ".join(dst.lower().split()))
            for src, dst in zip(source_texts, translated_texts)
            if len(re.findall(r"[A-Za-z]", src)) >= 4
        ]
        if comparable:
            identical = sum(1 for src, dst in comparable if src == dst)
            translated_vi = len(VIETNAMESE_DIACRITIC_PATTERN.findall(translated_joined))
            translated_alpha = len(re.findall(r"[A-Za-zÀ-ỹ]", translated_joined))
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
            if too_much_echo or long_without_vietnamese:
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
