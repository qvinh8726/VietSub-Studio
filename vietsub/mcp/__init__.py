"""VietSub Studio Model Context Protocol (MCP) server package."""
from __future__ import annotations

from vietsub.core.mcp import (
    JSONRPC_VERSION,
    PROTOCOL_VERSION,
    McpServer,
    ResourceSpec,
    ToolError,
    ToolSpec,
    serve_stdio,
)
from vietsub.mcp.backend import DirectBackend, HttpApiBackend, McpBackend
from vietsub.mcp.proxy import McpHttpProxy, discover_live_bridge, serve_stdio_proxy
from vietsub.mcp.tools import create_server
from vietsub.services.mcp_bridge import (
    DEFAULT_BRIDGE_PORT,
    LocalMcpBridge,
    read_bridge_state,
    remove_bridge_state,
    write_bridge_state,
)
from vietsub.services.mcp_http import (
    MCP_SESSION_HEADER,
    MCP_TOKEN_HEADER,
    McpHttpConfig,
    McpHttpServer,
    generate_token,
    read_token_file,
    write_token_file,
)

__all__ = [
    "DEFAULT_BRIDGE_PORT",
    "JSONRPC_VERSION",
    "MCP_SESSION_HEADER",
    "MCP_TOKEN_HEADER",
    "PROTOCOL_VERSION",
    "DirectBackend",
    "HttpApiBackend",
    "LocalMcpBridge",
    "McpBackend",
    "McpHttpConfig",
    "McpHttpProxy",
    "McpHttpServer",
    "McpServer",
    "ResourceSpec",
    "ToolError",
    "ToolSpec",
    "create_server",
    "discover_live_bridge",
    "generate_token",
    "read_bridge_state",
    "read_token_file",
    "remove_bridge_state",
    "serve_stdio",
    "serve_stdio_proxy",
    "write_bridge_state",
    "write_token_file",
]
