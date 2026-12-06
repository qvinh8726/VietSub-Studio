"""What follows a finished VietSub job: publish pack, source cleanup and the Auto Edit / Publish Hub chain."""
import copy
import json
import os
import time
from threading import current_thread

from vietsub import channel_presets, publish, redaction, storage
from vietsub import manifest as project_manifest
from vietsub.core.context import HOST as host


def _reserve_pipeline_job(job_id, paths=()):
    if not job_id:
        return
    normalized = {storage.canonical(path) for path in paths if isinstance(path, str) and path}
    with host.pipeline_state_lock:
        host.pipeline_inflight_jobs.add(job_id)
        if normalized:
            host.pipeline_inflight_paths[job_id] = host.pipeline_inflight_paths.get(job_id, set()) | normalized


def _release_pipeline_job(job_id):
    if not job_id:
        return
    with host.pipeline_state_lock:
        host.pipeline_inflight_jobs.discard(job_id)
        host.pipeline_inflight_paths.pop(job_id, None)


def pipeline_uses_job(job_id):
    with host.pipeline_state_lock:
        return job_id in host.pipeline_inflight_jobs


def pipeline_any_active():
    with host.pipeline_state_lock:
        if host.pipeline_inflight_jobs:
            return True
        live = {th for th in host.pipeline_publish_threads if th.is_alive()}
        host.pipeline_publish_threads.intersection_update(live)
        return bool(live)


def pipeline_protected_paths():
    with host.pipeline_state_lock:
        return set().union(*host.pipeline_inflight_paths.values()) if host.pipeline_inflight_paths else set()


def editor_uses_job(job_id):
    adapter = host.editor_api
    upload = host.uploader_api
    return bool(
        (adapter and adapter.jobs.active(job_id))
        or (upload and upload.active(job_id))
        or host.pipeline_uses_job(job_id)
    )


def editor_protected_paths():
    adapter = host.editor_api
    paths = adapter.jobs.protected_paths() if adapter else set()
    upload = host.uploader_api
    return paths | (upload.protected_paths() if upload else set()) | host.pipeline_protected_paths()


