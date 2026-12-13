"""Architecture-aligned v4 CRUD MCP tools & resources (``docs/V4_ARCHITECTURE.md`` §5.4)."""
from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, Protocol, cast

from vietsub.core.mcp import ResourceSpec, ToolError, ToolSpec
from vietsub.v4.contracts.project import (
    AudioConfig,
    CueV4,
    ProjectV4,
    SubtitleStylePreset,
    blur_zones_from_list,
    ocr_zones_from_list,
    voice_cast_from_dict,
)
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.contracts.style_preset import StylePresetFileV4
from vietsub.v4.mocks.providers import V4ServiceRegistry
from vietsub.v4.qc_mcp.auto_fixer import QcAutoFixer
from vietsub.v4.qc_mcp.batch_orchestrator import BatchRenderOrchestrator
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService
from vietsub.v4.qc_mcp.providers import now_iso
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine
from vietsub.v4.qc_mcp.storage import project_summary


class _McpRuntimeView(Protocol):
    registry: V4ServiceRegistry
    qc_analyzer: QcGuardEngine
    qc_fixer: QcAutoFixer
    continuity_service: ContinuityMemoryService
    batch_orchestrator: BatchRenderOrchestrator


def _str_arg(args: Mapping[str, Any], key: str, default: str = "") -> str:
    val = args.get(key)
    return val if isinstance(val, str) else default


def _require_project(runtime: _McpRuntimeView, project_id: str) -> ProjectV4:
    project = runtime.registry.projects.get(project_id)
    if project is None:
        raise ToolError(f"Project {project_id!r} not found.")
    return project


def _require_series(runtime: _McpRuntimeView, profile_id: str) -> SeriesProfileV4:
    profile = runtime.registry.series_profiles.get(profile_id)
    if profile is None:
        raise ToolError(f"Series profile {profile_id!r} not found.")
    return profile


def _project_crud_tools(runtime: _McpRuntimeView) -> tuple[ToolSpec, ...]:
    def update_cues(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        raw_cues = args.get("cues")
        if not isinstance(raw_cues, list):
            raise ToolError("'cues' must be a list of CueV4 objects.")
        project.cues = [
            CueV4.from_dict(item, f"cues[{idx}]")
            for idx, item in enumerate(cast("list[object]", raw_cues))
        ]
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="cues")
        return {"project_id": saved.project_id, "cue_count": len(saved.cues), "cues": [c.to_dict() for c in saved.cues]}

    def set_zones(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        if "ocr_zones" in args and args["ocr_zones"] is not None:
            project.ocr_zones = ocr_zones_from_list(args["ocr_zones"], "ocr_zones")
        if "blur_zones" in args and args["blur_zones"] is not None:
            project.blur_zones = blur_zones_from_list(args["blur_zones"], "blur_zones")
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="zones")
        return {
            "project_id": saved.project_id,
            "ocr_zones": [z.to_dict() for z in saved.ocr_zones],
            "blur_zones": [z.to_dict() for z in saved.blur_zones],
        }

    def set_voice_cast(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        if "voice_cast" in args and args["voice_cast"] is not None:
            project.voice_cast = voice_cast_from_dict(args["voice_cast"], "voice_cast")
        if "audio_config" in args and args["audio_config"] is not None:
            project.audio_config = AudioConfig.from_dict(args["audio_config"], "audio_config")
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="audio")
        return {
            "project_id": saved.project_id,
            "voice_cast": {k: v.to_dict() for k, v in saved.voice_cast.items()},
            "audio_config": saved.audio_config.to_dict(),
        }

    def render_start(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        output_path = _str_arg(args, "output_path") or f"{project.project_id}.v4.mp4"
        state = runtime.registry.renderer.render_video(project, output_path)
        project.render_state = state
        project.updated_at = now_iso()
        runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish(
            "v4.render.completed",
            project.project_id,
            stage="render",
            progress_pct=100.0,
            payload=state.to_dict(),
        )
        return {"project_id": project.project_id, "render_state": state.to_dict()}

    return (
        ToolSpec(
            name="v4_project_list",
            description="List all v4 projects (tabs) with QC and render summaries.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: {
                "projects": [project_summary(p) for p in runtime.registry.projects.list_all()],
                "total": len(runtime.registry.projects.list_all()),
            },
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_project_get",
            description="Retrieve the full ProjectV4 document for one project_id.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {"project_id": {"type": "string"}},
                "additionalProperties": False,
            },
            handler=lambda args: {"project": _require_project(runtime, _str_arg(args, "project_id")).to_dict()},
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_project_update_cues",
            description="Replace validated CueV4 list on a v4 project.",
            input_schema={
                "type": "object",
                "required": ["project_id", "cues"],
                "properties": {"project_id": {"type": "string"}, "cues": {"type": "array"}},
                "additionalProperties": False,
            },
            handler=update_cues,
        ),
        ToolSpec(
            name="v4_project_set_zones",
            description="Update OCR and/or blur zones on a v4 project.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "ocr_zones": {"type": "array"},
                    "blur_zones": {"type": "array"},
                },
                "additionalProperties": False,
            },
            handler=set_zones,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_project_set_voice_cast",
            description="Update voice_cast and/or audio_config on a v4 project.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "voice_cast": {"type": "object"},
                    "audio_config": {"type": "object"},
                },
                "additionalProperties": False,
            },
            handler=set_voice_cast,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_render_start",
            description="Render one v4 project through the configured ISubtitleRendererV4.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "output_path": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=render_start,
        ),
    )


