"""MCP Server v4 Tool & Resource Registry (namespace ``v4_*``, JSON-RPC 2.0).

Exports ``register_v4_tools(server, registry, ...)`` which registers all v4 autopilot
and CRUD tools plus ``vietsub://v4/*`` resources onto a ``vietsub.core.mcp.McpServer``
using dependency-injected real or mock providers from ``V4ServiceRegistry``.
"""
from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from vietsub.core.mcp import McpServer, ToolError, ToolSpec
from vietsub.v4.contracts.events import InMemoryEventBus
from vietsub.v4.contracts.project import ProjectV4
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.mocks.providers import V4ServiceRegistry, create_mock_registry
from vietsub.v4.qc_mcp._tools_crud import build_crud_tools, build_v4_resources
from vietsub.v4.qc_mcp.auto_fixer import QcAutoFixer
from vietsub.v4.qc_mcp.batch_orchestrator import BatchRenderOrchestrator, StageHook
from vietsub.v4.qc_mcp.casting import cast_project_voices
from vietsub.v4.qc_mcp.continuity import ContinuityMemoryService
from vietsub.v4.qc_mcp.providers import (
    AudioProvider,
    LlmProvider,
    RegistryAudioProvider,
    RegistryVisualProvider,
    VisualProvider,
    now_iso,
)
from vietsub.v4.qc_mcp.qc_guard import QcGuardEngine
from vietsub.v4.qc_mcp.srt_reviewer import ReviewMode, review_project_srt
from vietsub.v4.qc_mcp.storage import (
    BatchCheckpointStore,
    SeriesProfileStore,
    StylePresetStore,
    V4ProjectStore,
    series_profile_summary,
)

V4_SERVER_INSTRUCTIONS = (
    "VietSub Studio v4.0 MCP server. Use v4_manage_series_profile, v4_review_srt, "
    "v4_cast_voices, v4_qc_inspect, v4_auto_fix_qc, v4_batch_render, v4_get_job_status, "
    "and v4_cancel_job (plus v4_project_*/v4_series_*/v4_style_* tools and vietsub://v4/* "
    "resources) to run autonomous multi-episode production pipelines."
)


@dataclass
class V4McpRuntime:
    """Wired runtime services backing all v4 MCP tools and optional HTTP routes."""

    registry: V4ServiceRegistry
    visual_provider: VisualProvider
    audio_provider: AudioProvider
    llm_provider: LlmProvider | None
    qc_analyzer: QcGuardEngine
    qc_fixer: QcAutoFixer
    continuity_service: ContinuityMemoryService
    checkpoint_store: BatchCheckpointStore
    batch_orchestrator: BatchRenderOrchestrator


def _str_arg(args: Mapping[str, Any], key: str, default: str = "") -> str:
    val = args.get(key)
    return val if isinstance(val, str) else default


def _opt_str_arg(args: Mapping[str, Any], key: str) -> str | None:
    val = args.get(key)
    return val if isinstance(val, str) and val.strip() else None


def _bool_arg(args: Mapping[str, Any], key: str, default: bool = False) -> bool:
    val = args.get(key)
    return val if type(val) is bool else default


def _opt_bool_arg(args: Mapping[str, Any], key: str) -> bool | None:
    val = args.get(key)
    return val if type(val) is bool else None


def _int_arg(args: Mapping[str, Any], key: str, default: int) -> int:
    val = args.get(key)
    return val if type(val) is int else default


def _str_list_arg(args: Mapping[str, Any], key: str) -> list[str] | None:
    raw = args.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ToolError(f"Argument {key!r} must be a list of strings.")
    result: list[str] = []
    for item in cast("list[object]", raw):
        if not isinstance(item, str) or not item.strip():
            raise ToolError(f"Every item in {key!r} must be a non-empty string.")
        result.append(item)
    return result


def _dict_list_arg(args: Mapping[str, Any], key: str) -> list[dict[str, Any]] | None:
    raw = args.get(key)
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ToolError(f"Argument {key!r} must be a list of objects.")
    items: list[dict[str, Any]] = []
    for item in cast("list[object]", raw):
        if not isinstance(item, dict):
            raise ToolError(f"Every item in {key!r} must be an object.")
        items.append(cast("dict[str, Any]", item))
    return items


def _resolve_series(runtime: V4McpRuntime, project: ProjectV4, explicit_id: str | None) -> SeriesProfileV4 | None:
    profile_id = explicit_id or project.series_profile_id
    if not profile_id:
        return None
    profile = runtime.registry.series_profiles.get(profile_id)
    if profile is None and explicit_id is not None:
        raise ToolError(f"Series profile {explicit_id!r} not found.")
    return profile


