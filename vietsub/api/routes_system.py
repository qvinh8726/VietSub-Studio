"""Pages, static files and app-level endpoints: health, update, shortcut, diagnostics."""
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, send_from_directory

from vietsub import manifest as project_manifest
from vietsub import redaction
from vietsub.api.accepts import accepts
from vietsub.api.openapi import build_document as build_openapi_document
from vietsub.api.schema import Body, Field
from vietsub.core import ui_language
from vietsub.core.context import HOST as host
from vietsub.services import diagnostics as diagnostics_service
from vietsub.services.asr import settings as asr_settings
from vietsub.sources import registry as source_registry
from vietsub.sources import ytdlp_source

bp = Blueprint("system", __name__)

# Shapes of the JSON bodies; see vietsub/api/schema.py.
DIAGNOSTICS_BODY = Body({"reveal": Field("boolean")})
OPEN_FOLDER_BODY = Body({"path": Field("string", required=True)})


# Web routes
@bp.route('/')
def index():
    # ?lang= is a language switch in progress: the page renders in it, and the page itself saves the choice.
    language = ui_language.choose(request.args.get("lang"), host.load_app_config())
    return render_template('index.html', app_version=host.APP_VERSION, api_token="" if host.desktop_bridge_token else host.API_TOKEN,
                           ui_language=language)


@bp.route('/static/<path:filename>')
def static_asset(filename):
    if filename not in {
        "api-token.js", "i18n.js", "locales/vi.js", "locales/en.js", "app.js", "editor.js", "uploader.js", "uploader-THIRD-PARTY.txt", "editor-THIRD-PARTY.txt", "style.css", "motion.css", "sakuga-vfx.js", "animated-icons.js", "workbench.js", "fonts.css", "sakuga-LICENSE.txt",
        "fonts/anton.ttf", "fonts/anton-OFL.txt",
        "fonts/be-vietnam-pro-regular.ttf", "fonts/be-vietnam-pro-medium.ttf",
        "fonts/be-vietnam-pro-semibold.ttf", "fonts/be-vietnam-pro-bold.ttf",
        "fonts/noto-sans-sc.ttf", "fonts/jetbrains-mono.ttf",
        "fonts/be-vietnam-pro-OFL.txt", "fonts/noto-sans-sc-OFL.txt", "fonts/jetbrains-mono-OFL.txt",
        "v4/contracts.js",
        "v4/ui/v4-studio.css",
        "v4/ui/sakuga-v2-theme.css",
        "v4/ui/sakuga-v2-preload.js",
        "v4/ui/sakuga-v2-csp-patch.js",
        "v4/ui/v4-utils.js",
        "v4/ui/v4-api.js",
        "v4/ui/waveform-timeline.js",
        "v4/ui/voice-cast-panel.js",
        "v4/ui/zone-overlay.js",
        "v4/ui/series-profile-manager.js",
        "v4/ui/batch-render-queue.js",
        "v4/ui/qc-panel.js",
        "v4/ui/sakuga-motion-lab.js",
        "v4/ui/v4-studio-shell.js",
        "v4/ui/v4-host-bridge.js",
        "v4/ui/sakuga-v2-enhancer.js",
        "v4/vendor/sakuga/core.js",
        "v4/vendor/sakuga/accordion.js",
        "v4/vendor/sakuga/agent-status.js",
        "v4/vendor/sakuga/button.js",
        "v4/vendor/sakuga/checkbox.js",
        "v4/vendor/sakuga/command.js",
        "v4/vendor/sakuga/composer.js",
        "v4/vendor/sakuga/copy.js",
        "v4/vendor/sakuga/dial.js",
        "v4/vendor/sakuga/dialog.js",
        "v4/vendor/sakuga/dropzone.js",
        "v4/vendor/sakuga/hold-button.js",
        "v4/vendor/sakuga/input.js",
        "v4/vendor/sakuga/notify-stack.js",
        "v4/vendor/sakuga/otp.js",
        "v4/vendor/sakuga/popover.js",
        "v4/vendor/sakuga/progress.js",
        "v4/vendor/sakuga/pull-refresh.js",
        "v4/vendor/sakuga/radio.js",
        "v4/vendor/sakuga/rating.js",
        "v4/vendor/sakuga/segmented.js",
        "v4/vendor/sakuga/select.js",
        "v4/vendor/sakuga/slider.js",
        "v4/vendor/sakuga/sortable.js",
        "v4/vendor/sakuga/star-rating.js",
        "v4/vendor/sakuga/stepper.js",
        "v4/vendor/sakuga/swipe-deck.js",
        "v4/vendor/sakuga/tabs.js",
        "v4/vendor/sakuga/toast.js",
        "v4/vendor/sakuga/toggle.js",
        "v4/vendor/sakuga/tooltip.js",
    }:
        return jsonify({"error": "Static asset không tồn tại."}), 404
    return send_from_directory(os.path.join(host.RESOURCE_DIR, "static"), filename)


