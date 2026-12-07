"""Whole-file writes that either complete or leave the previous file untouched.

Every writer in the app follows one recipe: write a temporary file next to the
target, flush it, then ``os.replace`` it over the target. This module is the single
implementation of that recipe; callers keep their own serialization and checks.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

PathInput = str | os.PathLike[str]
#: Called with every path this module is about to create, replace or delete. It raises
#: to refuse a path, for example one that runs through a symlink or junction.
Guard = Callable[[Path], object]
#: Opens the (not yet existing) temporary file for binary writing and returns a file
#: descriptor, for callers that need a restrictive creation mode.
Opener = Callable[[Path], int]

TEMPORARY_SUFFIX = ".tmp"
_WINDOWS_REPLACE_ATTEMPTS = 8
_WINDOWS_REPLACE_BASE_DELAY = 0.005
_WINDOWS_RETRYABLE_ERRORS = frozenset({5, 32})


def _replace_atomic(temporary: Path, target: Path) -> None:
    """Replace ``target`` with ``temporary``, retrying transient Windows sharing/access locks."""
    for attempt in range(_WINDOWS_REPLACE_ATTEMPTS):
        try:
            os.replace(temporary, target)
            return
        except PermissionError as error:
            winerror: object = getattr(error, "winerror", None)
            if (
                os.name != "nt"
                or winerror not in _WINDOWS_RETRYABLE_ERRORS
                or attempt + 1 >= _WINDOWS_REPLACE_ATTEMPTS
            ):
                raise
            time.sleep(_WINDOWS_REPLACE_BASE_DELAY * (2 ** attempt))


def _open_exclusive(temporary: Path) -> int:
    return os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o666)


def _discard(temporary: Path, guard: Guard | None) -> None:
    if guard is not None:
        guard(temporary)
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass  # The normal case: os.replace() already moved the file.
    except OSError:
        # Best-effort: a leftover that cannot be deleted right now (for example while
        # antivirus holds it) must not replace the error that made the write fail.
        pass


def write_bytes_atomic(
    path: PathInput,
    data: bytes,
    *,
    prefix: str | None = None,
    fsync: bool = True,
    guard: Guard | None = None,
    opener: Opener | None = None,
    make_parents: bool = True,
) -> Path:
    """Replace ``path`` with ``data`` in one step and return the target path.

    The temporary file is ``<prefix><random>.tmp`` in the target's own directory,
    because ``os.replace`` is only atomic within one volume; ``prefix`` defaults to
    ``.<target name>.``. With ``fsync`` the data reaches the disk before the rename,
    so a power loss leaves either the old or the new file, never a truncated one.
    """
    target = Path(path)
    if guard is not None:
        guard(target)
    if make_parents:
        target.parent.mkdir(parents=True, exist_ok=True)
    name = f"{'.' + target.name + '.' if prefix is None else prefix}{uuid.uuid4().hex}{TEMPORARY_SUFFIX}"
    temporary = target.parent / name
    descriptor = (opener or _open_exclusive)(temporary)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        if guard is not None:
            guard(temporary)
            guard(target)
        _replace_atomic(temporary, target)
    finally:
        _discard(temporary, guard)
    return target


def _translate_newlines(text: str, newline: str | None) -> str:
    """Mirror ``open(..., newline=...)`` for writing: None means the platform default."""
    separator = os.linesep if newline is None else newline
    return text if separator in ("", "\n") else text.replace("\n", separator)


def write_text_atomic(
    path: PathInput,
    text: str,
    *,
    encoding: str = "utf-8",
    newline: str | None = "\n",
    prefix: str | None = None,
    fsync: bool = True,
    guard: Guard | None = None,
    opener: Opener | None = None,
    make_parents: bool = True,
) -> Path:
    """Atomic counterpart of ``open(path, "w", encoding=..., newline=...).write(text)``."""
    data = _translate_newlines(text, newline).encode(encoding)
    return write_bytes_atomic(path, data, prefix=prefix, fsync=fsync, guard=guard, opener=opener,
                              make_parents=make_parents)


def write_json_atomic(
    path: PathInput,
    value: Any,
    *,
    indent: int | None = 2,
    separators: tuple[str, str] | None = None,
    ensure_ascii: bool = False,
    allow_nan: bool = False,
    trailing_newline: bool = False,
    newline: str | None = "\n",
    prefix: str | None = None,
    fsync: bool = True,
    guard: Guard | None = None,
    opener: Opener | None = None,
    make_parents: bool = True,
) -> Path:
    """Serialize ``value`` first, then write it atomically as UTF-8.

    A value that cannot be serialized raises before any file is touched.
    """
    text = json.dumps(value, indent=indent, separators=separators, ensure_ascii=ensure_ascii, allow_nan=allow_nan)
    if trailing_newline:
        text += "\n"
    return write_text_atomic(path, text, newline=newline, prefix=prefix, fsync=fsync, guard=guard, opener=opener,
                             make_parents=make_parents)
