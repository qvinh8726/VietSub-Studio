"""VietSub workspace endpoints: previews, projects, the job queue, progress and history."""
import copy
import os
import secrets
import sqlite3
import time
import uuid

from flask import Blueprint, Response, jsonify, request, send_file

from vietsub import manifest as project_manifest
from vietsub import storage
from vietsub.api.accepts import accepts
from vietsub.api.schema import Body, Field
from vietsub.core.context import HOST as host

bp = Blueprint("vietsub", __name__)

# Shapes of the JSON bodies; see vietsub/api/schema.py. Rules that need the app's state stay in the routes.
PREVIEW_BODY = Body({"url": Field("string")})
HANDOFF_BODY = Body({"workspace": Field("string", required=True, choices=("editor", "uploader"))}, closed=True,
                    message="Chỉ nhận workspace editor hoặc uploader; không nhận đường dẫn file.")
CAPCUT_DRAFT_BODY = Body({"options": Field("object", required=True)}, closed=True,
                         message="JSON cần chứa options của Auto Edit.")
QUEUE_BODY = Body({
    "url": Field("string"), "lang": Field("string"), "name": Field("string", nullable=True),
    "crop_coords": Field("any"), "video_resolution": Field("any"), "preview_id": Field("string", nullable=True),
    "channel_preset_id": Field("string", nullable=True),
})
BULK_DELETE_BODY = Body({"ids": Field("array", required=True, items="string"), "delete_files": Field("boolean"),
                         "keep_srt": Field("boolean"), "dry_run": Field("boolean")})
PROCESS_BODY = Body({"url": Field("string"), "lang": Field("string"), "name": Field("string", nullable=True)})


@bp.route('/api/previews', methods=['POST'])
@accepts(PREVIEW_BODY)
def prepare_preview():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body is required"}), 400
    try:
        return jsonify(host.create_video_preview(data.get("url"))), 201
    except ValueError as error:
        return host.api_error(error, 400)
    except RuntimeError as error:
        return host.api_error(error, 409)
    except (FileNotFoundError, TimeoutError, OSError) as error:
        return host.api_error(error, 500)


@bp.route('/api/previews/local', methods=['POST'])
def prepare_local_preview():
    upload = request.files.get("video")
    if upload is None:
        return jsonify({"error": "Hãy chọn một file MP4 trên máy."}), 400
    try:
        return jsonify(host.create_local_video_preview(upload)), 201
    except ValueError as error:
        return host.api_error(error, 400)
    except RuntimeError as error:
        return host.api_error(error, 409)
    except OSError as error:
        return host.api_error(f"Không thể lưu video local: {error}", 500)


@bp.route('/api/previews/<preview_id>/video')
def stream_preview_video(preview_id):
    preview = host.get_video_preview(preview_id)
    if not preview or not storage.safe_regular(preview.get("source_video", "")):
        return jsonify({"error": "Preview không còn tồn tại."}), 404
    source_video = preview["source_video"]
    mimetype = "video/x-matroska" if source_video.lower().endswith(".mkv") else "video/mp4"
    return send_file(source_video, conditional=True, mimetype=mimetype)


