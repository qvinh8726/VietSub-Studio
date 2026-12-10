"""Shared constants and strict validation helpers of the v4 frozen contracts.

Every helper refuses the values Python happily coerces: a ``bool`` is never a number,
``NaN`` and ``Infinity`` are never finite numbers, control characters never belong in text.
Pure standard library; the only project import is the atomic file writer.
"""
from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from vietsub.core import fsio

SCHEMA_VERSION = "4.0"
MAX_CONTRACT_BYTES = 16 * 1024 * 1024
MAX_TIMELINE_MS = 86_400_000
OCR_LANGS: tuple[str, ...] = ("ch", "en", "ja", "ko", "vi")

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}\Z")


class ContractValidationError(ValueError):
    """A payload broke a frozen contract; ``field`` names the offending path."""

    def __init__(self, message: str, field: str = "") -> None:
        super().__init__(f"{field}: {message}" if field else message)
        self.field = field
        self.reason = message


def _has_control(text: str, *, allow_newlines: bool) -> bool:
    allowed = "\n\t" if allow_newlines else ""
    return any(
        (ord(ch) < 32 and ch not in allowed) or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in text
    )


def require_mapping(value: object, field: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ContractValidationError("must be a JSON object", field)
    items = cast("Mapping[object, Any]", value)
    if any(not isinstance(key, str) for key in items):
        raise ContractValidationError("object keys must be strings", field)
    return cast("Mapping[str, Any]", value)


def require_list(value: object, field: str, *, max_len: int | None = None) -> list[Any]:
    if not isinstance(value, list):
        raise ContractValidationError("must be a list", field)
    items = cast("list[Any]", value)
    if max_len is not None and len(items) > max_len:
        raise ContractValidationError(f"has more than {max_len} items", field)
    return items


def require_str(value: object, field: str, *, allow_empty: bool = True, max_len: int = 4096,
                allow_newlines: bool = False) -> str:
    if not isinstance(value, str):
        raise ContractValidationError("must be a string", field)
    if not allow_empty and not value.strip():
        raise ContractValidationError("must not be empty", field)
    if len(value) > max_len:
        raise ContractValidationError(f"is longer than {max_len} characters", field)
    if _has_control(value, allow_newlines=allow_newlines):
        raise ContractValidationError("contains control characters", field)
    return value


def require_id(value: object, field: str, *, max_len: int = 128) -> str:
    text = require_str(value, field, allow_empty=False, max_len=max_len)
    if not _ID_RE.fullmatch(text):
        raise ContractValidationError("must start with a letter or digit and use only letters, digits, _ . : -", field)
    return text


def require_bool(value: object, field: str) -> bool:
    if type(value) is not bool:
        raise ContractValidationError("must be true or false", field)
    return value


def require_int(value: object, field: str, *, min_val: int | None = None, max_val: int | None = None) -> int:
    if type(value) is not int:
        raise ContractValidationError("must be an integer", field)
    if min_val is not None and value < min_val:
        raise ContractValidationError(f"must be at least {min_val}", field)
    if max_val is not None and value > max_val:
        raise ContractValidationError(f"must be at most {max_val}", field)
    return value


def require_float(value: object, field: str, *, min_val: float | None = None, max_val: float | None = None) -> float:
    if type(value) not in (int, float):
        raise ContractValidationError("must be a number", field)
    number = float(cast("float", value))
    if not math.isfinite(number):
        raise ContractValidationError("must be a finite number", field)
    if min_val is not None and number < min_val:
        raise ContractValidationError(f"must be at least {min_val:g}", field)
    if max_val is not None and number > max_val:
        raise ContractValidationError(f"must be at most {max_val:g}", field)
    return number


def require_choice(value: object, field: str, choices: Collection[str]) -> str:
    if not isinstance(value, str) or value not in choices:
        raise ContractValidationError(f"must be one of: {', '.join(sorted(choices))}", field)
    return value


def require_hex_color(value: object, field: str) -> str:
    if not isinstance(value, str) or not _COLOR_RE.fullmatch(value):
        raise ContractValidationError("must be a #RRGGBB color", field)
    return value.lower()


def require_normalized_box(x: float, y: float, w: float, h: float, field: str) -> None:
    """A rectangle in normalized 0..1 video coordinates, fully inside the frame."""
    if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
        raise ContractValidationError("x,y must be in [0,1) and w,h in (0,1]", field)
    if x + w > 1.000001 or y + h > 1.000001:
        raise ContractValidationError("the box must lie inside the frame", field)


def require_pixel_bbox(value: object, field: str) -> tuple[int, int, int, int]:
    """One source-text box ``[x, y, w, h]`` in source pixels."""
    items = require_list(value, field, max_len=4)
    if len(items) != 4:
        raise ContractValidationError("must be [x, y, w, h]", field)
    x = require_int(items[0], f"{field}[0]", min_val=0)
    y = require_int(items[1], f"{field}[1]", min_val=0)
    w = require_int(items[2], f"{field}[2]", min_val=1)
    h = require_int(items[3], f"{field}[3]", min_val=1)
    return x, y, w, h


def reject_unknown_keys(mapping: Mapping[str, Any], allowed: Iterable[str], field: str) -> None:
    extra = sorted(set(mapping) - set(allowed))
    if extra:
        raise ContractValidationError(f"unsupported field(s): {', '.join(extra)}", field)


def optional_id(value: object, field: str) -> str | None:
    return None if value is None else require_id(value, field)


def optional_text(value: object, field: str, *, max_len: int = 256) -> str | None:
    return None if value is None else require_str(value, field, max_len=max_len)


def string_list(value: object, field: str, *, max_len: int = 1000, item_max: int = 2000,
                allow_newlines: bool = False) -> list[str]:
    return [require_str(item, f"{field}[{index}]", max_len=item_max, allow_newlines=allow_newlines)
            for index, item in enumerate(require_list(value, field, max_len=max_len))]


def unique(values: Iterable[object], field: str, what: str) -> None:
    seen: set[object] = set()
    for value in values:
        if value in seen:
            raise ContractValidationError(f"duplicate {what}: {value!r}", field)
        seen.add(value)


def _reject_constant(name: str) -> object:
    raise ContractValidationError(f"{name} is not valid JSON")


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractValidationError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def parse_json_strict(raw_text: str, *, field: str = "payload") -> dict[str, Any]:
    """Parse a JSON object, refusing NaN/Infinity and repeated keys."""
    try:
        value: object = json.loads(raw_text, parse_constant=_reject_constant, object_pairs_hook=_unique_pairs)
    except ContractValidationError:
        raise
    except (ValueError, RecursionError) as error:
        raise ContractValidationError(f"invalid JSON ({error})", field) from None
    return dict(require_mapping(value, field))


def dump_json_strict(data: Mapping[str, Any]) -> str:
    try:
        return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (ValueError, TypeError) as error:
        raise ContractValidationError(f"not serializable as strict JSON ({error})") from None


def refuse_links(path: str | os.PathLike[str]) -> None:
    """Refuse a path that is, or runs through, a symlink or Windows junction."""
    current = os.path.abspath(path)
    while True:
        if os.path.islink(current) or (hasattr(os.path, "isjunction") and os.path.isjunction(current)):
            raise ContractValidationError("refusing to follow a symlink or junction", str(path))
        parent = os.path.dirname(current)
        if parent == current:
            return
        current = parent


def read_json_file(path: str | os.PathLike[str]) -> dict[str, Any]:
    refuse_links(path)
    with open(path, "rb") as handle:
        raw = handle.read(MAX_CONTRACT_BYTES + 1)
    if len(raw) > MAX_CONTRACT_BYTES:
        raise ContractValidationError("file is larger than the contract limit", str(path))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ContractValidationError("file is not UTF-8", str(path)) from None
    return parse_json_strict(text, field=Path(path).name)


def write_json_file_atomic(path: str | os.PathLike[str], data: Mapping[str, Any]) -> Path:
    text = dump_json_strict(data)
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_CONTRACT_BYTES:
        raise ContractValidationError("document is larger than the contract limit", str(path))
    return fsio.write_bytes_atomic(path, encoded, prefix=".v4-", guard=refuse_links)


def sequence_of_mappings(value: object, field: str, *, max_len: int = 100_000) -> list[Mapping[str, Any]]:
    return [require_mapping(item, f"{field}[{index}]") for index, item in enumerate(require_list(value, field, max_len=max_len))]


def as_sequence(value: object) -> Sequence[object]:
    return cast("Sequence[object]", value) if isinstance(value, (list, tuple)) else ()
