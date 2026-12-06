"""Settings of speech recognition, and whether VietSub jobs take their subtitles from it instead of OCR.

Body fields and config keys have the same names. Reading is lenient: a saved value that
is no longer valid falls back to its default. Saving is strict: one bad field saves nothing.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import asdict, dataclass
from typing import Any

SOURCE_SETTING = "subtitle_source"
SOURCES = ("ocr", "asr")
MODELS = ("tiny", "base", "small", "medium", "large-v3", "large-v3-turbo", "distil-large-v3")
DEVICES = ("auto", "cpu", "cuda")
COMPUTE_TYPES = ("auto", "default", "int8", "int8_float16", "int8_float32", "float16", "float32")
INSTALL_COMMAND = "python -m pip install faster-whisper"
FIELDS = (SOURCE_SETTING, "asr_model", "asr_language", "asr_device", "asr_compute_type", "asr_beam_size",
          "asr_vad_filter", "asr_model_dir", "asr_local_files_only")
_OCR_LANGUAGES = {"ch": "zh", "en": "en", "ja": "ja", "ko": "ko", "vi": "vi"}
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,95})?\Z")
_LANGUAGE = re.compile(r"^[a-z]{2,3}\Z")


@dataclass(frozen=True)
class AsrSettings:
    model: str = "small"
    language: str = ""
    device: str = "auto"
    compute_type: str = "auto"
    beam_size: int = 5
    vad_filter: bool = True
    model_dir: str = ""
    local_files_only: bool = False


def validate_model(value: object) -> str:
    """A model name (``small``, ``Systran/faster-whisper-small``...) or an existing model folder."""
    text = value.strip() if isinstance(value, str) else ""
    if text and os.path.isabs(text):
        if not os.path.isdir(text):
            raise ValueError("Thư mục model Whisper không tồn tại.")
        return os.path.normpath(text)
    if not _MODEL_NAME.match(text) or ".." in text:
        raise ValueError("Model Whisper phải là tên model (ví dụ small, large-v3) hoặc thư mục model trên máy.")
    return text


def validate_language(value: object) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not _LANGUAGE.match(value):
        raise ValueError("Ngôn ngữ nhận dạng phải để trống (tự nhận) hoặc là mã ngôn ngữ như zh, vi, en.")
    return value


def _choice(values: tuple[str, ...], message: str) -> Callable[[object], str]:
    def validate(value: object) -> str:
        if not isinstance(value, str) or value not in values:
            raise ValueError(message)
        return value
    return validate


validate_device = _choice(DEVICES, "Thiết bị nhận dạng phải là auto, cpu hoặc cuda.")
validate_compute_type = _choice(COMPUTE_TYPES, "Kiểu tính toán của Whisper không hợp lệ.")
validate_source = _choice(SOURCES, "Nguồn phụ đề phải là ocr hoặc asr.")


def validate_beam_size(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 10:
        raise ValueError("Beam size phải là số nguyên từ 1 đến 10.")
    return value


def validate_model_dir(value: object) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or not os.path.isabs(value.strip()) or os.path.isfile(value.strip()):
        raise ValueError("Thư mục lưu model phải là đường dẫn tuyệt đối tới một thư mục.")
    return os.path.normpath(value.strip())


def _flag(name: str) -> Callable[[object], bool]:
    def validate(value: object) -> bool:
        if type(value) is not bool:
            raise ValueError(f"{name} phải là true hoặc false.")
        return value
    return validate


_VALIDATORS: Mapping[str, Callable[[object], object]] = {
    SOURCE_SETTING: validate_source, "asr_model": validate_model, "asr_language": validate_language,
    "asr_device": validate_device, "asr_compute_type": validate_compute_type, "asr_beam_size": validate_beam_size,
    "asr_vad_filter": _flag("asr_vad_filter"), "asr_model_dir": validate_model_dir,
    "asr_local_files_only": _flag("asr_local_files_only"),
}


def _saved(config: Mapping[str, Any], key: str, default: Any) -> Any:
    if key not in config:
        return default
    try:
        return _VALIDATORS[key](config[key])
    except ValueError:
        return default


def from_config(config: Mapping[str, Any]) -> AsrSettings:
    default = AsrSettings()
    return AsrSettings(**{name: _saved(config, f"asr_{name}", value) for name, value in asdict(default).items()})


def subtitle_source(config: Mapping[str, Any]) -> str:
    return str(_saved(config, SOURCE_SETTING, "ocr"))


def language_for_ocr(ocr_lang: object) -> str:
    """The Whisper language of a VietSub OCR language; "" lets the model detect it."""
    return _OCR_LANGUAGES.get(ocr_lang, "") if isinstance(ocr_lang, str) else ""


def apply_update(config: MutableMapping[str, Any], data: Mapping[str, object]) -> None:
    changes = {key: _VALIDATORS[key](data[key]) for key in FIELDS if key in data}
    config.update(changes)


def view(config: Mapping[str, Any]) -> dict[str, Any]:
    return {SOURCE_SETTING: subtitle_source(config), **{f"asr_{key}": value for key, value in asdict(from_config(config)).items()},
            "models": list(MODELS), "devices": list(DEVICES), "compute_types": list(COMPUTE_TYPES),
            "install_command": INSTALL_COMMAND}
