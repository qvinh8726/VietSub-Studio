"""Translating an SRT through the Gemini Notebook page in the automation browser."""
import os
import time
from urllib.parse import urlparse

from vietsub.core.context import HOST as host
from vietsub.sources import browser_capture


def first_visible_locator(page, selectors, *, require_enabled=False):
    for selector in selectors:
        try:
            locator = page.locator(selector)
            for index in range(locator.count()):
                candidate = locator.nth(index)
                if not candidate.is_visible():
                    continue
                if require_enabled and not candidate.is_enabled():
                    continue
                return candidate
        except Exception:
            pass
    return None


def edge_page_needs_login(page):
    hostname = (urlparse(page.url).hostname or "").lower()
    if hostname == "accounts.google.com" or hostname.endswith(".accounts.google.com"):
        return True
    return host.first_visible_locator(page, host.GEMINI_LOGIN_SELECTORS) is not None


def wait_for_gemini_prompt(page, timeout_seconds=15):
    deadline = time.monotonic() + timeout_seconds
    while True:
        host.check_cancel_requested()
        prompt_input = host.first_visible_locator(page, host.GEMINI_INPUT_SELECTORS)
        if prompt_input is not None or host.edge_page_needs_login(page):
            return prompt_input
        if time.monotonic() >= deadline:
            return None
        page.wait_for_timeout(500)


def find_last_response(page, selectors):
    for selector in selectors:
        locator = page.locator(selector)
        if locator.count() > 0:
            return locator.last
    return None


def is_gemini_generating(page):
    stop_selectors = [
        "button[aria-label*='Stop']",
        "button[aria-label*='stop']",
        "button[aria-label*='Dừng']",
        "button[aria-label*='dừng']",
        "button.stop-button",
    ]
    for selector in stop_selectors:
        locator = page.locator(selector)
        if locator.count() > 0 and locator.first.is_visible():
            return True
    return False


def stop_gemini_generation(page):
    stop_selectors = [
        "button[aria-label*='Stop']",
        "button[aria-label*='stop']",
        "button[aria-label*='Dừng']",
        "button[aria-label*='dừng']",
        "button.stop-button",
    ]
    for selector in stop_selectors:
        locator = page.locator(selector)
        if locator.count() > 0 and locator.first.is_visible():
            try:
                locator.first.click(timeout=2000)
                return True
            except Exception:
                pass
    return False


def translate_gemini_chunk(
    gemini_page,
    prompt_input,
    response_selectors,
    submit_selectors,
    source_srt,
    chunk_index,
    chunk_count,
    translation_instructions=None,
    source_lang="ch",
    glossary=None,
):
    previous_response = host.find_last_response(gemini_page, response_selectors)
    previous_response_text = previous_response.inner_text() if previous_response else ""
    prompt = host.build_translation_prompt(
        source_srt,
        translation_instructions,
        source_lang=source_lang,
        glossary=glossary,
    )
    host.log_to_app(
        f"Nạp đoạn dịch {chunk_index}/{chunk_count} ({len(source_srt):,} ký tự)..."
    )
    try:
        prompt_input.focus()
        prompt_input.fill(prompt, timeout=120_000)
    except Exception as error:
        raise RuntimeError(
            f"Không thể nạp đoạn dịch {chunk_index}/{chunk_count} "
            f"({len(source_srt):,} ký tự): {type(error).__name__}."
        ) from error

    submit_btn = host.first_visible_locator(
        gemini_page,
        submit_selectors,
        require_enabled=True,
    )
    if not submit_btn:
        raise RuntimeError("Không tìm thấy nút gửi của Gemini; không thể gửi an toàn.")

    host.log_to_app(f"Gửi đoạn dịch {chunk_index}/{chunk_count} sang NotebookLM...")
    submit_btn.click()
    host.log_to_app(f"Chờ Gemini trả lời đoạn {chunk_index}/{chunk_count}...")
    start_wait = time.monotonic()
    last_length = 0
    stable_count = 0
    while True:
        if host.cancel_requested():
            host.stop_gemini_generation(gemini_page)
            host.check_cancel_requested()
            raise host.WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.")
        if time.monotonic() - start_wait > 300:
            host.stop_gemini_generation(gemini_page)
            raise TimeoutError(
                f"Thời gian dịch đoạn {chunk_index}/{chunk_count} của Gemini quá lâu (quá 5 phút)."
            )
        current_response = host.find_last_response(gemini_page, response_selectors)
        if current_response:
            try:
                text = current_response.inner_text()
                length = len(text)
                if host.is_gemini_generating(gemini_page):
                    stable_count = 0
                    last_length = length
                elif text and text != previous_response_text and length == last_length:
                    stable_count += 1
                    if stable_count >= 3:
                        break
                else:
                    stable_count = 0
                    last_length = length
            except Exception:
                pass
        time.sleep(1)

    translated = host.extract_gemini_translated_srt(
        host.find_last_response(gemini_page, response_selectors),
        source_srt,
        source_lang=source_lang,
    )
    host.log_to_app(f"Đã dịch xong đoạn {chunk_index}/{chunk_count}.")
    return translated