@bp.route('/avatar.jpg')
def avatar_image():
    return send_from_directory(host.RESOURCE_DIR, "avatar.jpg", mimetype="image/jpeg")


@bp.route('/api/check-edge')
def check_edge():
    # Status only: never starts the browser (it opens on demand).
    return jsonify({"connected": host.check_browser_status(), "browser": host.browser_label(short=True)})


@bp.route('/api/edge/show', methods=['POST'])
def show_edge():
    config = host.load_app_config()
    try:
        host.show_edge_for_login(config.get("notebook_url"))
    except (RuntimeError, ValueError, OSError) as error:
        return host.api_error(str(error), 400)
    except Exception as error:
        # Playwright errors are not RuntimeError subclasses.
        return host.api_error(f"Không mở được {host.browser_label(short=True)}: {error}", 400)
    return jsonify({"ok": True})


def update_check_enabled(config=None):
    """Whether the app asks GitHub for a newer release by itself when it opens."""
    return (host.load_app_config() if config is None else config).get("check_updates_on_start", True) is not False


def update_prereleases_enabled(config=None):
    """Whether update checks include GitHub pre-release (Beta) builds."""
    return (host.load_app_config() if config is None else config).get("update_include_prereleases", False) is True


@bp.route('/api/update')
def check_update():
    # ?force=1 is the user's "check now" button; it works even with the automatic check off.
    force = request.args.get("force") == "1"
    if not force and not host.update_check_enabled():
        return jsonify({
            "current_version": host.APP_VERSION,
            "latest_version": "",
            "update_available": False,
            "check_disabled": True,
        })
    try:
        return jsonify(host.get_update_status(force=True) if force else host.get_update_status())
    except (RuntimeError, ValueError, urllib.error.URLError):
        return jsonify({
            "current_version": host.APP_VERSION,
            "latest_version": "",
            "update_available": False,
            "check_failed": True,
        })


@bp.route('/api/update/open', methods=['POST'])
def open_update():
    try:
        release_url = host.get_update_status().get("release_url", host.LATEST_RELEASE_URL)
    except (RuntimeError, ValueError, urllib.error.URLError):
        release_url = host.LATEST_RELEASE_URL
    if not webbrowser.open(host.validate_release_url(release_url), new=2):
        return jsonify({"error": "Không thể mở trang cập nhật trong trình duyệt."}), 500
    return jsonify({"ok": True, "url": release_url})


