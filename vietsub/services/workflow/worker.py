"""The queue worker: runs queued VietSub jobs one at a time and prefetches the next download."""
import copy
import os
import time

from vietsub import redaction, storage
from vietsub.core.context import HOST as host
from vietsub.sources import ytdlp_source


def run_single_workflow(video_url, ocr_lang, project_name=None):
    source_url = host.detect_video_source(video_url).url
    host.validate_ocr_lang(ocr_lang)
    if project_name is not None and not isinstance(project_name, str):
        raise ValueError("Tên bộ file không hợp lệ.")
    with host.operation_admission_lock:
        if host.update_install_lock.locked():
            raise RuntimeError("Ứng dụng đang chuẩn bị cập nhật; chưa thể chạy workflow CLI.")
        if host.preview_lock.locked() or not host.workflow_lock.acquire(blocking=False):
            raise RuntimeError("Một tác vụ VietSub Studio khác đang chạy.")
    host.cancel_event.clear()
    host.reset_progress()
    try:
        host.run_workflow_thread(source_url, ocr_lang, project_name, release_workflow_lock=False)
    finally:
        host.cancel_event.clear()
        host.workflow_lock.release()
    return host.progress_snapshot()


def run_prefetch_worker():
    host.workflow_context.quiet = True
    host.workflow_context.detached = True
    host.workflow_context.cancel_event = host.prefetch_cancel_event
    try:
        # Wait until the running job is past its download step so two downloads
        # never run at the same time.
        while not host.prefetch_cancel_event.is_set():
            with host.status_lock:
                status = host.progress_status["status"]
                step = host.progress_status["step"]
            if status != "running":
                return
            if step in {"ocr", "translate"}:
                break
            time.sleep(2)
        if host.prefetch_cancel_event.is_set():
            return

        with host.queue_state_lock:
            target = next(
                (
                    dict(job) for job in host.workflow_jobs
                    if job["status"] == "queued"
                    and not job.get("source_video")
                    and job.get("source_type", "douyin") in host.DOWNLOAD_SOURCE_TYPES
                ),
                None,
            )
            if not target:
                return
            host.prefetch_job_id = target["id"]
        try:
            notebook_url = host.get_translation_browser_url(host.load_app_config())
            downloaded = host.download_video_source(target["source_url"], notebook_url)
        except host.WorkflowCancelled:
            return
        except Exception:
            # Best effort only: the queue worker downloads normally on failure.
            return

        with host.queue_state_lock:
            candidate_jobs = copy.deepcopy(host.workflow_jobs)
            for job in candidate_jobs:
                if job["id"] == target["id"] and job["status"] == "queued":
                    job["source_url"] = downloaded["source_url"]
                    job["video_id"] = downloaded["video_id"]
                    job["source_video"] = downloaded["source_video"]
                    if not job.get("video_title"):
                        job["video_title"] = downloaded.get("video_title", "")
                    try:
                        host.commit_queue_jobs_locked(candidate_jobs)
                    except OSError as error:
                        host.log_to_app(f"Prefetch chưa thể lưu trạng thái hàng đợi: {error}", "error")
                    break
    finally:
        host.prefetch_job_id = ""
        host.workflow_context.quiet = False
        host.workflow_context.detached = False
        host.workflow_context.cancel_event = None


def start_prefetch_thread():
    if host.app.config.get("TESTING") or host.shutdown_event.is_set():
        return
    if host.prefetch_thread and host.prefetch_thread.is_alive():
        return
    host.prefetch_cancel_event.clear()
    host.prefetch_thread = host.Thread(target=host.run_prefetch_worker, daemon=True)
    host.prefetch_thread.start()


def coordinate_prefetch_before_job(job):
    thread = host.prefetch_thread
    if not thread or not thread.is_alive():
        return
    if host.prefetch_job_id == job.get("id"):
        # The prefetch is fetching exactly this job; let it finish and reuse the file.
        thread.join()
    elif not job.get("source_video"):
        # This job needs its own download; stop the unrelated prefetch first.
        host.prefetch_cancel_event.set()
        thread.join()


def missing_runtime_dependencies(source_types):
    source_types = set(source_types or ())
    missing = []
    if not os.path.isfile(host.resolve_videocr_cli()):
        missing.append("VideOCR")
    try:
        translation_config = host.get_translation_runtime_config(require_ready=True)
    except (OSError, UnicodeError, ValueError):
        missing.append("cấu hình dịch")
        translation_config = {"provider": ""}
    # Douyin and Kuaishou pages open in the automation browser, like Notebook translation.
    needs_browser = translation_config.get("provider") == "notebook" or bool(source_types & host.BROWSER_SOURCE_TYPES)
    if needs_browser and not host.resolve_browser_executable():
        missing.append(host.browser_label())
    if source_types & host.YTDLP_SOURCE_TYPES and not ytdlp_source.ytdlp_version():
        missing.append("yt-dlp")
    return missing


