"""One VietSub job from start to finish: prepare the video, OCR, translate, finalize."""
import copy
import os

from vietsub import channel_presets, redaction
from vietsub.core.context import HOST as host
from vietsub.services.asr import settings as asr_settings
from vietsub.v4 import pipeline_hooks as v4_hooks


class _JobRun:
    """What a job has produced so far. The error handlers read it wherever the job stopped."""

    def __init__(self, video_url, prepared_video):
        self.project = None
        self.video_id = ""
        self.source_url = video_url
        self.source_type = (
            prepared_video.get("source_type", "douyin") if prepared_video else host.source_type_for_url(video_url)
        )

    def write_manifest(self, status, **extra):
        host.write_project_manifest(
            self.project,
            video_id=self.video_id,
            source_url=self.source_url,
            status=status,
            **extra,
        )


def _translation_setup(config, channel_preset_id, channel_preset_pinned):
    """The translation backend for this job, with the glossary of its channel preset."""
    override_glossary_id = None
    if channel_preset_pinned:
        effective_preset = (
            channel_presets.get_active_preset(host.CONFIG_DIR, override_id=channel_preset_id)
            if channel_preset_id else None
        )
    else:
        effective_preset = channel_presets.get_active_preset(host.CONFIG_DIR, override_id=channel_preset_id or None)
    if effective_preset is not None:
        resolved_preset = channel_presets.resolve_preset(host.CONFIG_DIR, effective_preset)
        override_glossary_id = resolved_preset["glossary_id"]
    runtime = host.get_translation_runtime_config(
        config,
        require_ready=True,
        glossary_id=override_glossary_id,
    )
    series_id = config.get("active_series_profile_id") or None
    if series_id:
        context_block = v4_hooks.build_series_translation_context(host.CONFIG_DIR, str(series_id))
        if context_block:
            runtime = dict(runtime)
            runtime["continuity_context"] = context_block
            runtime["series_profile_id"] = str(series_id)
    return runtime


def _resume_project(run, resume_project, resume_step, prepared_video, video_url):
    """Continue from the files an earlier attempt left in the project folder."""
    resume_project = resume_project if isinstance(resume_project, dict) else {}
    required_keys = ("project_name", "project_dir", "video", "raw_srt", "translated_srt")
    if not all(resume_project.get(key) for key in required_keys):
        raise FileNotFoundError("Bộ file cũ không còn đầy đủ để chạy tiếp.")
    project = run.project = dict(resume_project)
    if not os.path.isfile(project["video"]) and os.path.isfile(str(project.get("video_destination") or "")):
        project["video"] = project["video_destination"]
        project["move_source_video"] = False
    project["source_video"] = resume_project.get("source_video", project["video"])
    project["thumbnail"] = resume_project.get("thumbnail", "")
    project["video_destination"] = resume_project.get("video_destination", project["video"])
    project["move_source_video"] = bool(resume_project.get("move_source_video"))
    if not os.path.isdir(project["project_dir"]) or not os.path.isfile(project["video"]):
        raise FileNotFoundError("Video dự án không còn tồn tại để chạy tiếp.")
    run.source_url = prepared_video.get("source_url", video_url) if prepared_video else video_url
    run.video_id = prepared_video.get("video_id", "") if prepared_video else ""
    host.log_to_app(
        "Dùng lại bộ file đã có và tiếp tục từ bước dịch."
        if resume_step == "translate"
        else "Dùng lại video dự án và tiếp tục từ bước OCR."
    )
    host.update_progress(step=resume_step, result=project)


def _obtain_video(run, video_url, prepared_video, notebook_url):
    """The source video of a new job: the prepared preview, or a fresh download. Returns (file, title)."""
    if prepared_video:
        run.source_url = prepared_video["source_url"]
        run.video_id = prepared_video["video_id"]
        video_file = prepared_video["source_video"]
        video_title = prepared_video.get("video_title", "")
        if not os.path.isfile(video_file):
            raise FileNotFoundError("Video preview không còn tồn tại. Hãy tạo lại preview.")
        host.log_to_app("Dùng video đã chuẩn bị từ preview, bỏ qua bước tải lại.")
        return video_file, video_title
    host.reset_download_progress(run.source_type)
    try:
        downloaded = host.download_video_source(video_url, notebook_url)
    finally:
        host.clear_download_progress()
    run.source_url = downloaded["source_url"]
    run.video_id = downloaded["video_id"]
    run.source_type = downloaded.get("source_type", run.source_type)
    return downloaded["source_video"], downloaded.get("video_title", "")