@bp.route('/api/update/install', methods=['POST'])
def install_update():
    with host.operation_admission_lock:
        if not host.update_install_lock.acquire(blocking=False):
            return jsonify({"error": "Một lượt cập nhật khác đang được chuẩn bị."}), 409
        with host.queue_state_lock:
            queue_active = bool(host.queue_worker_thread and host.queue_worker_thread.is_alive())
        if host.workflow_lock.locked() or host.preview_lock.locked() or queue_active:
            host.update_install_lock.release()
            return jsonify({"error": "Hãy chờ mọi job và preview hiện tại chạy xong rồi cập nhật app."}), 409
        editor = host.editor_api
        if (editor and editor.jobs.any_active()) or host.pipeline_any_active():
            host.update_install_lock.release()
            return jsonify({
                "error": "Auto Edit hoặc Auto Pipeline đang có tác vụ chờ hoặc đang chạy; hãy chờ hoàn tất hoặc huỷ trước khi cập nhật app."
            }), 409
        uploader = host.uploader_api
        if uploader and uploader.any_active():
            host.update_install_lock.release()
            return jsonify({
                "error": "Publish Hub đang có phiên đăng nhập, tạo metadata hoặc tác vụ upload đang hoạt động; hãy chờ hoàn tất trước khi cập nhật app."
            }), 409

    keep_locked_for_exit = False
    update_package = None
    try:
        host.prefetch_cancel_event.set()
        if host.prefetch_thread and host.prefetch_thread.is_alive():
            host.prefetch_thread.join(timeout=10)
            if host.prefetch_thread.is_alive():
                return jsonify({"error": "Chưa thể dừng tải trước an toàn để cập nhật."}), 409

        try:
            payload = host.fetch_latest_release_payload()
            update_package = host.prepare_update_executable(payload)
            host.launch_update_helper(update_package)
        except (OSError, RuntimeError, ValueError, urllib.error.URLError, subprocess.SubprocessError) as error:
            if update_package:
                staged_path = update_package.get("staged_path")
                try:
                    if staged_path and os.path.exists(staged_path):
                        os.remove(staged_path)
                except OSError:
                    pass
                update_dir = update_package.get("update_dir")
                if update_dir:
                    shutil.rmtree(update_dir, ignore_errors=True)
            return host.api_error(str(error), 400)

        host.schedule_app_exit()
        keep_locked_for_exit = not host.app.config.get("TESTING")
        install_mode = update_package.get("install_mode", "portable")
        message = (
            "Đã xác minh bộ cài đặt bản mới. Ứng dụng sẽ đóng để cập nhật và tự mở lại."
            if install_mode == "installer"
            else "Đã xác minh bản cập nhật. App sẽ tự khởi động lại."
        )
        return jsonify({
            "status": "installing",
            "version": update_package["version"],
            "install_mode": install_mode,
            "message": message,
        }), 202
    finally:
        if not keep_locked_for_exit:
            host.prefetch_cancel_event.clear()
            host.update_install_lock.release()


@bp.route('/api/shortcut', methods=['POST'])
def create_shortcut():
    try:
        shortcut_path = host.create_desktop_shortcut()
        with host.config_write_lock:
            config = host.load_app_config(strict=True)
            config["desktop_shortcut_initialized"] = True
            host.save_app_config(config)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        return host.api_error(str(error), 400)
    return jsonify({"ok": True, "path": shortcut_path})


