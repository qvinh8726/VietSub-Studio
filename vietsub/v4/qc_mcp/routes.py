"""Flask Blueprint for VietSub Studio v4 QC, Series Profiles, Style Presets, and Batch Jobs.

Ready for Agent 5 to register onto ``app.py`` alongside visual/audio v4 blueprints; never
imported by v3 ``app.py`` during parallel development.
"""
from __future__ import annotations

import copy
from typing import Any, cast

from flask import Blueprint, jsonify, request

from vietsub.v4.contracts.common import ContractValidationError, require_mapping
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.contracts.style_preset import StylePresetFileV4
from vietsub.v4.qc_mcp.providers import now_iso
from vietsub.v4.qc_mcp.tools_v4 import V4McpRuntime


def _json_body() -> dict[str, Any]:
    raw: object = request.get_json(silent=True)
    return dict(require_mapping(raw, "body"))


def _require_project(runtime: V4McpRuntime, project_id: str) -> Any:
    project = runtime.registry.projects.get(project_id)
    if project is None:
        raise KeyError(f"Project {project_id!r} not found.")
    return project


def _require_series(runtime: V4McpRuntime, profile_id: str) -> SeriesProfileV4:
    profile = runtime.registry.series_profiles.get(profile_id)
    if profile is None:
        raise KeyError(f"Series profile {profile_id!r} not found.")
    return profile


def _register_qc_routes(bp: Blueprint, runtime: V4McpRuntime) -> None:
    def qc_analyze(project_id: str) -> Any:
        project = _require_project(runtime, project_id)
        profile = runtime.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        report = runtime.qc_analyzer.analyze(project, series_profile=profile)
        project.qc_report = report
        project.updated_at = now_iso()
        runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish(
            "v4.qc.completed", project_id, stage="qc", progress_pct=100.0, payload=report.to_dict()
        )
        return jsonify({"project_id": project_id, "qc_report": report.to_dict()})

    def qc_autofix(project_id: str) -> Any:
        project = _require_project(runtime, project_id)
        body = _json_body() if request.data else {}
        issue_ids = body.get("issue_ids")
        if issue_ids is not None and (
            not isinstance(issue_ids, list)
            or not all(isinstance(item, str) for item in cast("list[object]", issue_ids))
        ):
            raise ContractValidationError("must be a list of strings or null", "issue_ids")
        max_rounds = body.get("max_rounds", 2)
        if type(max_rounds) is not int or not 1 <= max_rounds <= 5:
            raise ContractValidationError("must be an integer between 1 and 5", "max_rounds")
        profile = runtime.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        fix_report = runtime.qc_fixer.auto_fix_qc(
            project,
            series_profile=profile,
            max_rounds=max_rounds,
            issue_ids=cast("list[str] | None", issue_ids),
        )
        saved = runtime.registry.projects.save(fix_report.project)
        runtime.registry.event_bus.publish("v4.qc.completed", project_id, stage="autofix", progress_pct=100.0)
        return jsonify({
            "project": saved.to_dict(),
            "fixed_issue_ids": fix_report.fixed_issue_ids,
            "before_score": fix_report.before_score,
            "after_score": fix_report.after_score,
            "rounds_run": fix_report.rounds_run,
        })

    bp.add_url_rule("/api/v4/projects/<project_id>/qc/analyze", "qc_analyze", qc_analyze, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/qc/autofix", "qc_autofix", qc_autofix, methods=["POST"])


def _register_series_routes(bp: Blueprint, runtime: V4McpRuntime) -> None:
    def series_collection() -> Any:
        if request.method == "GET":
            items = [item.to_dict() for item in runtime.registry.series_profiles.list_all()]
            return jsonify({"series_profiles": items, "total": len(items)})
        body = _json_body()
        profile = SeriesProfileV4.from_dict(body.get("series_profile", body))
        profile.updated_at = now_iso()
        saved = runtime.registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()}), 201

    def series_item(profile_id: str) -> Any:
        if request.method == "GET":
            return jsonify({"series_profile": _require_series(runtime, profile_id).to_dict()})
        if request.method == "DELETE":
            if not runtime.registry.series_profiles.delete(profile_id):
                raise KeyError(f"Series profile {profile_id!r} not found.")
            return jsonify({"deleted": True, "profile_id": profile_id})
        body = _json_body()
        payload = dict(require_mapping(body.get("series_profile", body), "series_profile"))
        payload["profile_id"] = profile_id
        profile = SeriesProfileV4.from_dict(payload)
        profile.updated_at = now_iso()
        saved = runtime.registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()})

    def series_apply(profile_id: str, project_id: str) -> Any:
        profile = _require_series(runtime, profile_id)
        project = _require_project(runtime, project_id)
        project.series_profile_id = profile.profile_id
        project.ocr_zones = copy.deepcopy(profile.ocr_zones)
        project.blur_zones = copy.deepcopy(profile.blur_zones)
        project.subtitle_style_preset = copy.deepcopy(profile.subtitle_style_preset)
        project.voice_cast = copy.deepcopy(profile.voice_cast)
        project.audio_config = copy.deepcopy(profile.audio_config)
        project.updated_at = now_iso()
        saved = runtime.registry.projects.save(project)
        runtime.registry.event_bus.publish(
            "v4.project.updated", project_id, stage="series_apply", message=f"Applied {profile.series_name}"
        )
        return jsonify({"project": saved.to_dict()})

    def series_continuity_sync(profile_id: str) -> Any:
        profile = _require_series(runtime, profile_id)
        body = _json_body()
        project_id = body.get("project_id")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ContractValidationError("project_id is required", "project_id")
        project = _require_project(runtime, project_id)
        updated = runtime.continuity_service.update_memory_from_episode(profile, project)
        saved = runtime.registry.series_profiles.save(updated)
        return jsonify({"series_profile": saved.to_dict()})

    bp.add_url_rule("/api/v4/series-profiles", "series_collection", series_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>", "series_item", series_item, methods=["GET", "PUT", "DELETE"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>/apply/<project_id>", "series_apply", series_apply, methods=["POST"])
    bp.add_url_rule(
        "/api/v4/series-profiles/<profile_id>/continuity/sync",
        "series_continuity_sync",
        series_continuity_sync,
        methods=["POST"],
    )


