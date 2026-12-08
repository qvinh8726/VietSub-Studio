"""Model Context Protocol (MCP) JSON-RPC 2.0 core and stdio transport.

Pure standard-library implementation with no Flask or host imports: registers tools and
resources, validates tool arguments against JSON Schema subsets, dispatches MCP protocol
methods (``initialize``, ``ping``, ``tools/*``, ``resources/*``), and serves line-delimited
JSON-RPC over stdio.
"""
from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TextIO, cast

from vietsub.core import redaction

JSONRPC_VERSION = "2.0"
PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS: tuple[str, ...] = ("2025-03-26", "2024-11-05")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

ToolHandler = Callable[[Mapping[str, Any]], Any]
ResourceReader = Callable[[], Any]


class ToolError(RuntimeError):
    """A safe domain error returned to the MCP client with ``isError: true``."""


@dataclass(frozen=True)
class ToolSpec:
    """Metadata, JSON Schema, and handler for one MCP tool."""

    name: str
    description: str
    input_schema: Mapping[str, Any]
    handler: ToolHandler
    read_only: bool = False
    destructive: bool = False
    idempotent: bool = False

    def descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": dict(self.input_schema),
            "annotations": {
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.idempotent,
                "openWorldHint": False,
            },
        }


@dataclass(frozen=True)
class ResourceSpec:
    """Metadata and reader for one read-only MCP resource."""

    uri: str
    name: str
    description: str
    reader: ResourceReader
    mime_type: str = "application/json"

    def descriptor(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


def _redact(error: object) -> str:
    redacted: Any = redaction.redact_error(error)  # pyright: ignore[reportUnknownMemberType]
    return str(redacted)


def _json_error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _json_result(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def _check_type(value: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return type(value) is int
    if expected == "number":
        return type(value) in (int, float) and math.isfinite(float(value))
    if expected == "boolean":
        return type(value) is bool
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "null":
        return value is None
    return True


def validate_tool_arguments(schema: Mapping[str, Any], arguments: Mapping[str, Any]) -> None:
    """Check ``arguments`` against the subset of JSON Schema used by MCP tool specs."""
    properties = cast(Mapping[str, Mapping[str, Any]], schema.get("properties") or {})
    required = cast(list[str], schema.get("required") or [])
    for key in required:
        if key not in arguments or arguments[key] is None:
            raise ValueError(f"Missing required argument: {key!r}.")
    if schema.get("additionalProperties") is False:
        extra = sorted(set(arguments) - set(properties))
        if extra:
            raise ValueError(f"Unexpected argument(s): {', '.join(extra)}.")
    for key, value in arguments.items():
        prop = properties.get(key)
        if prop is None or value is None:
            continue
        expected_type = prop.get("type")
        if isinstance(expected_type, str) and not _check_type(value, expected_type):
            raise ValueError(f"Argument {key!r} must have type {expected_type!r}.")
        enum_values = prop.get("enum")
        if isinstance(enum_values, list) and value not in enum_values:
            raise ValueError(f"Argument {key!r} must be one of {enum_values!r}.")
        minimum = prop.get("minimum")
        if (
            isinstance(minimum, (int, float))
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value < minimum
        ):
            raise ValueError(f"Argument {key!r} must be >= {minimum}.")
        maximum = prop.get("maximum")
        if (
            isinstance(maximum, (int, float))
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > maximum
        ):
            raise ValueError(f"Argument {key!r} must be <= {maximum}.")


def _format_tool_payload(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        return {"content": [{"type": "text", "text": payload}], "isError": False}
    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    result: dict[str, Any] = {"content": [{"type": "text", "text": encoded}], "isError": False}
    if isinstance(payload, dict):
        result["structuredContent"] = payload
    return result


@dataclass
class McpServer:
    """In-process MCP server dispatching JSON-RPC 2.0 requests to registered tools and resources."""

    name: str = "vietsub-studio"
    version: str = "3.3.0"
    instructions: str = ""
    _tools: dict[str, ToolSpec] = field(default_factory=dict[str, ToolSpec])
    _resources: dict[str, ResourceSpec] = field(default_factory=dict[str, ResourceSpec])

    def register_tool(self, tool: ToolSpec) -> None:
        if tool.name in self._tools:
            raise ValueError(f"MCP tool {tool.name!r} is already registered.")
        self._tools[tool.name] = tool

    def register_resource(self, resource: ResourceSpec) -> None:
        if resource.uri in self._resources:
            raise ValueError(f"MCP resource {resource.uri!r} is already registered.")
        self._resources[resource.uri] = resource

    def tool_names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def resource_uris(self) -> tuple[str, ...]:
        return tuple(self._resources)

    def handle_json_text(self, raw: str) -> str | None:
        """Decode one JSON-RPC payload, dispatch it, and return serialized JSON (or None for notifications)."""
        try:
            decoded: Any = json.loads(raw)
        except ValueError as error:
            return json.dumps(_json_error(None, PARSE_ERROR, f"Invalid JSON: {error}"), ensure_ascii=False)
        response = self.handle_message(decoded)
        if response is None:
            return None
        return json.dumps(response, ensure_ascii=False)

    def handle_message(self, payload: Any) -> dict[str, Any] | list[dict[str, Any]] | None:
        """Process one JSON-RPC object or batch; returns None when all messages are notifications."""
        if isinstance(payload, list):
            items = cast(list[Any], payload)
            if not items:
                return _json_error(None, INVALID_REQUEST, "Empty JSON-RPC batch.")
            responses = [reply for item in items if (reply := self._handle_one(item)) is not None]
            return responses if responses else None
        return self._handle_one(payload)

    def _handle_one(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping):
            return _json_error(None, INVALID_REQUEST, "JSON-RPC message must be an object.")
        req = cast(Mapping[str, Any], message)
        has_id = "id" in req
        request_id = req.get("id")
        if req.get("jsonrpc") != JSONRPC_VERSION or not isinstance(req.get("method"), str):
            return _json_error(request_id if has_id else None, INVALID_REQUEST, "Malformed JSON-RPC request.")
        method: str = req["method"]
        params: Any = req.get("params")
        if params is not None and not isinstance(params, Mapping):
            return _json_error(request_id, INVALID_PARAMS, "JSON-RPC 'params' must be an object.") if has_id else None
        param_map = cast(Mapping[str, Any], params or {})

        if not has_id:
            # Notifications receive no response per JSON-RPC 2.0.
            return None

        try:
            result = self._dispatch(method, param_map)
            return _json_result(request_id, result)
        except _RpcError as error:
            return _json_error(request_id, error.code, error.message)
        except Exception as error:  # noqa: BLE001 - JSON-RPC server boundary must return -32603 instead of crashing
            safe = _redact(error)
            return _json_error(request_id, INTERNAL_ERROR, f"Internal error: {safe}")

    def _dispatch(self, method: str, params: Mapping[str, Any]) -> Any:
        if method == "initialize":
            return self._handle_initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [tool.descriptor() for tool in self._tools.values()]}
        if method == "tools/call":
            return self._handle_tool_call(params)
        if method == "resources/list":
            return {"resources": [resource.descriptor() for resource in self._resources.values()]}
        if method == "resources/read":
            return self._handle_resource_read(params)
        raise _RpcError(METHOD_NOT_FOUND, f"Method not found: {method!r}.")

    def _handle_initialize(self, params: Mapping[str, Any]) -> dict[str, Any]:
        requested = params.get("protocolVersion")
        negotiated = requested if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        result: dict[str, Any] = {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
            },
            "serverInfo": {"name": self.name, "version": self.version},
        }
        if self.instructions:
            result["instructions"] = self.instructions
        return result

    def _handle_tool_call(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise _RpcError(INVALID_PARAMS, "tools/call requires a non-empty 'name'.")
        tool = self._tools.get(name)
        if tool is None:
            raise _RpcError(INVALID_PARAMS, f"Unknown tool: {name!r}.")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise _RpcError(INVALID_PARAMS, "tools/call 'arguments' must be an object.")
        arg_map = cast(Mapping[str, Any], arguments)
        try:
            validate_tool_arguments(tool.input_schema, arg_map)
        except ValueError as error:
            raise _RpcError(INVALID_PARAMS, str(error)) from None
        try:
            outcome = tool.handler(arg_map)
        except (ToolError, ValueError, KeyError, LookupError, RuntimeError, FileNotFoundError, OSError) as error:
            return {
                "content": [{"type": "text", "text": _redact(error)}],
                "isError": True,
            }
        return _format_tool_payload(outcome)

    def _handle_resource_read(self, params: Mapping[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            raise _RpcError(INVALID_PARAMS, "resources/read requires a non-empty 'uri'.")
        resource = self._resources.get(uri)
        if resource is None:
            raise _RpcError(INVALID_PARAMS, f"Unknown resource URI: {uri!r}.")
        payload = resource.reader()
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
        return {
            "contents": [
                {
                    "uri": resource.uri,
                    "mimeType": resource.mime_type,
                    "text": text,
                }
            ]
        }


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def serve_stdio(server: McpServer, stdin: TextIO, stdout: TextIO) -> int:
    """Run line-delimited JSON-RPC over ``stdin``/``stdout`` until EOF."""
    for raw_line in stdin:
        line = raw_line.strip()
        if not line:
            continue
        reply = server.handle_json_text(line)
        if reply is not None:
            stdout.write(reply + "\n")
            stdout.flush()
    return 0
