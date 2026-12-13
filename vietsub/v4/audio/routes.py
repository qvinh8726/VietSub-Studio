"""Optional Flask Blueprint exposing real v4 audio pipeline routes for Agent 5 wiring."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flask import Blueprint, jsonify, request

from vietsub.v4.audio._dsp import AudioPipelineError, resolve_within_dir
from vietsub.v4.audio.diarization import SpeakerDiarizer, VoiceCaster
from vietsub.v4.audio.mixer import HybridAudioMixer
from vietsub.v4.audio.model_manager import AudioModelManager
from vietsub.v4.audio.tts_engine import MultiVoiceTtsEngine
from vietsub.v4.audio.vocal_separation import HybridBedBuilder, VocalSeparator
from vietsub.v4.audio.waveform import WaveformPeakExtractor
from vietsub.v4.contracts.common import ContractValidationError, require_mapping
from vietsub.v4.contracts.events import V4EventBus
from vietsub.v4.contracts.project import ProjectV4, VoiceCastEntry
from vietsub.v4.interfaces.storage import IProjectV4Repository, ISeriesProfileRepository
from vietsub.v4.interfaces.visual import ProgressFn


@dataclass(frozen=True)
class AudioPipelineServices:
    """Bundled real v4 audio services wired into :func:`create_audio_blueprint`."""

    projects: IProjectV4Repository
    event_bus: V4EventBus
    work_root: Path
    model_manager: AudioModelManager
    diarizer: SpeakerDiarizer
    voice_caster: VoiceCaster
    vocal_isolator: VocalSeparator
    hybrid_bed_builder: HybridBedBuilder
    tts_engine: MultiVoiceTtsEngine
    audio_mixer: HybridAudioMixer
    waveform_extractor: WaveformPeakExtractor
    series_profiles: ISeriesProfileRepository | None = None


def create_default_audio_services(
    projects: IProjectV4Repository,
    event_bus: V4EventBus,
    work_root: str | Path,
    *,
    models_dir: str | Path | None = None,
    series_profiles: ISeriesProfileRepository | None = None,
    ffmpeg_path: str | None = None,
) -> AudioPipelineServices:
    """Construct a complete, ready-to-wire :class:`AudioPipelineServices` container."""
    root = Path(work_root).resolve()
    model_dir = Path(models_dir).resolve() if models_dir is not None else (root / "models")
    manager = AudioModelManager(model_dir)
    bed_builder = HybridBedBuilder(ffmpeg_path=ffmpeg_path)
    return AudioPipelineServices(
        projects=projects,
        event_bus=event_bus,
        work_root=root,
        model_manager=manager,
        diarizer=SpeakerDiarizer(model_manager=manager, ffmpeg_path=ffmpeg_path),
        voice_caster=VoiceCaster(),
        vocal_isolator=VocalSeparator(
            model_manager=manager,
            cache_dir=root / "stem_cache",
            ffmpeg_path=ffmpeg_path,
        ),
        hybrid_bed_builder=bed_builder,
        tts_engine=MultiVoiceTtsEngine(cache_dir=root / "tts_proxy_cache", ffmpeg_path=ffmpeg_path),
        audio_mixer=HybridAudioMixer(bed_builder=bed_builder, ffmpeg_path=ffmpeg_path),
        waveform_extractor=WaveformPeakExtractor(ffmpeg_path=ffmpeg_path),
        series_profiles=series_profiles,
    )


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _project_or_404(services: AudioPipelineServices, project_id: str) -> ProjectV4:
    project = services.projects.get(project_id)
    if project is None:
        raise KeyError(f"Project {project_id!r} not found.")
    return project


def _project_audio_dir(services: AudioPipelineServices, project_id: str, sub: str) -> Path:
    proj_dir = resolve_within_dir(services.work_root, project_id)
    target = resolve_within_dir(proj_dir, sub)
    target.mkdir(parents=True, exist_ok=True)
    return target


def _progress_emitter(
    event_bus: V4EventBus,
    project_id: str,
    task_id: str,
    stage: str,
) -> ProgressFn:
    def emit(pct: float, msg: str) -> None:
        event_bus.publish(
            "v4.audio.progress",
            project_id,
            task_id=task_id,
            stage=stage,
            progress_pct=pct,
            message=msg,
        )

    return emit


def _optional_json_body() -> dict[str, Any]:
    if not request.data:
        return {}
    raw: object = request.get_json(silent=True)
    return dict(require_mapping(raw, "body"))


def _register_core_audio_routes(bp: Blueprint, services: AudioPipelineServices) -> None:
    def audio_diarize(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _optional_json_body()
        source = str(body.get("audio_path") or project.source_video_path)
        result = services.diarizer.diarize_with_profiles(
            source,
            project.cues,
            on_progress=_progress_emitter(services.event_bus, project_id, task_id, "diarize"),
        )
        series = (
            services.series_profiles.get(project.series_profile_id)
            if services.series_profiles is not None and project.series_profile_id
            else None
        )
        cast_result = services.voice_caster.cast_speakers(
            result.profiles,
            result.cues,
            series_profile=series,
            existing_voice_cast=project.voice_cast,
        )
        project.cues = cast_result.cues
        project.voice_cast = cast_result.voice_cast
        project.updated_at = _now_iso()
        saved = services.projects.save(project)
        services.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="diarize", progress_pct=100.0)
        return (
            jsonify({
                "task_id": task_id,
                "backend": result.backend,
                "profiles": {k: v.to_dict() for k, v in result.profiles.items()},
                "voice_cast": {k: v.to_dict() for k, v in saved.voice_cast.items()},
                "cues": [cue.to_dict() for cue in saved.cues],
            }),
            202,
        )

    def audio_isolate(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _optional_json_body()
        source = str(body.get("audio_path") or project.source_video_path)
        stems_dir = _project_audio_dir(services, project_id, "stems")
        result, meta = services.vocal_isolator.isolate_with_metadata(
            source,
            str(stems_dir),
            project.audio_config,
            on_progress=_progress_emitter(services.event_bus, project_id, task_id, "isolate"),
        )
        services.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="isolate", progress_pct=100.0)
        return (
            jsonify({
                "task_id": task_id,
                "vocals_path": result.vocals_path,
                "instrumental_path": result.instrumental_path,
                "model_name": result.model_name,
                "duration_ms": result.duration_ms,
                "backend": meta.backend,
                "cache_hit": meta.cache_hit,
                "warnings": list(meta.warnings),
            }),
            202,
        )

    def audio_synthesize(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        task_id = uuid.uuid4().hex[:16]
        tts_dir = _project_audio_dir(services, project_id, "tts")
        project.cues = services.tts_engine.synthesize_cues(
            project.cues,
            project.voice_cast,
            project.audio_config,
            str(tts_dir),
            on_progress=_progress_emitter(services.event_bus, project_id, task_id, "tts"),
        )
        project.updated_at = _now_iso()
        saved = services.projects.save(project)
        services.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="tts", progress_pct=100.0)
        return jsonify({"task_id": task_id, "cues": [cue.to_dict() for cue in saved.cues]}), 202

    def audio_mix(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        task_id = uuid.uuid4().hex[:16]
        body = _optional_json_body()
        source = str(body.get("audio_path") or project.source_video_path)
        inst_raw = body.get("instrumental_path")
        inst_path = str(inst_raw) if isinstance(inst_raw, str) and inst_raw.strip() else None
        mix_dir = _project_audio_dir(services, project_id, "mix")
        out_wav = mix_dir / "master.wav"
        result = services.audio_mixer.mix_tracks(
            source,
            inst_path,
            project.cues,
            project.audio_config,
            str(out_wav),
            on_progress=_progress_emitter(services.event_bus, project_id, task_id, "mix"),
        )
        project.qc_report.measured_lufs = result.measured_lufs
        project.qc_report.true_peak_dbtp = result.peak_dbfs
        project.updated_at = _now_iso()
        services.projects.save(project)
        services.event_bus.publish("v4.audio.completed", project_id, task_id=task_id, stage="mix", progress_pct=100.0)
        return (
            jsonify({
                "task_id": task_id,
                "output_path": result.output_path,
                "measured_lufs": result.measured_lufs,
                "peak_dbfs": result.peak_dbfs,
                "duration_ms": result.duration_ms,
            }),
            202,
        )

    bp.add_url_rule("/api/v4/projects/<project_id>/audio/diarize", "audio_diarize", audio_diarize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/isolate-vocals", "audio_isolate", audio_isolate, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/synthesize-tts", "audio_synthesize", audio_synthesize, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/mix", "audio_mix", audio_mix, methods=["POST"])


def _register_utility_audio_routes(bp: Blueprint, services: AudioPipelineServices) -> None:
    def audio_preview_cue(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        body = _optional_json_body()
        cue_id = str(body.get("cue_id") or "")
        cue = project.find_cue(cue_id)
        if cue is None:
            raise KeyError(f"Cue {cue_id!r} not found.")
        if "voice_entry" in body:
            voice = VoiceCastEntry.from_dict(body["voice_entry"], "voice_entry")
        elif cue.speaker_id and cue.speaker_id in project.voice_cast:
            voice = project.voice_cast[cue.speaker_id]
        else:
            voice = VoiceCastEntry(voice_id="vi-VN-NamMinhNeural", provider="edge_tts")
        proxy_dir = _project_audio_dir(services, project_id, "proxy")
        preview = services.tts_engine.synthesize_single_cue(cue, voice, proxy_dir)
        return jsonify(preview.to_dict())

    def audio_waveform(project_id: str) -> Any:
        project = _project_or_404(services, project_id)
        body = _optional_json_body()
        source = str(body.get("source_audio_path") or project.source_video_path)
        tts_raw = body.get("tts_audio_path")
        tts_path = str(tts_raw) if isinstance(tts_raw, str) and tts_raw.strip() else None
        pps_raw = body.get("peaks_per_second", 50)
        pps = int(pps_raw) if type(pps_raw) is int else 50
        peaks = services.waveform_extractor.extract_dual_tracks(source, tts_path, peaks_per_second=pps)
        return jsonify(peaks.to_dict())

    def audio_models() -> Any:
        probe = services.model_manager.detect_execution_providers()
        models = [
            {
                "model_id": spec.model_id,
                "filename": spec.filename,
                "category": spec.category,
                "size_bytes": spec.size_bytes,
                "installed": services.model_manager.is_model_installed(spec.model_id),
                "description": spec.description,
            }
            for spec in services.model_manager.list_models()
        ]
        return jsonify({
            "active_provider": probe.active_provider,
            "available_providers": list(probe.available_providers),
            "onnxruntime_installed": probe.onnxruntime_installed,
            "models": models,
        })

    bp.add_url_rule("/api/v4/projects/<project_id>/audio/preview-cue", "audio_preview_cue", audio_preview_cue, methods=["POST"])
    bp.add_url_rule("/api/v4/projects/<project_id>/audio/waveform", "audio_waveform", audio_waveform, methods=["POST"])
    bp.add_url_rule("/api/v4/audio/models", "audio_models", audio_models, methods=["GET"])


def create_audio_blueprint(services: AudioPipelineServices) -> Blueprint:
    """Create the Flask Blueprint exposing Agent 2's v4 audio pipeline routes."""
    bp = Blueprint("v4_audio", __name__)

    def handle_bad_request(error: Exception) -> Any:
        return jsonify({"error": str(error)}), 400

    def handle_not_found(error: Exception) -> Any:
        message = error.args[0] if error.args else str(error)
        return jsonify({"error": str(message)}), 404

    def handle_pipeline_error(error: AudioPipelineError) -> Any:
        return jsonify({"error": str(error)}), 500

    bp.register_error_handler(ContractValidationError, handle_bad_request)
    bp.register_error_handler(ValueError, handle_bad_request)
    bp.register_error_handler(KeyError, handle_not_found)
    bp.register_error_handler(FileNotFoundError, handle_not_found)
    bp.register_error_handler(AudioPipelineError, handle_pipeline_error)

    _register_core_audio_routes(bp, services)
    _register_utility_audio_routes(bp, services)
    return bp


__all__ = [
    "AudioPipelineServices",
    "create_audio_blueprint",
    "create_default_audio_services",
]