def _register_style_and_batch_routes(bp: Blueprint, runtime: V4McpRuntime) -> None:
    def style_collection() -> Any:
        if request.method == "GET":
            items = [item.to_dict() for item in runtime.registry.style_presets.list_all()]
            return jsonify({"style_presets": items, "total": len(items)})
        body = _json_body()
        preset = StylePresetFileV4.from_dict(body.get("style_preset", body))
        saved = runtime.registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_export(preset_id: str) -> Any:
        preset = runtime.registry.style_presets.get(preset_id)
        if preset is None:
            raise KeyError(f"Style preset {preset_id!r} not found.")
        return jsonify(preset.to_dict())

    def style_import() -> Any:
        body = _json_body()
        preset = StylePresetFileV4.from_dict(body.get("style_preset", body))
        saved = runtime.registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_delete(preset_id: str) -> Any:
        if not runtime.registry.style_presets.delete(preset_id):
            raise KeyError(f"Style preset {preset_id!r} not found.")
        return jsonify({"deleted": True, "preset_id": preset_id})

    def batch_collection() -> Any:
        if request.method == "GET":
            jobs = runtime.batch_orchestrator.list_jobs()
            return jsonify({"jobs": jobs, "total": len(jobs)})
        body = _json_body()
        raw_tabs = body.get("tab_ids")
        tab_ids = cast("list[str] | None", raw_tabs) if isinstance(raw_tabs, list) else None
        job = runtime.batch_orchestrator.start_batch(
            tab_ids=tab_ids,
            folder_path=str(body["folder_path"]) if isinstance(body.get("folder_path"), str) else None,
            series_profile_id=str(body["series_profile_id"]) if isinstance(body.get("series_profile_id"), str) else None,
            output_dir=str(body["output_dir"]) if isinstance(body.get("output_dir"), str) else None,
            resume_job_id=str(body["resume_job_id"]) if isinstance(body.get("resume_job_id"), str) else None,
            auto_fix_qc=bool(body.get("auto_fix_qc", True)),
            max_qc_rounds=int(body.get("max_qc_rounds", 2)),
            update_continuity=bool(body.get("update_continuity", True)),
            run_async=True,
        )
        return jsonify({"job": job}), 202

    def batch_item(job_id: str) -> Any:
        return jsonify({"job": runtime.batch_orchestrator.get_job_status(job_id)})

    def batch_cancel(job_id: str) -> Any:
        return jsonify({"job": runtime.batch_orchestrator.cancel_job(job_id)})

    bp.add_url_rule("/api/v4/style-presets", "style_collection", style_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>/export", "style_export", style_export, methods=["GET"])
    bp.add_url_rule("/api/v4/style-presets/import", "style_import", style_import, methods=["POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>", "style_delete", style_delete, methods=["DELETE"])
    bp.add_url_rule("/api/v4/batch-jobs", "batch_collection", batch_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/batch-jobs/<job_id>", "batch_item", batch_item, methods=["GET"])
    bp.add_url_rule("/api/v4/batch-jobs/<job_id>/cancel", "batch_cancel", batch_cancel, methods=["POST"])


def create_qc_mcp_blueprint(runtime: V4McpRuntime) -> Blueprint:
    """Create the Flask blueprint exposing v4 QC, Series Profile, Style Preset, and Batch routes."""
    bp = Blueprint("v4_qc_mcp", __name__)

    def handle_validation(error: Exception) -> Any:
        return jsonify({"error": str(error)}), 400

    def handle_not_found(error: KeyError) -> Any:
        message = error.args[0] if error.args else str(error)
        return jsonify({"error": str(message)}), 404

    bp.register_error_handler(ContractValidationError, handle_validation)
    bp.register_error_handler(ValueError, handle_validation)
    bp.register_error_handler(KeyError, handle_not_found)

    _register_qc_routes(bp, runtime)
    _register_series_routes(bp, runtime)
    _register_style_and_batch_routes(bp, runtime)
    return bp


__all__ = [
    "create_qc_mcp_blueprint",
]