def _handle_manage_series_profile(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    action = _str_arg(args, "action")
    include_context = _bool_arg(args, "include_context", False)
    max_tokens = _int_arg(args, "max_tokens", 1500)

    if action == "list":
        profiles = runtime.registry.series_profiles.list_all()
        return {
            "action": action,
            "total": len(profiles),
            "series_profiles": [series_profile_summary(item) for item in profiles],
        }

    if action == "get":
        profile_id = _str_arg(args, "profile_id")
        if not profile_id:
            raise ToolError("profile_id is required for action='get'.")
        profile = runtime.registry.series_profiles.get(profile_id)
        if profile is None:
            raise ToolError(f"Series profile {profile_id!r} not found.")
        payload: dict[str, Any] = {"action": action, "series_profile": profile.to_dict()}
        if include_context:
            payload["translation_context"] = runtime.continuity_service.build_translation_context(
                profile, max_tokens=max_tokens
            )
        return payload

    if action in ("create", "update"):
        raw = args.get("profile")
        if not isinstance(raw, Mapping):
            raise ToolError(f"'profile' object is required for action={action!r}.")
        data = dict(cast("Mapping[str, Any]", raw))
        explicit_id = _opt_str_arg(args, "profile_id")
        if explicit_id:
            data["profile_id"] = explicit_id
        profile = SeriesProfileV4.from_dict(data)
        exists = runtime.registry.series_profiles.get(profile.profile_id) is not None
        if action == "create" and exists:
            raise ToolError(f"Series profile {profile.profile_id!r} already exists.")
        if action == "update" and not exists:
            raise ToolError(f"Series profile {profile.profile_id!r} not found.")
        profile.updated_at = now_iso()
        saved = runtime.registry.series_profiles.save(profile)
        return {"action": action, "series_profile": saved.to_dict()}

    if action == "delete":
        profile_id = _str_arg(args, "profile_id")
        if not profile_id:
            raise ToolError("profile_id is required for action='delete'.")
        if not runtime.registry.series_profiles.delete(profile_id):
            raise ToolError(f"Series profile {profile_id!r} not found.")
        return {"action": action, "deleted": True, "profile_id": profile_id}

    if action == "extract_continuity":
        profile_id = _str_arg(args, "profile_id")
        project_id = _str_arg(args, "project_id")
        if not profile_id or not project_id:
            raise ToolError("profile_id and project_id are required for action='extract_continuity'.")
        profile = runtime.registry.series_profiles.get(profile_id)
        if profile is None:
            raise ToolError(f"Series profile {profile_id!r} not found.")
        project = runtime.registry.projects.get(project_id)
        if project is None:
            raise ToolError(f"Project {project_id!r} not found.")
        updated = runtime.continuity_service.update_memory_from_episode(profile, project)
        saved = runtime.registry.series_profiles.save(updated)
        return {
            "action": action,
            "series_profile": saved.to_dict(),
            "translation_context": runtime.continuity_service.build_translation_context(
                saved, max_tokens=max_tokens
            ),
        }

    raise ToolError(f"Unsupported action: {action!r}.")


def _handle_review_srt(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    project_id = _str_arg(args, "project_id")
    project = runtime.registry.projects.get(project_id)
    if project is None:
        raise ToolError(f"Project {project_id!r} not found.")
    raw_mode = _str_arg(args, "mode", "report_only")
    mode: ReviewMode = "apply_fixes" if raw_mode == "apply_fixes" else "report_only"
    profile = _resolve_series(runtime, project, _opt_str_arg(args, "series_profile_id"))
    raw_pronouns = args.get("pronoun_map")
    pronoun_map: dict[str, str] | None = None
    if isinstance(raw_pronouns, Mapping):
        pronoun_map = {
            str(k): str(v)
            for k, v in cast("Mapping[object, object]", raw_pronouns).items()
            if isinstance(k, str) and isinstance(v, str)
        }
    updated, report = review_project_srt(
        project,
        mode=mode,
        series_profile=profile,
        qc_analyzer=runtime.qc_analyzer,
        visual_provider=runtime.visual_provider,
        capitalize_start=_bool_arg(args, "capitalize_start", True),
        fix_spacing=_bool_arg(args, "fix_spacing", True),
        normalize_cjk=_bool_arg(args, "normalize_cjk_punctuation", True),
        apply_glossary=_bool_arg(args, "apply_glossary", True),
        pronoun_map=pronoun_map,
    )
    if mode == "apply_fixes" and report["applied"]:
        runtime.registry.projects.save(updated)
        runtime.registry.event_bus.publish(
            "v4.project.updated",
            updated.project_id,
            stage="review_srt",
            message=f"Applied {report['change_count']} SRT review fix(es)",
        )
    return report


def _handle_cast_voices(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    project_id = _str_arg(args, "project_id")
    project = runtime.registry.projects.get(project_id)
    if project is None:
        raise ToolError(f"Project {project_id!r} not found.")
    profile = _resolve_series(runtime, project, _opt_str_arg(args, "series_profile_id"))
    raw_overrides = args.get("overrides")
    overrides = cast("Mapping[str, Any]", raw_overrides) if isinstance(raw_overrides, Mapping) else None
    updated, summary = cast_project_voices(
        project,
        audio_provider=runtime.audio_provider,
        llm_provider=runtime.llm_provider,
        series_profile=profile,
        run_diarization=_bool_arg(args, "run_diarization", True),
        use_llm_casting=_bool_arg(args, "use_llm_casting", True),
        overrides=overrides,
        available_voices=_dict_list_arg(args, "available_voices"),
    )
    runtime.registry.projects.save(updated)
    runtime.registry.event_bus.publish(
        "v4.project.updated",
        updated.project_id,
        stage="cast_voices",
        message=f"Cast {len(updated.voice_cast)} speaker voice(s)",
    )
    return summary


def _handle_qc_inspect(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    project_id = _opt_str_arg(args, "project_id")
    all_tabs = _bool_arg(args, "all_tabs", project_id is None)
    explicit_series = _opt_str_arg(args, "series_profile_id")
    media_path = _opt_str_arg(args, "media_path")
    verify_tts = _opt_bool_arg(args, "verify_tts_files")

    if project_id and not all_tabs:
        project = runtime.registry.projects.get(project_id)
        if project is None:
            raise ToolError(f"Project {project_id!r} not found.")
        profile = _resolve_series(runtime, project, explicit_series)
        report = runtime.qc_analyzer.analyze(
            project,
            series_profile=profile,
            media_path=media_path,
            verify_tts_files=verify_tts,
        )
        project.qc_report = report
        project.updated_at = now_iso()
        runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish(
            "v4.qc.completed",
            project.project_id,
            stage="qc",
            progress_pct=100.0,
            payload=report.to_dict(),
        )
        return {
            "project_id": project.project_id,
            "score": report.score,
            "passed": report.passed,
            "qc_report": report.to_dict(),
        }

    projects = runtime.registry.projects.list_all()
    results: list[dict[str, Any]] = []
    for project in projects:
        profile = _resolve_series(runtime, project, explicit_series)
        report = runtime.qc_analyzer.analyze(project, series_profile=profile, verify_tts_files=verify_tts)
        project.qc_report = report
        project.updated_at = now_iso()
        runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish(
            "v4.qc.completed",
            project.project_id,
            stage="qc",
            progress_pct=100.0,
            payload=report.to_dict(),
        )
        results.append({
            "project_id": project.project_id,
            "project_name": project.project_name,
            "score": report.score,
            "passed": report.passed,
            "issue_count": len(report.issues),
            "qc_report": report.to_dict(),
        })
    passed_count = sum(1 for item in results if item["passed"])
    avg_score = round(sum(float(item["score"]) for item in results) / len(results), 2) if results else 100.0
    return {
        "inspected_count": len(results),
        "passed_count": passed_count,
        "failed_count": len(results) - passed_count,
        "average_score": avg_score,
        "reports": results,
    }


def _handle_auto_fix_qc(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    project_id = _str_arg(args, "project_id")
    project = runtime.registry.projects.get(project_id)
    if project is None:
        raise ToolError(f"Project {project_id!r} not found.")
    profile = _resolve_series(runtime, project, _opt_str_arg(args, "series_profile_id"))
    fix_report = runtime.qc_fixer.auto_fix_qc(
        project,
        series_profile=profile,
        max_rounds=_int_arg(args, "max_rounds", 2),
        issue_ids=_str_list_arg(args, "issue_ids"),
        media_path=_opt_str_arg(args, "media_path"),
        verify_tts_files=_opt_bool_arg(args, "verify_tts_files"),
    )
    runtime.registry.projects.save(fix_report.project)
    runtime.registry.event_bus.publish(
        "v4.qc.completed",
        project.project_id,
        stage="autofix",
        progress_pct=100.0,
        message=f"QC score {fix_report.before_score:.1f} -> {fix_report.after_score:.1f}",
        payload=fix_report.after_report.to_dict(),
    )
    return fix_report.to_dict()


def _handle_batch_render(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    return runtime.batch_orchestrator.start_batch(
        tab_ids=_str_list_arg(args, "tab_ids"),
        folder_path=_opt_str_arg(args, "folder_path"),
        series_profile_id=_opt_str_arg(args, "series_profile_id"),
        output_dir=_opt_str_arg(args, "output_dir"),
        resume_job_id=_opt_str_arg(args, "resume_job_id"),
        auto_fix_qc=_bool_arg(args, "auto_fix_qc", True),
        max_qc_rounds=_int_arg(args, "max_qc_rounds", 2),
        update_continuity=_bool_arg(args, "update_continuity", True),
        run_async=True,
    )


def _handle_get_job_status(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    job_id = _opt_str_arg(args, "job_id")
    if job_id:
        return runtime.batch_orchestrator.get_job_status(job_id)
    jobs = runtime.batch_orchestrator.list_jobs()
    return {"jobs": jobs, "total": len(jobs)}


def _handle_cancel_job(runtime: V4McpRuntime, args: Mapping[str, Any]) -> dict[str, Any]:
    job_id = _str_arg(args, "job_id")
    if not job_id:
        raise ToolError("job_id is required.")
    return runtime.batch_orchestrator.cancel_job(job_id)


def _build_autopilot_tools(runtime: V4McpRuntime) -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="v4_manage_series_profile",
            description=(
                "Manage SeriesProfileV4 records and cross-episode continuity memory "
                "(action: list | get | create | update | delete | extract_continuity)."
            ),
            input_schema={
                "type": "object",
                "required": ["action"],
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["list", "get", "create", "update", "delete", "extract_continuity"],
                    },
                    "profile_id": {"type": "string"},
                    "profile": {"type": "object"},
                    "project_id": {"type": "string"},
                    "include_context": {"type": "boolean"},
                    "max_tokens": {"type": "integer", "minimum": 50, "maximum": 8000},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_manage_series_profile(runtime, args),
        ),
        ToolSpec(
            name="v4_review_srt",
            description="Inspect or fix SRT subtitles on a v4 project (mode: 'report_only' | 'apply_fixes').",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "mode": {"type": "string", "enum": ["report_only", "apply_fixes"]},
                    "series_profile_id": {"type": "string"},
                    "capitalize_start": {"type": "boolean"},
                    "fix_spacing": {"type": "boolean"},
                    "normalize_cjk_punctuation": {"type": "boolean"},
                    "apply_glossary": {"type": "boolean"},
                    "pronoun_map": {"type": "object"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_review_srt(runtime, args),
        ),
        ToolSpec(
            name="v4_cast_voices",
            description=(
                "Diarize speakers, inherit voice cast from series_profile_id, cast unassigned speakers "
                "via LLM/fallback, and apply manual overrides."
            ),
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "run_diarization": {"type": "boolean"},
                    "series_profile_id": {"type": "string"},
                    "overrides": {"type": "object"},
                    "available_voices": {"type": "array"},
                    "use_llm_casting": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_cast_voices(runtime, args),
        ),
        ToolSpec(
            name="v4_qc_inspect",
            description="Run Pre-Publish QC Guard on one project_id or across all open tabs.",
            input_schema={
                "type": "object",
                "properties": {
                    "project_id": {"type": "string"},
                    "all_tabs": {"type": "boolean"},
                    "series_profile_id": {"type": "string"},
                    "media_path": {"type": "string"},
                    "verify_tts_files": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_qc_inspect(runtime, args),
        ),
        ToolSpec(
            name="v4_auto_fix_qc",
            description="Run Self-Healing QC Auto-Fix loop (up to max_rounds) and return detailed before/after diff.",
            input_schema={
                "type": "object",
                "required": ["project_id"],
                "properties": {
                    "project_id": {"type": "string"},
                    "max_rounds": {"type": "integer", "minimum": 1, "maximum": 5},
                    "issue_ids": {"type": "array"},
                    "series_profile_id": {"type": "string"},
                    "media_path": {"type": "string"},
                    "verify_tts_files": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_auto_fix_qc(runtime, args),
        ),
        ToolSpec(
            name="v4_batch_render",
            description=(
                "Start or resume a non-blocking, crash-resilient batch render job from tab_ids, "
                "folder_path + series_profile_id, or resume_job_id; returns job_id immediately."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "tab_ids": {"type": "array"},
                    "folder_path": {"type": "string"},
                    "series_profile_id": {"type": "string"},
                    "output_dir": {"type": "string"},
                    "resume_job_id": {"type": "string"},
                    "auto_fix_qc": {"type": "boolean"},
                    "max_qc_rounds": {"type": "integer", "minimum": 1, "maximum": 5},
                    "update_continuity": {"type": "boolean"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_batch_render(runtime, args),
        ),
        ToolSpec(
            name="v4_get_job_status",
            description="Get live/checkpointed progress for one batch job_id or list all batch jobs.",
            input_schema={
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_get_job_status(runtime, args),
            read_only=True,
            idempotent=True,
        ),
        ToolSpec(
            name="v4_cancel_job",
            description="Cancel a queued or running v4 batch render job by job_id.",
            input_schema={
                "type": "object",
                "required": ["job_id"],
                "properties": {
                    "job_id": {"type": "string"},
                },
                "additionalProperties": False,
            },
            handler=lambda args: _handle_cancel_job(runtime, args),
            destructive=True,
        ),
    )


def _resolve_checkpoint_store(
    registry: V4ServiceRegistry,
    checkpoint_dir: str | os.PathLike[str] | None,
) -> BatchCheckpointStore:
    if checkpoint_dir is not None:
        return BatchCheckpointStore(checkpoint_dir)
    if isinstance(registry.projects, V4ProjectStore):
        return BatchCheckpointStore(registry.projects.root_dir / "_checkpoints")
    return BatchCheckpointStore(Path(tempfile.gettempdir()) / "vietsub_v4_checkpoints")


def build_v4_runtime(
    registry: V4ServiceRegistry,
    *,
    llm_provider: LlmProvider | None = None,
    visual_provider: VisualProvider | None = None,
    audio_provider: AudioProvider | None = None,
    qc_analyzer: QcGuardEngine | None = None,
    qc_fixer: QcAutoFixer | None = None,
    continuity_service: ContinuityMemoryService | None = None,
    checkpoint_store: BatchCheckpointStore | None = None,
    checkpoint_dir: str | os.PathLike[str] | None = None,
    batch_orchestrator: BatchRenderOrchestrator | None = None,
    stage_hook: StageHook | None = None,
    verify_tts_files: bool = False,
) -> V4McpRuntime:
    """Assemble a ``V4McpRuntime`` using real Agent 4 engines + injected visual/audio/LLM providers."""
    visual = visual_provider if visual_provider is not None else RegistryVisualProvider.from_registry(registry)
    audio = audio_provider if audio_provider is not None else RegistryAudioProvider.from_registry(registry)
    analyzer = (
        qc_analyzer
        if qc_analyzer is not None
        else (
            registry.qc_analyzer
            if isinstance(registry.qc_analyzer, QcGuardEngine)
            else QcGuardEngine(verify_tts_files=verify_tts_files)
        )
    )
    continuity = (
        continuity_service
        if continuity_service is not None
        else (
            registry.continuity_manager
            if isinstance(registry.continuity_manager, ContinuityMemoryService)
            else ContinuityMemoryService(llm_provider=llm_provider)
        )
    )
    fixer = (
        qc_fixer
        if qc_fixer is not None
        else (
            registry.qc_fixer
            if isinstance(registry.qc_fixer, QcAutoFixer)
            else QcAutoFixer(
                analyzer=analyzer,
                llm_provider=llm_provider,
                audio_provider=audio,
                visual_provider=visual,
                continuity_service=continuity,
            )
        )
    )
    store = checkpoint_store if checkpoint_store is not None else _resolve_checkpoint_store(registry, checkpoint_dir)
    orchestrator = (
        batch_orchestrator
        if batch_orchestrator is not None
        else BatchRenderOrchestrator(
            projects=registry.projects,
            series_profiles=registry.series_profiles,
            event_bus=registry.event_bus,
            checkpoint_store=store,
            visual_provider=visual,
            audio_provider=audio,
            qc_analyzer=analyzer,
            qc_fixer=fixer,
            continuity_service=continuity,
            stage_hook=stage_hook,
        )
    )
    return V4McpRuntime(
        registry=registry,
        visual_provider=visual,
        audio_provider=audio,
        llm_provider=llm_provider,
        qc_analyzer=analyzer,
        qc_fixer=fixer,
        continuity_service=continuity,
        checkpoint_store=store,
        batch_orchestrator=orchestrator,
    )


def register_v4_tools(
    server: McpServer,
    registry: V4ServiceRegistry,
    *,
    llm_provider: LlmProvider | None = None,
    visual_provider: VisualProvider | None = None,
    audio_provider: AudioProvider | None = None,
    qc_analyzer: QcGuardEngine | None = None,
    qc_fixer: QcAutoFixer | None = None,
    continuity_service: ContinuityMemoryService | None = None,
    checkpoint_store: BatchCheckpointStore | None = None,
    checkpoint_dir: str | os.PathLike[str] | None = None,
    batch_orchestrator: BatchRenderOrchestrator | None = None,
    stage_hook: StageHook | None = None,
    verify_tts_files: bool = False,
) -> V4McpRuntime:
    """Register all ``v4_*`` MCP tools and ``vietsub://v4/*`` resources onto ``server``."""
    runtime = build_v4_runtime(
        registry,
        llm_provider=llm_provider,
        visual_provider=visual_provider,
        audio_provider=audio_provider,
        qc_analyzer=qc_analyzer,
        qc_fixer=qc_fixer,
        continuity_service=continuity_service,
        checkpoint_store=checkpoint_store,
        checkpoint_dir=checkpoint_dir,
        batch_orchestrator=batch_orchestrator,
        stage_hook=stage_hook,
        verify_tts_files=verify_tts_files,
    )
    for tool in (*_build_autopilot_tools(runtime), *build_crud_tools(runtime)):
        server.register_tool(tool)
    for resource in build_v4_resources(runtime):
        server.register_resource(resource)
    return runtime


def create_v4_qc_mcp_registry(
    data_root: str | os.PathLike[str],
    *,
    llm_provider: LlmProvider | None = None,
    base_registry: V4ServiceRegistry | None = None,
    verify_tts_files: bool = True,
) -> V4ServiceRegistry:
    """Build a ``V4ServiceRegistry`` wired with real atomic filesystem stores & Agent 4 engines."""
    root = Path(data_root)
    base = base_registry if base_registry is not None else create_mock_registry(seed_demo=False)
    analyzer = QcGuardEngine(verify_tts_files=verify_tts_files)
    continuity = ContinuityMemoryService(llm_provider=llm_provider)
    visual = RegistryVisualProvider.from_registry(base)
    audio = RegistryAudioProvider.from_registry(base)
    fixer = QcAutoFixer(
        analyzer=analyzer,
        llm_provider=llm_provider,
        audio_provider=audio,
        visual_provider=visual,
        continuity_service=continuity,
    )
    return V4ServiceRegistry(
        projects=V4ProjectStore(root / "projects"),
        series_profiles=SeriesProfileStore(root / "series_profiles"),
        style_presets=StylePresetStore(root / "style_presets"),
        event_bus=InMemoryEventBus(),
        ocr_engine=base.ocr_engine,
        mask_builder=base.mask_builder,
        line_breaker=base.line_breaker,
        renderer=base.renderer,
        diarizer=base.diarizer,
        vocal_isolator=base.vocal_isolator,
        tts_engine=base.tts_engine,
        audio_mixer=base.audio_mixer,
        qc_analyzer=analyzer,
        qc_fixer=fixer,
        continuity_manager=continuity,
    )


def create_v4_mcp_server(
    registry: V4ServiceRegistry | None = None,
    *,
    llm_provider: LlmProvider | None = None,
    checkpoint_dir: str | os.PathLike[str] | None = None,
    stage_hook: StageHook | None = None,
    verify_tts_files: bool = False,
    version: str = "4.0.0",
) -> tuple[McpServer, V4McpRuntime]:
    """Create a standalone JSON-RPC 2.0 ``McpServer`` loaded with all v4 tools and resources."""
    active_registry = registry if registry is not None else create_mock_registry(seed_demo=True)
    server = McpServer(name="vietsub-studio-v4", version=version, instructions=V4_SERVER_INSTRUCTIONS)
    runtime = register_v4_tools(
        server,
        active_registry,
        llm_provider=llm_provider,
        checkpoint_dir=checkpoint_dir,
        stage_hook=stage_hook,
        verify_tts_files=verify_tts_files,
    )
    return server, runtime


__all__ = [
    "V4_SERVER_INSTRUCTIONS",
    "V4McpRuntime",
    "build_v4_runtime",
    "create_v4_mcp_server",
    "create_v4_qc_mcp_registry",
    "register_v4_tools",
]