def _start_project(run, video_url, project_name, prepared_video, notebook_url, output_dir):
    """Download step of a new job: get the video and lay out its project folder."""
    host.update_progress(step="download")
    video_file, video_title = _obtain_video(run, video_url, prepared_video, notebook_url)
    host.update_progress(result={"source_video": video_file})
    downloadable = run.source_type in host.DOWNLOAD_SOURCE_TYPES
    run.project = host.prepare_project_files(
        video_file,
        project_name,
        run.video_id,
        video_title=video_title,
        output_dir=output_dir,
        defer_video_move=downloadable and host.should_move_downloaded_source(video_file),
        include_thumbnail=downloadable,
    )
    host.update_progress(result=run.project)


def _record_requested_geometry(project, crop_coords, use_saved_crop, video_resolution):
    if "crop_coords" not in project and not use_saved_crop:
        project["crop_coords"] = host.validate_crop_coords(crop_coords)
    if "video_resolution" not in project and video_resolution:
        resolution = host.validate_video_resolution(video_resolution)
        project["video_resolution"] = {"width": resolution[0], "height": resolution[1]}


def _asr_subtitles(project, ocr_lang, config):
    """The raw subtitles from the speech of the video (ASR, Settings > subtitle_source) instead of OCR."""
    from vietsub.services.asr import base as asr_base
    from vietsub.services.asr import service as asr_service

    settings = asr_settings.from_config(config)
    host.log_to_app(f"Nhận dạng giọng nói (ASR) thay cho OCR: faster-whisper, model {settings.model}.")

    def progress(event):
        if isinstance(event.get("percent"), (int, float)):
            host.report_step_progress(event["percent"], 100)
        if event.get("message") and (event.get("stage") != "asr" or event.get("level") == "warning"):
            host.log_to_app(event["message"], "error" if event.get("level") == "warning" else "system")

    try:
        result = asr_service.transcribe_media(
            project["video"], project["raw_srt"], ffmpeg=host.resolve_ffmpeg_executable(), settings=settings,
            runtime_python=config.get("editor_runtime_python") or None,
            language=settings.language or asr_settings.language_for_ocr(ocr_lang),
            cancel=lambda: host.shutdown_event.is_set() or host.cancel_requested(), progress=progress)
    except asr_base.AsrCancelled:
        host.check_cancel_requested()
        raise
    return result["path"]


def _ocr_step(project, resume_step, ocr_lang, crop_coords, use_saved_crop, video_resolution, config=None):
    """The raw subtitle file: the one already on disk when resuming at translation, else a new OCR or ASR run."""
    if resume_step == "translate":
        raw_srt = project["raw_srt"]
        if not os.path.isfile(raw_srt):
            raise FileNotFoundError("File sub OCR không còn tồn tại để chạy tiếp bước dịch.")
        return raw_srt
    host.update_progress(step="ocr")
    if config is not None and asr_settings.subtitle_source(config) == "asr":
        raw_srt = _asr_subtitles(project, ocr_lang, config)
        host.update_progress(result={**project, "raw_srt": raw_srt})
        return raw_srt
    host.workflow_context.ocr_geometry = None
    raw_srt = host.PROVIDERS.ocr("videocr").recognize(
        project["video"],
        ocr_lang=ocr_lang,
        output_srt=project["raw_srt"],
        crop_coords=crop_coords,
        use_saved_crop=use_saved_crop,
        video_resolution=video_resolution,
    )
    geometry = getattr(host.workflow_context, "ocr_geometry", None)
    if isinstance(geometry, dict):
        project.update(copy.deepcopy(geometry))
    series_id = (config or {}).get("active_series_profile_id") if isinstance(config, dict) else None
    v4_hooks.sync_v4_project_after_ocr(
        project,
        raw_srt,
        config_dir=host.CONFIG_DIR,
        ocr_bboxes_by_index=getattr(host.workflow_context, "ocr_bboxes_by_index", None),
        series_profile_id=str(series_id) if series_id else None,
    )
    host.update_progress(result={**project, "raw_srt": raw_srt})
    return raw_srt


def _translate_step(project, raw_srt, translation_config, ocr_lang):
    host.update_progress(step="translate")
    translated_srt = host.PROVIDERS.translation(translation_config["provider"]).translate_srt(
        raw_srt,
        translation_config,
        output_srt=project["translated_srt"],
        source_lang=ocr_lang,
    )
    host.update_progress(result={"translated_srt": translated_srt})
    return translated_srt


