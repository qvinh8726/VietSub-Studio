"""ElevenLabs text-to-speech, the first official TTS provider of Auto Edit.

It needs the account's API key, a voice ID and a model. ``eleven_flash_v2_5`` is the
default: it reads Vietnamese and costs the fewest credits; ``MODELS`` lists the others
offered in Settings, and any other ElevenLabs model ID is accepted as typed. Audio comes
back as 24 kHz WAV, the sample rate of the speech cache, so nothing is decoded twice
before the local speed and pitch effects.
"""
from __future__ import annotations

import json
import re
from os import PathLike
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote, urlencode

from vietsub.core.providers import ProgressCallback
from vietsub.editor.capcut_tts import ProviderUnavailable, TTSError, validate_text

from . import http

PROVIDER = "elevenlabs"
LABEL = "ElevenLabs"
API = "https://api.elevenlabs.io"
DEFAULT_MODEL = "eleven_flash_v2_5"
MODELS = ("eleven_flash_v2_5", "eleven_turbo_v2_5", "eleven_multilingual_v2", "eleven_v3")
OUTPUT_FORMAT = "wav_24000"
DEFAULT_WORKERS = 2
MAX_WORKERS = 10
MAX_VOICE_PAGES = 10
_VOICE_ID = re.compile(r"^[A-Za-z0-9]{8,64}\Z")
_MODEL_ID = re.compile(r"^[a-z][a-z0-9_]{1,63}\Z")
_LANGUAGE = re.compile(r"^[a-z]{2}\Z")


def validate_model(value: object) -> str:
    if value in (None, ""):
        return DEFAULT_MODEL
    if not isinstance(value, str) or not _MODEL_ID.match(value):
        raise ValueError("Model ElevenLabs không hợp lệ (ví dụ eleven_flash_v2_5).")
    return value


def validate_language(value: object) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not _LANGUAGE.match(value):
        raise ValueError("Ngôn ngữ đọc của ElevenLabs phải là mã ISO 639-1 hai chữ cái, ví dụ vi.")
    return value


def validate_voice(value: object) -> str:
    if not isinstance(value, str) or not _VOICE_ID.match(value):
        raise ValueError("Voice ID ElevenLabs không hợp lệ.")
    return value


