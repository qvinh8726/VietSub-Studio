"""Path validation, symlink/traversal guards, and atomic I/O helpers for v4 visual engine."""
from __future__ import annotations

import os
import re
from pathlib import Path

from vietsub.core import fsio
from vietsub.v4.contracts.common import ContractValidationError, refuse_links

_WINDOWS_DRIVE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def _check_path_text(raw_path: str | os.PathLike[str], *, field: str = "path") -> str:
    try:
        text = os.fspath(raw_path)
    except TypeError as exc:
        raise ContractValidationError("must be a string or path-like object", field) from exc
    if not text.strip():
        raise ContractValidationError("must be a non-empty path", field)
    if len(text) > 4096:
        raise ContractValidationError("path exceeds 4096 characters", field)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ContractValidationError("path contains control characters", field)
    return text


def validate_safe_path(
    raw_path: str | os.PathLike[str],
    *,
    field: str = "path",
    allow_parent_refs: bool = False,
    base_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """Validate path syntax, reject traversal/symlinks/junctions, and optionally confine to ``base_dir``."""
    text = _check_path_text(raw_path, field=field)
    parts = Path(text).parts
    if not allow_parent_refs and ".." in parts:
        raise ContractValidationError("path traversal ('..') is not allowed", field)
    refuse_links(text)
    resolved = Path(text).resolve(strict=False)
    if base_dir is not None:
        refuse_links(base_dir)
        base_abs = Path(base_dir).resolve(strict=False)
        try:
            resolved.relative_to(base_abs)
        except ValueError:
            raise ContractValidationError("path escapes allowed base directory", field) from None
    return resolved


def validate_input_file(raw_path: str | os.PathLike[str], *, field: str = "input_path") -> Path:
    """Ensure an existing regular file with no symlink/junction segments."""
    resolved = validate_safe_path(raw_path, field=field)
    if not resolved.is_file():
        raise FileNotFoundError(f"{field}: file does not exist: {resolved}")
    return resolved


def validate_output_path(
    raw_path: str | os.PathLike[str],
    *,
    field: str = "output_path",
    base_dir: str | os.PathLike[str] | None = None,
) -> Path:
    """Validate an output target path without following symlinks or junctions."""
    resolved = validate_safe_path(raw_path, field=field, base_dir=base_dir)
    if resolved.exists() and resolved.is_dir():
        raise ContractValidationError("output path must not be an existing directory", field)
    return resolved


def escape_ffmpeg_filter_path(path: str | os.PathLike[str]) -> str:
    """Escape a filesystem path for FFmpeg filter arguments (e.g. ``subtitles=filename=...``).

    Safely preserves Unicode/Vietnamese characters and spaces on Windows without shell quoting.
    """
    value = _check_path_text(path, field="filter_path")
    if os.name == "nt" or _WINDOWS_DRIVE_RE.match(value):
        value = value.replace("\\", "/")
    # Escape AVOption layer first, then filtergraph parsing layer.
    av_escaped = "".join("\\" + ch if ch in "\\': " else ch for ch in value)
    return "".join("\\" + ch if ch in "\\'[],; " else ch for ch in av_escaped)


def atomic_write_text(
    path: str | os.PathLike[str],
    text: str,
    *,
    encoding: str = "utf-8",
    newline: str = "\n",
    prefix: str = ".v4-visual-",
) -> Path:
    """Atomically write text after enforcing symlink/junction guards."""
    target = validate_output_path(path, field="output_path")
    return fsio.write_text_atomic(
        target,
        text,
        encoding=encoding,
        newline=newline,
        prefix=prefix,
        guard=refuse_links,
    )


def atomic_write_bytes(
    path: str | os.PathLike[str],
    data: bytes,
    *,
    prefix: str = ".v4-visual-",
) -> Path:
    """Atomically write bytes after enforcing symlink/junction guards."""
    target = validate_output_path(path, field="output_path")
    return fsio.write_bytes_atomic(target, data, prefix=prefix, guard=refuse_links)


__all__ = [
    "atomic_write_bytes",
    "atomic_write_text",
    "escape_ffmpeg_filter_path",
    "validate_input_file",
    "validate_output_path",
    "validate_safe_path",
]