@host.late_decorator("browser_automation")
def generate_publish_pack(project, translation_config):
    prompt = publish.build_prompt(host.read_text_file(project["translated_srt"]), project["project_name"])
    host.check_cancel_requested()
    if translation_config["provider"] == "notebook":
        response = host.request_notebook_completion(translation_config, prompt)
    else:
        response = host.request_translation_completion(translation_config, [
            {"role": "system", "content": "Bạn là biên tập viên video tiếng Việt. Chỉ trả về JSON hợp lệ."},
            {"role": "user", "content": prompt},
        ], stream=False)
    metadata = publish.parse_response(response)
    host.check_cancel_requested()
    destination = os.path.join(project["project_dir"], project["project_name"] + ".publish.json")
    host.write_text_atomic(destination, json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
    project["publish_metadata"] = destination
    try:
        project_manifest.save_project(project, metadata=metadata, status="success")
    except (OSError, ValueError) as manifest_error:
        host.log_to_app(f"Publish pack đã lưu; chưa đồng bộ manifest Workbench: {manifest_error}", "error")
    host.log_to_app(f"Đã tạo gói dữ liệu xuất bản: {destination}")
    return destination


def auto_cleanup_source_video(project, config):
    if config.get("auto_delete_source_video") is not True:
        return 0
    # Revalidate subtitles before any destructive operation, even when called
    # independently. A cleaned result keeps subtitle readiness across restarts.
    host.validate_project_result(project)
    with host.operation_admission_lock, host.queue_state_lock:
        protected = host.editor_protected_paths()
        for job in host.workflow_jobs:
            if job["id"] != host.current_job_id:
                protected.update(storage.video_paths(job))
        paths = storage.video_paths({"result": project}) - protected
        items = storage.inventory(paths)
        freed, errors = storage.delete_inventory(items)
        host.DISK_USAGE_CACHE.clear()
        project["source_video_deleted"] = not os.path.isfile(project["video"])
        project["source_cleanup_bytes"] = freed
        project["source_cleanup_errors"] = errors
    failed_paths = {entry["path"] for entry in errors}
    if items:
        with host.preview_registry_lock:
            for preview_id, preview in list(host.preview_registry.items()):
                path = preview.get("source_video")
                if path and storage.canonical(path) in items and storage.canonical(path) not in failed_paths:
                    host.preview_registry.pop(preview_id, None)
    for error in errors:
        host.log_to_app(f"Chưa dọn được video nguồn: {error['error']}", "error")
    if freed:
        host.log_to_app(f"Đã dọn video nguồn, giải phóng {host.format_megabytes(freed)}; giữ phụ đề.")
    return freed


def _update_pipeline_status(job_id, result, updates):
    """Persist pipeline stage status in both project manifest and queue snapshot safely."""
    now = int(time.time())
    merged = {}
    try:
        with project_manifest.LOCK:
            target = project_manifest.path_for(result)
            value = project_manifest.snapshot(result)
            stage = copy.deepcopy(value.get("stages", {}).get("pipeline") or {})
            stage.update(updates)
            stage["updated_at"] = now
            value["stages"]["pipeline"] = stage
            value["updated_at"] = now
            project_manifest.write_atomic(target, value)
            merged = stage
    except (OSError, ValueError):
        merged = {**updates, "updated_at": now}
    with host.queue_state_lock:
        for item in host.workflow_jobs:
            if item["id"] == job_id:
                existing = copy.deepcopy(item.get("pipeline") or {})
                existing.update(merged)
                item["pipeline"] = existing
                host.queue_revision += 1
                try:
                    host.persist_queue_state_locked()
                except (OSError, UnicodeError):
                    pass
                break
    return merged


def maybe_trigger_auto_pipeline(job_id, *, pre_reserved=False):
    """Chain VietSub success -> EditorJobs render -> optional UploadQueue after workflow_lock & current_job_id clear."""
    handoff_claimed = False
    result = {}
    pipeline_meta = None
    auto_publish_enabled = False
    try:
        if host.shutdown_event.is_set() or host.update_install_lock.locked():
            return None
        config = host.load_app_config()
        if config.get("auto_edit_after_translate") is not True:
            return None
        editor = host.editor_api
        if editor is None:
            return None

        with host.queue_state_lock:
            job = next((copy.deepcopy(item) for item in host.workflow_jobs if item["id"] == job_id), None)
        if not job or job.get("status") != "success" or not job.get("result_ready"):
            return None
        result = job.get("result") or {}
        if result.get("source_video_deleted") is True:
            host.log_to_app("[Auto Pipeline] Bỏ qua Auto Edit vì video nguồn đã bị xoá.", "error")
            return None

        if not pre_reserved:
            host._reserve_pipeline_job(job_id, storage.candidates(job, keep_srt=False))
            pre_reserved = True

        # Distinguish jobs explicitly enqueued without a preset (channel_preset_pinned=True, id="")
        # from legacy pre-3.2 jobs (channel_preset_pinned=False -> fall back to current active preset).
        requested_preset_id = job.get("channel_preset_id") or ""
        preset_pinned = bool(job.get("channel_preset_pinned", False))
        if preset_pinned:
            preset = (
                channel_presets.get_active_preset(host.CONFIG_DIR, override_id=requested_preset_id)
                if requested_preset_id else None
            )
        else:
            preset = channel_presets.get_active_preset(host.CONFIG_DIR, override_id=requested_preset_id or None)
        auto_publish_requested = config.get("auto_queue_publish") is True

        uploader = host.uploader_api
        uploader_profiles = None
        if uploader is not None:
            try:
                uploader_profiles = uploader.services()[0].list()
            except Exception:
                uploader_profiles = None

        with project_manifest.LOCK:
            snap = project_manifest.snapshot(
                result,
                video_id=job.get("video_id") or "",
                source_url=job.get("source_url") or "",
                status="success",
                geometry_fallback=host.project_geometry_fallback(job),
            )
        inherited_crop = snap.get("crop_box")

        pipeline_warnings = []
        if preset is not None:
            resolved = channel_presets.resolve_preset(
                host.CONFIG_DIR,
                preset,
                uploader_profiles=uploader_profiles,
                project_dir=result.get("project_dir"),
                inherited_crop=inherited_crop,
            )
            render_options = resolved["editor_options"]
            publish_defaults = resolved["publish_defaults"]
            pipeline_warnings.extend(resolved["warnings"])
            preset_id = resolved["preset_id"]
            preset_name = resolved["preset_name"]
        else:
            render_options = copy.deepcopy(snap.get("editor_options") or {})
            if inherited_crop is None and render_options.get("crop_box") is None and render_options.get("mask_mode", "none") != "none":
                render_options["mask_mode"] = "none"
                pipeline_warnings.append("Dự án không có vùng crop OCR; đã tự chuyển chế độ che chữ về Không che.")
            publish_defaults = None
            preset_id = ""
            preset_name = ""
            if requested_preset_id and preset_pinned:
                pipeline_warnings.append("Hồ sơ kênh gắn với job đã bị xoá; dùng cấu hình mặc định.")
            if auto_publish_requested:
                pipeline_warnings.append("Chưa chọn Hồ sơ kênh nên bỏ qua bước tự xếp hàng Publish Hub.")

        auto_publish_enabled = auto_publish_requested and bool(publish_defaults) and uploader is not None
        for warning in pipeline_warnings:
            host.log_to_app(f"[Auto Pipeline] {warning}", "system")

        pipeline_meta = {
            "enabled": True,
            "preset_id": preset_id,
            "preset_name": preset_name,
            "auto_edit": "queued",
            "auto_publish": "pending" if auto_publish_enabled else "disabled",
            "upload_job_ids": [],
            "warnings": list(pipeline_warnings),
            "error": "",
        }

        def after_editor_terminal(task_snapshot, state):
            if state != "success":
                try:
                    host._update_pipeline_status(job_id, result, {
                        "auto_edit": state,
                        "auto_publish": "skipped" if auto_publish_enabled else "disabled",
                        "error": task_snapshot.get("error", ""),
                    })
                finally:
                    host._release_pipeline_job(job_id)
                return
            if not auto_publish_enabled or host.shutdown_event.is_set() or host.update_install_lock.locked():
                try:
                    host._update_pipeline_status(job_id, result, {
                        "auto_edit": "success",
                        "auto_publish": "skipped" if auto_publish_enabled else "disabled",
                    })
                finally:
                    host._release_pipeline_job(job_id)
                return

            def run_auto_publish():
                try:
                    if host.shutdown_event.is_set() or host.update_install_lock.locked():
                        host._update_pipeline_status(job_id, result, {
                            "auto_edit": "success",
                            "auto_publish": "skipped",
                        })
                        return
                    outcome = uploader.enqueue_pipeline_upload(job_id, publish_defaults, preset_id=preset_id)
                    combined_warnings = list(dict.fromkeys([*pipeline_warnings, *(outcome.get("warnings") or [])]))
                    host._update_pipeline_status(job_id, result, {
                        "auto_edit": "success",
                        "auto_publish": outcome.get("status", "skipped"),
                        "upload_job_ids": outcome.get("job_ids", []),
                        "warnings": combined_warnings,
                        "error": outcome.get("error", ""),
                    })
                    if outcome.get("job_ids"):
                        host.log_to_app(
                            f"[Auto Pipeline] Đã tự xếp {len(outcome['job_ids'])} tác vụ Publish Hub "
                            f"({publish_defaults.get('upload_mode', 'assisted')} / {publish_defaults.get('visibility', 'private')})."
                        )
                except Exception as pub_err:
                    safe_msg = redaction.redact_error(pub_err)
                    host.log_to_app(f"[Auto Pipeline] Không thể tự xếp hàng Publish Hub: {safe_msg}", "error")
                    host._update_pipeline_status(job_id, result, {
                        "auto_edit": "success",
                        "auto_publish": "error",
                        "error": safe_msg,
                    })
                finally:
                    host._release_pipeline_job(job_id)
                    with host.pipeline_state_lock:
                        host.pipeline_publish_threads.discard(current_thread())

            worker_thread = host.Thread(target=run_auto_publish, name=f"pipeline-publish-{job_id[:8]}", daemon=True)
            with host.pipeline_state_lock:
                host.pipeline_publish_threads.add(worker_thread)
            try:
                worker_thread.start()
            except Exception:
                with host.pipeline_state_lock:
                    host.pipeline_publish_threads.discard(worker_thread)
                host._release_pipeline_job(job_id)
                raise

        task = editor.enqueue_project_task(
            job_id,
            "render",
            render_options,
            allow_preset_watermark=True,
            pipeline_meta=pipeline_meta,
            after_terminal=after_editor_terminal,
        )
        # Keep job reserved across Gap 2 until after_editor_terminal / run_auto_publish completes.
        handoff_claimed = True
        host._update_pipeline_status(job_id, result, {**pipeline_meta, "editor_task_id": task["id"]})
        host.log_to_app(
            f"[Auto Pipeline] Đã tự đẩy Auto Edit render cho {result.get('project_name') or job_id[:8]}"
            + (f" (Hồ sơ: {preset_name})." if preset_name else ".")
        )
        return task
    except Exception as error:
        safe_msg = redaction.redact_error(error)
        host.log_to_app(f"[Auto Pipeline] Không thể tự chạy Auto Edit: {safe_msg}", "error")
        if result:
            base_meta = pipeline_meta if isinstance(pipeline_meta, dict) else {"enabled": True}
            host._update_pipeline_status(job_id, result, {
                **base_meta,
                "auto_edit": "error",
                "auto_publish": "skipped" if auto_publish_enabled else "disabled",
                "error": safe_msg,
            })
        return None
    finally:
        if pre_reserved and not handoff_claimed:
            host._release_pipeline_job(job_id)