@bp.route('/api/health')
def health():
    config = host.load_app_config()
    try:
        host.validate_notebook_url(config.get("notebook_url"))
        notebook_ok = True
    except ValueError:
        notebook_ok = False
    try:
        translation_provider = host.validate_translation_provider(
            config.get("translation_provider")
        )
    except ValueError:
        translation_provider = "notebook"
    try:
        runtime_config = host.get_translation_runtime_config(config, require_ready=True)
        translation_ok = True
        translation_detail = (
            f"Dịch bằng Gemini Notebook qua {host.browser_label(host.get_browser_kind(config), short=True)}."
            if runtime_config["provider"] == "notebook"
            else f"{runtime_config['label']} · model {runtime_config['model']}"
        )
    except (OSError, UnicodeError, ValueError) as error:
        translation_ok = False
        translation_detail = redaction.redact_error(error)
    browser_kind = host.get_browser_kind(config)
    browser_name = host.browser_label(browser_kind)
    browser_executable = host.resolve_browser_executable(config)
    browser_available = bool(browser_executable)
    ytdlp_version = ytdlp_source.ytdlp_version()
    js_runtime = host.get_js_runtime()
    js_runtime_name = next(iter(js_runtime), "") if js_runtime else ""
    use_asr = asr_settings.subtitle_source(config) == "asr"
    checks = {
        "videocr": {
            "ok": os.path.isfile(host.resolve_videocr_cli()),
            "required": not use_asr,
            "detail": (
                "Không cần khi nguồn phụ đề là ASR (faster-whisper)."
                if use_asr
                else "Cài VideOCR, hoặc chọn thư mục đã cài trong Thiết lập > Chung & Hệ thống."
            ),
        },
        "ffprobe": {
            "ok": bool(host.resolve_ffprobe_executable()),
            "required": False,
            "detail": "Khuyên dùng; giúp chia video dài và đổi vùng crop OCR chính xác.",
        },
        "ffmpeg": {
            "ok": bool(host.resolve_ffmpeg_executable()),
            "required": use_asr,
            "detail": (
                "Bắt buộc để tách âm thanh khi nguồn phụ đề là ASR (faster-whisper)."
                if use_asr
                else "Khuyên dùng cho video dài hoặc video ghép bị đổi độ phân giải giữa chừng."
            ),
        },
        "translation": {
            "ok": translation_ok,
            "required": True,
            "detail": translation_detail,
        },
        "notebook": {
            "ok": notebook_ok,
            "required": translation_provider == "notebook",
            "detail": (
                "Dán link Gemini Notebook của bạn trong phần Thiết lập."
                if translation_provider == "notebook"
                else "Không cần khi đang dịch bằng API."
            ),
        },
        "browser": {
            "ok": browser_available,
            "required": translation_provider == "notebook",
            "connected": host.check_browser_status(),
            "label": browser_name,
            "detail": (
                redaction.redact_text(
                    f"{browser_name}: {browser_executable}. Chỉ mở khi dịch bằng Notebook, khi tải video cần "
                    "trình duyệt hoặc khi bạn bấm mở trang đăng nhập; dùng profile riêng của app.",
                    redact_paths=True,
                )
                if browser_available
                else host.missing_browser_message(browser_kind)
            ),
        },
        "douyin_source": {
            "ok": browser_available,
            "required": False,
            "detail": (
                f"Douyin thử trang chia sẻ qua HTTP trước, rồi mới mở {browser_name} riêng của app; "
                f"Kuaishou luôn tải qua {browser_name}. Đăng nhập một lần trong Thiết lập để ít gặp "
                "captcha và tải được video cần tài khoản."
            ),
        },
        "ytdlp": {
            "ok": bool(ytdlp_version),
            "required": False,
            "detail": (
                f"yt-dlp {ytdlp_version} tải Xiaohongshu, Bilibili, TikTok và YouTube."
                if ytdlp_version
                else "Thiếu yt-dlp; link Xiaohongshu, Bilibili, TikTok và YouTube sẽ không tải được."
            ),
        },
        "js_runtime": {
            "ok": bool(js_runtime) and ytdlp_source.ejs_available(),
            "required": False,
            "detail": (
                f"YouTube dùng {js_runtime_name} để giải thử thách JavaScript."
                if js_runtime and ytdlp_source.ejs_available()
                else (
                    "Thiếu gói yt-dlp-ejs; hãy cài lại VietSub Studio."
                    if js_runtime
                    else "YouTube cần Deno 2.3+ hoặc Node 22+ trong PATH; nguồn khác không cần."
                )
            ),
        },
    }
    ready_local = all(item["ok"] for item in checks.values() if item["required"])
    ready_browser = ready_local and browser_available
    ready_ytdlp = ready_local and bool(ytdlp_version)
    ready_sources = {"local": ready_local}
    for source in source_registry.SUPPORTED_SITES:
        ready_sources[source] = ready_browser if source in host.BROWSER_SOURCE_TYPES else ready_ytdlp
    return jsonify({
        "ready": ready_local,
        "ready_local": ready_local,
        "ready_douyin": ready_browser,
        "ready_web": ready_ytdlp,
        "ready_sources": ready_sources,
        "checks": checks,
    })