def _series_and_style_crud_tools(runtime: _McpRuntimeView) -> tuple[ToolSpec, ...]:
    def series_upsert(args: Mapping[str, Any]) -> dict[str, Any]:
        raw: object = args.get("series_profile")
        if not isinstance(raw, Mapping):
            raise ToolError("'series_profile' must be a JSON object.")
        profile = SeriesProfileV4.from_dict(cast("Mapping[str, Any]", raw))
        profile.updated_at = now_iso()
        saved = runtime.registry.series_profiles.save(profile)
        return {"series_profile": saved.to_dict()}

    def series_apply(args: Mapping[str, Any]) -> dict[str, Any]:
        profile = _require_series(runtime, _str_arg(args, "profile_id"))
        project = _require_project(runtime, _str_arg(args, "project_id"))
        project.series_profile_id = profile.profile_id
        project.ocr_zones = copy.deepcopy(profile.ocr_zones)
        project.blur_zones = copy.deepcopy(profile.blur_zones)
        project.subtitle_style_preset = copy.deepcopy(profile.subtitle_style_preset)
        project.voice_cast = copy.deepcopy(profile.voice_cast)
        project.audio_config = copy.deepcopy(profile.audio_config)
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="series_apply")
        return {"project": saved.to_dict()}

    def series_sync(args: Mapping[str, Any]) -> dict[str, Any]:
        profile = _require_series(runtime, _str_arg(args, "profile_id"))
        project = _require_project(runtime, _str_arg(args, "project_id"))
        updated = runtime.continuity_service.update_memory_from_episode(profile, project)
        saved = runtime.registry.series_profiles.save(updated)
        return {
            "series_profile": saved.to_dict(),
            "translation_context": runtime.continuity_service.build_translation_context(saved),
        }

    def style_import(args: Mapping[str, Any]) -> dict[str, Any]:
        raw: object = args.get("style_preset")
        if not isinstance(raw, Mapping):
            raise ToolError("'style_preset' must be a JSON object.")
        preset = StylePresetFileV4.from_dict(cast("Mapping[str, Any]", raw))
        saved = runtime.registry.style_presets.save(preset)
        return {"style_preset": saved.to_dict()}

    def qc_analyze(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        profile = runtime.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        report = runtime.qc_analyzer.analyze(project, series_profile=profile)
        project.qc_report = report
        project.updated_at = now_iso()
        runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish("v4.qc.completed", project.project_id, stage="qc", progress_pct=100.0)
        return {"project_id": project.project_id, "qc_report": report.to_dict()}

    def qc_autofix(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        profile = runtime.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        raw_ids = args.get("issue_ids")
        issue_ids = (
            [str(i) for i in cast("list[object]", raw_ids)]
            if isinstance(raw_ids, list)
            else None
        )
        fix_report = runtime.qc_fixer.auto_fix_qc(project, series_profile=profile, issue_ids=issue_ids)
        runtime.registry.projects.save(fix_report.project)
        runtime.registry.event_bus.publish("v4.qc.completed", project.project_id, stage="autofix", progress_pct=100.0)
        return {
            **fix_report.to_dict(),
            "project": fix_report.project.to_dict(),
        }

    def style_export(args: Mapping[str, Any]) -> dict[str, Any]:
        preset_id = _str_arg(args, "preset_id")
        preset = runtime.registry.style_presets.get(preset_id)
        if preset is None:
            raise ToolError(f"Style preset {preset_id!r} not found.")
        return preset.to_dict()

    def style_list(_args: Mapping[str, Any]) -> dict[str, Any]:
        items = [p.to_dict() for p in runtime.registry.style_presets.list_all()]
        return {"style_presets": items, "total": len(items)}

    def project_set_style(args: Mapping[str, Any]) -> dict[str, Any]:
        project = _require_project(runtime, _str_arg(args, "project_id"))
        raw: object = args.get("subtitle_style_preset")
        if not isinstance(raw, Mapping):
            raise ToolError("'subtitle_style_preset' must be a JSON object.")
        project.subtitle_style_preset = SubtitleStylePreset.from_dict(cast("Mapping[str, Any]", raw))
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        return {"project_id": saved.project_id, "subtitle_style_preset": saved.subtitle_style_preset.to_dict()}

    _ = project_set_style
    return (
        ToolSpec(
            name="v4_qc_analyze",
            description="Run Pre-Publish QC Guard analysis on one v4 project.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {"project_id": {"type": "string"}},
                "additionalProperties": False,
            },
            handler=qc_analyze,
        ),
        ToolSpec(
            name="v4_qc_autofix",
            description="Apply Self-Healing QC auto-fix on one v4 project.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "issue_ids": {"type": "array"},
                },
                "additionalProperties": False,
            },
            handler=qc_autofix,
        ),
        ToolSpec(
            name="v4_series_list",
            description="List all saved SeriesProfileV4 records.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda _args: {
                "series_profiles": [p.to_dict() for p in runtime.registry.series_profiles.list_all()],
                "total": len(runtime.registry.series_profiles.list_all()),
            },
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_series_get",
            description="Get one SeriesProfileV4 by profile_id.",
            input_schema={
                "type": "object",
                "required": ["profile_id"],
                "properties": {"profile_id": {"type": "string"}},
                "additionalProperties": False,
            },
            handler=lambda args: {"series_profile": _require_series(runtime, _str_arg(args, "profile_id")).to_dict()},
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_series_upsert",
            description="Create or update a validated SeriesProfileV4.",
            input_schema={
                "type": "object",
                "required": ["series_profile"],
                "properties": {"series_profile": {"type": "object"}},
                "additionalProperties": False,
            },
            handler=series_upsert,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_series_apply",
            description="Apply a SeriesProfileV4's zones, style, voice cast, and audio defaults to a project.",
            input_schema={
                "type": "object",
                "required": ["profile_id", "project_id"],
                "properties": {
                    "profile_id": {"type": "string"},
                    "project_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=series_apply,
        ),
        ToolSpec(
            name="v4_series_sync_continuity",
            description="Extract and merge characters, pronoun matrix, and rolling episode summary into a SeriesProfileV4.",
            input_schema={
                "type": "object",
                "required": ["profile_id", "project_id"],
                "properties": {
                    "profile_id": {"type": "string"},
                    "project_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=series_sync,
        ),
        ToolSpec(
            name="v4_style_list",
            description="List all saved shareable v4 style presets.",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            handler=style_list,
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_style_export",
            description="Export one StylePresetFileV4 document by preset_id.",
            input_schema={
                "type": "object",
                "required": ["preset_id"],
                "properties": {"preset_id": {"type": "string"}},
                "additionalProperties": False,
            },
            handler=style_export,
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_style_import",
            description="Validate and save an imported StylePresetFileV4 document.",
            input_schema={
                "type": "object",
                "required": ["style_preset"],
                "properties": {"style_preset": {"type": "object"}},
                "additionalProperties": False,
            },
            handler=style_import,
            idempotent=True,
        ),
    )


def build_crud_tools(runtime: _McpRuntimeView) -> tuple[ToolSpec, ...]:
    """Return all 16 architecture §5.4 v4 CRUD MCP tools."""
    return (*_project_crud_tools(runtime), *_series_and_style_crud_tools(runtime))


def build_v4_resources(runtime: _McpRuntimeView) -> tuple[ResourceSpec, ...]:
    """Return all read-only ``vietsub://v4/*`` MCP resources."""
    return (
        ResourceSpec(
            uri="vietsub://v4/projects",
            name="VietSub v4 Projects",
            description="Summary snapshot of all v4 projects / open tabs.",
            reader=lambda: {
                "projects": [project_summary(p) for p in runtime.registry.projects.list_all()],
            },
        ),
        ResourceSpec(
            uri="vietsub://v4/series-profiles",
            name="VietSub v4 Series Profiles",
            description="All saved SeriesProfileV4 records including glossaries and continuity memory.",
            reader=lambda: {
                "series_profiles": [p.to_dict() for p in runtime.registry.series_profiles.list_all()],
            },
        ),
        ResourceSpec(
            uri="vietsub://v4/style-presets",
            name="VietSub v4 Style Presets",
            description="All saved portable StylePresetFileV4 subtitle presets.",
            reader=lambda: {
                "style_presets": [p.to_dict() for p in runtime.registry.style_presets.list_all()],
            },
        ),
        ResourceSpec(
            uri="vietsub://v4/batch-jobs",
            name="VietSub v4 Batch Jobs",
            description="Current and historical crash-resilient v4 batch render job checkpoints.",
            reader=lambda: {
                "jobs": runtime.batch_orchestrator.list_jobs(),
            },
        ),
    )


__all__ = [
    "build_crud_tools",
    "build_v4_resources",
]
