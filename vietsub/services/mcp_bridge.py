"""Opt-in in-process Local MCP Bridge for the running VietSub Studio app.

Runs ``McpHttpServer`` inside the live desktop/web process bound strictly to ``127.0.0.1``
using its own dedicated DPAPI-protected bearer token (never the desktop WebView2
``API_TOKEN``). When active, writes an owner-only runtime descriptor
``mcp-bridge.json`` inside ``CONFIG_DIR`` so local stdio bridges can attach to the live
window, and deletes it when disabled or when the app exits.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from vietsub.core import redaction
from vietsub.core.mcp import McpServer
from vietsub.services.mcp_http import (
    MIN_CUSTOM_TOKEN_LENGTH,
    McpHttpConfig,
    McpHttpServer,
    generate_token,
    is_loopback_host,
    is_symlink_or_reparse,
    write_private_text_file,
)

BRIDGE_HOST = "127.0.0.1"
BRIDGE_ENDPOINT = "/mcp"
DEFAULT_BRIDGE_PORT = 8765
MIN_BRIDGE_PORT = 1024
MAX_BRIDGE_PORT = 65535
BRIDGE_STATE_FILENAME = "mcp-bridge.json"

ServerFactory = Callable[[], McpServer]


def validate_bridge_port(value: Any, *, allow_ephemeral: bool = False) -> int:
    """Validate a loopback TCP port for the embedded MCP bridge."""
    if type(value) is not int:
        raise ValueError("Cổng MCP Bridge phải là số nguyên.")
    if allow_ephemeral and value == 0:
        return 0
    if not MIN_BRIDGE_PORT <= value <= MAX_BRIDGE_PORT:
        raise ValueError(f"Cổng MCP Bridge phải nằm trong khoảng {MIN_BRIDGE_PORT}–{MAX_BRIDGE_PORT}.")
    return value


def mask_token(token: str) -> str:
    """Return a short non-recoverable preview of a bearer token for UI display."""
    cleaned = token.strip()
    if len(cleaned) < 10:
        return ""
    return f"{cleaned[:4]}…{cleaned[-4:]}"


def bridge_state_path(config_dir: str | os.PathLike[str]) -> Path:
    return Path(config_dir) / BRIDGE_STATE_FILENAME


def write_bridge_state(
    config_dir: str | os.PathLike[str],
    *,
    url: str,
    host: str,
    port: int,
    endpoint: str,
    token: str,
    app_version: str,
) -> Path:
    """Write the owner-only runtime descriptor for an active local MCP bridge."""
    cleaned_token = token.strip()
    if len(cleaned_token) < MIN_CUSTOM_TOKEN_LENGTH:
        raise ValueError("MCP bridge token is too short.")
    payload = {
        "pid": os.getpid(),
        "url": url,
        "host": host,
        "port": int(port),
        "endpoint": endpoint,
        "token": cleaned_token,
        "app_version": str(app_version),
        "started_at": int(time.time()),
    }
    target = bridge_state_path(config_dir)
    return write_private_text_file(
        target,
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
    )


def read_bridge_state(config_dir: str | os.PathLike[str]) -> dict[str, Any] | None:
    """Read and validate an active owner-only runtime descriptor, or return None."""
    target = bridge_state_path(config_dir)
    if is_symlink_or_reparse(target) or not target.is_file():
        return None
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    data = cast(dict[str, Any], raw)
    host = data.get("host")
    port = data.get("port")
    endpoint = data.get("endpoint")
    token = data.get("token")
    if (
        not isinstance(host, str)
        or not is_loopback_host(host)
        or type(port) is not int
        or not 1 <= port <= MAX_BRIDGE_PORT
        or not isinstance(endpoint, str)
        or not endpoint.startswith("/")
        or not isinstance(token, str)
        or len(token.strip()) < MIN_CUSTOM_TOKEN_LENGTH
    ):
        return None
    cleaned = token.strip()
    redaction.register_secret(cleaned, pinned=True)  # pyright: ignore[reportUnknownMemberType]
    host_url = f"[{host}]" if ":" in host else host
    return {
        "pid": data.get("pid") if type(data.get("pid")) is int else 0,
        "host": host,
        "port": port,
        "endpoint": endpoint,
        "url": f"http://{host_url}:{port}{endpoint}",
        "token": cleaned,
        "app_version": str(data.get("app_version") or ""),
        "started_at": data.get("started_at") if type(data.get("started_at")) is int else 0,
    }


def remove_bridge_state(config_dir: str | os.PathLike[str]) -> None:
    """Remove the runtime descriptor if it is a regular file."""
    target = bridge_state_path(config_dir)
    if is_symlink_or_reparse(target):
        return
    with contextlib.suppress(OSError):
        target.unlink()


def ensure_bridge_token(
    config: dict[str, Any],
    *,
    protect: Callable[[str], Any],
    unprotect: Callable[[Any], str],
    rotate: bool = False,
) -> tuple[str, bool]:
    """Return ``(plaintext_token, config_mutated)`` using protected storage in ``config``."""
    if not rotate:
        stored = config.get("mcp_bridge_token_protected")
        if stored:
            with contextlib.suppress(OSError, UnicodeError, ValueError):
                existing = unprotect(stored).strip()
                if len(existing) >= MIN_CUSTOM_TOKEN_LENGTH:
                    redaction.register_secret(existing, pinned=True)  # pyright: ignore[reportUnknownMemberType]
                    return existing, False
    fresh = generate_token()
    redaction.register_secret(fresh, pinned=True)  # pyright: ignore[reportUnknownMemberType]
    config["mcp_bridge_token_protected"] = protect(fresh)
    return fresh, True


def configured_port(config: Mapping[str, Any]) -> int:
    raw = config.get("mcp_bridge_port", DEFAULT_BRIDGE_PORT)
    try:
        return validate_bridge_port(raw)
    except ValueError:
        return DEFAULT_BRIDGE_PORT


def build_client_snippets(*, url: str, token: str) -> dict[str, Any]:
    """Build copy-pasteable MCP client configurations for HTTP and stdio auto-bridge modes."""
    http_config = {
        "mcpServers": {
            "vietsub-studio": {
                "url": url,
                "headers": {
                    "Authorization": f"Bearer {token}",
                },
            }
        }
    }
    is_frozen = bool(getattr(sys, "frozen", False))
    stdio_command = "python" if is_frozen else sys.executable
    stdio_config = {
        "mcpServers": {
            "vietsub-studio": {
                "command": stdio_command,
                "args": ["-m", "vietsub.mcp", "--transport", "stdio", "--backend", "auto"],
            }
        }
    }
    return {
        "url": url,
        "http_json": json.dumps(http_config, ensure_ascii=False, indent=2),
        "stdio_json": json.dumps(stdio_config, ensure_ascii=False, indent=2),
        "packaged": is_frozen,
    }


class LocalMcpBridge:
    """Manages the embedded loopback MCP HTTP server lifecycle for one running app."""

    def __init__(
        self,
        server_factory: ServerFactory,
        *,
        log: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._server_factory = server_factory
        self._log = log
        self._lock = threading.RLock()
        self._httpd: McpHttpServer | None = None
        self._state_dir: Path | None = None
        self._configured_port: int = DEFAULT_BRIDGE_PORT
        self._token_preview: str = ""
        self._tool_count: int = 0
        self._resource_count: int = 0
        self._last_error: str = ""

    def _emit_log(self, message: str, level: str = "system") -> None:
        if self._log is not None:
            with contextlib.suppress(Exception):
                self._log(message, level)

    def is_running(self) -> bool:
        with self._lock:
            return self._httpd is not None

    def start(
        self,
        *,
        port: int,
        token: str,
        config_dir: str | os.PathLike[str],
        app_version: str,
        allow_ephemeral: bool = False,
    ) -> dict[str, Any]:
        """Start (or restart) the loopback MCP HTTP server and write ``mcp-bridge.json``."""
        valid_port = validate_bridge_port(port, allow_ephemeral=allow_ephemeral)
        cleaned_token = token.strip()
        if len(cleaned_token) < MIN_CUSTOM_TOKEN_LENGTH:
            raise ValueError(f"MCP token phải dài ít nhất {MIN_CUSTOM_TOKEN_LENGTH} ký tự.")
        with self._lock:
            if (
                self._httpd is not None
                and self._configured_port == valid_port
                and valid_port != 0
                and self._httpd.token == cleaned_token
                and self._state_dir == Path(config_dir)
            ):
                return self.status()
            if self._httpd is not None:
                self.stop()
            mcp = self._server_factory()
            http_cfg = McpHttpConfig(
                host=BRIDGE_HOST,
                port=valid_port,
                token=cleaned_token,
                endpoint=BRIDGE_ENDPOINT,
            )
            try:
                httpd = McpHttpServer(mcp, http_cfg)
                httpd.start_background()
            except OSError as error:
                self._last_error = f"Không mở được cổng MCP {BRIDGE_HOST}:{valid_port}: {error}"
                self._emit_log(f"[MCP Bridge] {self._last_error}", "error")
                raise RuntimeError(self._last_error) from error
            try:
                write_bridge_state(
                    config_dir,
                    url=httpd.url,
                    host=BRIDGE_HOST,
                    port=httpd.port,
                    endpoint=BRIDGE_ENDPOINT,
                    token=httpd.token,
                    app_version=app_version,
                )
            except BaseException:
                httpd.close()
                raise
            self._httpd = httpd
            self._state_dir = Path(config_dir)
            self._configured_port = httpd.port
            self._token_preview = mask_token(httpd.token)
            self._tool_count = len(mcp.tool_names())
            self._resource_count = len(mcp.resource_uris())
            self._last_error = ""
            self._emit_log(
                f"[MCP Bridge] Đang lắng nghe cục bộ tại {httpd.url} ({self._tool_count} công cụ).",
                "system",
            )
            return self.status()

    def stop(self, *, config_dir: str | os.PathLike[str] | None = None) -> None:
        """Stop the embedded MCP server and remove ``mcp-bridge.json``."""
        with self._lock:
            httpd, self._httpd = self._httpd, None
            state_dir, self._state_dir = self._state_dir, None
            self._token_preview = ""  # nosec B105 - cleared display preview, not a secret
            if httpd is not None:
                with contextlib.suppress(OSError):
                    httpd.close()
                self._emit_log("[MCP Bridge] Đã tắt cầu nối MCP cục bộ.", "system")
            target_dir = state_dir if state_dir is not None else (Path(config_dir) if config_dir is not None else None)
            if target_dir is not None:
                remove_bridge_state(target_dir)

    def status(self, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Return a token-safe status payload for the Settings UI and API."""
        with self._lock:
            running = self._httpd is not None
            port = self._httpd.port if self._httpd is not None else (
                configured_port(config) if config is not None else self._configured_port
            )
            url = (
                self._httpd.url
                if self._httpd is not None
                else f"http://{BRIDGE_HOST}:{port}{BRIDGE_ENDPOINT}"
            )
            enabled = (config.get("mcp_bridge_enabled") is True) if config is not None else running
            token_set = bool(self._token_preview) or (
                bool(config.get("mcp_bridge_token_protected")) if config is not None else False
            )
            tool_count = self._tool_count
            resource_count = self._resource_count
            if tool_count == 0:
                with contextlib.suppress(Exception):
                    mcp = self._server_factory()
                    tool_count = len(mcp.tool_names())
                    resource_count = len(mcp.resource_uris())
            return {
                "enabled": enabled,
                "running": running,
                "host": BRIDGE_HOST,
                "port": port,
                "url": url,
                "endpoint": BRIDGE_ENDPOINT,
                "token_set": token_set,
                "token_preview": self._token_preview,
                "tool_count": tool_count,
                "resource_count": resource_count,
                "last_error": self._last_error,
            }
