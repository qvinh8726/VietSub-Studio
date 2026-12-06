"""Windows-only primitives. Importable everywhere; the functions need Windows to run."""
from __future__ import annotations

import ctypes
from typing import Any

#: CRYPTPROTECT_UI_FORBIDDEN: never show a prompt, fail instead.
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DataBlob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_byte))]


def _windll() -> Any:
    try:
        return ctypes.windll  # type: ignore[attr-defined]
    except AttributeError:
        raise OSError("Windows DPAPI is only available on Windows.") from None


def _crypt(function_name: str, data: bytes) -> bytes | None:
    """Run CryptProtectData or CryptUnprotectData; None when Windows reports failure."""
    windll = _windll()
    input_buffer = ctypes.create_string_buffer(data)
    input_blob = _DataBlob(len(data), ctypes.cast(input_buffer, ctypes.POINTER(ctypes.c_byte)))
    output_blob = _DataBlob()
    succeeded = getattr(windll.crypt32, function_name)(
        ctypes.byref(input_blob), None, None, None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(output_blob))
    if not succeeded:
        return None
    try:
        return ctypes.string_at(output_blob.data, output_blob.size)
    finally:
        windll.kernel32.LocalFree(output_blob.data)


def dpapi_protect(data: bytes) -> bytes | None:
    """Encrypt ``data`` for the current Windows user; None when Windows refuses."""
    return _crypt("CryptProtectData", data)


def dpapi_unprotect(encrypted: bytes) -> bytes | None:
    """Decrypt a DPAPI blob of the current Windows user; None when Windows refuses."""
    return _crypt("CryptUnprotectData", encrypted)
