"""Loopback JSON-RPC HTTP forwarder connecting ``stdio`` MCP clients to a live Local MCP Bridge.

When VietSub Studio is running with its opt-in Local MCP Bridge enabled, this proxy
reads the owner-only ``mcp-bridge.json`` runtime descriptor and forwards every line of
JSON-RPC from ``stdin`` to the running desktop window over loopback Streamable HTTP,
writing the response straight back to ``stdout``.
"""
from __future__ import annotations

import http.client
import json
import os
import urllib.parse
from pathlib import Path
from typing import Any, TextIO, cast

from vietsub.core import redaction
from vietsub.core.mcp import INTERNAL_ERROR, JSONRPC_VERSION
from vietsub.services.mcp_bridge import read_bridge_state
from vietsub.services.mcp_http import MCP_SESSION_HEADER, is_loopback_host

MAX_PROXY_RESPONSE_BYTES = 8 * 1024 * 1024


class McpHttpProxy:
    """Forwards JSON-RPC text payloads to a loopback ``McpHttpServer``."""

    def __init__(self, url: str, token: str, *, timeout: float = 120.0) -> None:
        parsed = urllib.parse.urlparse(url.strip())
        if (
            parsed.scheme != "http"
            or parsed.username
            or parsed.password
            or not parsed.hostname
            or not is_loopback_host(parsed.hostname)
        ):
            raise ValueError("McpHttpProxy only connects to loopback http://127.0.0.1, localhost, or [::1].")
        cleaned_token = token.strip()
        if not cleaned_token:
            raise ValueError("McpHttpProxy requires a bearer token.")
        self._host = parsed.hostname
        self._port = parsed.port or 80
        self._path = parsed.path or "/mcp"
        self._token = cleaned_token
        self._timeout = float(timeout)
        self._session_id: str = ""
        redaction.register_secret(self._token, pinned=True)  # pyright: ignore[reportUnknownMemberType]

    @property
    def url(self) -> str:
        host = f"[{self._host}]" if ":" in self._host else self._host
        return f"http://{host}:{self._port}{self._path}"

    def forward_json_text(self, raw_json: str, *, timeout: float | None = None) -> str | None:
        """Send one JSON-RPC request/notification over Streamable HTTP and return raw JSON text (or None on 202)."""
        body = raw_json.encode("utf-8")
        host_header = f"[{self._host}]:{self._port}" if ":" in self._host else f"{self._host}:{self._port}"
        headers: dict[str, str] = {
            "Host": host_header,
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
            "Accept": "application/json",
        }
        if self._session_id:
            headers[MCP_SESSION_HEADER] = self._session_id
        conn = http.client.HTTPConnection(
            self._host,
            self._port,
            timeout=self._timeout if timeout is None else float(timeout),
        )
        try:
            conn.request("POST", self._path, body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(MAX_PROXY_RESPONSE_BYTES + 1)
            if len(raw) > MAX_PROXY_RESPONSE_BYTES:
                raise RuntimeError("Local MCP bridge response exceeded size limit.")
            session_id = resp.getheader(MCP_SESSION_HEADER)
            if session_id:
                self._session_id = session_id.strip()
            if resp.status == 202:
                return None
            text = raw.decode("utf-8", "replace")
            if resp.status >= 400:
                detail = " ".join(text.split())[:240] or resp.reason
                raise RuntimeError(f"Local MCP bridge returned HTTP {resp.status}: {detail}")
            return text
        finally:
            conn.close()

    def ping(self, *, timeout: float = 1.5) -> bool:
        """Return True if the live loopback MCP bridge accepts an authenticated ping."""
        probe = json.dumps({"jsonrpc": JSONRPC_VERSION, "id": "bridge-probe", "method": "ping"})
        try:
            reply_text = self.forward_json_text(probe, timeout=timeout)
        except (OSError, RuntimeError, http.client.HTTPException):
            return False
        if not reply_text:
            return False
        try:
            decoded: Any = json.loads(reply_text)
        except ValueError:
            return False
        if not isinstance(decoded, dict):
            return False
        payload = cast(dict[str, Any], decoded)
        return payload.get("id") == "bridge-probe" and "result" in payload

    def close_session(self) -> None:
        """Best-effort DELETE of the active MCP HTTP session."""
        if not self._session_id:
            return
        host_header = f"[{self._host}]:{self._port}" if ":" in self._host else f"{self._host}:{self._port}"
        headers = {
            "Host": host_header,
            "Authorization": f"Bearer {self._token}",
            MCP_SESSION_HEADER: self._session_id,
        }
        conn = http.client.HTTPConnection(self._host, self._port, timeout=2.0)
        try:
            conn.request("DELETE", self._path, headers=headers)
            conn.getresponse().read()
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
            self._session_id = ""


def discover_live_bridge(
    config_dir: str | os.PathLike[str],
    *,
    timeout: float = 1.5,
) -> McpHttpProxy | None:
    """Return a verified ``McpHttpProxy`` if a live Local MCP Bridge is active in ``config_dir``."""
    state = read_bridge_state(Path(config_dir))
    if state is None:
        return None
    try:
        proxy = McpHttpProxy(str(state["url"]), str(state["token"]))
    except ValueError:
        return None
    if not proxy.ping(timeout=timeout):
        return None
    return proxy


def _request_id_from_raw(raw_line: str) -> Any:
    try:
        decoded: Any = json.loads(raw_line)
    except ValueError:
        return None
    if isinstance(decoded, dict):
        payload = cast(dict[str, Any], decoded)
        if "id" in payload:
            return payload["id"]
    return None


def serve_stdio_proxy(proxy: McpHttpProxy, stdin: TextIO, stdout: TextIO) -> int:
    """Forward line-delimited JSON-RPC over ``stdin``/``stdout`` to a live ``McpHttpProxy``."""
    try:
        for raw_line in stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                reply = proxy.forward_json_text(line)
            except (OSError, RuntimeError, http.client.HTTPException) as error:
                request_id = _request_id_from_raw(line)
                if request_id is None:
                    continue
                safe_error = str(cast(object, cast(Any, redaction).redact_error(error)))
                reply = json.dumps(
                    {
                        "jsonrpc": JSONRPC_VERSION,
                        "id": request_id,
                        "error": {"code": INTERNAL_ERROR, "message": f"Local MCP bridge error: {safe_error}"},
                    },
                    ensure_ascii=False,
                )
            if reply is not None:
                stdout.write(reply + "\n")
                stdout.flush()
        return 0
    finally:
        proxy.close_session()
