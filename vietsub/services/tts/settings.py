"""Settings of the official TTS providers: encrypted API keys, ElevenLabs model and language, Azure region.

Keys are encrypted by the caller's ``protect`` function (Windows DPAPI in the app) and
kept under ``tts_api_keys_protected``. They are never sent back: a view only says whether
a key is set.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any, cast

from . import azure_speech, elevenlabs

KEYS_SETTING = "tts_api_keys_protected"
PROVIDERS = (elevenlabs.PROVIDER, azure_speech.PROVIDER)
ELEVENLABS_MODEL = "editor_tts_elevenlabs_model"
ELEVENLABS_LANGUAGE = "editor_tts_elevenlabs_language"
ELEVENLABS_VOICE_ID = "editor_tts_elevenlabs_voice_id"
ELEVENLABS_WORKERS = "editor_tts_elevenlabs_workers"
AZURE_REGION = "editor_tts_azure_region"
AZURE_VOICE = "editor_tts_azure_voice"
AZURE_WORKERS = "editor_tts_azure_workers"
DEFAULT_ELEVENLABS_LANGUAGE = "vi"
FIELDS = ("elevenlabs_api_key", "elevenlabs_model", "elevenlabs_language", "elevenlabs_voice_id", "elevenlabs_workers",
          "azure_speech_api_key", "azure_speech_region", "azure_speech_voice", "azure_speech_workers")
_KEY = re.compile(r"^[\x21-\x7e]{16,256}\Z")
_LABELS = {elevenlabs.PROVIDER: elevenlabs.LABEL, azure_speech.PROVIDER: azure_speech.LABEL}
_WORKERS = {ELEVENLABS_WORKERS: (elevenlabs.DEFAULT_WORKERS, elevenlabs.MAX_WORKERS),
            AZURE_WORKERS: (azure_speech.DEFAULT_WORKERS, azure_speech.MAX_WORKERS)}


def validate_api_key(value: object, provider: str) -> str:
    key = value.strip() if isinstance(value, str) else None
    if key is None or not _KEY.match(key):
        raise ValueError(f"API key {_LABELS[provider]} không hợp lệ: cần 16–256 ký tự, không có khoảng trắng.")
    return key


def _saved(config: Mapping[str, Any], key: str, validate: Callable[[object], str], default: str) -> str:
    try:
        return validate(config.get(key)) or default
    except ValueError:
        return default


def validate_elevenlabs_voice_id(value: object) -> str:
    if value in (None, ""):
        return ""
    text = value.strip() if isinstance(value, str) else value
    if text == "":
        return ""
    return elevenlabs.validate_voice(text)


def validate_azure_voice(value: object) -> str:
    if value in (None, ""):
        return ""
    text = value.strip() if isinstance(value, str) else None
    if text == "":
        return ""
    azure_speech.voice_locale(text)
    return cast(str, text)


def elevenlabs_model(config: Mapping[str, Any]) -> str:
    return _saved(config, ELEVENLABS_MODEL, elevenlabs.validate_model, elevenlabs.DEFAULT_MODEL)


def elevenlabs_language(config: Mapping[str, Any]) -> str:
    if config.get(ELEVENLABS_LANGUAGE) == "":
        return ""
    return _saved(config, ELEVENLABS_LANGUAGE, elevenlabs.validate_language, DEFAULT_ELEVENLABS_LANGUAGE)


def elevenlabs_voice_id(config: Mapping[str, Any]) -> str:
    return _saved(config, ELEVENLABS_VOICE_ID, validate_elevenlabs_voice_id, "")


def azure_region(config: Mapping[str, Any]) -> str:
    return _saved(config, AZURE_REGION, azure_speech.validate_region, "")


def azure_voice(config: Mapping[str, Any]) -> str:
    return _saved(config, AZURE_VOICE, validate_azure_voice, "")


def default_voice(config: Mapping[str, Any], provider: str) -> str:
    if provider == elevenlabs.PROVIDER:
        return elevenlabs_voice_id(config)
    if provider == azure_speech.PROVIDER:
        return azure_voice(config)
    return ""


def workers(config: Mapping[str, Any], key: str) -> int:
    default, maximum = _WORKERS[key]
    value = config.get(key, default)
    return value if type(value) is int and 1 <= value <= maximum else default


def saved_keys(config: Mapping[str, Any]) -> dict[str, str]:
    saved: object = config.get(KEYS_SETTING)
    if not isinstance(saved, dict):
        return {}
    value = cast(dict[str, object], saved)
    keys: dict[str, str] = {}
    for provider in PROVIDERS:
        protected = value.get(provider)
        if isinstance(protected, str) and protected:
            keys[provider] = protected
    return keys


def credential(config: Mapping[str, Any], provider: str, unprotect: Callable[[str], str]) -> str:
    """The plain API key of ``provider`` ("" when none is saved); decrypted only on request."""
    protected = saved_keys(config).get(provider, "")
    return unprotect(protected).strip() if protected else ""


def _workers_update(value: object, key: str) -> int:
    maximum = _WORKERS[key][1]
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"Số luồng phải là số nguyên từ 1 đến {maximum}.")
    return value


def apply_update(config: MutableMapping[str, Any], data: Mapping[str, object], *, protect: Callable[[str], str]) -> None:
    """Validate every field of ``data`` first, then change ``config``; a bad field changes nothing."""
    changes: dict[str, Any] = {}
    keys = saved_keys(config)
    for provider in PROVIDERS:
        field = f"{provider}_api_key"
        if field not in data:
            continue
        if data[field] is None:
            keys.pop(provider, None)
        elif data[field] != "":
            keys[provider] = protect(validate_api_key(data[field], provider))
    if "elevenlabs_model" in data:
        changes[ELEVENLABS_MODEL] = elevenlabs.validate_model(data["elevenlabs_model"])
    if "elevenlabs_language" in data:
        changes[ELEVENLABS_LANGUAGE] = elevenlabs.validate_language(data["elevenlabs_language"])
    if "elevenlabs_voice_id" in data:
        changes[ELEVENLABS_VOICE_ID] = validate_elevenlabs_voice_id(data["elevenlabs_voice_id"])
    if "azure_speech_region" in data:
        changes[AZURE_REGION] = azure_speech.validate_region(data["azure_speech_region"])
    if "azure_speech_voice" in data:
        changes[AZURE_VOICE] = validate_azure_voice(data["azure_speech_voice"])
    for field, key in (("elevenlabs_workers", ELEVENLABS_WORKERS), ("azure_speech_workers", AZURE_WORKERS)):
        if field in data:
            changes[key] = _workers_update(data[field], key)
    config.update(changes)
    config[KEYS_SETTING] = keys


def view(config: Mapping[str, Any]) -> dict[str, Any]:
    keys = saved_keys(config)
    return {
        elevenlabs.PROVIDER: {"api_key_set": elevenlabs.PROVIDER in keys, "model": elevenlabs_model(config),
                              "models": list(elevenlabs.MODELS), "language": elevenlabs_language(config),
                              "voice_id": elevenlabs_voice_id(config),
                              "workers": workers(config, ELEVENLABS_WORKERS), "max_workers": elevenlabs.MAX_WORKERS},
        azure_speech.PROVIDER: {"api_key_set": azure_speech.PROVIDER in keys, "region": azure_region(config),
                                "voice": azure_voice(config),
                                "workers": workers(config, AZURE_WORKERS), "max_workers": azure_speech.MAX_WORKERS},
    }
