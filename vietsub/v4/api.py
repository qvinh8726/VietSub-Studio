"""Production Flask Blueprint for VietSub Studio v4.0 (``/api/v4/*`` & SSE ``/api/v4/events``).

Connects directly to the live Agent 1 (Visual), Agent 2 (Audio), and Agent 4 (Storage / QC /
Continuity / Batch) implementations via :class:`V4RuntimeManager`.
"""
from __future__ import annotations

import copy
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

from flask import Blueprint, Response, jsonify, request, stream_with_context

from vietsub.v4.audio._dsp import AudioPipelineError, resolve_within_dir
from vietsub.v4.contracts.common import (
    ContractValidationError,
    refuse_links,
    require_mapping,
)
from vietsub.v4.contracts.events import V4Event
from vietsub.v4.contracts.migration import migrate_v3_project_dir, migrate_v3_to_v4
from vietsub.v4.contracts.project import (
    AudioConfig,
    CueV4,
    ProjectV4,
    SubtitleStylePreset,
    VoiceCastEntry,
    blur_zones_from_list,
    ocr_zones_from_list,
    voice_cast_from_dict,
)
from vietsub.v4.contracts.series import SeriesProfileV4
from vietsub.v4.contracts.style_preset import StylePresetFileV4
from vietsub.v4.interfaces.visual import ProgressFn
from vietsub.v4.runtime import V3HostLlmProvider, V4LiveRuntime, V4RuntimeManager
from vietsub.v4.visual.renderer import SubtitleRendererV4

_LOG = logging.getLogger(__name__)
_FILLER_RE = re.compile(
    r"\b(?:thực sự|thật sự|quả thật|rất là|cực kỳ|vô cùng|bây giờ thì|hiện tại thì|một cách|có thể nói là)\s+",
    flags=re.IGNORECASE,
)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _json_body(*, optional: bool = False) -> dict[str, Any]:
    if optional and not request.data:
        return {}
    raw: object = request.get_json(silent=True)
    if optional and raw is None:
        return {}
    return dict(require_mapping(raw, "body"))


def _require_project(rt: V4LiveRuntime, project_id: str) -> ProjectV4:
    project = rt.registry.projects.get(project_id)
    if project is None:
        raise KeyError(f"Project {project_id!r} not found.")
    return project


def _require_series(rt: V4LiveRuntime, profile_id: str) -> SeriesProfileV4:
    profile = rt.registry.series_profiles.get(profile_id)
    if profile is None:
        raise KeyError(f"Series profile {profile_id!r} not found.")
    return profile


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


def _progress_emitter(
    rt: V4LiveRuntime,
    event_type: str,
    project_id: str,
    task_id: str,
    stage: str,
) -> ProgressFn:
    def emit(pct: float, msg: str) -> None:
        rt.registry.event_bus.publish(
            event_type,
            project_id,
            task_id=task_id,
            stage=stage,
            progress_pct=pct,
            message=msg,
        )

    return emit


def _project_audio_dir(rt: V4LiveRuntime, project_id: str, sub: str) -> Path:
    proj_dir = resolve_within_dir(rt.audio_services.work_root, project_id)
    target = resolve_within_dir(proj_dir, sub)
    target.mkdir(parents=True, exist_ok=True)
    return target


def _condense_vietnamese_text(text: str, target_ratio: float = 0.75) -> str:
    original = text.strip()
    if not original:
        return original
    condensed = re.sub(r"\s+", " ", _FILLER_RE.sub("", original)).strip()
    if len(condensed) >= len(original) * 0.9:
        words = condensed.split(" ")
        keep = max(3, int(len(words) * max(0.55, min(0.85, target_ratio))))
        if keep < len(words):
            tail_punct = condensed[-1] if condensed[-1] in ".!?…" else ""
            condensed = " ".join(words[:keep]).rstrip(",;: ") + tail_punct
    return condensed or original


def _extract_source_audio_clip(
    source_path: str,
    start_ms: int,
    end_ms: int,
    *,
    ffmpeg_path: str | None,
) -> bytes:
    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source media not found: {source_path}")
    refuse_links(src)
    ffmpeg_bin = ffmpeg_path or shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg executable not found.")
    start_s = max(0.0, start_ms / 1000.0)
    duration_s = max(0.15, min(30.0, (end_ms - start_ms) / 1000.0))
    with tempfile.TemporaryDirectory(prefix="v4-src-clip-") as tmp_dir:
        clip_path = Path(tmp_dir) / "clip.wav"
        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start_s:.3f}",
            "-t",
            f"{duration_s:.3f}",
            "-i",
            str(src),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "24000",
            "-c:a",
            "pcm_s16le",
            str(clip_path),
        ]
        completed = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0 or not clip_path.is_file():
            raise AudioPipelineError(f"FFmpeg clip extraction failed: {completed.stderr.strip()[:300]}")
        return clip_path.read_bytes()


