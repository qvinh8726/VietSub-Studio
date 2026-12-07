"""Loopback-only Streamable HTTP transport for the VietSub Studio MCP server.

Security boundary (see PROGRESS.md Phase 4):
- Binds strictly to loopback (``127.0.0.1``, ``localhost``, ``::1``).
- Uses its own dedicated bearer token (never the desktop window's ``API_TOKEN``, and never
  embedded in any HTML page), checked with constant-time comparison.
- Rejects foreign ``Host`` headers (DNS rebinding) and unexpected ``Origin`` headers (CSRF).
"""
from __future__ import annotations

import http.server
import os
import secrets
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self, cast

from vietsub.core import fsio, redaction
from vietsub.core.mcp import McpServer

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
MCP_TOKEN_HEADER = "X-VietSub-MCP-Token"  # nosec B105 - HTTP header name, not a secret
MCP_SESSION_HEADER = "Mcp-Session-Id"
DEFAULT_MAX_BODY_BYTES = 1024 * 1024


def generate_token() -> str:
    """Create a fresh per-launch MCP bearer token."""
    return secrets.token_urlsafe(32)


def _private_opener(temporary: Path) -> int:
    return os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)


def write_token_file(path: str | os.PathLike[str], token: str) -> Path:
    """Atomically write an MCP bearer token to an explicit operator-chosen file."""
    target = Path(path)
    fsio.write_text_atomic(target, token.strip() + "\n", opener=_private_opener, fsync=True)
    return target


def read_token_file(path: str | os.PathLike[str]) -> str:
    """Read a trimmed bearer token from disk."""
    token = Path(path).read_text(encoding="utf-8-sig").strip()
    if not token:
        raise ValueError(f"Token file is empty: {path}")
    return token


def is_loopback_host(host: str) -> bool:
    cleaned = host.strip()
    if cleaned.startswith("["):
        hostname = cleaned.split("]", 1)[0].lstrip("[").lower()
    else:
        hostname = cleaned.rsplit(":", 1)[0].lower()
    return hostname in LOOPBACK_HOSTS


@dataclass(frozen=True)
class McpHttpConfig:
    """Configuration for ``McpHttpServer``."""

    host: str = "127.0.0.1"
    port: int = 8765
    token: str = ""
    endpoint: str = "/mcp"
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    allow_origins: frozenset[str] = field(default_factory=frozenset[str])

    def __post_init__(self) -> None:
        if not is_loopback_host(self.host):
            raise ValueError(f"MCP HTTP server may only bind to loopback, refused host {self.host!r}.")
        if type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ValueError("MCP HTTP port must be an integer between 0 and 65535.")
        if not self.endpoint.startswith("/"):
            raise ValueError("MCP HTTP endpoint must start with '/'.")
        if type(self.max_body_bytes) is not int or self.max_body_bytes <= 0:
            raise ValueError("max_body_bytes must be a positive integer.")


