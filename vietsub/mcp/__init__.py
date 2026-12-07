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
from vietsub.mcp.tools import create_server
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
    "JSONRPC_VERSION",
    "MCP_SESSION_HEADER",
    "MCP_TOKEN_HEADER",
    "PROTOCOL_VERSION",
    "DirectBackend",
    "HttpApiBackend",
    "McpBackend",
    "McpHttpConfig",
    "McpHttpServer",
    "McpServer",
    "ResourceSpec",
    "ToolError",
    "ToolSpec",
    "create_server",
    "generate_token",
    "read_token_file",
    "serve_stdio",
    "write_token_file",
]