def start_workflow_queue():
    with host.operation_admission_lock:
        if host.shutdown_event.is_set():
            raise RuntimeError("Ứng dụng đang đóng; chưa thể chạy hàng đợi.")
        if host.update_install_lock.locked():
            raise RuntimeError("Ứng dụng đang chuẩn bị cập nhật; chưa thể chạy hàng đợi.")
        if host.preview_lock.locked():
            raise RuntimeError("Hãy chờ preview hiện tại chuẩn bị xong trước khi chạy hàng đợi.")
        with host.queue_state_lock:
            has_queued = any(job["status"] == "queued" for job in host.workflow_jobs)
            if not has_queued:
                raise RuntimeError("Hàng đợi chưa có video nào sẵn sàng.")
            queued_sources = {
                job.get("source_type", "douyin")
                for job in host.workflow_jobs
                if job["status"] == "queued"
            }
            missing = [] if host.app.config.get("TESTING") else host.missing_runtime_dependencies(queued_sources)
            if missing:
                raise RuntimeError("Thiếu thành phần bắt buộc: " + ", ".join(missing) + ".")
            if host.queue_worker_thread and host.queue_worker_thread.is_alive():
                return host.queue_worker_thread
            host.queue_worker_thread = host.Thread(target=host.run_queue_worker, daemon=True)
            host.queue_worker_thread.start()
            return host.queue_worker_thread


def run_queue_worker():
    while True:
        with host.queue_state_lock:
            picked = None
            if not host.shutdown_event.is_set():
                picked = next((item for item in host.workflow_jobs if item["status"] == "queued"), None)
            if not picked:
                host.current_job_id = ""
                host.queue_worker_thread = None
                return
            picked_snapshot = {"id": picked["id"], "source_video": picked.get("source_video", "")}
        # Outside the lock: wait for a prefetch of this exact job, or stop an unrelated one.
        host.coordinate_prefetch_before_job(picked_snapshot)
        with host.queue_state_lock:
            if host.shutdown_event.is_set():
                host.current_job_id = ""
                host.queue_worker_thread = None
                return
            candidate_jobs = copy.deepcopy(host.workflow_jobs)
            job = next(
                (
                    item for item in candidate_jobs
                    if item["id"] == picked_snapshot["id"] and item["status"] == "queued"
                ),
                None,
            )
            if not job:
                continue
            job.update({
                "status": "running",
                "error": "",
                "error_code": "",
                "needs_edge_login": False,
                "result_ready": False,
                "started_at": int(time.time()),
            })
            # Clear the previous job's cancel before this job becomes visible as
            # running, so a cancel sent from here on applies to this job.
            host.cancel_event.clear()
            host.current_job_id = job["id"]
            job_data = copy.deepcopy(job)
            try:
                host.commit_queue_jobs_locked(candidate_jobs)
            except OSError as error:
                host.current_job_id = ""
                host.log_to_app(f"Không thể ghi trạng thái bắt đầu job: {error}", "error")
                host.queue_worker_thread = None
                return
        host.workflow_lock.acquire()
        host.reset_progress(job_data["id"])
        stop_worker = False
        try:
            host.start_prefetch_thread()
            host.start_ocr_worker()
            prepared_video = None
            if job_data.get("source_video"):
                prepared_video = {
                    "source_url": job_data["source_url"],
                    "video_id": job_data["video_id"],
                    "source_video": job_data["source_video"],
                    "video_title": job_data.get("video_title", ""),
                    "source_type": job_data.get("source_type", "douyin"),
                }
            host.run_workflow_thread(
                job_data["source_url"],
                job_data["ocr_lang"],
                job_data.get("project_name"),
                prepared_video=prepared_video,
                crop_coords=job_data.get("crop_coords"),
                use_saved_crop=job_data.get("use_saved_crop", True),
                video_resolution=job_data.get("video_resolution"),
                resume_project=job_data.get("result"),
                resume_step=job_data.get("resume_step", "download"),
                channel_preset_id=job_data.get("channel_preset_id") or "",
                channel_preset_pinned=bool(job_data.get("channel_preset_pinned", False)),
                release_workflow_lock=False,
            )
        except host.QueuePersistenceError as error:
            stop_worker = True
            host.log_to_app(str(error), "error")
        except Exception as error:
            try:
                host.update_progress(status="error", error=str(error))
            except host.QueuePersistenceError as persist_error:
                error = persist_error
                stop_worker = True
            host.log_to_app(f"Worker queue gặp lỗi ngoài dự kiến: {error}", "error")
        finally:
            host.cancel_event.clear()
            host.workflow_lock.release()
            should_trigger_pipeline = False
            with host.queue_state_lock:
                candidate_jobs = copy.deepcopy(host.workflow_jobs)
                finished_job = None
                for item in candidate_jobs:
                    if item["id"] == job_data["id"]:
                        item["finished_at"] = int(time.time())
                        finished_job = item
                        break
                if (not stop_worker and finished_job
                        and finished_job.get("status") == "success"
                        and finished_job.get("result_ready")):
                    host._reserve_pipeline_job(job_data["id"], storage.candidates(finished_job, keep_srt=False))
                    should_trigger_pipeline = True
                host.current_job_id = ""
                if stop_worker:
                    host.replace_queue_jobs_locked(candidate_jobs)
                else:
                    try:
                        host.commit_queue_jobs_locked(candidate_jobs, retain_on_failure=True)
                    except OSError as error:
                        stop_worker = True
                        host.log_to_app(f"Không thể lưu thời điểm kết thúc job: {error}", "error")
        if stop_worker:
            if should_trigger_pipeline:
                host._release_pipeline_job(job_data["id"])
            host.queue_worker_thread = None
            return
        if should_trigger_pipeline:
            try:
                host.maybe_trigger_auto_pipeline(job_data["id"], pre_reserved=True)
            except Exception as pipe_error:
                host._release_pipeline_job(job_data["id"])
                host.log_to_app(f"[Auto Pipeline] Lỗi ngoài dự kiến khi chuyển tiếp: {redaction.redact_error(pipe_error)}", "error")
