"""MCP tool and resource definitions for VietSub Studio."""
from __future__ import annotations

import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from vietsub.core.mcp import McpServer, ResourceSpec, ToolError, ToolSpec
from vietsub.core.providers import PROVIDER_KINDS
from vietsub.mcp.backend import QUEUE_KINDS, DirectBackend, McpBackend

if TYPE_CHECKING:
    from vietsub.v4.mocks.providers import V4ServiceRegistry
    from vietsub.v4.qc_mcp.providers import LlmProvider
    from vietsub.v4.qc_mcp.tools_v4 import V4McpRuntime

SERVER_INSTRUCTIONS = (
    "VietSub Studio local MCP server. Use read-only tools to inspect system readiness, "
    "SQLite job queues (vietsub/editor/upload), live progress, OCR crop region, ASR/TTS status, "
    "Auto Edit capabilities/projects/SRT cues, and registered providers; use mutating tools to "
    "preview/enqueue videos, adjust crop coordinates, start/run/cancel VietSub workflows, edit "
    "SRT subtitles, configure Auto Edit options, and start/cancel Auto Edit renders or TTS tasks."
)

EDITOR_ACTIONS: tuple[str, ...] = ("render", "tts", "extract_audio", "audio_preview", "asr")


def _str_arg(args: Mapping[str, Any], key: str, default: str = "") -> str:
    value = args.get(key)
    return value if isinstance(value, str) else default


def _int_arg(args: Mapping[str, Any], key: str, default: int) -> int:
    value = args.get(key)
    return value if type(value) is int else default


