"""Loopback-only Streamable HTTP transport for the VietSub Studio MCP server.

Security boundary (see PROGRESS.md Phase 4):
- Binds strictly to loopback (``127.0.0.1``, ``localhost``, ``::1``).
- Uses its own dedicated bearer token (never the desktop window's ``API_TOKEN``, and never
  embedded in any HTML page), checked with constant-time comparison.
- Rejects foreign ``Host`` headers (DNS rebinding) and unexpected ``Origin`` headers (CSRF).
"""
from __future__ import annotations

import contextlib
import getpass
import http.server
import math
import os
import re
import secrets
import shutil
import socket
import stat
import subprocess
import threading
import time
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
DEFAULT_MAX_SESSIONS = 256
DEFAULT_SESSION_TTL_SECONDS = 3600.0
MIN_CUSTOM_TOKEN_LENGTH = 16
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z")


def generate_token() -> str:
    """Create a fresh per-launch MCP bearer token."""
    return secrets.token_urlsafe(32)


def _is_symlink_or_reparse(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and bool(isjunction(path)):
            return True
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    attrs = int(getattr(info, "st_file_attributes", 0))
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


def _is_symlink_or_junction(path: Path) -> bool:
    """Return True when ``path`` is a symlink or NTFS junction (without flagging cloud placeholders)."""
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if callable(isjunction) and bool(isjunction(path)):
            return True
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode)


def _guard_token_path(path: Path) -> None:
    if _is_symlink_or_reparse(path):
        raise OSError(f"Refusing to write MCP token through symlink or reparse point: {path.name}.")
    current = Path(os.path.abspath(path)).parent
    while True:
        if _is_symlink_or_junction(current):
            raise OSError(
                f"Refusing to write MCP token through symlink or junction directory: {current.name or current}."
            )
        parent = current.parent
        if parent == current:
            break
        current = parent


def _restrict_token_file_permissions(path: Path) -> None:
    """Restrict token file permissions to the current user (icacls on Windows, 0600 on POSIX)."""
    if os.name == "nt":
        system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
        icacls = os.path.join(system_root, "System32", "icacls.exe")
        if not os.path.isfile(icacls):
            icacls = shutil.which("icacls") or "icacls"
        username = (os.environ.get("USERNAME") or getpass.getuser()).strip()
        if not username:
            raise RuntimeError("Could not determine the Windows account to restrict MCP token file permissions.")
        domain = (os.environ.get("USERDOMAIN") or "").strip()
        principals = [f"{domain}\\{username}", username] if domain else [username]
        last_proc: subprocess.CompletedProcess[str] | None = None
        for principal in principals:
            proc = subprocess.run(
                [icacls, str(path), "/inheritance:r", "/grant:r", f"{principal}:(R,W,D)"],
                shell=False,
                check=False,
                capture_output=True,
                text=True,
            )
            last_proc = proc
            if proc.returncode == 0:
                return
        detail = ((last_proc.stderr or last_proc.stdout) if last_proc is not None else "").strip()
        code = last_proc.returncode if last_proc is not None else "unknown"
        raise RuntimeError(
            f"Could not restrict MCP token file permissions with icacls (exit {code}): {detail or 'unknown error'}"
        )
    os.chmod(path, 0o600)


def _private_opener(temporary: Path) -> int:
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        _restrict_token_file_permissions(temporary)
    except BaseException:
        os.close(descriptor)
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
    return descriptor


def write_private_text_file(path: str | os.PathLike[str], text: str) -> Path:
    """Atomically write UTF-8 text to an owner-only file guarded against symlink/junction traversal."""
    target = Path(path)
    fsio.write_text_atomic(
        target,
        text,
        guard=_guard_token_path,
        opener=_private_opener,
        fsync=True,
    )
    return target


def is_symlink_or_reparse(path: Path) -> bool:
    """Return True when ``path`` is a symlink, junction, or Windows reparse point."""
    return _is_symlink_or_reparse(path)


def write_token_file(path: str | os.PathLike[str], token: str) -> Path:
    """Atomically write an MCP bearer token to an explicit owner-only file."""
    cleaned = token.strip()
    if not cleaned:
        raise ValueError("MCP token cannot be empty.")
    return write_private_text_file(path, cleaned + "\n")


def read_token_file(path: str | os.PathLike[str]) -> str:
    """Read a trimmed bearer token from disk."""
    token = Path(path).read_text(encoding="utf-8-sig").strip()
    if not token:
        raise ValueError(f"Token file is empty: {path}")
    return token


def _is_valid_port(port_text: str) -> bool:
    return bool(port_text) and port_text.isascii() and port_text.isdigit() and 1 <= int(port_text) <= 65535


def is_valid_session_id(session_id: str) -> bool:
    """Return True if ``session_id`` uses safe visible ASCII token characters within length bounds."""
    return isinstance(cast(object, session_id), str) and bool(_SESSION_ID_PATTERN.match(session_id))


