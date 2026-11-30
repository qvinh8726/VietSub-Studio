"""Where API keys, cookies and OAuth tokens are encrypted before they reach the config file.

Stored values carry a scheme prefix. ``dpapi:`` is a Windows DPAPI blob bound to the
current Windows user. ``plain:`` is the unencrypted form that source builds on other
systems used to write: it is still readable so nothing already saved is lost, but no
store writes it any more.
"""
from __future__ import annotations

import base64
import os
from typing import Protocol

from . import platform_win

DPAPI_PREFIX = "dpapi:"
LEGACY_PLAIN_PREFIX = "plain:"


class SecretStore(Protocol):
    """Turns a secret into a string that is safe to keep in the config file, and back."""

    def protect(self, secret: str) -> str: ...

    def unprotect(self, protected: str) -> str: ...


def _read_legacy_plain(protected: str) -> str:
    return base64.b64decode(protected[len(LEGACY_PLAIN_PREFIX):], validate=True).decode("utf-8")


class DpapiSecretStore:
    """Windows DPAPI: only the same Windows user on the same machine can decrypt."""

    def protect(self, secret: str) -> str:
        encrypted = platform_win.dpapi_protect(secret.encode("utf-8"))
        if encrypted is None:
            raise OSError("Windows không thể mã hoá API key.")
        return DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")

    def unprotect(self, protected: str) -> str:
        if protected.startswith(LEGACY_PLAIN_PREFIX):
            return _read_legacy_plain(protected)
        if not protected.startswith(DPAPI_PREFIX):
            raise ValueError("API key đã lưu không thể giải mã trên máy này.")
        raw = platform_win.dpapi_unprotect(base64.b64decode(protected[len(DPAPI_PREFIX):], validate=True))
        if raw is None:
            raise OSError("Windows không thể giải mã API key đã lưu.")
        return raw.decode("utf-8")


class UnavailableSecretStore:
    """A system without a supported secret store: nothing new is saved, old values still load."""

    def protect(self, secret: str) -> str:
        raise OSError(
            "Hệ điều hành này chưa có kho bí mật được hỗ trợ (cần Windows DPAPI); "
            "app không lưu API key, cookie hay token dưới dạng văn bản thường."
        )

    def unprotect(self, protected: str) -> str:
        if protected.startswith(LEGACY_PLAIN_PREFIX):
            return _read_legacy_plain(protected)
        raise ValueError("API key đã lưu không thể giải mã trên máy này.")


def default_secret_store(os_name: str | None = None) -> SecretStore:
    """The store for this operating system: DPAPI on Windows, otherwise the refusing store."""
    return DpapiSecretStore() if (os.name if os_name is None else os_name) == "nt" else UnavailableSecretStore()