def _extract_token(headers: Any) -> str:
    auth = str(headers.get("Authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return str(headers.get(MCP_TOKEN_HEADER) or "").strip()


class _ThreadingMcpServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_class: type[http.server.BaseHTTPRequestHandler],
                 *, mcp: McpServer, config: McpHttpConfig, token: str) -> None:
        self.mcp = mcp
        self.config = config
        self.token = token
        self.sessions_lock = threading.Lock()
        self.sessions: set[str] = set()
        super().__init__(server_address, handler_class)


class _McpRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Never write HTTP headers or bearer tokens to stderr by default.
        return

    def _app_server(self) -> _ThreadingMcpServer:
        return cast(_ThreadingMcpServer, self.server)

    def _send_bytes(self, status: int, body: bytes, *, content_type: str = "application/json; charset=utf-8",
                    extra_headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if body:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _send_json_error(self, status: int, message: str, *, extra_headers: dict[str, str] | None = None) -> None:
        payload = f'{{"error": "{message}"}}'.encode()
        self._send_bytes(status, payload, extra_headers=extra_headers)

    def _check_access(self) -> bool:
        srv = self._app_server()
        host_header = str(self.headers.get("Host") or "")
        if not host_header or not is_loopback_host(host_header):
            self._send_json_error(403, "Forbidden host.")
            return False
        origin = str(self.headers.get("Origin") or "").strip()
        if origin and origin not in srv.config.allow_origins:
            self._send_json_error(403, "Forbidden origin.")
            return False
        supplied = _extract_token(self.headers)
        if not secrets.compare_digest(
            supplied.encode("utf-8", "surrogateescape"),
            srv.token.encode("utf-8"),
        ):
            self._send_json_error(401, "Unauthorized.", extra_headers={"WWW-Authenticate": "Bearer"})
            return False
        path = self.path.split("?", 1)[0]
        if path != srv.config.endpoint:
            self._send_json_error(404, "Not found.")
            return False
        return True

    def do_GET(self) -> None:
        if not self._check_access():
            return
        self._send_json_error(405, "Use POST for MCP JSON-RPC requests.", extra_headers={"Allow": "POST, DELETE"})

    def do_DELETE(self) -> None:
        if not self._check_access():
            return
        srv = self._app_server()
        session_id = str(self.headers.get(MCP_SESSION_HEADER) or "").strip()
        if session_id:
            with srv.sessions_lock:
                srv.sessions.discard(session_id)
        self._send_bytes(204, b"")

    def do_POST(self) -> None:
        if not self._check_access():
            return
        srv = self._app_server()
        content_type = str(self.headers.get("Content-Type") or "").lower()
        if "application/json" not in content_type:
            self._send_json_error(415, "Content-Type must be application/json.")
            return
        raw_length = str(self.headers.get("Content-Length") or "").strip()
        if not raw_length.isascii() or not raw_length.isdigit():
            self._send_json_error(411, "Valid Content-Length header is required.")
            return
        length = int(raw_length)
        if length > srv.config.max_body_bytes:
            self._send_json_error(413, "Request body too large.")
            return
        raw_body = self.rfile.read(length)
        try:
            text = raw_body.decode("utf-8")
        except UnicodeDecodeError:
            self._send_json_error(400, "Request body must be valid UTF-8.")
            return

        session_id = str(self.headers.get(MCP_SESSION_HEADER) or "").strip()
        if not session_id:
            session_id = uuid.uuid4().hex
            with srv.sessions_lock:
                srv.sessions.add(session_id)

        reply = srv.mcp.handle_json_text(text)
        extra = {MCP_SESSION_HEADER: session_id}
        if reply is None:
            self._send_bytes(202, b"", extra_headers=extra)
            return
        self._send_bytes(200, reply.encode("utf-8"), extra_headers=extra)


class McpHttpServer:
    """Lifecycle wrapper around the loopback MCP HTTP server."""

    def __init__(self, mcp: McpServer, config: McpHttpConfig | None = None) -> None:
        self.mcp = mcp
        self.config = config or McpHttpConfig()
        self.token = self.config.token.strip() or generate_token()
        redaction.register_secret(self.token, pinned=True)  # pyright: ignore[reportUnknownMemberType]
        self._httpd = _ThreadingMcpServer(
            (self.config.host, self.config.port),
            _McpRequestHandler,
            mcp=mcp,
            config=self.config,
            token=self.token,
        )
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        host = f"[{self.config.host}]" if ":" in self.config.host else self.config.host
        return f"http://{host}:{self.port}{self.config.endpoint}"

    def start_background(self) -> threading.Thread:
        if self._thread is not None and self._thread.is_alive():
            return self._thread
        thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        thread.start()
        self._thread = thread
        return thread

    def serve_forever(self) -> None:
        self._httpd.serve_forever()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5)
            self._thread = None

    def __enter__(self) -> Self:
        self.start_background()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
