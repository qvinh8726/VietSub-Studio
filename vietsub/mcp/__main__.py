"""CLI entry point: ``python -m vietsub.mcp`` (stdio, live-bridge proxy, or loopback Streamable HTTP)."""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence

from vietsub.core.mcp import serve_stdio
from vietsub.mcp.backend import DirectBackend, HttpApiBackend, McpBackend
from vietsub.mcp.proxy import discover_live_bridge, serve_stdio_proxy
from vietsub.mcp.tools import create_server
from vietsub.services.mcp_http import (
    McpHttpConfig,
    McpHttpServer,
    read_token_file,
    write_token_file,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m vietsub.mcp",
        description="Run the VietSub Studio local MCP server (stdio, live-bridge proxy, or loopback HTTP with bearer token).",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="Transport protocol: 'stdio' for desktop AI hosts, or 'http' for loopback Streamable HTTP.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Loopback bind host for HTTP mode (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8765, help="Loopback port for HTTP mode (default: 8765).")
    parser.add_argument("--endpoint", default="/mcp", help="HTTP endpoint path (default: /mcp).")
    parser.add_argument(
        "--token",
        default="",
        help="Explicit MCP HTTP bearer token (default: VIETSUB_MCP_TOKEN env or freshly generated).",
    )
    parser.add_argument(
        "--token-file",
        default="",
        help="Write the active MCP HTTP bearer token to this owner-only file so external clients can read it.",
    )
    parser.add_argument(
        "--print-token",
        action="store_true",
        help="Print the MCP HTTP bearer token to stderr when launching (opt-in).",
    )
    parser.add_argument(
        "--backend",
        choices=("direct", "api", "auto", "bridge"),
        default="direct",
        help=(
            "Backend mode: 'direct' (in-process SQLite + host), 'api' (loopback REST API), "
            "'auto' (attach to live VietSub Studio Local MCP Bridge when enabled, else direct), "
            "or 'bridge' (require live Local MCP Bridge)."
        ),
    )
    parser.add_argument(
        "--bridge-dir",
        default="",
        help="Optional VietSub Studio config directory containing mcp-bridge.json for --backend auto/bridge.",
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:5000", help="VietSub Studio API URL for --backend api.")
    parser.add_argument(
        "--api-token",
        default="",
        help="VietSub Studio X-VietSub-Token for --backend api (default: VIETSUB_API_TOKEN env).",
    )
    parser.add_argument("--api-token-file", default="", help="Read X-VietSub-Token for --backend api from this file.")
    return parser


def _default_bridge_dir() -> str:
    explicit = os.environ.get("VIETSUB_STUDIO_CONFIG_DIR", "").strip()
    if explicit:
        return explicit
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        return os.path.join(appdata, "VietSub Studio")
    return os.path.join(os.path.expanduser("~"), ".vietsub-studio")


def _resolve_backend(args: argparse.Namespace) -> McpBackend:
    if args.backend in ("direct", "auto"):
        return DirectBackend()
    token = args.api_token or os.environ.get("VIETSUB_API_TOKEN", "")
    if not token and args.api_token_file:
        token = read_token_file(args.api_token_file)
    return HttpApiBackend(args.api_url, token)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.backend in ("auto", "bridge"):
            if args.transport != "stdio":
                raise ValueError("--backend auto/bridge chỉ dùng với --transport stdio.")
            bridge_dir = args.bridge_dir.strip() or _default_bridge_dir()
            proxy = discover_live_bridge(bridge_dir)
            if proxy is not None:
                print(
                    f"Connected to live VietSub Studio Local MCP Bridge at {proxy.url}",
                    file=sys.stderr,
                    flush=True,
                )
                return serve_stdio_proxy(proxy, sys.stdin, sys.stdout)
            if args.backend == "bridge":
                raise RuntimeError(
                    "Chưa thấy Cầu nối MCP cục bộ đang chạy. Hãy mở VietSub Studio và bật "
                    "'Cầu nối MCP cục bộ' trong Thiết lập → Chung & Hệ thống."
                )
        backend = _resolve_backend(args)
        server = create_server(backend, include_v4=(args.backend in ("direct", "auto")))
        if args.transport == "stdio":
            return serve_stdio(server, sys.stdin, sys.stdout)
        explicit_token = args.token or os.environ.get("VIETSUB_MCP_TOKEN", "")
        config = McpHttpConfig(
            host=args.host,
            port=args.port,
            token=explicit_token,
            endpoint=args.endpoint,
        )
        http_server = McpHttpServer(server, config)
        try:
            if args.token_file:
                write_token_file(args.token_file, http_server.token)
            print(f"VietSub Studio MCP HTTP server listening on {http_server.url}", file=sys.stderr, flush=True)
            if args.print_token:
                print(f"MCP Bearer token: {http_server.token}", file=sys.stderr, flush=True)
            http_server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            http_server.close()
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Lỗi MCP server: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