def is_loopback_host(host: str) -> bool:
    """Return True only for strict loopback hostnames or Host header values (127.0.0.1, localhost, ::1)."""
    if not isinstance(cast(object, host), str):
        return False
    cleaned = host.strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return False
    if cleaned.startswith("["):
        close_idx = cleaned.find("]")
        if close_idx == -1:
            return False
        inner = cleaned[1:close_idx].lower()
        rest = cleaned[close_idx + 1:]
        if inner != "::1":
            return False
        if not rest:
            return True
        if not rest.startswith(":"):
            return False
        return _is_valid_port(rest[1:])
    lowered = cleaned.lower()
    if lowered == "::1":
        return True
    if ":" in lowered:
        hostname, sep, port_text = lowered.partition(":")
        if not sep or ":" in port_text or hostname not in {"127.0.0.1", "localhost"}:
            return False
        return _is_valid_port(port_text)
    return lowered in {"127.0.0.1", "localhost"}


@dataclass(frozen=True)
class McpHttpConfig:
    """Configuration for ``McpHttpServer``."""

    host: str = "127.0.0.1"
    port: int = 8765
    token: str = ""
    endpoint: str = "/mcp"
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    allow_origins: frozenset[str] = field(default_factory=frozenset[str])
    max_sessions: int = DEFAULT_MAX_SESSIONS
    session_ttl_seconds: float = DEFAULT_SESSION_TTL_SECONDS

    def __post_init__(self) -> None:
        bind_host = self.host.strip().lower()
        if bind_host not in LOOPBACK_HOSTS:
            raise ValueError(f"MCP HTTP server may only bind to loopback, refused host {self.host!r}.")
        object.__setattr__(self, "host", bind_host)
        if type(self.port) is not int or not 0 <= self.port <= 65535:
            raise ValueError("MCP HTTP port must be an integer between 0 and 65535.")
        if not self.endpoint.startswith("/"):
            raise ValueError("MCP HTTP endpoint must start with '/'.")
        if type(self.max_body_bytes) is not int or self.max_body_bytes <= 0:
            raise ValueError("max_body_bytes must be a positive integer.")
        if type(self.max_sessions) is not int or self.max_sessions <= 0:
            raise ValueError("max_sessions must be a positive integer.")
        if (
            type(self.session_ttl_seconds) not in (int, float)
            or not math.isfinite(float(self.session_ttl_seconds))
            or float(self.session_ttl_seconds) <= 0
        ):
            raise ValueError("session_ttl_seconds must be a positive number.")
        if self.token:
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in self.token):
                raise ValueError("Custom MCP bearer token cannot contain control characters.")
            cleaned_token = self.token.strip()
            if len(cleaned_token) < MIN_CUSTOM_TOKEN_LENGTH:
                raise ValueError(
                    f"Custom MCP bearer token must be at least {MIN_CUSTOM_TOKEN_LENGTH} characters long."
                )


def _header_values(headers: Any, name: str) -> list[str]:
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):
        raw_values: object = get_all(name)
        if isinstance(raw_values, list):
            return [str(item) for item in cast(list[object], raw_values)]
        return []
    single: object = headers.get(name)
    return [] if single is None else [str(single)]


def _extract_token(headers: Any) -> str:
    auth_values = _header_values(headers, "Authorization")
    if len(auth_values) > 1:
        return ""
    if auth_values:
        auth = auth_values[0].strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
    token_values = _header_values(headers, MCP_TOKEN_HEADER)
    if len(token_values) != 1:
        return ""
    return token_values[0].strip()