@bp.route('/api/projects/<job_id>')
def get_project(job_id):
    try:
        with host.operation_admission_lock, host.queue_state_lock:
            job, project = host.project_for_job(job_id)
            value = project_manifest.snapshot(project, video_id=job.get("video_id") or "",
                                              source_url=job.get("source_url") or "",
                                              status=job.get("status") or "error",
                                              geometry_fallback=host.project_geometry_fallback(job))
            asset = request.args.get("workspace")
            if asset is not None and asset not in {"editor", "uploader"}:
                raise ValueError("Workspace không hợp lệ.")
            return jsonify(host.project_handoff_payload(job, project, value, asset))
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except (RuntimeError, ValueError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/projects/<job_id>/handoff', methods=['POST'])
@accepts(HANDOFF_BODY)
def handoff_project(job_id):
    data = request.get_json(silent=True)
    if (not isinstance(data, dict) or set(data) != {"workspace"}
            or not isinstance(data.get("workspace"), str) or data["workspace"] not in {"editor", "uploader"}):
        return jsonify({"error": "Chỉ nhận workspace editor hoặc uploader; không nhận đường dẫn file."}), 400
    try:
        # The same admission lock used by cleanup/retry makes readiness and saving
        # one atomic operation relative to queue deletion or a new workflow.
        with host.operation_admission_lock, host.queue_state_lock:
            job, project = host.project_for_job(job_id)
            if (job.get("status") != "success" or not job.get("result_ready")
                    or job_id in {host.current_job_id, host.prefetch_job_id}):
                raise RuntimeError("Chỉ có thể bàn giao job VietSub đã hoàn tất hợp lệ và không còn được xử lý.")
            with project_manifest.LOCK:
                value = project_manifest.snapshot(project, video_id=job.get("video_id") or "",
                                                  source_url=job.get("source_url") or "", status="success",
                                                  geometry_fallback=host.project_geometry_fallback(job))
                payload = host.project_handoff_payload(job, project, value, data["workspace"])
                if not payload["ready"]:
                    raise RuntimeError("Video hoặc sub Việt đã bị dọn / di chuyển. Hãy khôi phục file trước khi chuyển workspace.")
                host.validate_project_result(project)
                # Persist precisely the validated snapshot; other modules' assets
                # and metadata are retained, never reset by a legacy queue result.
                value["updated_at"] = int(time.time())
                project_manifest.write_atomic(payload["manifest_path"], value)
                host.log_to_app(f"[Workbench] Đã bàn giao {value['project_name']} sang {data['workspace']}.")
                return jsonify(payload)
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except (RuntimeError, ValueError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/editor/projects/<job_id>/capcut-draft', methods=['POST'])
@accepts(CAPCUT_DRAFT_BODY)
def export_capcut_draft(job_id):
    """Reserve a desktop draft export in the same cancellable editor queue."""
    from vietsub import capcut_draft
    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) != {'options'}:
            raise ValueError('JSON cần chứa options của Auto Edit.')
        with host.operation_admission_lock, host.queue_state_lock, project_manifest.LOCK:
            if host.shutdown_event.is_set():
                raise RuntimeError('App đang đóng.')
            if host.update_install_lock.locked():
                raise RuntimeError('App đang chuẩn bị cài đặt bản cập nhật; hãy thử lại sau.')
            _, result, value = host.editor_api._project(job_id, require_ready=True)
            options = host.editor_api._options(value, data['options'])
            ffmpeg, ffprobe = host.resolve_ffmpeg_executable(), host.resolve_ffprobe_executable()
            if not ffmpeg or not ffprobe:
                raise RuntimeError('Xuất Draft cần FFmpeg và FFprobe.')
            config = host.editor_api.config()
            project = copy.deepcopy(value)
            project['project_dir'] = os.path.abspath(result['project_dir'])
            target = project_manifest.path_for(result)
            identifier = uuid.uuid4().hex
            value['editor_options'] = options
            value['stages']['editor'] = {'status': 'queued', 'action': 'capcut_draft',
                                        'task_id': identifier, 'updated_at': int(time.time())}
            def execute(task_id, cancel, update):
                return capcut_draft.execute(task_id, project, options, ffmpeg=ffmpeg, ffprobe=ffprobe,
                    fonts_dir=os.path.join(host.RESOURCE_DIR, 'static', 'fonts'), cancel=cancel, update=update,
                    runtime_python=config.get('editor_runtime_python'), capcut_config={**config,
                        'separation_model_dir': config.get('editor_separation_model_dir'),
                        'separation_model': config.get('editor_separation_model') or 'UVR-MDX-NET-Inst_HQ_3.onnx'})
            task = host.editor_api.jobs.submit(job_id, 'capcut_draft', execute, identifier=identifier,
                prepare=lambda task: project_manifest.write_atomic(target, value),
                finish=lambda task, state: host.editor_api._finish(result, target, task, state),
                protected_paths=[*project['assets'].values(), options.get('watermark_path')])
            return jsonify(host.editor_api._signed(task)), 202
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except (RuntimeError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/projects/<job_id>/video')
def stream_project_video(job_id):
    try:
        with host.queue_state_lock:
            job, project = host.project_for_job(job_id)
            value = project_manifest.snapshot(project, status=job.get("status") or "error")
            asset = request.args.get("asset", "source")
            if asset not in {"source", "edited"}:
                raise KeyError("Video dự án không tồn tại.")
            video = value["assets"]["edited_video" if asset == "edited" else "video"]
            expected = host.project_media_signature(job_id, video)
            supplied = request.args.get("signature", "").encode("utf-8")
            if not secrets.compare_digest(supplied, expected.encode("ascii")):
                return jsonify({"error": "Liên kết video không hợp lệ hoặc phiên ứng dụng đã thay đổi."}), 403
            if not video or os.path.splitext(video)[1].lower() not in {".mp4", ".mkv"} or not storage.safe_regular(video):
                raise KeyError("Video dự án không còn tồn tại.")
            mimetype = "video/x-matroska" if video.lower().endswith(".mkv") else "video/mp4"
            return send_file(video, conditional=True, mimetype=mimetype)
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except (RuntimeError, ValueError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/queue', methods=['GET', 'POST'])
@accepts(QUEUE_BODY)
def handle_queue():
    if request.method == 'GET':
        try:
            client_revision = int(request.args.get("revision", "-1"))
        except ValueError:
            client_revision = -1
        try:
            offset, limit = host.queue_paging(request.args)
            wanted = host.queue_filter(request.args)
        except ValueError as error:
            return host.api_error(error, 400)
        with host.queue_state_lock:
            current_revision = host.queue_revision
            active_job_id = host.current_job_id
        page = host.queue_page(offset, limit, wanted)
        if client_revision == current_revision:
            page["jobs"] = None         # the client's list is current; it only needs the totals
        return jsonify({
            **page,
            "revision": current_revision,
            "running": host.workflow_lock.locked(),
            "current_job_id": active_job_id,
        })
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body is required"}), 400
    try:
        job = host.enqueue_workflow(
            data.get("url"),
            data.get("lang", "ch"),
            data.get("name"),
            crop_coords=data.get("crop_coords"),
            video_resolution=data.get("video_resolution"),
            preview_id=data.get("preview_id", ""),
            use_saved_crop=not bool(data.get("preview_id")),
            channel_preset_id=data.get("channel_preset_id"),
        )
        return jsonify(job), 201
    except KeyError as error:
        return host.api_error(error.args[0] if error.args else error, 404)
    except ValueError as error:
        return host.api_error(error, 400)
    except RuntimeError as error:
        return host.api_error(error, 409)


@bp.route('/api/events')
def stream_events():
    """Server-sent events: queue changes and the live progress of the running job."""
    def whole(name, default):
        raw = request.args.get(name, default)
        if not raw.removeprefix("-").isascii() or not raw.removeprefix("-").isdigit():
            raise ValueError(f"{name} phải là số nguyên.")
        return int(raw)

    try:
        after, revision = whole("after", "0"), whole("revision", "-1")
        if after < 0:
            raise ValueError("after không được âm.")
    except ValueError as error:
        return host.api_error(error, 400)
    response = Response(host.event_stream(after, revision), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@bp.route('/api/queue/bulk-delete', methods=['POST'])
@accepts(BULK_DELETE_BODY)
def bulk_delete_queue():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body is required"}), 400
    try:
        return jsonify(host.bulk_delete_jobs(
            data.get("ids"), delete_files=data.get("delete_files", False),
            keep_srt=data.get("keep_srt", True), dry_run=data.get("dry_run", False),
        ))
    except ValueError as error:
        return host.api_error(error, 400)
    except host.QueuePersistenceError:
        raise
    except (RuntimeError, OSError) as error:
        return host.api_error(error, 409)


@bp.route('/api/queue/start', methods=['POST'])
def start_queue():
    try:
        host.start_workflow_queue()
    except RuntimeError as error:
        return host.api_error(error, 409)
    return jsonify({"status": "started"}), 202


@bp.route('/api/queue/<job_id>', methods=['DELETE'])
def delete_queue_job(job_id):
    try:
        return jsonify(host.remove_queued_job(job_id))
    except ValueError as error:
        return host.api_error(error, 404)
    except RuntimeError as error:
        return host.api_error(error, 409)


@bp.route('/api/queue/<job_id>/retry', methods=['POST'])
def retry_job(job_id):
    try:
        return jsonify(host.retry_queue_job(job_id))
    except ValueError as error:
        return host.api_error(error, 404)
    except FileNotFoundError as error:
        return host.api_error(error, 400)
    except RuntimeError as error:
        return host.api_error(error, 409)


@bp.route('/api/queue/finished', methods=['DELETE'])
def clear_queue_finished():
    try:
        host.clear_finished_jobs()
    except RuntimeError as error:
        return host.api_error(error, 409)
    return jsonify({"ok": True})


@bp.route('/api/history')
def get_history():
    if not os.path.exists(host.DOUZY_DB):
        return jsonify([])
    try:
        conn = sqlite3.connect(host.DOUZY_DB, timeout=2)
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT title, download_time, file_path, aweme_id FROM aweme ORDER BY download_time DESC LIMIT 15"
            )
            rows = cursor.fetchall()
            cursor.close()
        finally:
            conn.close()

        history = []
        for r in rows:
            history.append({
                "title": r[0],
                "download_time": r[1],
                "file_path": r[2],
                "aweme_id": r[3]
            })
        return jsonify(history)
    except Exception as e:
        host.log_to_app(f"Không đọc được lịch sử Douzy: {e}", "error", durable=False)
        return jsonify([])


@bp.route('/api/process', methods=['POST'])
@accepts(PROCESS_BODY)
def process():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "JSON body is required"}), 400
    try:
        host.queue_workflow(data.get("url"), data.get("lang", "ch"), data.get("name"))
    except ValueError as e:
        return host.api_error(e, 400)
    except RuntimeError as e:
        return host.api_error(e, 409)
    return jsonify({"status": "started"}), 202


@bp.route('/api/cancel', methods=['POST'])
def cancel_process():
    if not host.request_workflow_cancel():
        return jsonify({"error": "Không có quy trình nào đang chạy."}), 409
    return jsonify({"status": "cancelling"}), 202


@bp.route('/api/progress')
def get_progress():
    try:
        after_log_index = int(request.args.get("after", "0"))
    except ValueError:
        after_log_index = 0
    return jsonify(host.progress_snapshot(after_log_index))
