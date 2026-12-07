"""HTTPS calls of the official speech APIs: no redirects, bounded bodies, cancellable retries.

API keys travel only in request headers. Nothing here logs a request, and errors name
the HTTP status and the service's short error code, never the key or the text.
"""
from __future__ import annotations

import email.utils
import http.client
import json
import math
import re
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from typing import IO

from vietsub.core.providers import ProgressCallback
from vietsub.editor.capcut_tts import (
    ProviderUnavailable,
    TTSCancelled,
    TTSError,
    TTSTimeout,
)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_AUDIO_BYTES = 64 * 1024 * 1024
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_ERROR_BYTES = 64 * 1024
MAX_RETRY_AFTER = 10.0
_CODE = re.compile(r"^[A-Za-z0-9_.-]{1,64}\Z")


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: Mapping[str, str] = field(default_factory=dict[str, str])
    body: bytes | None = None


@dataclass(frozen=True)
class Response:
    status: int
    headers: Mapping[str, str]
    body: bytes

    def parse_json(self, label: str) -> object:
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeError, ValueError):
            raise TTSError(f"{label} trả về dữ liệu JSON không hợp lệ.") from None


Transport = Callable[[Request, float, int], Response]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str,
                         headers: http.client.HTTPMessage, newurl: str) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def urllib_transport(request: Request, timeout: float, max_bytes: int) -> Response:
    """One HTTPS exchange. A redirect is answered as an error, so the key never follows it."""
    if not request.url.startswith("https://"):
        raise ValueError("Official speech APIs are called over HTTPS only")
    prepared = urllib.request.Request(request.url, data=request.body, headers=dict(request.headers),
                                      method=request.method)
    try:
        with _OPENER.open(prepared, timeout=timeout) as reply:
            body: bytes = reply.read(max_bytes + 1)
            status: int = reply.status
            headers = dict(reply.headers.items())
    except urllib.error.HTTPError as error:
        try:
            body, status, headers = error.read(MAX_ERROR_BYTES), error.code, dict(error.headers.items())
        finally:
            error.close()
    if len(body) > max_bytes:
        raise TTSError("Phản hồi của dịch vụ giọng đọc vượt giới hạn kích thước.")
    return Response(status, {key.lower(): value for key, value in headers.items()}, body)


def check_cancel(cancel: object) -> None:
    """``cancel`` is a ``threading.Event``-like object or a zero-argument callable."""
    if cancel is None:
        return
    is_set = getattr(cancel, "is_set", None)
    probe = is_set if callable(is_set) else cancel
    if callable(probe) and probe():
        raise TTSCancelled("Speech/audio work cancelled")


def pause(seconds: float, *, cancel: object, deadline: float, clock: Callable[[], float] = time.monotonic) -> None:
    end = min(clock() + max(0.0, seconds), deadline)
    while True:
        check_cancel(cancel)
        remaining = end - clock()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 0.05))


def retry_after(headers: Mapping[str, str], *, now: float | None = None) -> float | None:
    """Seconds asked for by a ``Retry-After`` header (number or HTTP date), at most 10."""
    value = headers.get("retry-after", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            moment = email.utils.parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        seconds = moment.timestamp() - (time.time() if now is None else now)
    return min(MAX_RETRY_AFTER, max(0.0, seconds)) if math.isfinite(seconds) else None


def safe_code(value: object) -> str:
    """A service error code that is safe to show: a short identifier, never free text."""
    return value if isinstance(value, str) and _CODE.match(value) else ""


def send(request: Request, *, label: str, provider: str, cancel: object = None,
         progress: ProgressCallback | None = None, timeout: float = 60.0, max_bytes: int = MAX_AUDIO_BYTES,
         attempts: int = 3, transport: Transport | None = None,
         clock: Callable[[], float] = time.monotonic) -> Response:
    """Send ``request``; network failures, 429 and 5xx are retried within one ``timeout`` budget."""
    deliver = transport or urllib_transport
    deadline = clock() + timeout
    for attempt in range(1, attempts + 1):
        check_cancel(cancel)
        remaining = deadline - clock()
        if remaining <= 0:
            raise TTSTimeout(f"{label}: hết thời gian chờ phản hồi.")
        backoff = min(2.0 ** (attempt - 1), 4.0)
        try:
            response = deliver(request, min(remaining, 30.0), max_bytes)
        except ssl.SSLCertVerificationError:
            raise ProviderUnavailable(f"{label}: không xác minh được chứng chỉ SSL/TLS của dịch vụ.") from None
        except TimeoutError:
            if attempt == attempts:
                raise TTSTimeout(f"{label}: hết thời gian chờ phản hồi.") from None
            pause(backoff, cancel=cancel, deadline=deadline, clock=clock)
            continue
        except (OSError, http.client.HTTPException) as error:
            reason: object = error.reason if isinstance(error, urllib.error.URLError) else None
            if isinstance(reason, ssl.SSLCertVerificationError):
                raise ProviderUnavailable(f"{label}: không xác minh được chứng chỉ SSL/TLS của dịch vụ.") from None
            if attempt == attempts:
                if isinstance(reason, TimeoutError):
                    raise TTSTimeout(f"{label}: hết thời gian chờ phản hồi.") from None
                raise ProviderUnavailable(f"{label}: không kết nối được tới dịch vụ (mạng, proxy hoặc tường lửa).") from None
            pause(backoff, cancel=cancel, deadline=deadline, clock=clock)
            continue
        if response.status not in RETRY_STATUSES or attempt == attempts:
            return response
        if response.status == 429 and progress is not None:
            progress({"stage": "tts_http", "http_status": 429, "provider": provider,
                      "message": f"{label} HTTP 429: tạm chờ rồi gửi lại."})
        pause(retry_after(response.headers) or backoff, cancel=cancel, deadline=deadline, clock=clock)
    raise TTSTimeout(f"{label}: hết thời gian chờ phản hồi.")


def raise_for_status(response: Response, *, label: str, code: str = "") -> None:
    status = response.status
    if 200 <= status < 300:
        return
    detail = f" (HTTP {status}{', ' + code if code else ''})"
    if status in (401, 403):
        raise ProviderUnavailable(f"{label} từ chối API key hoặc quyền truy cập{detail}. Kiểm tra key trong Thiết lập.")
    if status == 402:
        raise ProviderUnavailable(f"{label}: tài khoản đã hết hạn mức hoặc credit{detail}.")
    if status == 404:
        raise TTSError(f"{label}: không tìm thấy giọng hoặc tài nguyên đã chọn{detail}.")
    if status == 429:
        raise ProviderUnavailable(f"{label}: vượt giới hạn tốc độ hoặc số yêu cầu đồng thời{detail}.")
    if status >= 500:
        raise ProviderUnavailable(f"{label}: dịch vụ đang lỗi tạm thời{detail}.")
    raise TTSError(f"{label}: yêu cầu không được chấp nhận{detail}.")


def is_wav(data: bytes) -> bool:
    return len(data) > 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