def _finalize(run, raw_srt, translated_srt, config, translation_config):
    """Check the subtitles, move the assets into place and record the finished project."""
    project = run.project
    project["raw_srt"] = raw_srt
    project["translated_srt"] = translated_srt
    host.validate_project_result(project, allow_manual_srt=False)
    project = run.project = host.finalize_project_assets(project, run.video_id)
    host.update_progress(result=project)
    host.validate_project_result(project, allow_manual_srt=False)
    if config.get("generate_publish_metadata") is True:
        host.generate_publish_pack(project, translation_config)
    run.write_manifest("success", reset_manual_srt=True)
    series_id = translation_config.get("series_profile_id") or config.get("active_series_profile_id")
    v4_hooks.sync_v4_project_and_continuity_after_translate(
        project,
        translated_srt,
        config_dir=host.CONFIG_DIR,
        series_profile_id=str(series_id) if series_id else None,
    )


def _clean_source_video(run):
    """Delete the source video after a successful job when Settings asks for it."""
    project = run.project
    fresh_config = host.load_app_config()
    if fresh_config.get("auto_delete_source_video") is not True:
        return
    if fresh_config.get("auto_edit_after_translate") is True:
        host.log_to_app("Đang bật Tự động Auto Edit sau khi dịch nên giữ nguyên video nguồn để render.")
        return
    # Persist the completed subtitle export before unlinking media. A crash
    # during cleanup must not turn valid subtitles into a missing-video job.
    project["source_video_deleted"] = True
    host.update_progress(status="success", step="done", result=project, result_ready=True)
    run.write_manifest("success")
    try:
        host.auto_cleanup_source_video(project, fresh_config)
    except OSError as cleanup_error:
        project["source_video_deleted"] = not os.path.isfile(project["video"])
        project["source_cleanup_errors"] = [{"error": redaction.redact_error(cleanup_error)}]
        host.log_to_app(f"Phụ đề đã xuất; chưa dọn được video nguồn: {cleanup_error}", "error")
    host.update_progress(result=project)
    run.write_manifest("success")


def _record_stopped_job(run, status, error, *, report_failure=False):
    """Leave the reason a job stopped in its project manifest, when it got as far as having a project."""
    if not run.project:
        return
    try:
        run.write_manifest(status, error=str(error))
    except OSError as manifest_error:
        if report_failure:
            host.log_to_app(f"Không thể lưu manifest huỷ job: {manifest_error}", "error")


def run_workflow_thread(
    video_url,
    ocr_lang,
    project_name=None,
    *,
    prepared_video=None,
    crop_coords=None,
    use_saved_crop=True,
    video_resolution=None,
    resume_project=None,
    resume_step="download",
    channel_preset_id="",
    channel_preset_pinned=False,
    release_workflow_lock=True,
):
    run = _JobRun(video_url, prepared_video)
    try:
        host.check_cancel_requested()
        config = host.load_app_config()
        translation_config = _translation_setup(config, channel_preset_id, channel_preset_pinned)
        notebook_url = translation_config.get("notebook_url", "")
        output_dir = host.validate_output_dir(config.get("output_dir", ""))

        if resume_step in {"ocr", "translate"}:
            _resume_project(run, resume_project, resume_step, prepared_video, video_url)
        else:
            _start_project(run, video_url, project_name, prepared_video, notebook_url, output_dir)
        _record_requested_geometry(run.project, crop_coords, use_saved_crop, video_resolution)
        run.write_manifest("processing")
        host.note_video_duration(run.project["video"])

        raw_srt = _ocr_step(run.project, resume_step, ocr_lang, crop_coords, use_saved_crop, video_resolution, config)
        translated_srt = _translate_step(run.project, raw_srt, translation_config, ocr_lang)
        _finalize(run, raw_srt, translated_srt, config, translation_config)
        _clean_source_video(run)
        host.update_progress(result=run.project)

        host.update_progress(status="success", step="done", result_ready=True)
        host.log_to_app("Success! Hoàn thành toàn bộ quy trình.")
    except host.QueuePersistenceError:
        raise
    except host.WorkflowCancelled as e:
        host.update_progress(status="cancelled", error=str(e))
        host.log_to_app(str(e), "error")
        _record_stopped_job(run, "cancelled", e, report_failure=True)
    except host.EdgeLoginRequired as e:
        host.update_progress(status="error", error=str(e))
        try:
            host.update_current_job_metadata(needs_edge_login=True)
        except host.QueuePersistenceError as persist_error:
            raise host.mark_current_job_persistence_error(persist_error) from persist_error
        host.log_to_app(str(e), "error")
        _record_stopped_job(run, "error", e)
    except Exception as e:
        host.update_progress(status="error", error=str(e))
        host.log_to_app(f"Lỗi quy trình: {e}", "error")
        _record_stopped_job(run, "error", e)
    finally:
        host.cancel_event.clear()
        if release_workflow_lock and host.workflow_lock.locked():
            host.workflow_lock.release()
