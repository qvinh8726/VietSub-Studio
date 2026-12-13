"""Translation instructions and the prompts built from them."""

from vietsub import glossary as translation_glossary

MAX_TRANSLATION_INSTRUCTIONS_CHARS = 16_000

# Default instructions for community builds: neutral rules for any kind of video.
TRANSLATION_DEFAULT_INSTRUCTIONS = """\
Bạn là biên dịch viên phụ đề chuyên nghiệp, dịch sang tiếng Việt.

QUY TẮC:
- Dịch tự nhiên, sát nghĩa và đúng ngữ cảnh của cả đoạn; không dịch word-by-word.
- Chọn đại từ nhân xưng theo quan hệ và sắc thái nhân vật (tôi/bạn, anh/em, tao/mày,
  ngài/tôi...) và giữ cách xưng hô nhất quán trong toàn bộ đoạn.
- Giữ tên riêng, thương hiệu và thuật ngữ chuyên ngành ở cách gọi phổ biến nhất với người
  Việt; nếu không chắc, giữ nguyên cách viết gốc.
- Câu ngắn gọn, dễ đọc trên màn hình; mỗi block không quá 2 dòng.
- Giữ nguyên tuyệt đối số thứ tự và timestamp của từng block.
- Chỉ trả về đúng một block SRT; không thêm lời giải thích hay ghi chú.
""".strip()


def validate_translation_instructions(value):
    if value in (None, ""):
        return TRANSLATION_DEFAULT_INSTRUCTIONS
    if not isinstance(value, str):
        raise ValueError("Cách dịch mong muốn không hợp lệ.")
    normalized = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return TRANSLATION_DEFAULT_INSTRUCTIONS
    if len(normalized) > MAX_TRANSLATION_INSTRUCTIONS_CHARS:
        raise ValueError(
            f"Cách dịch mong muốn không được vượt quá {MAX_TRANSLATION_INSTRUCTIONS_CHARS:,} ký tự."
        )
    if any(ord(character) < 32 and character not in "\n\t" for character in normalized):
        raise ValueError("Cách dịch mong muốn chứa ký tự điều khiển không hợp lệ.")
    return normalized

SOURCE_LANGUAGE_NAMES = {
    "ch": "tiếng Trung",
    "en": "tiếng Anh",
    "ja": "tiếng Nhật",
    "ko": "tiếng Hàn",
    "vi": "tiếng Việt",
}


def source_language_name(source_lang):
    return SOURCE_LANGUAGE_NAMES.get(source_lang, SOURCE_LANGUAGE_NAMES["ch"])


def build_translation_task_rules(source_lang="ch"):
    if source_lang == "vi":
        return (
            "ĐẦU VÀO LÀ PHỤ ĐỀ TIẾNG VIỆT NHẬN DẠNG BẰNG OCR. ĐẦU RA BẮT BUỘC LÀ TIẾNG VIỆT.\n"
            "Chỉ sửa lỗi chính tả, dấu và chữ nhận dạng sai; giữ nguyên ý và cách xưng hô.\n"
            "Giữ nguyên số thứ tự và timestamp; chỉ sửa phần nội dung phụ đề.\n"
            "Đặt toàn bộ SRT đã sửa trong đúng một block code srt.\n\n"
            "Hãy sửa SRT sau đây, không được bỏ sót block nào:\n\n"
        )
    if source_lang == "ch":
        language_rules = (
            "ĐẦU VÀO LÀ TIẾNG TRUNG. ĐẦU RA BẮT BUỘC LÀ TIẾNG VIỆT.\n"
            "Mỗi block chỉ được có nội dung tiếng Việt tự nhiên.\n"
            "Tuyệt đối không chép lại câu tiếng Trung và không xuất song ngữ Trung-Việt.\n"
        )
    else:
        name = source_language_name(source_lang)
        language_rules = (
            f"ĐẦU VÀO LÀ {name.upper()}. ĐẦU RA BẮT BUỘC LÀ TIẾNG VIỆT.\n"
            "Mỗi block chỉ được có nội dung tiếng Việt tự nhiên.\n"
            f"Tuyệt đối không chép lại câu {name} gốc và không xuất song ngữ.\n"
        )
    return (
        language_rules
        + "Giữ nguyên số thứ tự và timestamp; chỉ dịch phần nội dung phụ đề.\n"
        + "Đặt toàn bộ SRT đã dịch trong đúng một block code srt.\n\n"
        + "Hãy dịch SRT sau đây, không được bỏ sót block nào:\n\n"
    )


def build_translation_prompt(
    srt_content,
    translation_instructions=None,
    source_lang="ch",
    glossary=None,
    continuity_context=None,
):
    instructions = validate_translation_instructions(translation_instructions)
    glossary_block = translation_glossary.format_prompt_block(glossary, source_text=srt_content)
    context_block = continuity_context.strip() if isinstance(continuity_context, str) else ""
    parts = [part for part in (instructions, glossary_block, context_block) if part]
    prefix = "\n\n".join(parts)
    return (
        prefix
        + "\n\n"
        + build_translation_task_rules(source_lang)
        + "```srt\n"
        + f"{srt_content}\n"
        + "```"
    )


def build_translation_system_prompt(source_lang="ch"):
    if source_lang == "vi":
        return (
            "Bạn là biên tập viên phụ đề tiếng Việt chuyên nghiệp. Đầu vào là phụ đề tiếng Việt "
            "nhận dạng bằng OCR; hãy sửa lỗi chính tả, dấu và chữ nhận sai mà không đổi ý. "
            "Tuân thủ quy tắc trong yêu cầu người dùng. Giữ nguyên số thứ tự và timestamp, "
            "đặt SRT trong đúng một block code srt."
        )
    if source_lang == "ch":
        direction = "Trung sang Việt"
        echo_rule = "tuyệt đối không chép lại tiếng Trung và không xuất song ngữ"
    else:
        name = source_language_name(source_lang)
        direction = f"{name[len('tiếng '):].capitalize()} sang Việt"
        echo_rule = f"tuyệt đối không chép lại câu {name} gốc và không xuất song ngữ"
    name = source_language_name(source_lang)
    return (
        f"Bạn là biên dịch viên phụ đề {direction} chuyên nghiệp. Đầu vào là {name}, đầu ra chỉ "
        f"được là tiếng Việt; {echo_rule}. Tuân thủ từ điển và quy tắc trong yêu cầu người dùng. "
        "Giữ nguyên số thứ tự và timestamp, đặt SRT trong đúng một block code srt."
    )
