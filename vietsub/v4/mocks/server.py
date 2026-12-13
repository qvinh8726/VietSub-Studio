"""Standalone loopback mock HTTP & SSE server for v4 parallel development.

Run with::

    python -m vietsub.v4.mocks.server --port 5040

Binds strictly to ``127.0.0.1``. Never registered on v3.3.0 ``app.app`` so v3 route
ownership and OpenAPI snapshots stay untouched until Agent 5 integrates all branches.
"""
from __future__ import annotations

import argparse
import copy
import secrets
import time
import uuid
from collections.abc import Iterator
from typing import Any, cast

from flask import Blueprint, Flask, Response, jsonify, request

from vietsub.v4.contracts.common import (
    SCHEMA_VERSION,
    ContractValidationError,
    require_mapping,
)
from vietsub.v4.contracts.events import V4Event
from vietsub.v4.contracts.migration import migrate_v3_to_v4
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
from vietsub.v4.interfaces.visual import ProgressFn
from vietsub.v4.mocks.providers import V4ServiceRegistry, create_mock_registry

API_TOKEN_HEADER = "X-VietSub-Token"  # nosec B105
DEFAULT_MOCK_HOST = "127.0.0.1"
DEFAULT_MOCK_PORT = 5040


def _json_body() -> dict[str, Any]:
    raw: object = request.get_json(silent=True)
    return dict(require_mapping(raw, "body"))


def _project_or_404(registry: V4ServiceRegistry, project_id: str) -> ProjectV4:
    project = registry.projects.get(project_id)
    if project is None:
        raise KeyError(f"Project {project_id!r} not found.")
    return project


def _series_or_404(registry: V4ServiceRegistry, profile_id: str) -> SeriesProfileV4:
    profile = registry.series_profiles.get(profile_id)
    if profile is None:
        raise KeyError(f"Series profile {profile_id!r} not found.")
    return profile


def _preset_or_404(registry: V4ServiceRegistry, preset_id: str) -> StylePresetFileV4:
    preset = registry.style_presets.get(preset_id)
    if preset is None:
        raise KeyError(f"Style preset {preset_id!r} not found.")
    return preset


def _project_summary(project: ProjectV4) -> dict[str, Any]:
    return {
        "project_id": project.project_id,
        "project_name": project.project_name,
        "version": project.version,
        "series_profile_id": project.series_profile_id,
        "episode_number": project.episode_number,
        "cue_count": len(project.cues),
        "qc_score": project.qc_report.score,
        "qc_passed": project.qc_report.passed,
        "render_status": project.render_state.status,
        "updated_at": project.updated_at,
    }


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _progress_emitter(
    registry: V4ServiceRegistry,
    event_type: str,
    project_id: str,
    task_id: str,
    stage: str,
) -> ProgressFn:
    def emit(pct: float, msg: str) -> None:
        registry.event_bus.publish(
            event_type,
            project_id,
            task_id=task_id,
            stage=stage,
            progress_pct=pct,
            message=msg,
        )

    return emit