@host.late_decorator("browser_automation")
def translate_srt_via_gemini_edge(
    srt_path,
    notebook_url,
    output_srt=None,
    translation_instructions=None,
    source_lang="ch",
    glossary=None,
):
    host.check_cancel_requested()
    host.log_to_app("Đang đọc nội dung phụ đề thô...")
    with open(srt_path, "r", encoding="utf-8-sig") as f:
        srt_content = f.read().strip()
    if not srt_content:
        raise ValueError("File phụ đề trống. Không có gì để dịch.")
    translation_instructions = host.validate_translation_instructions(
        translation_instructions
    )

    video_path = host.infer_translation_video_path(srt_path)
    video_duration = host.get_video_duration_seconds(video_path) if os.path.isfile(video_path) else None
    translation_chunks, is_long_video = host.split_srt_for_translation(
        srt_content,
        video_duration_seconds=video_duration,
    )
    if is_long_video:
        host.log_to_app(f"SRT dài hoặc dày; chia thành {len(translation_chunks)} đoạn để dịch.")
    else:
        host.log_to_app("SRT nằm trong giới hạn một lượt; dịch toàn bộ trong một lần.")

    notebook_url = host.validate_notebook_url(notebook_url)
    edge_background = bool(host.load_app_config().get("edge_background", True))
    host.ensure_browser_running()
    label = host.browser_label(short=True)

    host.log_to_app(f"Kết nối Playwright vào {label} để thực hiện dịch phụ đề...")
    with host.get_sync_playwright()() as p:
        context = host.browser_context(p)
        notebook_id = urlparse(notebook_url).path.rstrip("/").rsplit("/", 1)[-1]
        gemini_page = next(
            (page for page in context.pages if notebook_id in page.url),
            None,
        )
        if not gemini_page:
            host.log_to_app(f"Notebook chưa mở. Đang mở Notebook trong {label}: {notebook_url}...")
            # The browser starts on one blank tab; reuse it so Notebook never gets a twin tab.
            gemini_page = host.reuse_blank_page(context)
            gemini_page.goto(notebook_url)
            gemini_page.wait_for_timeout(5000)

        host.log_to_app(f"Đã liên kết thành công với tab Notebook: '{gemini_page.title()}'")
        host.log_to_app("Đang chờ giao diện Notebook sẵn sàng...")
        prompt_input = host.wait_for_gemini_prompt(gemini_page)
        if prompt_input is None and browser_capture.page_needs_attention(gemini_page):
            host.require_visible_browser(context, gemini_page)
            host.log_to_app("Vui lòng hoàn tất xác minh trong trình duyệt; app chờ tối đa 3 phút.")
            prompt_input = host.wait_for_gemini_prompt(gemini_page, timeout_seconds=180)
        if prompt_input is None and host.edge_page_needs_login(gemini_page):
            host.require_visible_browser(context, gemini_page)
            raise host.EdgeLoginRequired(
                f"Phiên Google đã hết hạn. {label} đã được mở để đăng nhập; đăng nhập xong hãy bấm Chạy lại."
            )
        if prompt_input is None:
            if edge_background:
                host.require_visible_browser(context, gemini_page)
                raise host.EdgeLoginRequired(
                    f"App chưa tìm thấy khung chat của Notebook khi {label} chạy ẩn. "
                    f"{label} đã được mở để kiểm tra; khi khung chat hiện ra hãy bấm Chạy lại."
                )
            raise RuntimeError("Không tìm thấy khung nhập liệu chat của Gemini.")
        host.set_browser_window_visibility(context, gemini_page, not edge_background)

        response_selectors = [
            "message-content",
            ".model-response",
            ".assistant-message",
            "[data-message-author='assistant']",
            "div.markdown",
            ".chat-message",
        ]
        submit_selectors = [
            "button.send-button",
            "button[aria-label*='Send']",
            "button[aria-label*='Gửi']",
            "button[aria-label*='send']",
            "button[aria-label*='gửi']",
        ]
        translated_chunks = []
        for chunk_index, source_chunk in enumerate(translation_chunks, 1):
            host.check_cancel_requested()
            try:
                translated_chunks.append(
                    host.translate_gemini_chunk(
                        gemini_page,
                        prompt_input,
                        response_selectors,
                        submit_selectors,
                        source_chunk,
                        chunk_index,
                        len(translation_chunks),
                        translation_instructions,
                        source_lang=source_lang,
                        glossary=glossary,
                    )
                )
            except RuntimeError as error:
                if edge_background and "nút gửi" in str(error):
                    host.set_browser_window_visibility(context, gemini_page, True)
                    raise host.EdgeLoginRequired(str(error)) from error
                raise
            host.report_step_progress(chunk_index, len(translation_chunks))

    translated_srt = host.normalize_translated_srt(
        srt_content,
        "\n\n".join(chunk.strip() for chunk in translated_chunks),
        source_lang=source_lang,
    )
    output_translated_srt = host.translation_output_path(srt_path, output_srt)
    host.write_text_atomic(output_translated_srt, translated_srt)
    host.log_to_app(f"Đã tạo file phụ đề dịch thành công: {output_translated_srt}")
    return output_translated_srt
