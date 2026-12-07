"""MCP tool and resource definitions for VietSub Studio."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vietsub.core.mcp import McpServer, ResourceSpec, ToolSpec
from vietsub.core.providers import PROVIDER_KINDS
from vietsub.mcp.backend import QUEUE_KINDS, DirectBackend, McpBackend

SERVER_INSTRUCTIONS = (
    "VietSub Studio local MCP server. Use read-only tools to inspect system readiness, "
    "SQLite job queues (vietsub/editor/upload), live progress, ASR/TTS status, and registered providers; "
    "use mutating tools to enqueue videos, start/run workflows, retry failed jobs, or cancel an active run."
)


def _str_arg(args: Mapping[str, Any], key: str, default: str = "") -> str:
    value = args.get(key)
    return value if isinstance(value, str) else default


def _int_arg(args: Mapping[str, Any], key: str, default: int) -> int:
    value = args.get(key)
    return value if type(value) is int else default


def _bool_arg(args: Mapping[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key)
    return value if type(value) is bool else default


def create_server(backend: McpBackend | None = None, *, version: str = "3.0.0") -> McpServer:
    """Build an ``McpServer`` populated with all VietSub Studio tools and resources."""
    active_backend: McpBackend = backend if backend is not None else DirectBackend()
    server = McpServer(name="vietsub-studio", version=version, instructions=SERVER_INSTRUCTIONS)

    tools = (
        ToolSpec(
            name="vietsub_get_status",
            description="Get VietSub Studio readiness checks, active run state, SQLite queue counts, and loaded plugins.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.get_status(),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_get_progress",
            description="Get live workflow progress (status, step, percent, ETA, recent logs, and result).",
            input_schema={
                "type": "object",
                "properties": {
                    "after": {"type": "integer", "minimum": 0, "description": "Return log lines from this index onward."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.get_progress(_int_arg(args, "after", 0)),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_list_queue",
            description="List and filter jobs in the SQLite queue (vietsub, editor, or upload).",
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(QUEUE_KINDS), "description": "Queue workspace kind."},
                    "q": {"type": "string", "description": "Case/accent-insensitive search query."},
                    "status": {"type": "string", "description": "Comma-separated status filter (e.g. 'queued,error')."},
                    "source": {"type": "string", "description": "Comma-separated source filter for vietsub jobs."},
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 500},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.list_queue(
                kind=_str_arg(args, "kind", "vietsub"),
                q=_str_arg(args, "q"),
                status=_str_arg(args, "status"),
                source=_str_arg(args, "source"),
                offset=_int_arg(args, "offset", 0),
                limit=_int_arg(args, "limit", 50),
            ),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_get_job",
            description="Inspect one job and its recorded SQLite steps by job_id.",
            input_schema={
                "type": "object",
                "required": ["job_id"],
                "properties": {
                    "job_id": {"type": "string", "description": "Unique job identifier."},
                    "kind": {"type": "string", "enum": list(QUEUE_KINDS)},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.get_job(
                _str_arg(args, "job_id"),
                kind=_str_arg(args, "kind", "vietsub"),
            ),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_add_job",
            description="Add a video URL to the VietSub queue, optionally starting the queue worker immediately.",
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {"type": "string", "description": "Video link or mobile share snippet."},
                    "lang": {"type": "string", "enum": ["ch", "en", "ja", "ko", "vi"]},
                    "name": {"type": "string", "description": "Optional project file base name."},
                    "channel_preset_id": {"type": "string", "description": "Optional channel preset id."},
                    "autostart": {"type": "boolean", "description": "Start processing the queue right away."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.add_job(
                url=_str_arg(args, "url"),
                lang=_str_arg(args, "lang", "ch"),
                name=_str_arg(args, "name"),
                channel_preset_id=args.get("channel_preset_id") if isinstance(args.get("channel_preset_id"), str) else None,
                autostart=_bool_arg(args, "autostart", False),
            ),
        ),
        ToolSpec(
            name="vietsub_start_queue",
            description="Start processing pending jobs in the VietSub queue.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.start_queue(),
        ),
        ToolSpec(
            name="vietsub_run_workflow",
            description="Run a VietSub workflow: single URL ('single'), enqueue & start ('enqueue'), or drain queue ('queue').",
            input_schema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["single", "enqueue", "queue"]},
                    "url": {"type": "string"},
                    "lang": {"type": "string", "enum": ["ch", "en", "ja", "ko", "vi"]},
                    "name": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.run_workflow(
                url=_str_arg(args, "url"),
                lang=_str_arg(args, "lang", "ch"),
                name=_str_arg(args, "name"),
                mode=_str_arg(args, "mode", "single"),
            ),
        ),
        ToolSpec(
            name="vietsub_retry_job",
            description="Re-queue a failed or cancelled VietSub job from its resume step.",
            input_schema={
                "type": "object",
                "required": ["job_id"],
                "properties": {"job_id": {"type": "string"}},
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.retry_job(_str_arg(args, "job_id")),
        ),
        ToolSpec(
            name="vietsub_cancel_workflow",
            description="Request cancellation of the currently running VietSub workflow.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.cancel_workflow(),
            destructive=True,
        ),
        ToolSpec(
            name="vietsub_list_providers",
            description="List registered OCR, ASR, translation, TTS, source, and publish providers and loaded plugins.",
            input_schema={
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": list(PROVIDER_KINDS)},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.list_providers(
                kind=args.get("kind") if isinstance(args.get("kind"), str) else None
            ),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_asr_status",
            description="Check speech recognition (faster-whisper) availability and non-sensitive ASR/TTS settings.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.get_asr_status(),
            read_only=True,
            idempotent=True,
        ),
    )

    for tool in tools:
        server.register_tool(tool)

    resources = (
        ResourceSpec(
            uri="vietsub://status",
            name="System Status",
            description="Current VietSub Studio readiness checks and queue summary.",
            reader=active_backend.get_status,
        ),
        ResourceSpec(
            uri="vietsub://queue",
            name="VietSub Queue",
            description="Current VietSub SQLite job queue snapshot (up to 100 jobs).",
            reader=lambda: active_backend.list_queue(kind="vietsub", limit=100),
        ),
        ResourceSpec(
            uri="vietsub://progress",
            name="Live Progress",
            description="Live workflow progress snapshot and step ETA.",
            reader=lambda: active_backend.get_progress(0),
        ),
        ResourceSpec(
            uri="vietsub://providers",
            name="Providers & Plugins",
            description="Registered built-in and plugin providers across all kinds.",
            reader=lambda: active_backend.list_providers(kind=None),
        ),
    )

    for resource in resources:
        server.register_resource(resource)

    return server