def _migrate_v3_job(context: Any, job_id: str) -> ProjectV4:
    _job, result = context.project_for_job(job_id)
    project_dir = str(result.get("project_dir") or "").strip()
    if not project_dir or not os.path.isdir(project_dir):
        raise KeyError(f"Project directory for job {job_id!r} not found.")
    sidecar = Path(project_dir) / "project.vss.json"
    if sidecar.is_file():
        return ProjectV4.load(sidecar)
    return migrate_v3_project_dir(project_dir)


def _register_project_routes(bp: Blueprint, manager: V4RuntimeManager, context: Any) -> None:
    def health() -> Any:
        """Inspect v4.0 runtime readiness, counts, ONNX provider, and GPU encoder."""
        rt = manager.get()
        probe = rt.audio_services.model_manager.detect_execution_providers()
        return jsonify({
            "ok": True,
            "mode": "live",
            "schema_version": "4.0",
            "projects": len(rt.registry.projects.list_all()),
            "series_profiles": len(rt.registry.series_profiles.list_all()),
            "style_presets": len(rt.registry.style_presets.list_all()),
            "audio_execution_provider": probe.active_provider,
            "ffmpeg_available": bool(rt.ffmpeg_path or shutil.which("ffmpeg")),
        })

    def projects_collection() -> Any:
        """List v4 projects or create/migrate a v4 project."""
        rt = manager.get()
        if request.method == "GET":
            items = [_project_summary(project) for project in rt.registry.projects.list_all()]
            return jsonify({"projects": items, "total": len(items)})
        body = _json_body()
        if "migrate_from_job_id" in body and context is not None:
            job_id = str(body["migrate_from_job_id"] or "").strip()
            if not job_id:
                raise ContractValidationError("migrate_from_job_id must not be empty", "migrate_from_job_id")
            project = _migrate_v3_job(context, job_id)
        elif "migrate_from_v3_manifest" in body:
            project = migrate_v3_to_v4(
                require_mapping(body["migrate_from_v3_manifest"], "migrate_from_v3_manifest"),
                raw_cues=cast("list[dict[str, Any]] | None", body.get("raw_cues")),
                translated_cues=cast("list[dict[str, Any]] | None", body.get("translated_cues")),
            )
        else:
            project = ProjectV4.from_dict(body.get("project", body))
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, message="Project created")
        return jsonify({"project": saved.to_dict()}), 201

    def project_item(project_id: str) -> Any:
        """Read, save, or delete a single v4 project."""
        rt = manager.get()
        if request.method == "GET":
            return jsonify({"project": _require_project(rt, project_id).to_dict()})
        if request.method == "DELETE":
            if not rt.registry.projects.delete(project_id):
                raise KeyError(f"Project {project_id!r} not found.")
            return jsonify({"deleted": True, "project_id": project_id})
        body = _json_body()
        payload = dict(require_mapping(body.get("project", body), "project"))
        payload["project_id"] = project_id
        project = ProjectV4.from_dict(payload)
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, message="Project saved")
        return jsonify({"project": saved.to_dict()})

    def patch_cues(project_id: str) -> Any:
        """Replace subtitle cues on a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body()
        raw_cues = body.get("cues")
        if not isinstance(raw_cues, list):
            raise ContractValidationError("must be a list of cues", "cues")
        project.cues = [
            CueV4.from_dict(item, f"cues[{idx}]")
            for idx, item in enumerate(cast("list[object]", raw_cues))
        ]
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="cues", message="Cues updated")
        return jsonify({"project_id": saved.project_id, "cues": [cue.to_dict() for cue in saved.cues]})

    def put_zones(project_id: str) -> Any:
        """Update OCR and blur zone geometry on a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body()
        if "ocr_zones" in body:
            project.ocr_zones = ocr_zones_from_list(body["ocr_zones"], "ocr_zones")
        if "blur_zones" in body:
            project.blur_zones = blur_zones_from_list(body["blur_zones"], "blur_zones")
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="zones", message="Zones updated")
        return jsonify({
            "project_id": saved.project_id,
            "ocr_zones": [zone.to_dict() for zone in saved.ocr_zones],
            "blur_zones": [zone.to_dict() for zone in saved.blur_zones],
        })

    def put_voice_cast(project_id: str) -> Any:
        """Update speaker voice casting and audio configuration on a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body()
        if "voice_cast" in body:
            project.voice_cast = voice_cast_from_dict(body["voice_cast"], "voice_cast")
        if "audio_config" in body:
            project.audio_config = AudioConfig.from_dict(body["audio_config"], "audio_config")
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="audio", message="Voice cast updated")
        return jsonify({
            "project_id": saved.project_id,
            "voice_cast": {key: val.to_dict() for key, val in saved.voice_cast.items()},
            "audio_config": saved.audio_config.to_dict(),
        })

    def put_style(project_id: str) -> Any:
        """Update subtitle style preset on a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body()
        project.subtitle_style_preset = SubtitleStylePreset.from_dict(
            body.get("subtitle_style_preset", body),
            "subtitle_style_preset",
        )
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.project.updated", saved.project_id, stage="style", message="Style updated")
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