def _register_project_routes(bp: Blueprint, registry: V4ServiceRegistry) -> None:
    def health() -> Any:
        return jsonify({
            "ok": True,
            "mode": "mock",
            "schema_version": SCHEMA_VERSION,
            "projects": len(registry.projects.list_all()),
            "series_profiles": len(registry.series_profiles.list_all()),
            "style_presets": len(registry.style_presets.list_all()),
        })

    def projects_collection() -> Any:
        if request.method == "GET":
            items = [_project_summary(project) for project in registry.projects.list_all()]
            return jsonify({"projects": items, "total": len(items)})
        body = _json_body()
        if "migrate_from_v3_manifest" in body:
            project = migrate_v3_to_v4(
                require_mapping(body["migrate_from_v3_manifest"], "migrate_from_v3_manifest"),
                raw_cues=cast("list[dict[str, Any]] | None", body.get("raw_cues")),
                translated_cues=cast("list[dict[str, Any]] | None", body.get("translated_cues")),
            )
        else:
            payload = body.get("project", body)
            project = ProjectV4.from_dict(payload)
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, message="Project created")
        return jsonify({"project": saved.to_dict()}), 201

    def project_item(project_id: str) -> Any:
        if request.method == "GET":
            return jsonify({"project": _project_or_404(registry, project_id).to_dict()})
        if request.method == "DELETE":
            if not registry.projects.delete(project_id):
                raise KeyError(f"Project {project_id!r} not found.")
            return jsonify({"deleted": True, "project_id": project_id})
        body = _json_body()
        payload = dict(require_mapping(body.get("project", body), "project"))
        payload["project_id"] = project_id
        project = ProjectV4.from_dict(payload)
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, message="Project saved")
        return jsonify({"project": saved.to_dict()})

    def patch_cues(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body()
        raw_cues = body.get("cues")
        if not isinstance(raw_cues, list):
            raise ContractValidationError("must be a list of cues", "cues")
        project.cues = [
            CueV4.from_dict(item, f"cues[{idx}]")
            for idx, item in enumerate(cast("list[object]", raw_cues))
        ]
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, stage="cues", message="Cues updated")
        return jsonify({"project_id": saved.project_id, "cues": [cue.to_dict() for cue in saved.cues]})

    def put_zones(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body()
        if "ocr_zones" in body:
            project.ocr_zones = ocr_zones_from_list(body["ocr_zones"], "ocr_zones")
        if "blur_zones" in body:
            project.blur_zones = blur_zones_from_list(body["blur_zones"], "blur_zones")
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, stage="zones", message="Zones updated")
        return jsonify({
            "project_id": saved.project_id,
            "ocr_zones": [zone.to_dict() for zone in saved.ocr_zones],
            "blur_zones": [zone.to_dict() for zone in saved.blur_zones],
        })

    def put_voice_cast(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body()
        if "voice_cast" in body:
            project.voice_cast = voice_cast_from_dict(body["voice_cast"], "voice_cast")
        if "audio_config" in body:
            project.audio_config = AudioConfig.from_dict(body["audio_config"], "audio_config")
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, stage="audio", message="Voice cast updated")
        return jsonify({
            "project_id": saved.project_id,
            "voice_cast": {key: val.to_dict() for key, val in saved.voice_cast.items()},
            "audio_config": saved.audio_config.to_dict(),
        })

    def put_style(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body()
        style_raw = body.get("subtitle_style_preset", body)
        project.subtitle_style_preset = SubtitleStylePreset.from_dict(style_raw, "subtitle_style_preset")
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.project.updated", saved.project_id, stage="style", message="Style updated")
        return jsonify({
            "project_id": saved.project_id,
            "subtitle_style_preset": saved.subtitle_style_preset.to_dict(),
        })

    bp.add_url_rule("/api/v4/health", "health", health, methods=["GET"])
    bp.add_url_rule("/api/v4/projects", "projects_collection", projects_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>", "project_item", project_item, methods=["GET", "PUT", "DELETE"])
    bp.add_url_rule("/api/v4/projects/<project_id>/cues", "patch_cues", patch_cues, methods=["PATCH"])
    bp.add_url_rule("/api/v4/projects/<project_id>/zones", "put_zones", put_zones, methods=["PUT"])
    bp.add_url_rule("/api/v4/projects/<project_id>/voice-cast", "put_voice_cast", put_voice_cast, methods=["PUT"])
    bp.add_url_rule("/api/v4/projects/<project_id>/style", "put_style", put_style, methods=["PUT"])


def _register_pipeline_routes(bp: Blueprint, registry: V4ServiceRegistry) -> None:
    def run_visual_ocr(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        task_id = uuid.uuid4().hex[:16]
        cues = registry.ocr_engine.extract_cues(
            project.source_video_path,
            project.ocr_zones,
            on_progress=_progress_emitter(registry, "v4.visual.progress", project_id, task_id, "ocr"),
        )
        project.cues = cues
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.visual.completed", project_id, task_id=task_id, stage="ocr", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def visual_mask_preview(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        preview = registry.mask_builder.build_mask_filtergraph(project.video_meta, project.blur_zones, project.cues)
        return jsonify({
            "project_id": project_id,
            "filtergraph": preview.filtergraph,
            "active_zone_count": preview.active_zone_count,
            "dynamic_zone_count": preview.dynamic_zone_count,
            "warnings": preview.warnings,
        })

    def visual_format_subtitles(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        profile = registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        glossary = profile.glossary if profile is not None else []
        project.cues = registry.line_breaker.format_cues(project.cues, project.subtitle_style_preset, glossary=glossary)
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.visual.completed", project_id, stage="format", progress_pct=100.0)
        return jsonify({"project_id": project_id, "cues": [cue.to_dict() for cue in saved.cues]})

    def visual_render(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body() if request.data else {}
        output_path = str(body.get("output_path") or f"C:/Exports/{project_id}.v4.mp4")
        task_id = uuid.uuid4().hex[:16]
        state = registry.renderer.render_video(
            project,
            output_path,
            on_progress=_progress_emitter(registry, "v4.render.progress", project_id, task_id, "render"),
        )
        state.task_id = task_id
        project.render_state = state
        project.updated_at = _now_iso()
        registry.projects.save(project)
        registry.event_bus.publish(
            "v4.render.completed", project_id, task_id=task_id, stage="render", progress_pct=100.0,
            payload=state.to_dict(),
        )
        return jsonify({"task_id": task_id, "render_state": state.to_dict()}), 202

    def audio_diarize(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        task_id = uuid.uuid4().hex[:16]
        project.cues = registry.diarizer.diarize(
            project.source_video_path,
            project.cues,
            on_progress=_progress_emitter(registry, "v4.audio.progress", project_id, task_id, "diarize"),
        )
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="diarize", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def audio_isolate(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        task_id = uuid.uuid4().hex[:16]
        result = registry.vocal_isolator.isolate(
            project.source_video_path,
            f"C:/Exports/{project_id}/.v4/stems",
            project.audio_config,
            on_progress=_progress_emitter(registry, "v4.audio.progress", project_id, task_id, "isolate"),
        )
        registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="isolate", progress_pct=100.0)
        return jsonify({
            "task_id": task_id,
            "vocals_path": result.vocals_path,
            "instrumental_path": result.instrumental_path,
            "model_name": result.model_name,
            "duration_ms": result.duration_ms,
        }), 202

    def audio_synthesize(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        task_id = uuid.uuid4().hex[:16]
        project.cues = registry.tts_engine.synthesize_cues(
            project.cues,
            project.voice_cast,
            project.audio_config,
            f"C:/Exports/{project_id}/.v4/tts",
            on_progress=_progress_emitter(registry, "v4.audio.progress", project_id, task_id, "tts"),
        )
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="tts", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def audio_mix(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        task_id = uuid.uuid4().hex[:16]
        result = registry.audio_mixer.mix_tracks(
            project.source_video_path,
            None,
            project.cues,
            project.audio_config,
            f"C:/Exports/{project_id}/.v4/mixed.wav",
            on_progress=_progress_emitter(registry, "v4.audio.progress", project_id, task_id, "mix"),
        )
        project.qc_report.measured_lufs = result.measured_lufs
        registry.projects.save(project)
        registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="mix", progress_pct=100.0)
        return jsonify({
            "task_id": task_id,
            "output_path": result.output_path,
            "measured_lufs": result.measured_lufs,
            "peak_dbfs": result.peak_dbfs,
            "duration_ms": result.duration_ms,
        }), 202

    def qc_analyze(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        profile = registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        report = registry.qc_analyzer.analyze(project, series_profile=profile)
        project.qc_report = report
        project.updated_at = _now_iso()
        registry.projects.save(project)
        registry.event_bus.publish("v4.qc.completed", project_id, stage="qc", progress_pct=100.0, payload=report.to_dict())
        return jsonify({"project_id": project_id, "qc_report": report.to_dict()})

    def qc_autofix(project_id: str) -> Any:
        project = _project_or_404(registry, project_id)
        body = _json_body() if request.data else {}
        issue_ids = body.get("issue_ids")
        if issue_ids is not None and (
            not isinstance(issue_ids, list)
            or not all(isinstance(i, str) for i in cast("list[object]", issue_ids))
        ):
            raise ContractValidationError("must be a list of strings or null", "issue_ids")
        profile = registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        updated, fixed = registry.qc_fixer.auto_fix(
            project,
            cast("list[str] | None", issue_ids),
            series_profile=profile,
        )
        updated.updated_at = _now_iso()
        saved = registry.projects.save(updated)
        registry.event_bus.publish("v4.qc.completed", project_id, stage="autofix", progress_pct=100.0)
        return jsonify({"project": saved.to_dict(), "fixed_issue_ids": fixed})

    bp.add_url_rule("/api/v4/projects/<project_id>/visual/ocr", "run_visual_ocr", run_visual_ocr, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/mask-preview", "visual_mask_preview", visual_mask_preview, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/format-subtitles", "visual_format_subtitles", visual_format_subtitles, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/render", "visual_render", visual_render, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/diarize", "audio_diarize", audio_diarize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/isolate-vocals", "audio_isolate", audio_isolate, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/synthesize-tts", "audio_synthesize", audio_synthesize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/mix", "audio_mix", audio_mix, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/qc/analyze", "qc_analyze", qc_analyze, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/qc/autofix", "qc_autofix", qc_autofix, methods=["POST"])


def _register_series_and_style_routes(bp: Blueprint, registry: V4ServiceRegistry) -> None:
    def series_collection() -> Any:
        if request.method == "GET":
            items = [profile.to_dict() for profile in registry.series_profiles.list_all()]
            return jsonify({"series_profiles": items, "total": len(items)})
        body = _json_body()
        payload = body.get("series_profile", body)
        profile = SeriesProfileV4.from_dict(payload)
        profile.updated_at = _now_iso()
        saved = registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()}), 201

    def series_item(profile_id: str) -> Any:
        if request.method == "GET":
            return jsonify({"series_profile": _series_or_404(registry, profile_id).to_dict()})
        if request.method == "DELETE":
            if not registry.series_profiles.delete(profile_id):
                raise KeyError(f"Series profile {profile_id!r} not found.")
            return jsonify({"deleted": True, "profile_id": profile_id})
        body = _json_body()
        payload = dict(require_mapping(body.get("series_profile", body), "series_profile"))
        payload["profile_id"] = profile_id
        profile = SeriesProfileV4.from_dict(payload)
        profile.updated_at = _now_iso()
        saved = registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()})

    def series_apply(profile_id: str, project_id: str) -> Any:
        profile = _series_or_404(registry, profile_id)
        project = _project_or_404(registry, project_id)
        project.series_profile_id = profile.profile_id
        project.ocr_zones = copy.deepcopy(profile.ocr_zones)
        project.blur_zones = copy.deepcopy(profile.blur_zones)
        project.subtitle_style_preset = copy.deepcopy(profile.subtitle_style_preset)
        project.voice_cast = copy.deepcopy(profile.voice_cast)
        project.audio_config = copy.deepcopy(profile.audio_config)
        project.updated_at = _now_iso()
        saved = registry.projects.save(project)
        registry.event_bus.publish(
            "v4.project.updated", project_id, stage="series_apply", message=f"Applied {profile.series_name}"
        )
        return jsonify({"project": saved.to_dict()})

    def series_continuity_sync(profile_id: str) -> Any:
        profile = _series_or_404(registry, profile_id)
        body = _json_body()
        project_id = body.get("project_id")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ContractValidationError("project_id is required", "project_id")
        project = _project_or_404(registry, project_id)
        profile.continuity_memory = registry.continuity_manager.extract_memory_delta(project, profile)
        profile.updated_at = _now_iso()
        saved = registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()})

    def style_collection() -> Any:
        if request.method == "GET":
            items = [preset.to_dict() for preset in registry.style_presets.list_all()]
            return jsonify({"style_presets": items, "total": len(items)})
        body = _json_body()
        payload = body.get("style_preset", body)
        preset = StylePresetFileV4.from_dict(payload)
        saved = registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_export(preset_id: str) -> Any:
        return jsonify(_preset_or_404(registry, preset_id).to_dict())

    def style_import() -> Any:
        body = _json_body()
        payload = body.get("style_preset", body)
        preset = StylePresetFileV4.from_dict(payload)
        saved = registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_delete(preset_id: str) -> Any:
        if not registry.style_presets.delete(preset_id):
            raise KeyError(f"Style preset {preset_id!r} not found.")
        return jsonify({"deleted": True, "preset_id": preset_id})

    bp.add_url_rule("/api/v4/series-profiles", "series_collection", series_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>", "series_item", series_item, methods=["GET", "PUT", "DELETE"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>/apply/<project_id>", "series_apply", series_apply, methods=["POST"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>/continuity/sync", "series_continuity_sync", series_continuity_sync, methods=["POST"])
    bp.add_url_rule("/api/v4/style-presets", "style_collection", style_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>/export", "style_export", style_export, methods=["GET"])
    bp.add_url_rule("/api/v4/style-presets/import", "style_import", style_import, methods=["POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>", "style_delete", style_delete, methods=["DELETE"])


def _register_event_routes(bp: Blueprint, registry: V4ServiceRegistry) -> None:
    def stream_events() -> Any:
        project_id = request.args.get("project_id") or None
        raw_after = request.args.get("after_seq", "0")
        if not raw_after.isascii() or not raw_after.isdigit():
            raise ContractValidationError("after_seq must be a non-negative integer", "after_seq")
        after_seq = int(raw_after)
        once = request.args.get("once") == "1"

        def generate() -> Iterator[str]:
            hello = V4Event(
                seq=registry.event_bus.last_seq,
                event_type="v4.hello",
                project_id=project_id or "",
                message="Connected to VietSub v4 event bus",
                timestamp=_now_iso(),
            )
            yield hello.to_sse()
            cursor = after_seq
            while True:
                events = registry.event_bus.history(after_seq=cursor, project_id=project_id)
                for event in events:
                    yield event.to_sse()
                    cursor = max(cursor, event.seq)
                if once or registry.event_bus.closed:
                    return
                next_seq = registry.event_bus.wait_for(cursor, timeout=15.0)
                if next_seq <= cursor:
                    yield ": keep-alive\n\n"

        response = Response(generate(), mimetype="text/event-stream")
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Accel-Buffering"] = "no"
        return response

    bp.add_url_rule("/api/v4/events", "stream_events", stream_events, methods=["GET"])


def create_v4_mock_blueprint(registry: V4ServiceRegistry) -> Blueprint:
    """Create the Flask blueprint exposing every frozen ``/api/v4/*`` mock endpoint."""
    bp = Blueprint("v4_mock", __name__)

    def handle_validation(error: Exception) -> Any:
        return jsonify({"error": str(error)}), 400

    def handle_not_found(error: KeyError) -> Any:
        message = error.args[0] if error.args else str(error)
        return jsonify({"error": str(message)}), 404

    bp.register_error_handler(ContractValidationError, handle_validation)
    bp.register_error_handler(ValueError, handle_validation)
    bp.register_error_handler(KeyError, handle_not_found)

    _register_project_routes(bp, registry)
    _register_pipeline_routes(bp, registry)
    _register_series_and_style_routes(bp, registry)
    _register_event_routes(bp, registry)
    return bp


def create_mock_app(
    *,
    registry: V4ServiceRegistry | None = None,
    seed_demo: bool = True,
    api_token: str = "",
) -> Flask:
    """Build a standalone Flask app serving ``/api/v4/*`` with optional ``X-VietSub-Token`` auth."""
    active_registry = registry if registry is not None else create_mock_registry(seed_demo=seed_demo)
    flask_app = Flask(__name__)
    flask_app.config["V4_REGISTRY"] = active_registry

    if api_token:
        expected = api_token.encode("utf-8")

        def check_token() -> Any:
            supplied = (request.headers.get(API_TOKEN_HEADER) or "").encode("utf-8")
            if not secrets.compare_digest(supplied, expected):
                return jsonify({"error": "Missing or invalid X-VietSub-Token."}), 403
            return None

        flask_app.before_request(check_token)

    flask_app.register_blueprint(create_v4_mock_blueprint(active_registry))
    return flask_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the VietSub Studio v4 loopback mock API server.")
    parser.add_argument("--port", type=int, default=DEFAULT_MOCK_PORT, help="Loopback TCP port (default: 5040).")
    parser.add_argument("--token", default="", help="Optional X-VietSub-Token required on every request.")
    parser.add_argument("--empty", action="store_true", help="Start without seeded demo fixtures.")
    args = parser.parse_args(argv)
    mock_app = create_mock_app(seed_demo=not args.empty, api_token=args.token)
    mock_app.run(host=DEFAULT_MOCK_HOST, port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "API_TOKEN_HEADER",
    "DEFAULT_MOCK_HOST",
    "DEFAULT_MOCK_PORT",
    "create_mock_app",
    "create_v4_mock_blueprint",
    "main",
]
