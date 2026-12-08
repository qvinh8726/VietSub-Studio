"""A support bundle the user can attach to a bug report.

The bundle holds versions, non-sensitive settings and the tail of the app log. It is
built from an allow-list: a setting that is not named here is never copied, and every
text goes through the caller's redaction function before it is written.
"""
from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from vietsub.core import fsio

#: Settings whose values are safe to share as they are.
PLAIN_SETTINGS = ("translation_provider", "translation_api_model", "ocr_lang", "ocr_model_mode", "ocr_frames_to_skip",
                  "edge_background", "sakuga_vfx_enabled", "vfx_intensity", "browser_kind", "check_updates_on_start",
                  "update_include_prereleases", "subtitle_source", "asr_model", "asr_device", "asr_compute_type",
                  "editor_tts_elevenlabs_model", "editor_tts_azure_region", "mcp_bridge_enabled", "mcp_bridge_port")
#: Settings that may identify the user or a private service: only "set" or "not set" is reported.
PRESENCE_SETTINGS = ("notebook_url", "translation_api_base_url", "translation_instructions", "output_dir", "browser_path",
                     "cookies_file", "videocr_path")
#: Encrypted secrets: only how many, and for which site or provider slot.
SECRET_MAPS = ("translation_api_keys_protected", "source_cookies_protected", "tts_api_keys_protected")

MAX_LOG_BYTES = 1024 * 1024
KEEP_BUNDLES = 5
BUNDLE_PREFIX = "vietsub-diagnostics-"
README = """VietSub Studio - goi chan doan / diagnostics bundle

Trong goi nay / This bundle contains:
  summary.json         phien ban app va cong cu, he dieu hanh, thiet lap khong nhay cam
                       app and tool versions, operating system, non-sensitive settings
  log.txt              phan cuoi nhat ky cua app, da che API key, cookie, token va thu muc nguoi dung
                       tail of the app log with API keys, cookies, tokens and the user folder masked
  editor-history.json  trang thai va thong bao loi cua cac tac vu Auto Edit gan day (khong co duong dan file)
                       status and error text of recent Auto Edit tasks (no file paths)

Khong co trong goi / Not included: video, phu de, API key, cookie, profile trinh duyet.
Nhat ky co the nhac ten video va link ban da xu ly. Hay xem qua truoc khi gui cho nguoi khac.
The log can mention titles and links of videos you processed. Review it before sharing.
"""


def summarize_settings(config: Mapping[str, Any]) -> dict[str, Any]:
    """The shareable view of the settings: allow-listed values, presence flags, secret counts."""
    summary: dict[str, Any] = {key: config.get(key) for key in PLAIN_SETTINGS if key in config}
    for key in PRESENCE_SETTINGS:
        summary[key] = "set" if config.get(key) else "not set"
    for key in SECRET_MAPS:
        value = config.get(key)
        summary[key] = sorted(str(name) for name in cast("Mapping[Any, Any]", value)) if isinstance(value, Mapping) else []
    return summary


def read_log_tail(path: Path, max_bytes: int = MAX_LOG_BYTES) -> str:
    """The last ``max_bytes`` of a log file, starting at a line boundary; '' if it does not exist."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, io.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - max_bytes))
            data = handle.read()
    except FileNotFoundError:
        return ""
    if size > max_bytes:
        data = data.split(b"\n", 1)[-1]          # drop the line that was cut in the middle
    return data.decode("utf-8", errors="replace")


def _redacted(value: Any, redact: Callable[[str], str]) -> Any:
    """Apply ``redact`` to every string inside a JSON-like value (keys included)."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        mapping = cast("Mapping[Any, Any]", value)
        return {redact(str(key)): _redacted(item, redact) for key, item in mapping.items()}
    if isinstance(value, (list, tuple)):
        return [_redacted(item, redact) for item in cast("Sequence[Any]", value)]
    return value


def build_bundle(directory: Path, stamp: str, *, summary: Mapping[str, Any], log_path: Path,
                 editor_history: Sequence[Mapping[str, Any]], redact: Callable[[str], str]) -> Path:
    """Write ``vietsub-diagnostics-<stamp>.zip`` into ``directory`` and keep only the newest bundles."""
    if not stamp.isascii() or not stamp.replace("-", "").isalnum():
        raise ValueError("The bundle stamp may only contain letters, digits and '-'.")
    files = {
        "README.txt": README,
        "summary.json": json.dumps(_redacted(summary, redact), ensure_ascii=False, indent=2, default=str),
        "log.txt": redact(read_log_tail(log_path)),
        "editor-history.json": json.dumps(_redacted(list(editor_history), redact), ensure_ascii=False, indent=2, default=str),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    target = fsio.write_bytes_atomic(directory / f"{BUNDLE_PREFIX}{stamp}.zip", buffer.getvalue())
    bundles = sorted(directory.glob(f"{BUNDLE_PREFIX}*.zip"), key=lambda item: item.stat().st_mtime, reverse=True)
    for old in bundles[KEEP_BUNDLES:]:
        if old != target:
            old.unlink(missing_ok=True)
    return target