def _register_visual_routes(bp: Blueprint, manager: V4RuntimeManager) -> None:
    def run_visual_ocr(project_id: str) -> Any:
        """Extract multi-zone OCR cues with bounding boxes for a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        task_id = uuid.uuid4().hex[:16]
        cues = rt.registry.ocr_engine.extract_cues(
            project.source_video_path,
            project.ocr_zones,
            on_progress=_progress_emitter(rt, "v4.visual.progress", project_id, task_id, "ocr"),
        )
        project.cues = cues
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.visual.completed", project_id, task_id=task_id, stage="ocr", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def visual_mask_preview(project_id: str) -> Any:
        """Build a maskedmerge FFmpeg filtergraph preview for dynamic and static blur zones."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        preview = rt.registry.mask_builder.build_mask_filtergraph(project.video_meta, project.blur_zones, project.cues)
        return jsonify({
            "project_id": project_id,
            "filtergraph": preview.filtergraph,
            "active_zone_count": preview.active_zone_count,
            "dynamic_zone_count": preview.dynamic_zone_count,
            "warnings": preview.warnings,
        })

    def visual_format_subtitles(project_id: str) -> Any:
        """Format Vietnamese subtitle lines semantically and extract keyword highlights."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        profile = rt.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        glossary = profile.glossary if profile is not None else []
        project.cues = rt.registry.line_breaker.format_cues(project.cues, project.subtitle_style_preset, glossary=glossary)
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.visual.completed", project_id, stage="format", progress_pct=100.0)
        return jsonify({"project_id": project_id, "cues": [cue.to_dict() for cue in saved.cues]})

    def visual_render(project_id: str) -> Any:
        """Render final MP4 with dynamic maskedmerge blur, ASS subtitles, and optional mastered audio."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body(optional=True)
        default_dir = rt.v4_root / "exports"
        default_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(body.get("output_path") or (default_dir / f"{project_id}.v4.mp4"))

        extra_audio: str | None = None
        if isinstance(body.get("extra_audio_path"), str) and str(body["extra_audio_path"]).strip():
            extra_audio = str(body["extra_audio_path"]).strip()
        else:
            candidate_mix = rt.audio_services.work_root / project_id / "mix" / "master.wav"
            if candidate_mix.is_file() and (
                project.audio_config.tts_enabled or project.audio_config.vocal_isolation_enabled
            ):
                extra_audio = str(candidate_mix)

        task_id = uuid.uuid4().hex[:16]
        renderer = rt.registry.renderer
        progress = _progress_emitter(rt, "v4.render.progress", project_id, task_id, "render")
        if isinstance(renderer, SubtitleRendererV4):
            state = renderer.render_video(project, output_path, extra_audio_path=extra_audio, on_progress=progress)
        else:
            state = renderer.render_video(project, output_path, on_progress=progress)
        state.task_id = task_id
        project.render_state = state
        project.updated_at = _now_iso()
        rt.registry.projects.save(project)

        if state.status == "success" and project.series_profile_id:
            profile = rt.registry.series_profiles.get(project.series_profile_id)
            if profile is not None:
                updated_profile = rt.mcp_runtime.continuity_service.update_memory_from_episode(profile, project)
                rt.registry.series_profiles.save(updated_profile)

        rt.registry.event_bus.publish(
            "v4.render.completed",
            project_id,
            task_id=task_id,
            stage="render",
            progress_pct=100.0 if state.status == "success" else state.progress_pct,
            payload=state.to_dict(),
        )
        return jsonify({"task_id": task_id, "render_state": state.to_dict()}), 202

    bp.add_url_rule("/api/v4/projects/<project_id>/visual/ocr", "run_visual_ocr", run_visual_ocr, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/mask-preview", "visual_mask_preview", visual_mask_preview, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/format-subtitles", "visual_format_subtitles", visual_format_subtitles, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/visual/render", "visual_render", visual_render, methods=["POST"])


def _register_audio_routes(bp: Blueprint, manager: V4RuntimeManager) -> None:
    def audio_diarize(project_id: str) -> Any:
        """Run speaker diarization and automatic multi-voice casting for a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _json_body(optional=True)
        source = str(body.get("audio_path") or project.source_video_path)
        result = rt.audio_services.diarizer.diarize_with_profiles(
            source,
            project.cues,
            on_progress=_progress_emitter(rt, "v4.audio.progress", project_id, task_id, "diarize"),
        )
        series = rt.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        cast_result = rt.audio_services.voice_caster.cast_speakers(
            result.profiles,
            result.cues,
            series_profile=series,
            existing_voice_cast=project.voice_cast,
        )
        project.cues = cast_result.cues
        project.voice_cast = cast_result.voice_cast
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="diarize", progress_pct=100.0)
        return jsonify({
            "task_id": task_id,
            "backend": result.backend,
            "profiles": {k: v.to_dict() for k, v in result.profiles.items()},
            "voice_cast": {k: v.to_dict() for k, v in saved.voice_cast.items()},
            "cues": [cue.to_dict() for cue in saved.cues],
        }), 202

    def audio_isolate(project_id: str) -> Any:
        """Separate vocals and instrumental/SFX stem for a v4 project."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _json_body(optional=True)
        source = str(body.get("audio_path") or project.source_video_path)
        stems_dir = _project_audio_dir(rt, project_id, "stems")
        result, meta = rt.audio_services.vocal_isolator.isolate_with_metadata(
            source,
            str(stems_dir),
            project.audio_config,
            on_progress=_progress_emitter(rt, "v4.audio.progress", project_id, task_id, "isolate"),
        )
        rt.registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="isolate", progress_pct=100.0)
        return jsonify({
            "task_id": task_id,
            "vocals_path": result.vocals_path,
            "instrumental_path": result.instrumental_path,
            "model_name": result.model_name,
            "duration_ms": result.duration_ms,
            "backend": meta.backend,
            "cache_hit": meta.cache_hit,
            "warnings": list(meta.warnings),
        }), 202

    def audio_synthesize(project_id: str) -> Any:
        """Synthesize multi-voice TTS cues with auto-shorten and tempo optimization."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        task_id = uuid.uuid4().hex[:16]
        tts_dir = _project_audio_dir(rt, project_id, "tts")
        project.cues = rt.audio_services.tts_engine.synthesize_cues(
            project.cues,
            project.voice_cast,
            project.audio_config,
            str(tts_dir),
            on_progress=_progress_emitter(rt, "v4.audio.progress", project_id, task_id, "tts"),
        )
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="tts", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def audio_mix(project_id: str) -> Any:
        """Mix multi-lane TTS cues with hybrid bed, sidechain ducking, and -14 LUFS mastering."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _json_body(optional=True)
        source = str(body.get("audio_path") or project.source_video_path)
        inst_raw = body.get("instrumental_path")
        inst_path = str(inst_raw) if isinstance(inst_raw, str) and inst_raw.strip() else None
        mix_dir = _project_audio_dir(rt, project_id, "mix")
        out_wav = mix_dir / "master.wav"
        result = rt.audio_services.audio_mixer.mix_tracks(
            source,
            inst_path,
            project.cues,
            project.audio_config,
            str(out_wav),
            on_progress=_progress_emitter(rt, "v4.audio.progress", project_id, task_id, "mix"),
        )
        project.qc_report.measured_lufs = result.measured_lufs
        project.qc_report.true_peak_dbtp = result.peak_dbfs
        project.updated_at = _now_iso()
        rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="mix", progress_pct=100.0)
        return jsonify({
            "task_id": task_id,
            "output_path": result.output_path,
            "measured_lufs": result.measured_lufs,
            "peak_dbfs": result.peak_dbfs,
            "duration_ms": result.duration_ms,
        }), 202

    def audio_preview_cue(project_id: str) -> Any:
        """Synthesize cached single-cue TTS preview metadata."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body(optional=True)
        cue_id = str(body.get("cue_id") or "")
        cue = project.find_cue(cue_id)
        if cue is None:
            raise KeyError(f"Cue {cue_id!r} not found.")
        voice = _resolve_cue_voice(project, cue, body)
        proxy_dir = _project_audio_dir(rt, project_id, "proxy")
        preview = rt.audio_services.tts_engine.synthesize_single_cue(cue, voice, proxy_dir)
        return jsonify(preview.to_dict())

    def audio_waveform(project_id: str) -> Any:
        """Extract dual-track normalized waveform peaks for the Mini Waveform Timeline."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body(optional=True)
        source = str(body.get("source_audio_path") or project.source_video_path)
        tts_raw = body.get("tts_audio_path")
        tts_path = str(tts_raw) if isinstance(tts_raw, str) and tts_raw.strip() else None
        pps_raw = body.get("peaks_per_second", 50)
        pps = int(pps_raw) if type(pps_raw) is int else 50
        peaks = rt.audio_services.waveform_extractor.extract_dual_tracks(source, tts_path, peaks_per_second=pps)
        return jsonify(peaks.to_dict())

    def audio_models() -> Any:
        """List local ONNX audio models and active hardware execution provider."""
        rt = manager.get()
        probe = rt.audio_services.model_manager.detect_execution_providers()
        models = [
            {
                "model_id": spec.model_id,
                "filename": spec.filename,
                "category": spec.category,
                "size_bytes": spec.size_bytes,
                "installed": rt.audio_services.model_manager.is_model_installed(spec.model_id),
                "description": spec.description,
            }
            for spec in rt.audio_services.model_manager.list_models()
        ]
        return jsonify({
            "active_provider": probe.active_provider,
            "available_providers": list(probe.available_providers),
            "onnxruntime_installed": probe.onnxruntime_installed,
            "models": models,
        })

    bp.add_url_rule("/api/v4/projects/<project_id>/audio/diarize", "audio_diarize", audio_diarize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/isolate-vocals", "audio_isolate", audio_isolate, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/synthesize-tts", "audio_synthesize", audio_synthesize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/mix", "audio_mix", audio_mix, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/preview-cue", "audio_preview_cue", audio_preview_cue, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/waveform", "audio_waveform", audio_waveform, methods=["POST"])
    bp.add_url_rule("/api/v4/audio/models", "audio_models", audio_models, methods=["GET"])


def _resolve_cue_voice(project: ProjectV4, cue: CueV4, body: dict[str, Any]) -> VoiceCastEntry:
    if "voice_entry" in body:
        return VoiceCastEntry.from_dict(body["voice_entry"], "voice_entry")
    if isinstance(body.get("voice_id"), str) and str(body["voice_id"]).strip():
        return VoiceCastEntry(
            voice_id=str(body["voice_id"]).strip(),
            provider=str(body.get("provider") or "edge_tts"),
            pitch=float(body.get("pitch", 0.0)),
            rate=float(body.get("rate", 1.0)),
            volume_db=float(body.get("volume_db", 0.0)),
            clone_ref_audio_path=str(body.get("clone_ref_audio_path") or ""),
        )
    if cue.speaker_id and cue.speaker_id in project.voice_cast:
        return project.voice_cast[cue.speaker_id]
    return VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts")


def _register_cue_interactive_routes(bp: Blueprint, manager: V4RuntimeManager) -> None:
    def cue_preview_tts(project_id: str, cue_id: str) -> Any:
        """Synthesize a single cue and stream audio/wav bytes for instant UI audition."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        cue = project.find_cue(cue_id)
        if cue is None:
            raise KeyError(f"Cue {cue_id!r} not found.")
        body = _json_body(optional=True)
        temp_cue = copy.deepcopy(cue)
        if isinstance(body.get("text"), str) and str(body["text"]).strip():
            temp_cue.translated_text = str(body["text"]).strip()
        voice = _resolve_cue_voice(project, temp_cue, body)
        proxy_dir = _project_audio_dir(rt, project_id, "proxy")
        preview = rt.audio_services.tts_engine.synthesize_single_cue(temp_cue, voice, proxy_dir)
        wav_bytes = Path(preview.audio_path).read_bytes()
        return Response(wav_bytes, mimetype="audio/wav", headers={"Cache-Control": "no-store"})

    def cue_source_audio(project_id: str, cue_id: str) -> Any:
        """Extract and stream the original video audio slice for a single cue."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        cue = project.find_cue(cue_id)
        if cue is None:
            raise KeyError(f"Cue {cue_id!r} not found.")
        wav_bytes = _extract_source_audio_clip(
            project.source_video_path,
            cue.start_ms,
            cue.end_ms,
            ffmpeg_path=rt.ffmpeg_path,
        )
        return Response(wav_bytes, mimetype="audio/wav", headers={"Cache-Control": "no-store"})

    def cue_shorten(project_id: str, cue_id: str) -> Any:
        """Condense a single over-speed Vietnamese cue and persist the updated cues list."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        cue = project.find_cue(cue_id)
        if cue is None:
            raise KeyError(f"Cue {cue_id!r} not found.")
        body = _json_body(optional=True)
        source_text = str(body.get("text") or cue.translated_text).strip()
        shortened = _condense_vietnamese_text(source_text, target_ratio=0.72)
        if rt.llm_provider is not None and source_text:
            try:
                reply = rt.llm_provider.complete(
                    "Rút ngắn câu phụ đề tiếng Việt cho vừa thời lượng đọc; giữ nguyên ý và xưng hô. Chỉ trả về câu đã rút ngắn.",
                    source_text,
                ).strip()
                if reply and len(reply) < len(source_text):
                    shortened = reply.splitlines()[0].strip()
            except Exception as exc:  # noqa: BLE001 — fallback cleanly to deterministic condenser
                _LOG.debug("LLM single-cue shorten unavailable; using deterministic condenser: %s", exc)
        cue.translated_text = shortened
        cue.formatted_lines = [shortened] if shortened else []
        window_ms = max(250, cue.end_ms - cue.start_ms)
        est_ms = max(350, len(shortened) * 58)
        cue.tts.duration_ms = min(window_ms, est_ms)
        cue.tts.speed_ratio = round(max(1.0, min(1.25, est_ms / float(window_ms))), 2)
        cue.tts.auto_shortened_count = min(10, cue.tts.auto_shortened_count + 1)
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        saved_cue = saved.find_cue(cue_id) or cue
        return jsonify({
            "project_id": saved.project_id,
            "cue": saved_cue.to_dict(),
            "cues": [item.to_dict() for item in saved.cues],
            "shortened": True,
        })

    bp.add_url_rule(
        "/api/v4/projects/<project_id>/cues/<cue_id>/preview-tts",
        "cue_preview_tts",
        cue_preview_tts,
        methods=["POST"],
    )
    bp.add_url_rule(
        "/api/v4/projects/<project_id>/cues/<cue_id>/source-audio",
        "cue_source_audio",
        cue_source_audio,
        methods=["GET"],
    )
    bp.add_url_rule(
        "/api/v4/projects/<project_id>/cues/<cue_id>/shorten",
        "cue_shorten",
        cue_shorten,
        methods=["POST"],
    )


def _register_qc_series_style_batch_routes(bp: Blueprint, manager: V4RuntimeManager) -> None:
    def qc_analyze(project_id: str) -> Any:
        """Run Pre-Publish QC Guard analysis across all 6 rule groups."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        profile = rt.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        report = rt.mcp_runtime.qc_analyzer.analyze(project, series_profile=profile)
        project.qc_report = report
        project.updated_at = _now_iso()
        rt.registry.projects.save(project)
        rt.registry.event_bus.publish("v4.qc.completed", project_id, stage="qc", progress_pct=100.0, payload=report.to_dict())
        return jsonify({"project_id": project_id, "qc_report": report.to_dict()})

    def qc_autofix(project_id: str) -> Any:
        """Run automated multi-round QC repair on auto-fixable issues."""
        rt = manager.get()
        project = _require_project(rt, project_id)
        body = _json_body(optional=True)
        issue_ids = body.get("issue_ids")
        if issue_ids is not None and (
            not isinstance(issue_ids, list)
            or not all(isinstance(item, str) for item in cast("list[object]", issue_ids))
        ):
            raise ContractValidationError("must be a list of strings or null", "issue_ids")
        max_rounds = body.get("max_rounds", 2)
        if type(max_rounds) is not int or not 1 <= max_rounds <= 5:
            raise ContractValidationError("must be an integer between 1 and 5", "max_rounds")
        profile = rt.registry.series_profiles.get(project.series_profile_id) if project.series_profile_id else None
        fix_report = rt.mcp_runtime.qc_fixer.auto_fix_qc(
            project,
            series_profile=profile,
            max_rounds=max_rounds,
            issue_ids=cast("list[str] | None", issue_ids),
        )
        saved = rt.registry.projects.save(fix_report.project)
        rt.registry.event_bus.publish("v4.qc.completed", project_id, stage="autofix", progress_pct=100.0)
        return jsonify({
            "project": saved.to_dict(),
            "fixed_issue_ids": fix_report.fixed_issue_ids,
            "before_score": fix_report.before_score,
            "after_score": fix_report.after_score,
            "rounds_run": fix_report.rounds_run,
        })

    def series_collection() -> Any:
        """List or create Series Profiles."""
        rt = manager.get()
        if request.method == "GET":
            items = [item.to_dict() for item in rt.registry.series_profiles.list_all()]
            return jsonify({"series_profiles": items, "total": len(items)})
        body = _json_body()
        profile = SeriesProfileV4.from_dict(body.get("series_profile", body))
        profile.updated_at = _now_iso()
        saved = rt.registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()}), 201

    def series_item(profile_id: str) -> Any:
        """Get, update, or delete one Series Profile."""
        rt = manager.get()
        if request.method == "GET":
            return jsonify({"series_profile": _require_series(rt, profile_id).to_dict()})
        if request.method == "DELETE":
            if not rt.registry.series_profiles.delete(profile_id):
                raise KeyError(f"Series profile {profile_id!r} not found.")
            return jsonify({"deleted": True, "profile_id": profile_id})
        body = _json_body()
        payload = dict(require_mapping(body.get("series_profile", body), "series_profile"))
        payload["profile_id"] = profile_id
        profile = SeriesProfileV4.from_dict(payload)
        profile.updated_at = _now_iso()
        saved = rt.registry.series_profiles.save(profile)
        return jsonify({"series_profile": saved.to_dict()})

    def series_apply(profile_id: str, project_id: str) -> Any:
        """Apply a Series Profile's zones, style, voice cast, and audio config to a project."""
        rt = manager.get()
        profile = _require_series(rt, profile_id)
        project = _require_project(rt, project_id)
        project.series_profile_id = profile.profile_id
        project.ocr_zones = copy.deepcopy(profile.ocr_zones)
        project.blur_zones = copy.deepcopy(profile.blur_zones)
        project.subtitle_style_preset = copy.deepcopy(profile.subtitle_style_preset)
        project.voice_cast = copy.deepcopy(profile.voice_cast)
        project.audio_config = copy.deepcopy(profile.audio_config)
        project.updated_at = _now_iso()
        saved = rt.registry.projects.save(project)
        rt.registry.event_bus.publish(
            "v4.project.updated", project_id, stage="series_apply", message=f"Applied {profile.series_name}"
        )
        return jsonify({"project": saved.to_dict()})

    def series_continuity_sync(profile_id: str) -> Any:
        """Extract episode summary, characters, and pronoun rules into Series Continuity Memory."""
        rt = manager.get()
        profile = _require_series(rt, profile_id)
        body = _json_body()
        project_id = body.get("project_id")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ContractValidationError("project_id is required", "project_id")
        project = _require_project(rt, project_id)
        updated = rt.mcp_runtime.continuity_service.update_memory_from_episode(profile, project)
        saved = rt.registry.series_profiles.save(updated)
        return jsonify({"series_profile": saved.to_dict()})

    def style_collection() -> Any:
        """List or save portable v4 subtitle style presets."""
        rt = manager.get()
        if request.method == "GET":
            items = [item.to_dict() for item in rt.registry.style_presets.list_all()]
            return jsonify({"style_presets": items, "total": len(items)})
        body = _json_body()
        preset = StylePresetFileV4.from_dict(body.get("style_preset", body))
        saved = rt.registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_export(preset_id: str) -> Any:
        """Export one style preset as validated style_preset.json."""
        rt = manager.get()
        preset = rt.registry.style_presets.get(preset_id)
        if preset is None:
            raise KeyError(f"Style preset {preset_id!r} not found.")
        return jsonify(preset.to_dict())

    def style_import() -> Any:
        """Import and validate a portable style_preset.json payload."""
        rt = manager.get()
        body = _json_body()
        preset = StylePresetFileV4.from_dict(body.get("style_preset", body))
        saved = rt.registry.style_presets.save(preset)
        return jsonify({"style_preset": saved.to_dict()}), 201

    def style_delete(preset_id: str) -> Any:
        """Delete a user style preset."""
        rt = manager.get()
        if not rt.registry.style_presets.delete(preset_id):
            raise KeyError(f"Style preset {preset_id!r} not found.")
        return jsonify({"deleted": True, "preset_id": preset_id})

    def batch_collection() -> Any:
        """List batch render jobs or start/resume a crash-resilient batch render job."""
        rt = manager.get()
        if request.method == "GET":
            jobs = rt.mcp_runtime.batch_orchestrator.list_jobs()
            return jsonify({"jobs": jobs, "total": len(jobs)})
        body = _json_body()
        raw_tabs = body.get("tab_ids")
        tab_ids = cast("list[str] | None", raw_tabs) if isinstance(raw_tabs, list) else None
        job = rt.mcp_runtime.batch_orchestrator.start_batch(
            tab_ids=tab_ids,
            folder_path=str(body["folder_path"]) if isinstance(body.get("folder_path"), str) else None,
            series_profile_id=str(body["series_profile_id"]) if isinstance(body.get("series_profile_id"), str) else None,
            output_dir=str(body["output_dir"]) if isinstance(body.get("output_dir"), str) else None,
            resume_job_id=str(body["resume_job_id"]) if isinstance(body.get("resume_job_id"), str) else None,
            auto_fix_qc=bool(body.get("auto_fix_qc", True)),
            max_qc_rounds=int(body.get("max_qc_rounds", 2)),
            update_continuity=bool(body.get("update_continuity", True)),
            run_async=bool(body.get("run_async", True)),
        )
        return jsonify({"job": job}), 202

    def batch_item(job_id: str) -> Any:
        """Inspect status and stage checkpoints of a batch render job."""
        rt = manager.get()
        return jsonify({"job": rt.mcp_runtime.batch_orchestrator.get_job_status(job_id)})

    def batch_cancel(job_id: str) -> Any:
        """Cancel a running or queued batch render job."""
        rt = manager.get()
        return jsonify({"job": rt.mcp_runtime.batch_orchestrator.cancel_job(job_id)})

    bp.add_url_rule("/api/v4/projects/<project_id>/qc/analyze", "qc_analyze", qc_analyze, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/qc/autofix", "qc_autofix", qc_autofix, methods=["POST"])
    bp.add_url_rule("/api/v4/series-profiles", "series_collection", series_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>", "series_item", series_item, methods=["GET", "PUT", "DELETE"])
    bp.add_url_rule("/api/v4/series-profiles/<profile_id>/apply/<project_id>", "series_apply", series_apply, methods=["POST"])
    bp.add_url_rule(
        "/api/v4/series-profiles/<profile_id>/continuity/sync",
        "series_continuity_sync",
        series_continuity_sync,
        methods=["POST"],
    )
    bp.add_url_rule("/api/v4/style-presets", "style_collection", style_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>/export", "style_export", style_export, methods=["GET"])
    bp.add_url_rule("/api/v4/style-presets/import", "style_import", style_import, methods=["POST"])
    bp.add_url_rule("/api/v4/style-presets/<preset_id>", "style_delete", style_delete, methods=["DELETE"])
    bp.add_url_rule("/api/v4/batch-jobs", "batch_collection", batch_collection, methods=["GET", "POST"])
    bp.add_url_rule("/api/v4/batch-jobs/<job_id>", "batch_item", batch_item, methods=["GET"])
    bp.add_url_rule("/api/v4/batch-jobs/<job_id>/cancel", "batch_cancel", batch_cancel, methods=["POST"])


def _register_event_routes(bp: Blueprint, manager: V4RuntimeManager) -> None:
    def stream_events() -> Any:
        """Stream real-time v4 progress and completion events over Server-Sent Events."""
        rt = manager.get()
        project_id = request.args.get("project_id") or None
        raw_after = request.headers.get("Last-Event-ID") or request.args.get("after_seq") or "0"
        try:
            after_seq = max(0, int(raw_after))
        except ValueError:
            after_seq = 0
        once = request.args.get("once") == "1"

        def generate() -> Iterator[str]:
            hello = V4Event(
                seq=after_seq,
                event_type="v4.hello",
                project_id=project_id or "",
                message="connected",
                timestamp=_now_iso(),
            )
            yield hello.to_sse()
            cursor = after_seq
            bus = rt.registry.event_bus
            while True:
                pending = bus.history(after_seq=cursor, project_id=project_id)
                for event in pending:
                    cursor = event.seq
                    yield event.to_sse()
                if once:
                    return
                if bus.closed:
                    return
                before = cursor
                latest = bus.wait_for(cursor, timeout=15.0)
                if latest == before:
                    yield ": keep-alive\n\n"

        return Response(
            stream_with_context(generate()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    bp.add_url_rule("/api/v4/events", "stream_events", stream_events, methods=["GET"])


def create_v4_blueprint(manager: V4RuntimeManager, *, context: Any = None) -> Blueprint:
    """Create the unified production Flask Blueprint ``v4``."""
    bp = Blueprint("v4", __name__)

    def handle_validation(error: Exception) -> Any:
        return jsonify({"error": str(error)}), 400

    def handle_not_found(error: Exception) -> Any:
        message = error.args[0] if error.args else str(error)
        return jsonify({"error": str(message)}), 404

    def handle_pipeline_error(error: AudioPipelineError) -> Any:
        return jsonify({"error": str(error)}), 500

    bp.register_error_handler(ContractValidationError, handle_validation)
    bp.register_error_handler(ValueError, handle_validation)
    bp.register_error_handler(KeyError, handle_not_found)
    bp.register_error_handler(FileNotFoundError, handle_not_found)
    bp.register_error_handler(AudioPipelineError, handle_pipeline_error)

    _register_project_routes(bp, manager, context)
    _register_visual_routes(bp, manager)
    _register_audio_routes(bp, manager)
    _register_cue_interactive_routes(bp, manager)
    _register_qc_series_style_batch_routes(bp, manager)
    _register_event_routes(bp, manager)
    return bp


class V4ApiAdapter:
    """Host handle exposed as ``app.v4_api`` mirroring ``editor_api`` and ``uploader_api``."""

    def __init__(self, manager: V4RuntimeManager, blueprint: Blueprint) -> None:
        self.manager = manager
        self.blueprint = blueprint

    def runtime(self) -> V4LiveRuntime:
        return self.manager.get()

    def any_active(self) -> bool:
        try:
            jobs = self.manager.get().mcp_runtime.batch_orchestrator.list_jobs()
        except Exception:  # noqa: BLE001 — status probe must not crash shutdown/update checks
            return False
        return any(item.get("status") in {"queued", "running"} for item in jobs)

    def shutdown(self) -> None:
        try:
            rt = self.manager.get()
        except Exception:  # noqa: BLE001 — ignore shutdown errors
            return
        rt.registry.event_bus.close()


def register(context: Any) -> V4ApiAdapter:
    """Wire the live v4.0 runtime and Flask Blueprint onto the host application context."""
    llm_provider = V3HostLlmProvider(context)
    manager = V4RuntimeManager(
        config_dir_getter=lambda: str(context.config_dir),
        ffmpeg_getter=lambda: context.ffmpeg(),
        ffprobe_getter=lambda: context.ffprobe(),
        fonts_dir_getter=lambda: os.path.join(str(context.resource_dir), "static", "fonts"),
        llm_provider=llm_provider,
    )
    bp = create_v4_blueprint(manager, context=context)
    context.flask_app.register_blueprint(bp)
    return V4ApiAdapter(manager, bp)


__all__ = [
    "V4ApiAdapter",
    "create_v4_blueprint",
    "register",
]