@bp.route('/api/openapi.json')
def openapi_document():
    """OpenAPI description of this local API, generated from the route table."""
    return jsonify(build_openapi_document(host.app, host.APP_VERSION))


@bp.route('/api/diagnostics/export', methods=['POST'])
@accepts(DIAGNOSTICS_BODY)
def export_diagnostics():
    """Write a support bundle (versions, non-sensitive settings, redacted log tail) into the config folder."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"reveal"} or type(data.get("reveal", False)) is not bool:
        return jsonify({"error": "Yêu cầu xuất gói chẩn đoán chỉ nhận trường reveal (true hoặc false)."}), 400
    config = host.load_app_config()
    with host.queue_state_lock:
        statuses = [str(job.get("status")) for job in host.workflow_jobs]
    summary = {
        "app_version": host.APP_VERSION,
        "packaged": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "settings": diagnostics_service.summarize_settings(config),
        "queue_jobs_by_status": {status: statuses.count(status) for status in sorted(set(statuses))},
        "tools": {
            "ffmpeg": bool(host.resolve_ffmpeg_executable()),
            "ffprobe": bool(host.resolve_ffprobe_executable()),
            "ytdlp_version": ytdlp_source.ytdlp_version(),
        },
        "health": health().get_json(),
    }
    history = host.editor_api.jobs.history(limit=50)["tasks"] if host.editor_api is not None else []
    try:
        target = diagnostics_service.build_bundle(
            Path(host.CONFIG_DIR) / "diagnostics", time.strftime("%Y%m%d-%H%M%S"), summary=summary, log_path=Path(host.LOG_PATH),
            editor_history=history, redact=lambda text: redaction.redact_text(text, redact_paths=True))
    except OSError as error:
        return host.api_error(f"Không tạo được gói chẩn đoán: {error}", 500)
    revealed = False
    if data.get("reveal") and os.name == "nt":
        try:
            subprocess.Popen([host.EXPLORER_EXE, f"/select,{target}"])
            revealed = True
        except OSError:
            revealed = False      # the bundle exists; the caller still gets its path
    host.log_to_app("Đã tạo gói chẩn đoán trong thư mục cấu hình.", "system")
    return jsonify({"path": str(target), "bytes": target.stat().st_size, "revealed": revealed})


@bp.route('/api/open-folder', methods=['POST'])
@accepts(OPEN_FOLDER_BODY)
def open_folder():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("path"), str):
        return jsonify({"error": "Yêu cầu mở thư mục cần JSON có trường path dạng chuỗi."}), 400
    path = data["path"]
    results = [host.progress_snapshot()["result"]]
    with host.queue_state_lock:
        results.extend(dict(job.get("result", {})) for job in host.workflow_jobs)
    allowed_paths = {
        value
        for result in results
        for key, value in result.items()
        if key in {
            "project_dir", "video", "thumbnail", "raw_srt", "translated_srt",
            "edited_video", "tts_audio", "extracted_audio",
        } and value
    }
    for result in results:
        if result.get("project_dir"):
            try:
                assets = project_manifest.snapshot(result).get("assets", {})
                for key in ("edited_video", "tts_audio", "extracted_audio"):
                    if assets.get(key):
                        allowed_paths.add(assets[key])
            except (OSError, ValueError, KeyError):
                pass
    if path not in allowed_paths:
        return jsonify({"error": "Chỉ có thể mở kết quả của quy trình hiện tại."}), 403
    if path and os.path.exists(path):
        try:
            if os.path.isdir(path):
                subprocess.Popen([host.EXPLORER_EXE, path])
            else:
                subprocess.Popen([host.EXPLORER_EXE, f"/select,{path}"])
            return jsonify({"ok": True})
        except Exception as e:
            return host.api_error(e, 500)
    return jsonify({"error": "Đường dẫn kết quả không còn tồn tại."}), 400