def _as_dict(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


def _as_list(value: object) -> list[object]:
    return cast(list[object], value) if isinstance(value, list) else []


def _error_code(response: http.Response) -> str:
    try:
        data: object = json.loads(response.body.decode("utf-8"))
    except (UnicodeError, ValueError):
        return ""
    detail = _as_dict(_as_dict(data).get("detail"))
    return http.safe_code(detail.get("code")) or http.safe_code(detail.get("status"))


def _voice_record(value: object) -> dict[str, Any] | None:
    voice = _as_dict(value)
    identifier, name, category = voice.get("voice_id"), voice.get("name"), voice.get("category")
    if not isinstance(identifier, str) or not _VOICE_ID.match(identifier):
        return None
    labels = _as_dict(voice.get("labels"))
    details = [text.strip()[:30] for key in ("gender", "accent") if isinstance(text := labels.get(key), str) and text.strip()]
    languages = sorted({code for item in _as_list(voice.get("verified_languages"))
                        if isinstance(code := _as_dict(item).get("language"), str) and _LANGUAGE.match(code)})
    title = name.strip()[:80] if isinstance(name, str) and name.strip() else identifier
    return {"id": identifier, "name": " · ".join([title, *details]), "language": "multilingual",
            "languages": languages, "category": category if isinstance(category, str) else "", "provider": PROVIDER}


class ElevenLabsProvider:
    provider = PROVIDER
    concurrent_safe = True

    def __init__(self, *, api_key: str, model: str = DEFAULT_MODEL, language: str = "", cancel: object = None,
                 progress: ProgressCallback | None = None, timeout: float = 60.0,
                 transport: http.Transport | None = None) -> None:
        self.api_key = api_key.strip()
        self.model, self.language = validate_model(model), validate_language(language)
        self.cancel, self.progress, self.timeout, self.transport = cancel, progress, timeout, transport

    def fork(self, *, cancel: object = None, progress: ProgressCallback | None = None) -> ElevenLabsProvider:
        return ElevenLabsProvider(api_key=self.api_key, model=self.model, language=self.language, cancel=cancel,
                                  progress=progress, timeout=self.timeout, transport=self.transport)

    def availability(self) -> dict[str, Any]:
        ready = bool(self.api_key)
        return {"provider": PROVIDER, "available": ready, "installed": True, "official": True,
                "service_verified": False, "network_checked": False, "model": self.model,
                "reason": ("Đã có API key ElevenLabs; kết nối được kiểm tra khi nạp giọng hoặc nghe thử."
                           if ready else "Chưa nhập API key ElevenLabs trong Thiết lập."),
                "guidance": "Tạo API key ở trang Developers > API Keys của ElevenLabs rồi lưu trong Thiết lập."}

    def cache_identity(self, voice: object) -> str:
        """The same voice reads differently with another model or language, so both belong to the cache key."""
        return f"{voice}|{self.model}|{self.language or '-'}|{OUTPUT_FORMAT}"

    def _headers(self, **extra: str) -> dict[str, str]:
        if not self.api_key:
            raise ProviderUnavailable("Chưa nhập API key ElevenLabs trong Thiết lập.")
        return {"xi-api-key": self.api_key, "User-Agent": "VietSub-Studio", **extra}

    def _send(self, request: http.Request, *, max_bytes: int) -> http.Response:
        response = http.send(request, label=LABEL, provider=PROVIDER, cancel=self.cancel, progress=self.progress,
                             timeout=self.timeout, max_bytes=max_bytes, transport=self.transport)
        http.raise_for_status(response, label=LABEL, code=_error_code(response))
        return response

    def voices(self, language: str = "vi") -> list[dict[str, Any]]:
        """The account's voices; those verified for ``language`` come first."""
        voices: list[dict[str, Any]] = []
        query = {"page_size": "100"}
        for _ in range(MAX_VOICE_PAGES):
            request = http.Request("GET", f"{API}/v2/voices?{urlencode(query)}", self._headers(Accept="application/json"))
            page = _as_dict(self._send(request, max_bytes=http.MAX_JSON_BYTES).parse_json(LABEL))
            if not isinstance(page.get("voices"), list):
                raise TTSError("ElevenLabs trả về danh sách giọng không hợp lệ.")
            voices.extend(record for item in _as_list(page["voices"]) if (record := _voice_record(item)))
            following = page.get("next_page_token")
            if page.get("has_more") is not True or not isinstance(following, str) or not following:
                break
            query = {"page_size": "100", "next_page_token": following}
        wanted = str(language or "").lower().split("-", 1)[0]
        return sorted(voices, key=lambda voice: wanted not in voice["languages"])

    def synthesize(self, text: str, voice: str, output_path: str | PathLike[str]) -> dict[str, Any]:
        text, voice = validate_text(text), validate_voice(voice)
        body: dict[str, object] = {"text": text, "model_id": self.model}
        if self.language and not self.model.startswith("eleven_multilingual"):
            body["language_code"] = self.language
        url = f"{API}/v1/text-to-speech/{quote(voice, safe='')}?{urlencode({'output_format': OUTPUT_FORMAT})}"
        headers = self._headers(**{"Content-Type": "application/json", "Accept": "audio/wav"})
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        audio = self._send(http.Request("POST", url, headers, payload), max_bytes=http.MAX_AUDIO_BYTES).body
        if not http.is_wav(audio):
            raise TTSError("ElevenLabs không trả về audio WAV.")
        Path(output_path).write_bytes(audio)
        return {"path": str(output_path), "provider": PROVIDER, "voice": voice, "warnings": []}
