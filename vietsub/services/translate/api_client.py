"""HTTP client for OpenAI-compatible chat completions: streaming, retry hints, cancellation, size limits."""
import http.client
import json
import math
import time
import urllib.request
from threading import Event

from vietsub.core.context import HOST as host


def chat_completions_url(base_url):
    normalized = base_url.rstrip("/")
    if normalized.lower().endswith("/chat/completions"):
        return normalized
    return normalized + "/chat/completions"


def extract_chat_completion_content(payload):
    if not isinstance(payload, dict):
        raise host.TranslationApiError("API dịch trả về JSON không hợp lệ.", retryable=True)
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        raise host.TranslationApiError("API dịch không trả về lựa chọn nào.", retryable=True)
    choice = choices[0]
    if not isinstance(choice, dict):
        raise host.TranslationApiError("API dịch trả về lựa chọn không hợp lệ.", retryable=True)
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else choice.get("text")
    if isinstance(content, list):
        content = "\n".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict) and item.get("text")
        )
    if choice.get("finish_reason") == "length":
        raise host.TranslationApiError("API đã cắt câu trả lời vì chạm giới hạn output token.")
    if not isinstance(content, str) or not content.strip():
        raise host.TranslationApiError("API dịch trả về nội dung trống.", retryable=True)
    return content.strip()


class TranslationApiError(RuntimeError):
    """A translation API failure that carries its retry decision.

    Retry logic reads these attributes instead of searching the message text.
    """

    def __init__(self, message, *, retryable=False, status=None, stream_unsupported=False, retry_after=None):
        super().__init__(message)
        self.retryable = bool(retryable)
        self.status = status
        self.stream_unsupported = bool(stream_unsupported)
        self.retry_after = retry_after


class RefuseRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow redirects from a translation API.

    urllib would resend the Authorization header to the redirect target, which can
    be another host or plain HTTP.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise host.TranslationApiError(
            f"API dịch chuyển hướng sang {newurl}; app không gửi API key theo chuyển hướng. "
            "Hãy nhập đúng Base URL cuối cùng trong Thiết lập.",
            status=code,
        )


def open_translation_api_request(request_object, timeout):
    return host.TRANSLATION_API_OPENER.open(request_object, timeout=timeout)


def parse_retry_after_seconds(headers):
    try:
        value = headers.get("Retry-After") if headers is not None else None
        parsed = float(str(value).strip())
        if not math.isfinite(parsed):
            return None
        seconds = int(parsed)
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return max(0, min(seconds, host.TRANSLATION_API_MAX_RETRY_AFTER_SECONDS))


def translation_http_error(error, *, stream_requested):
    try:
        raw_error = error.read(128 * 1024) or b""
    except Exception:
        raw_error = b""
    text = raw_error.decode("utf-8", errors="replace").strip()
    detail = text
    try:
        payload = json.loads(text)
        value = payload.get("error", payload) if isinstance(payload, dict) else payload
        if isinstance(value, dict):
            value = value.get("message") or value.get("code") or value
        detail = str(value)
    except ValueError:
        pass
    code = int(error.code or 0)
    return host.TranslationApiError(
        f"API dịch trả lỗi HTTP {code}: {detail[:500] or error.reason}",
        retryable=code in {408, 409, 425, 429} or code >= 500,
        status=code,
        # Only a 400-class rejection that mentions streaming is a streaming problem;
        # a wrong model name or bad parameter is reported at once.
        stream_unsupported=stream_requested and code in {400, 415, 422} and "stream" in detail.lower(),
        retry_after=host.parse_retry_after_seconds(getattr(error, "headers", None)),
    )


def read_streaming_chat_completion(response):
    content_parts = []
    received_bytes = 0
    finished = False
    for raw_line in iter(response.readline, b""):
        received_bytes += len(raw_line)
        if received_bytes > host.TRANSLATION_API_MAX_RESPONSE_BYTES:
            raise host.TranslationApiError("Phản hồi streaming của API dịch vượt quá giới hạn an toàn 16 MiB.")
        if isinstance(raw_line, bytes):
            line = raw_line.decode("utf-8", errors="replace").strip()
        else:
            line = str(raw_line).strip()
        if not line or not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            finished = True
            break
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("error"):
            detail = payload["error"]
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("code") or str(detail)
            raise host.TranslationApiError(f"API dịch trả lỗi streaming: {str(detail)[:500]}", retryable=True)
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices:
            continue
        choice = choices[0] if isinstance(choices[0], dict) else {}
        finish_reason = choice.get("finish_reason")
        if finish_reason == "length":
            raise host.TranslationApiError("API đã cắt câu trả lời vì chạm giới hạn output token.")
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        piece = delta.get("content")
        if piece is None:
            message = choice.get("message")
            piece = message.get("content") if isinstance(message, dict) else choice.get("text")
        if isinstance(piece, list):
            piece = "\n".join(
                str(item.get("text", ""))
                for item in piece
                if isinstance(item, dict) and item.get("text")
            )
        if isinstance(piece, str):
            content_parts.append(piece)
        if finish_reason:
            finished = True
    if not finished:
        raise host.TranslationApiError(
            "Luồng streaming của API dịch bị ngắt giữa chừng (không có finish_reason hay [DONE]).",
            retryable=True,
        )
    content = "".join(content_parts).strip()
    if not content:
        raise host.TranslationApiError("API dịch streaming không trả về nội dung.", retryable=True)
    return content