def _bool_arg(args: Mapping[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key)
    return value if type(value) is bool else default


def _opt_float_arg(args: Mapping[str, Any], key: str) -> float | None:
    value = args.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _opt_dict_arg(args: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    value = args.get(key)
    return cast(Mapping[str, Any], value) if isinstance(value, Mapping) else None


def _cues_arg(args: Mapping[str, Any], key: str = "cues") -> list[dict[str, Any]]:
    raw = args.get(key)
    if not isinstance(raw, list):
        raise ToolError(f"{key} must be a list of cue objects.")
    items = cast(list[object], raw)
    result: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            raise ToolError("Every subtitle cue must be an object.")
        result.append(cast(dict[str, Any], item))
    return result


def _vietsub_tools(active_backend: McpBackend) -> tuple[ToolSpec, ...]:
    return (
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
            description="Add a video URL to the VietSub queue, optionally with preview_id/crop_coords and autostart.",
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {"type": "string", "description": "Video link or mobile share snippet."},
                    "lang": {"type": "string", "enum": ["ch", "en", "ja", "ko", "vi"]},
                    "name": {"type": "string", "description": "Optional project file base name."},
                    "channel_preset_id": {"type": "string", "description": "Optional channel preset id."},
                    "autostart": {"type": "boolean", "description": "Start processing the queue right away."},
                    "crop_coords": {
                        "type": "object",
                        "description": "Optional normalized OCR crop box {crop_x, crop_y, crop_width, crop_height}.",
                    },
                    "preview_id": {"type": "string", "description": "Optional preview id returned by vietsub_create_preview."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.add_job(
                url=_str_arg(args, "url"),
                lang=_str_arg(args, "lang", "ch"),
                name=_str_arg(args, "name"),
                channel_preset_id=args.get("channel_preset_id") if isinstance(args.get("channel_preset_id"), str) else None,
                autostart=_bool_arg(args, "autostart", False),
                crop_coords=_opt_dict_arg(args, "crop_coords"),
                preview_id=_str_arg(args, "preview_id"),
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
        ToolSpec(
            name="vietsub_get_crop",
            description="Get the saved default OCR subtitle crop box (normalized 0..1 coordinates, or null for full frame).",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.get_crop(),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_set_crop",
            description="Update or reset the saved default OCR subtitle crop box (normalized 0..1 coordinates).",
            input_schema={
                "type": "object",
                "properties": {
                    "crop_x": {"type": "number", "minimum": 0, "maximum": 1},
                    "crop_y": {"type": "number", "minimum": 0, "maximum": 1},
                    "crop_width": {"type": "number", "minimum": 0.01, "maximum": 1},
                    "crop_height": {"type": "number", "minimum": 0.01, "maximum": 1},
                    "reset": {"type": "boolean", "description": "Set true to clear crop and scan full frame."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.set_crop(
                crop_x=_opt_float_arg(args, "crop_x"),
                crop_y=_opt_float_arg(args, "crop_y"),
                crop_width=_opt_float_arg(args, "crop_width"),
                crop_height=_opt_float_arg(args, "crop_height"),
                reset=_bool_arg(args, "reset", False),
            ),
            idempotent=True,
        ),
        ToolSpec(
            name="vietsub_create_preview",
            description="Resolve and prepare a video preview for a URL or mobile share text; returns preview_id and metadata.",
            input_schema={
                "type": "object",
                "required": ["url"],
                "properties": {
                    "url": {"type": "string", "description": "Video URL or mobile share snippet."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.create_preview(url=_str_arg(args, "url")),
        ),
    )


def _editor_tools(active_backend: McpBackend) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="editor_get_capabilities",
            description="Inspect Auto Edit FFmpeg/FFprobe availability, hardware encoders, presets, fonts, animations, and TTS providers.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: active_backend.get_editor_capabilities(),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="editor_get_project",
            description="Inspect a completed VietSub project's Auto Edit options, crop box, last render status, and active task.",
            input_schema={
                "type": "object",
                "required": ["job_id"],
                "properties": {
                    "job_id": {"type": "string", "description": "Completed VietSub job identifier."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.get_editor_project(_str_arg(args, "job_id")),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="editor_update_options",
            description="Validate and save Auto Edit options (mask_mode, subtitle style/animation, reframe, encoder, audio/TTS, banner) for a project.",
            input_schema={
                "type": "object",
                "required": ["job_id", "options"],
                "properties": {
                    "job_id": {"type": "string", "description": "Completed VietSub job identifier."},
                    "options": {"type": "object", "description": "Partial or full Auto Edit options dictionary."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.update_editor_options(
                _str_arg(args, "job_id"),
                _opt_dict_arg(args, "options") or {},
            ),
            idempotent=True,
        ),
        ToolSpec(
            name="editor_start_task",
            description="Start an Auto Edit task ('render', 'tts', 'extract_audio', 'audio_preview', or 'asr') for a completed project.",
            input_schema={
                "type": "object",
                "required": ["job_id", "action"],
                "properties": {
                    "job_id": {"type": "string", "description": "Completed VietSub job identifier."},
                    "action": {"type": "string", "enum": list(EDITOR_ACTIONS)},
                    "options": {"type": "object", "description": "Optional Auto Edit option overrides for this run."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.start_editor_task(
                _str_arg(args, "job_id"),
                _str_arg(args, "action"),
                _opt_dict_arg(args, "options"),
            ),
        ),
        ToolSpec(
            name="editor_get_task",
            description="Get live progress, phase, percent, fps, warnings, and terminal status of an Auto Edit task by task_id.",
            input_schema={
                "type": "object",
                "required": ["task_id"],
                "properties": {
                    "task_id": {"type": "string", "description": "Auto Edit task identifier."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.get_editor_task(_str_arg(args, "task_id")),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="editor_cancel_task",
            description="Cancel a queued or running Auto Edit task by task_id.",
            input_schema={
                "type": "object",
                "required": ["task_id"],
                "properties": {
                    "task_id": {"type": "string", "description": "Auto Edit task identifier."},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.cancel_editor_task(_str_arg(args, "task_id")),
            destructive=True,
        ),
        ToolSpec(
            name="editor_get_srt",
            description="Read paginated Vietnamese subtitle cues (and paired raw cues if present) for a completed project.",
            input_schema={
                "type": "object",
                "required": ["job_id"],
                "properties": {
                    "job_id": {"type": "string", "description": "Completed VietSub job identifier."},
                    "offset": {"type": "integer", "minimum": 0},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 1000},
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.get_editor_srt(
                _str_arg(args, "job_id"),
                offset=_int_arg(args, "offset", 0),
                limit=_int_arg(args, "limit", 200),
            ),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="editor_update_srt",
            description="Atomically save updated Vietnamese subtitle cues for a project (creates a .bak backup and marks rendered assets stale).",
            input_schema={
                "type": "object",
                "required": ["job_id", "cues"],
                "properties": {
                    "job_id": {"type": "string", "description": "Completed VietSub job identifier."},
                    "cues": {
                        "type": "array",
                        "description": "Full list of subtitle cue objects ({index, start_ms, end_ms, text} or {start, end, text}).",
                    },
                },
                "additionalProperties": False,
            },
            handler=lambda args: active_backend.update_editor_srt(
                _str_arg(args, "job_id"),
                _cues_arg(args, "cues"),
            ),
        ),
    )


def _attach_v4_tools(
    server: McpServer,
    *,
    v4_runtime: V4McpRuntime | None,
    v4_registry: V4ServiceRegistry | None,
    v4_llm: LlmProvider | None,
    v4_checkpoint_dir: str | os.PathLike[str] | None,
) -> None:
    from vietsub.v4.qc_mcp.tools_v4 import register_v4_tools

    if v4_runtime is not None:
        register_v4_tools(
            server,
            v4_runtime.registry,
            llm_provider=v4_llm if v4_llm is not None else v4_runtime.llm_provider,
            visual_provider=v4_runtime.visual_provider,
            audio_provider=v4_runtime.audio_provider,
            qc_analyzer=v4_runtime.qc_analyzer,
            qc_fixer=v4_runtime.qc_fixer,
            continuity_service=v4_runtime.continuity_service,
            checkpoint_store=v4_runtime.checkpoint_store,
            batch_orchestrator=v4_runtime.batch_orchestrator,
            verify_tts_files=True,
        )
        return
    if v4_registry is not None:
        register_v4_tools(
            server,
            v4_registry,
            llm_provider=v4_llm,
            checkpoint_dir=v4_checkpoint_dir,
            verify_tts_files=True,
        )


def create_server(
    backend: McpBackend | None = None,
    *,
    version: str = "4.0.0",
    v4_runtime: V4McpRuntime | None = None,
    v4_registry: V4ServiceRegistry | None = None,
    v4_llm: LlmProvider | None = None,
    v4_checkpoint_dir: str | os.PathLike[str] | None = None,
    include_v4: bool = False,
) -> McpServer:
    """Build an ``McpServer`` populated with all VietSub Studio tools and resources."""
    active_backend: McpBackend = backend if backend is not None else DirectBackend()
    server = McpServer(name="vietsub-studio", version=version, instructions=SERVER_INSTRUCTIONS)

    for tool in (*_vietsub_tools(active_backend), *_editor_tools(active_backend)):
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
        ResourceSpec(
            uri="vietsub://editor/capabilities",
            name="Auto Edit Capabilities",
            description="Available FFmpeg encoders, subtitle presets, fonts, animations, and TTS providers.",
            reader=active_backend.get_editor_capabilities,
        ),
    )

    for resource in resources:
        server.register_resource(resource)

    resolved_runtime = v4_runtime
    if resolved_runtime is None and v4_registry is None and include_v4:
        config_dir = os.environ.get("VIETSUB_STUDIO_CONFIG_DIR", "").strip()
        if not config_dir:
            appdata = os.environ.get("APPDATA", "").strip()
            config_dir = os.path.join(appdata, "VietSub Studio") if appdata else os.path.join(os.path.expanduser("~"), ".vietsub-studio")
        from vietsub.v4.runtime import create_v4_live_runtime

        resolved_runtime = create_v4_live_runtime(config_dir, llm_provider=v4_llm).mcp_runtime

    if resolved_runtime is not None or v4_registry is not None:
        _attach_v4_tools(
            server,
            v4_runtime=resolved_runtime,
            v4_registry=v4_registry,
            v4_llm=v4_llm,
            v4_checkpoint_dir=v4_checkpoint_dir,
        )

    return server
