"""Azure AI Speech text-to-speech: the official service behind the neural voices Edge TTS reads.

Voice names are the same (``vi-VN-HoaiMyNeural``, ``vi-VN-NamMinhNeural``...), so a
project can move from Edge TTS to Azure without choosing another voice. It needs the key
of a Speech resource and the resource's region; audio comes back as 24 kHz mono PCM WAV.
"""
from __future__ import annotations

import json
import re
from html import escape
from os import PathLike
from pathlib import Path
from typing import Any, cast

from vietsub.core.providers import ProgressCallback
from vietsub.editor.capcut_tts import ProviderUnavailable, TTSError, validate_text

from . import http

PROVIDER = "azure_speech"
LABEL = "Azure AI Speech"
OUTPUT_FORMAT = "riff-24khz-16bit-mono-pcm"
DEFAULT_WORKERS = 4
MAX_WORKERS = 10
MAX_VOICES = 5000
_REGION = re.compile(r"^[a-z][a-z0-9]{2,39}\Z")
_VOICE = re.compile(r"^([a-z]{2,3}-[A-Za-z0-9]{2,8})(?:-[A-Za-z0-9]{2,8})?-[A-Za-z0-9]{2,64}(?::[A-Za-z0-9]{2,40})?\Z")


def validate_region(value: object) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not _REGION.match(value.strip().lower()):
        raise ValueError("Region Azure Speech không hợp lệ (ví dụ southeastasia).")
    return value.strip().lower()


def voice_locale(value: object) -> str:
    """The locale of a voice name (``vi-VN`` for ``vi-VN-HoaiMyNeural``); an invalid name is refused."""
    match = _VOICE.match(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError("Tên giọng Azure Speech không hợp lệ (ví dụ vi-VN-HoaiMyNeural).")
    return match.group(1)


def _error_code(response: http.Response) -> str:
    try:
        data: object = json.loads(response.body.decode("utf-8"))
    except (UnicodeError, ValueError):
        return ""
    error = cast(dict[str, object], data).get("error") if isinstance(data, dict) else None
    return http.safe_code(cast(dict[str, object], error).get("code")) if isinstance(error, dict) else ""


def _matches(locale: str, language: str) -> bool:
    locale, language = locale.lower(), language.lower().replace("_", "-")
    return (not language or language == "*" or locale == language
            or ("-" not in language and locale.split("-", 1)[0] == language))


class AzureSpeechProvider:
    provider = PROVIDER
    concurrent_safe = True

    def __init__(self, *, api_key: str, region: str, cancel: object = None, progress: ProgressCallback | None = None,
                 timeout: float = 60.0, transport: http.Transport | None = None) -> None:
        self.api_key, self.region = api_key.strip(), validate_region(region)
        self.cancel, self.progress, self.timeout, self.transport = cancel, progress, timeout, transport

    def fork(self, *, cancel: object = None, progress: ProgressCallback | None = None) -> AzureSpeechProvider:
        return AzureSpeechProvider(api_key=self.api_key, region=self.region, cancel=cancel, progress=progress,
                                   timeout=self.timeout, transport=self.transport)

    def _missing(self) -> str:
        if not self.api_key:
            return "Chưa nhập key Azure Speech trong Thiết lập."
        return "" if self.region else "Chưa nhập region của tài nguyên Azure Speech trong Thiết lập."

    def availability(self) -> dict[str, Any]:
        missing = self._missing()
        return {"provider": PROVIDER, "available": not missing, "installed": True, "official": True,
                "service_verified": False, "network_checked": False, "region": self.region,
                "reason": missing or "Đã có key và region Azure Speech; kết nối được kiểm tra khi nạp giọng hoặc nghe thử.",
                "guidance": "Tạo tài nguyên Speech trên Azure Portal, chép Key 1 và Region rồi lưu trong Thiết lập."}

    def _send(self, method: str, path: str, *, headers: dict[str, str], body: bytes | None, max_bytes: int) -> bytes:
        missing = self._missing()
        if missing:
            raise ProviderUnavailable(missing)
        url = f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/{path}"
        request = http.Request(method, url, {"Ocp-Apim-Subscription-Key": self.api_key,
                                             "User-Agent": "VietSub-Studio", **headers}, body)
        response = http.send(request, label=LABEL, provider=PROVIDER, cancel=self.cancel, progress=self.progress,
                             timeout=self.timeout, max_bytes=max_bytes, transport=self.transport)
        http.raise_for_status(response, label=LABEL, code=_error_code(response))
        return response.body

    def voices(self, language: str = "vi") -> list[dict[str, Any]]:
        body = self._send("GET", "voices/list", headers={"Accept": "application/json"}, body=None,
                          max_bytes=http.MAX_JSON_BYTES)
        data = http.Response(200, {}, body).parse_json(LABEL)
        if not isinstance(data, list) or len(cast(list[object], data)) > MAX_VOICES:
            raise TTSError("Azure Speech trả về danh sách giọng không hợp lệ.")
        voices: list[dict[str, Any]] = []
        for item in cast(list[object], data):
            voice = cast(dict[str, object], item) if isinstance(item, dict) else {}
            identifier, locale = voice.get("ShortName"), voice.get("Locale")
            if not isinstance(identifier, str) or not isinstance(locale, str) or not _VOICE.match(identifier):
                continue
            if _matches(locale, str(language or "")):
                name = voice.get("LocalName") or voice.get("DisplayName") or identifier
                gender = voice.get("Gender")
                title = " · ".join(str(part) for part in (name, gender) if isinstance(part, str) and part)
                voices.append({"id": identifier, "name": title, "language": locale, "provider": PROVIDER})
        return voices

    def synthesize(self, text: str, voice: str, output_path: str | PathLike[str]) -> dict[str, Any]:
        text, locale = validate_text(text), voice_locale(voice)
        ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{locale}">'
                f'<voice name="{voice}">{escape(text, quote=False)}</voice></speak>')
        audio = self._send("POST", "v1", headers={"Content-Type": "application/ssml+xml",
                                                  "X-Microsoft-OutputFormat": OUTPUT_FORMAT},
                           body=ssml.encode("utf-8"), max_bytes=http.MAX_AUDIO_BYTES)
        if not http.is_wav(audio):
            raise TTSError("Azure Speech không trả về audio WAV.")
        Path(output_path).write_bytes(audio)
        return {"path": str(output_path), "provider": PROVIDER, "voice": voice, "warnings": []}