def call_openai_compatible_api(
    runtime_config,
    messages,
    *,
    max_tokens=16_000,
    stream=False,
    response_hook=None,
    timeout=None,
):
    body = {
        "model": runtime_config["model"],
        "messages": messages,
        "temperature": 0.1,
        "stream": bool(stream),
        "max_tokens": max_tokens,
    }
    if runtime_config.get("provider") == "deepseek":
        # DeepSeek enables reasoning by default; disable it so the output budget is
        # spent on the translated SRT instead of hidden chain-of-thought tokens.
        body["thinking"] = {"type": "disabled"}
        body["response_format"] = {"type": "text"}
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": f"VietSub-Studio/{host.APP_VERSION}",
    }
    if runtime_config.get("api_key"):
        headers["Authorization"] = f"Bearer {runtime_config['api_key']}"
    if runtime_config.get("provider") == "openrouter":
        headers["HTTP-Referer"] = f"https://github.com/{host.GITHUB_REPOSITORY}"
        headers["X-Title"] = "VietSub Studio"
    request_object = urllib.request.Request(
        host.chat_completions_url(runtime_config["base_url"]),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        effective_timeout = host.TRANSLATION_API_TIMEOUT_SECONDS if timeout is None else max(1.0, float(timeout))
        with host.open_translation_api_request(
            request_object,
            timeout=effective_timeout,
        ) as response:
            if response_hook:
                response_hook(response)
            content_type = ""
            headers = getattr(response, "headers", None)
            if headers is not None:
                content_type = str(headers.get("Content-Type", "")).lower()
            if stream and "text/event-stream" in content_type:
                return host.read_streaming_chat_completion(response)
            raw = response.read(host.TRANSLATION_API_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise host.translation_http_error(error, stream_requested=stream) from error
    except urllib.error.URLError as error:
        raise host.TranslationApiError(
            f"Không kết nối được API dịch: {error.reason}", retryable=True
        ) from error
    except (http.client.HTTPException, OSError) as error:
        # Includes IncompleteRead, reset connections and socket timeouts mid-response.
        raise host.TranslationApiError(
            f"Kết nối tới API dịch bị gián đoạn ({type(error).__name__}: {error}).",
            retryable=True,
        ) from error
    if len(raw) > host.TRANSLATION_API_MAX_RESPONSE_BYTES:
        raise host.TranslationApiError("Phản hồi API dịch vượt quá giới hạn an toàn 16 MiB.")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeError) as error:
        raise host.TranslationApiError("API dịch không trả về JSON UTF-8 hợp lệ.", retryable=True) from error
    return host.extract_chat_completion_content(payload)


def close_quietly(resource):
    try:
        if resource is not None:
            resource.close()
    except Exception:
        pass


def close_in_background(resource):
    """Close without waiting: HTTPResponse.close() blocks while another thread is in read()."""
    if resource is not None:
        host.Thread(target=host.close_quietly, args=(resource,), daemon=True).start()


def run_cancellable(func, *, deadline_seconds, timeout_message):
    """Run a blocking network call in a helper thread; stop waiting on cancel or deadline.

    func receives a callback that records the open response. Closing that response
    unblocks a read stuck on a slow or silent server, so Cancel takes effect within
    about half a second instead of when the server finally finishes.
    """
    state = {"response": None, "aborted": False}
    result = {}
    done = Event()

    def remember_response(response):
        state["response"] = response
        if state["aborted"]:
            host.close_quietly(response)

    def target():
        try:
            result["value"] = func(remember_response)
        except BaseException as error:
            result["error"] = error
        finally:
            done.set()

    host.Thread(target=target, daemon=True).start()
    deadline = time.monotonic() + deadline_seconds
    while not done.wait(0.5):
        cancelled = host.cancel_requested()
        if cancelled or time.monotonic() >= deadline:
            state["aborted"] = True
            host.close_in_background(state["response"])
            if cancelled:
                host.check_cancel_requested()
                raise host.WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.")
            raise host.TranslationApiError(timeout_message, retryable=True)
    if "error" in result:
        raise result["error"]
    return result.get("value")


def request_translation_completion(runtime_config, messages, *, stream):
    deadline_seconds = host.TRANSLATION_API_REQUEST_DEADLINE_SECONDS
    return host.run_cancellable(
        lambda remember_response: host.call_openai_compatible_api(
            runtime_config,
            messages,
            max_tokens=32_768,
            stream=stream,
            response_hook=remember_response,
        ),
        deadline_seconds=deadline_seconds,
        timeout_message=(
            f"API dịch không trả lời xong trong hạn chót {math.ceil(deadline_seconds / 60)} phút."
        ),
    )