class _ThreadingMcpServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # On POSIX, SO_REUSEADDR allows immediate restart after TIME_WAIT.
    # On Windows, SO_REUSEADDR allows another process to hijack an active port; use SO_EXCLUSIVEADDRUSE instead.
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        exclusive_opt = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if os.name == "nt" and isinstance(exclusive_opt, int):
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive_opt, 1)
        super().server_bind()

    def __init__(self, server_address: tuple[str, int], handler_class: type[http.server.BaseHTTPRequestHandler],
                 *, mcp: McpServer, config: McpHttpConfig, token: str) -> None:
        self.address_family = socket.AF_INET6 if ":" in server_address[0] else socket.AF_INET
        self.mcp = mcp
        self.config = config
        self.token = token
        self.sessions_lock = threading.Lock()
        self.sessions: dict[str, float] = {}
        super().__init__(server_address, handler_class)

    def _evict_locked(self, now: float, *, target_size: int) -> None:
        cutoff = now - float(self.config.session_ttl_seconds)
        expired = [sid for sid, seen_at in self.sessions.items() if seen_at < cutoff]
        for sid in expired:
            self.sessions.pop(sid, None)
        while len(self.sessions) > target_size:
            oldest = next(iter(self.sessions))
            self.sessions.pop(oldest, None)

    def prune_sessions(self, *, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        with self.sessions_lock:
            self._evict_locked(current, target_size=self.config.max_sessions)

    def register_or_touch_session(self, session_id: str | None = None, *, now: float | None = None) -> str:
        current = time.monotonic() if now is None else now
        with self.sessions_lock:
            if session_id:
                self.sessions.pop(session_id, None)
                self._evict_locked(current, target_size=self.config.max_sessions - 1)
                self.sessions[session_id] = current
                return session_id
            self._evict_locked(current, target_size=self.config.max_sessions - 1)
            new_id = uuid.uuid4().hex
            self.sessions[new_id] = current
            return new_id

    def delete_session(self, session_id: str) -> bool:
        with self.sessions_lock:
            return self.sessions.pop(session_id, None) is not None


class _McpRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Never write HTTP headers or bearer tokens to stderr by default.
        return

    def _app_server(self) -> _ThreadingMcpServer:
        return cast(_ThreadingMcpServer, self.server)

    def _send_bytes(self, status: int, body: bytes, *, content_type: str = "application/json; charset=utf-8",
                    extra_headers: dict[str, str] | None = None, close: bool = False) -> None:
        self.send_response(status)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if body:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.close_connection = True
            self.send_header("Connection", "close")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)
        if close:
            self.wfile.flush()
            with contextlib.suppress(OSError):
                self.connection.shutdown(socket.SHUT_WR)
                # Drain already-buffered unread request bytes (bounded, non-blocking) so
                # closing on Windows does not emit TCP RST before the client reads the error.
                self.connection.setblocking(False)
                drained = 0
                while drained < 65536:
                    try:
                        chunk = self.connection.recv(8192)
                    except BlockingIOError:
                        break
                    if not chunk:
                        break
                    drained += len(chunk)

    def _send_json_error(self, status: int, message: str, *, extra_headers: dict[str, str] | None = None,
                         close: bool = False) -> None:
        payload = f'{{"error": "{message}"}}'.encode()
        self._send_bytes(status, payload, extra_headers=extra_headers, close=close)

    def _check_access(self) -> bool:
        srv = self._app_server()
        host_headers = _header_values(self.headers, "Host")
        if len(host_headers) != 1 or not is_loopback_host(host_headers[0]):
            self._send_json_error(403, "Forbidden host.", close=True)
            return False
        origin_headers = _header_values(self.headers, "Origin")
        if len(origin_headers) > 1:
            self._send_json_error(403, "Forbidden origin.", close=True)
            return False
        if origin_headers:
            origin = origin_headers[0].strip()
            if not origin or origin not in srv.config.allow_origins:
                self._send_json_error(403, "Forbidden origin.", close=True)
                return False
        supplied = _extract_token(self.headers)
        if not secrets.compare_digest(
            supplied.encode("utf-8", "surrogateescape"),
            srv.token.encode("utf-8"),
        ):
            self._send_json_error(401, "Unauthorized.", extra_headers={"WWW-Authenticate": "Bearer"}, close=True)
            return False
        path = self.path.split("?", 1)[0]
        if path != srv.config.endpoint:
            self._send_json_error(404, "Not found.", close=True)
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
        session_headers = _header_values(self.headers, MCP_SESSION_HEADER)
        if len(session_headers) > 1:
            self._send_json_error(400, "Invalid Mcp-Session-Id header.")
            return
        if session_headers:
            session_id = session_headers[0].strip()
            if not is_valid_session_id(session_id):
                self._send_json_error(400, "Invalid Mcp-Session-Id header.")
                return
            srv.delete_session(session_id)
        self._send_bytes(204, b"")

    def do_POST(self) -> None:
        if not self._check_access():
            return
        srv = self._app_server()
        if _header_values(self.headers, "Transfer-Encoding"):
            self._send_json_error(400, "Transfer-Encoding is not supported.", close=True)
            return
        ct_headers = _header_values(self.headers, "Content-Type")
        media_type = ct_headers[0].split(";", 1)[0].strip().lower() if len(ct_headers) == 1 else ""
        if media_type != "application/json":
            self._send_json_error(415, "Content-Type must be application/json.", close=True)
            return
        length_headers = _header_values(self.headers, "Content-Length")
        raw_length = length_headers[0].strip() if len(length_headers) == 1 else ""
        if not raw_length.isascii() or not raw_length.isdigit():
            self._send_json_error(411, "Valid Content-Length header is required.", close=True)
            return
        length = int(raw_length)
        if length > srv.config.max_body_bytes:
            self._send_json_error(413, "Request body too large.", close=True)
            return
        session_headers = _header_values(self.headers, MCP_SESSION_HEADER)
        if len(session_headers) > 1:
            self._send_json_error(400, "Invalid Mcp-Session-Id header.", close=True)
            return
        supplied_session: str | None = None
        if session_headers:
            candidate = session_headers[0].strip()
            if not is_valid_session_id(candidate):
                self._send_json_error(400, "Invalid Mcp-Session-Id header.", close=True)
                return
            supplied_session = candidate

        raw_body = self.rfile.read(length)
        if len(raw_body) != length:
            self._send_json_error(400, "Incomplete request body.", close=True)
            return
        try:
            text = raw_body.decode("utf-8")
        except UnicodeDecodeError:
            self._send_json_error(400, "Request body must be valid UTF-8.", close=True)
            return

        session_id = srv.register_or_touch_session(supplied_session)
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
