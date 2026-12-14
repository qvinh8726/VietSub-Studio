import os
import sys
import re
import copy
import time
import uuid
import sqlite3
import shutil
import subprocess
import unicodedata
import urllib.error
import urllib.request
import json
import math
import http.client
import webbrowser
import hashlib
import hmac
import secrets
import tempfile
from queue import Empty, Full
from threading import Event, Lock, RLock, Thread, current_thread, local
from urllib.parse import parse_qs, urlparse
from flask import Flask, request, jsonify
from werkzeug.exceptions import HTTPException, InternalServerError
from werkzeug.serving import make_server

from vietsub import storage, publish, redaction
from vietsub import glossary as translation_glossary
from vietsub import manifest as project_manifest
from vietsub import srt_utils
from vietsub import updater as app_updater
from vietsub.api import routes_audio, routes_settings, routes_system, routes_vietsub
from vietsub.core import fsio
from vietsub.core.cache import TtlCache
from vietsub.core.providers import ProviderRegistry
from vietsub.services import mcp_bridge as mcp_bridge_service
from vietsub.services import providers as builtin_providers
from vietsub.services.ocr import videocr as ocr_videocr
from vietsub.services.ocr import runner as ocr_runner
from vietsub.services.ocr import ahead as ocr_ahead
from vietsub.services.translate import api_client as translate_api_client
from vietsub.services.translate import api_translate as translate_api
from vietsub.services.translate import gemini as translate_gemini
from vietsub.services.workflow import events as workflow_events
from vietsub.services.workflow import pipeline as workflow_pipeline
from vietsub.services.workflow import progress as workflow_progress
from vietsub.services.workflow import queue as workflow_queue
from vietsub.services.workflow import runner as workflow_runner
from vietsub.services.workflow import worker as workflow_worker
from vietsub.services.translate import prompts as translate_prompts
from vietsub.services.translate import chunking as translate_chunking
from vietsub.services.translate import validation as translate_validation
from vietsub.core.context import HOST, LateBoundContext
from vietsub.core.events import ChangeSignal
from vietsub.core.jobstore import JobStore
from vietsub.desktop import secrets as desktop_secrets
from vietsub.sources import browser as browser_source
from vietsub.sources import browser_capture
from vietsub.sources import cookies as cookie_utils
from vietsub.sources import douyin as douyin_source
from vietsub.sources import http_download
from vietsub.sources import local as local_source
from vietsub.sources import registry as source_registry
from vietsub.sources import sessions as session_sites
from vietsub.sources import web as web_source
from vietsub.sources import ytdlp_source
from vietsub.sources.base import DownloadCancelledError, SourceError, url_host

# Routes and orchestration that moved into vietsub/api and vietsub/services reach this
# module's functions and state through HOST, resolved at call time.
HOST.bind(globals())

SOURCE_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCE_DIR = getattr(sys, "_MEIPASS", SOURCE_DIR)
APP_HOME = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else SOURCE_DIR
if getattr(sys, "frozen", False):
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
    sys.stderr = open(os.devnull, "w", encoding="utf-8")
ICON_PATH = os.path.join(RESOURCE_DIR, "avatar.ico")
app = Flask(
    __name__,
    template_folder=os.path.join(RESOURCE_DIR, "templates"),
    static_folder=None,
)

# Paths
HOME_DIR = os.path.expanduser("~")
APPDATA = os.environ.get("APPDATA") or os.path.join(HOME_DIR, "AppData", "Roaming")
LOCALAPPDATA = os.environ.get("LOCALAPPDATA") or os.path.join(HOME_DIR, "AppData", "Local")


def get_windows_directory():
    if os.name != "nt":
        return ""
    import ctypes

    buffer = ctypes.create_unicode_buffer(32_768)
    length = ctypes.windll.kernel32.GetWindowsDirectoryW(buffer, len(buffer))
    return buffer.value if 0 < length < len(buffer) else r"C:\Windows"


WINDOWS_DIRECTORY = get_windows_directory()
POWERSHELL_EXE = os.path.join(
    WINDOWS_DIRECTORY,
    "System32",
    "WindowsPowerShell",
    "v1.0",
    "powershell.exe",
)
# System tools are always started by absolute path so a planted copy in the
# current or application directory (for example Downloads) is never executed.
EXPLORER_EXE = os.path.join(WINDOWS_DIRECTORY, "explorer.exe")
TASKKILL_EXE = os.path.join(WINDOWS_DIRECTORY, "System32", "taskkill.exe")
NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0

DOUZY_DB = os.path.join(APPDATA, "douyin-downloader-desktop", "dy_downloader.db")

VIDEOCR_CLI_NAME = "videocr-cli.exe"
DEFAULT_VIDEOCR_CLI = r"C:\Program Files\VideOCR\videocr-cli.exe"
# Tests and portable setups may point VIDEOCR_CLI elsewhere; resolve_videocr_cli()
# then uses exactly that path and skips the automatic search.
VIDEOCR_CLI = DEFAULT_VIDEOCR_CLI
VIDEOCR_CONFIG = os.path.join(APPDATA, "VideOCR", "videocr_gui_config.ini")

# Profile of the v1.6.0 Edge automation browser; only used to recognize (and close) it.
USER_DATA_DIR_DEBUG = os.path.join(LOCALAPPDATA, "Microsoft", "Edge", "User Data Debug")
BROWSER_DEBUG_PORT = browser_source.DEBUG_PORT
BROWSER_OWNER_CACHE_SECONDS = 10 * 60
BROWSER_COLD_START_POLLS = round(browser_source.COLD_START_SECONDS / browser_source.POLL_SECONDS)
# VIETSUB_STUDIO_CONFIG_DIR lets tests and portable setups keep settings, queue,
# managed videos, logs and the instance lock in an explicit directory.
CONFIG_DIR_OVERRIDE = os.environ.get("VIETSUB_STUDIO_CONFIG_DIR", "").strip()
if CONFIG_DIR_OVERRIDE:
    CONFIG_DIR = os.path.abspath(CONFIG_DIR_OVERRIDE)
elif getattr(sys, "frozen", False):
    CONFIG_DIR = os.path.join(APPDATA, "VietSub Studio")
else:
    CONFIG_DIR = APP_HOME
CONFIG_PATH = os.path.join(CONFIG_DIR, "app_config.json")
QUEUE_PATH = os.path.join(CONFIG_DIR, "workflow_queue.json")
LOCAL_VIDEO_DIR = os.path.join(CONFIG_DIR, "local_videos")
INSTANCE_LOCK_PATH = os.path.join(CONFIG_DIR, "instance.lock")
LOG_PATH = os.path.join(CONFIG_DIR, "vietsub-studio.log")
# VIETSUB_STUDIO_DOWNLOAD_DIR moves the folder where videos wait before they are
# moved into a project; by default it sits inside the output directory.
DOWNLOAD_DIR_OVERRIDE = os.environ.get("VIETSUB_STUDIO_DOWNLOAD_DIR", "").strip()
DOWNLOAD_CACHE_DIRNAME = ".vietsub-downloads"

SUPPORTED_OCR_LANGS = ocr_videocr.SUPPORTED_OCR_LANGS
SUPPORTED_OCR_MODEL_MODES = ocr_videocr.SUPPORTED_OCR_MODEL_MODES
MAX_OCR_FRAMES_TO_SKIP = ocr_videocr.MAX_OCR_FRAMES_TO_SKIP
VIDEOCR_CHUNK_SECONDS = 10 * 60
VIDEOCR_CHUNK_THRESHOLD_SECONDS = 45 * 60
VIDEOCR_PROCESS_TIMEOUT_SECONDS = ocr_videocr.VIDEOCR_PROCESS_TIMEOUT_SECONDS
VIDEOCR_UNKNOWN_SPAN_TIMEOUT_SECONDS = ocr_videocr.VIDEOCR_UNKNOWN_SPAN_TIMEOUT_SECONDS
VIDEOCR_TRANSCODE_TIMEOUT_SECONDS = 15 * 60
PROCESS_FAILURE_TAIL_LINES = 20
TRANSLATION_CHUNK_THRESHOLD_SECONDS = translate_chunking.TRANSLATION_CHUNK_THRESHOLD_SECONDS
TRANSLATION_CHUNK_TARGET_SECONDS = translate_chunking.TRANSLATION_CHUNK_TARGET_SECONDS
TRANSLATION_CHUNK_MAX_BLOCKS = translate_chunking.TRANSLATION_CHUNK_MAX_BLOCKS
TRANSLATION_CHUNK_MAX_CHARS = translate_chunking.TRANSLATION_CHUNK_MAX_CHARS
# Socket timeout for each read; the whole request also has an overall deadline.
TRANSLATION_API_TIMEOUT_SECONDS = 180
TRANSLATION_API_REQUEST_DEADLINE_SECONDS = 30 * 60
TRANSLATION_API_MAX_ATTEMPTS = 3
TRANSLATION_API_RETRY_DELAYS = (2, 4, 8)
TRANSLATION_API_MAX_RETRY_AFTER_SECONDS = 120
TRANSLATION_API_MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_TRANSLATION_INSTRUCTIONS_CHARS = translate_prompts.MAX_TRANSLATION_INSTRUCTIONS_CHARS
TRANSLATION_PROMPT_VERSION = "vi-v5-source-language"
# OCR and translation backends by kind and id (vietsub/services/providers.py lists the built-in ones).
PROVIDERS = builtin_providers.register_builtin(ProviderRegistry())
SUPPORTED_TRANSLATION_PROVIDERS = set(PROVIDERS.ids("translation"))
TRANSLATION_PROVIDER_PRESETS = builtin_providers.translation_presets(PROVIDERS)
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")
MAX_LOG_LINES = 2_000
MAX_LOG_FILE_BYTES = 2 * 1024 * 1024
MAX_LOG_BACKUPS = 2
MAX_PROJECT_NAME_LENGTH = 100
PREVIEW_TTL_SECONDS = 6 * 60 * 60
QUEUE_SCHEMA_VERSION = 2
# Machine-readable reasons for a terminal job error, so retry logic and the UI do
# not depend on the wording of Vietnamese messages.
JOB_ERROR_CODES = {"project_missing", "translation_invalid"}
MAX_PERSISTED_JOBS = 500
MAX_IN_MEMORY_JOBS = MAX_PERSISTED_JOBS
ALLOWED_LOCAL_VIDEO_EXTENSIONS = {".mp4"}
# Files picked in the native dialog are used in place, so MKV works there too.
LOCAL_VIDEO_FILE_TYPES = ("Video (*.mp4;*.mkv)", "Tất cả file (*.*)")
COOKIE_FILE_TYPES = ("Cookies (*.txt)", "Tất cả file (*.*)")
BROWSER_FILE_TYPES = ("Trình duyệt (*.exe)",)
DOWNLOAD_SOURCE_TYPES = source_registry.DOWNLOADABLE_SOURCE_TYPES
WEB_SOURCE_TYPES = frozenset(web_source.WEB_SITES)
SOURCE_LABELS = source_registry.SITE_LABELS
DOUYIN_HOME_URL = "https://www.douyin.com/"
# Platforms whose login session lives in the automation browser's profile (Settings shows them).
SESSION_SITES = session_sites.SESSION_SITES
# The browser's cookies are handed to yt-dlp for these sites only. YouTube is left out on
# purpose: yt-dlp warns that using account cookies can get a Google account flagged,
# and the debug profile is usually signed in to the user's Gemini account.
SOURCE_COOKIE_URLS = {
    "tiktok": ("https://www.tiktok.com/",),
    **{key: site.cookie_urls for key, site in SESSION_SITES.items()},
}
# How each non-Douyin site is downloaded, in order of preference.
WEB_DOWNLOAD_STRATEGY = {
    "tiktok": ("ytdlp",),
    "youtube": ("ytdlp",),
    "bilibili": ("ytdlp",),
    "xiaohongshu": ("ytdlp", "browser"),
    "kuaishou": ("browser",),  # yt-dlp has no Kuaishou extractor
}
# Sources whose main download method opens a page in the automation browser.
BROWSER_SOURCE_TYPES = frozenset({"douyin", "kuaishou"})
YTDLP_SOURCE_TYPES = frozenset(
    site for site, tiers in WEB_DOWNLOAD_STRATEGY.items() if tiers[0] == "ytdlp"
)
NO_VIDEO_PATTERN = re.compile(r"No video formats found", re.IGNORECASE)
DOWNLOAD_FOLDER_PATTERN = re.compile(
    r"(?:douyin|tiktok|youtube|bilibili|xiaohongshu|kuaishou)-[A-Za-z0-9_-]{1,64}"
)
JS_RUNTIME_CACHE_SECONDS = 10 * 60
ALLOWED_THUMBNAIL_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_THUMBNAIL_BYTES = 20 * 1024 * 1024
MAX_LOCAL_VIDEO_BYTES = 8 * 1024 * 1024 * 1024
APP_VERSION = "4.1.2"
GITHUB_REPOSITORY = "qvinh8726/VietSub-Studio"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
RELEASES_API = app_updater.RELEASES_API
LATEST_RELEASE_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases/latest"
UPDATE_CACHE_TTL_SECONDS = 15 * 60
UPDATE_DOWNLOAD_MAX_BYTES = 512 * 1024 * 1024
# Every portable build since v1.3.0 extracts exactly this member from the release ZIP.
UPDATE_ZIP_EXE_MEMBER = "VietSub Studio/VietSub Studio.exe"
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
# Native window colour shown before the page paints; must equal --surface-0 in
# static/style.css, otherwise the dark UI opens with a light flash.
WINDOW_BACKGROUND_COLOR = "#111214"
API_TOKEN = secrets.token_urlsafe(32)
API_TOKEN_HEADER = "X-VietSub-Token"
redaction.register_secret(API_TOKEN, pinned=True)
redaction.register_path_root(CONFIG_DIR, "<APP_DATA>")
redaction.register_path_root(LOCALAPPDATA, "<LOCAL_DATA>")
_user_home = os.path.expanduser("~")
if _user_home and _user_home != "~":
    redaction.register_path_root(_user_home, "<USER_HOME>")
if getattr(sys, "frozen", False) and RESOURCE_DIR != CONFIG_DIR:
    redaction.register_path_root(RESOURCE_DIR, "<APP_RUNTIME>")
for _env_secret_name in ("VIETSUB_CAPCUT_COOKIE", "VIETSUB_CAPCUT_BEARER"):
    redaction.register_secret(os.environ.get(_env_secret_name, ""), pinned=True)
app.config["MAX_CONTENT_LENGTH"] = MAX_LOCAL_VIDEO_BYTES + 16 * 1024 * 1024

# Global status state
progress_status = {
    "status": "idle",  # "idle" | "running" | "success" | "error" | "cancelled"
    "step": "resolve",  # "resolve" | "download" | "ocr" | "translate" | "done"
    "logs": [],
    "log_base_index": 0,
    "error": "",
    "job_id": "",
    "result_ready": False,
    "result": {
        "project_name": "",
        "project_dir": "",
        "video": "",
        "source_video": "",
        "thumbnail": "",
        "raw_srt": "",
        "translated_srt": ""
    }
}
status_lock = Lock()
workflow_lock = Lock()
cancel_event = Event()
active_process_lock = Lock()
active_processes = {}
preview_lock = Lock()
preview_registry_lock = Lock()
preview_registry = {}
queue_state_lock = Lock()
workflow_jobs = []
queue_worker_thread = None
current_job_id = ""
queue_state_initialized = False
# Only a process that loaded the saved queue may rewrite it. The CLI never loads
# the desktop queue, so its empty in-memory list must never reach the file.
queue_persistence_enabled = False
queue_revision = 0
# Bumped whenever the queue, the running job's state or its log changes; /api/events sleeps on it.
EVENTS = ChangeSignal()
update_cache_lock = Lock()
update_install_lock = Lock()
# True while the native window is the client: the index page then carries no token and
# asks DesktopApi.get_api_token() over the pywebview bridge instead.
desktop_bridge_token = False
# Durable job store (jobs.sqlite3): the VietSub queue and the Auto Edit history. See open_job_store.
JOB_STORE = None
job_store_lock = Lock()
# Feature APIs, registered at the end of this module; None until then.
editor_api = None
uploader_api = None
v4_api = None
mcp_bridge = None
operation_admission_lock = Lock()
shutdown_event = Event()
pipeline_state_lock = Lock()
pipeline_inflight_jobs = set()
pipeline_inflight_paths = {}
pipeline_publish_threads = set()
update_cache = {"checked_at": 0.0, "status": None}
browser_status_lock = Lock()
browser_status_cache = {}
# One automation browser launch at a time, so two requests never open two windows or tabs.
browser_launch_lock = Lock()
config_write_lock = RLock()
log_file_lock = Lock()
# Per-thread workflow context: the prefetch thread runs download helpers with its own
# cancel event, without touching the visible job console or the cancellable process list.
workflow_context = local()
prefetch_thread = None
prefetch_cancel_event = Event()
prefetch_job_id = ""
instance_lock_handle = None
# Live progress of the visible download (preview or job); background prefetch never writes it.
download_progress_lock = Lock()
download_progress = {}
js_runtime_cache = {"checked_at": 0.0, "value": None}


class WorkflowCancelled(RuntimeError):
    pass


class VideoDownloadError(RuntimeError):
    """Every download method failed; the message lists each reason."""


class EdgeLoginRequired(RuntimeError):
    """Gemini Notebook needs the user to sign in to Google in the automation browser."""


class BrowserStartError(RuntimeError):
    """The automation browser could not be started or reached; the message says why."""


class SourceLoginRequired(VideoDownloadError):
    """The platform only shows this video to signed-in users."""


class PostHasNoVideo(VideoDownloadError):
    """The post is a photo set; no other download method can find a video."""


class QueuePersistenceError(OSError):
    pass


class VideoOCRProcessError(RuntimeError):
    def __init__(self, returncode):
        self.returncode = int(returncode)
        unsigned_code = self.returncode & 0xFFFFFFFF
        if unsigned_code == 0xC0000005:
            detail = " / 0xC0000005: tiến trình native bị access violation"
        else:
            detail = ""
        super().__init__(f"Lỗi tiến trình VideOCR (Mã thoát {self.returncode}{detail})")


_prerelease_tokens = app_updater._prerelease_tokens
ReleaseVersion = app_updater.ReleaseVersion
parse_release_version = app_updater.parse_release_version


def is_newer_release(latest_version, current_version=None):
    return app_updater.is_newer_release(
        latest_version, APP_VERSION if current_version is None else current_version
    )


validate_release_url = app_updater.validate_release_url
validate_release_download_url = app_updater.validate_release_download_url


select_latest_release = app_updater.select_latest_release


def reset_update_cache():
    with update_cache_lock:
        update_cache.update({
            "checked_at": 0.0,
            "status": None,
            "include_prereleases": False,
            "install_mode": None,
        })


def fetch_latest_release_payload(*, include_prereleases=None):
    use_prereleases = (
        update_prereleases_enabled() if include_prereleases is None else bool(include_prereleases)
    )
    if use_prereleases:
        return app_updater.fetch_latest_release_payload(
            current_version=APP_VERSION,
            include_prereleases=True,
        )
    return app_updater.fetch_latest_release_payload(current_version=APP_VERSION)


release_asset_names = app_updater.release_asset_names
release_signature_name = app_updater.release_signature_name
signed_release_asset_names = app_updater.signed_release_asset_names
installer_asset_names = app_updater.installer_asset_names
installer_signature_name = app_updater.installer_signature_name
signed_installer_asset_names = app_updater.signed_installer_asset_names
signed_update_asset_names = app_updater.signed_update_asset_names
select_update_assets = app_updater.select_update_assets


def get_update_status(force=False, *, include_prereleases=None):
    use_prereleases = (
        update_prereleases_enabled() if include_prereleases is None else bool(include_prereleases)
    )
    return app_updater.get_update_status(
        force=force,
        cache=update_cache,
        cache_lock=update_cache_lock,
        current_version=APP_VERSION,
        fetch_payload=lambda: fetch_latest_release_payload(include_prereleases=use_prereleases),
        supports_update=supports_in_place_update,
        include_prereleases=use_prereleases,
        install_mode=detect_install_mode,
    )


reset_progress = workflow_progress.reset_progress
mark_current_job_persistence_error = workflow_progress.mark_current_job_persistence_error
update_progress = workflow_progress.update_progress
idle_download_progress = workflow_progress.idle_download_progress
download_progress_is_silent = workflow_progress.download_progress_is_silent
reset_download_progress = workflow_progress.reset_download_progress
clear_download_progress = workflow_progress.clear_download_progress
set_download_progress = workflow_progress.set_download_progress
format_megabytes = workflow_progress.format_megabytes
report_download_progress = workflow_progress.report_download_progress
bound_download_callbacks = workflow_progress.bound_download_callbacks
bound_download_connections_callback = workflow_progress.bound_download_connections_callback
log_download_summary = workflow_progress.log_download_summary
download_progress_snapshot = workflow_progress.download_progress_snapshot


download_progress.update(idle_download_progress())


progress_snapshot = workflow_progress.progress_snapshot
load_step_rates = workflow_progress.load_step_rates
report_step_progress = workflow_progress.report_step_progress
note_video_duration = workflow_progress.note_video_duration
event_stream = workflow_events.event_stream


def validate_notebook_url(value, allow_empty=False):
    if not isinstance(value, str):
        raise ValueError("Link Notebook không hợp lệ.")
    normalized = value.strip()
    if not normalized and allow_empty:
        return ""
    parsed = urlparse(normalized)
    if parsed.scheme != "https" or parsed.hostname != "gemini.google.com":
        raise ValueError("Link Notebook phải dùng HTTPS trên gemini.google.com.")
    if not re.fullmatch(r"/notebook/[A-Za-z0-9-]+/?", parsed.path):
        raise ValueError("Link Notebook không đúng định dạng /notebook/<id>.")
    return normalized


def validate_translation_provider(value):
    if value in (None, ""):
        return "notebook"
    if not isinstance(value, str) or value not in SUPPORTED_TRANSLATION_PROVIDERS:
        raise ValueError("Nhà cung cấp dịch không hợp lệ.")
    return value


def _translation_provider_defaults(provider):
    preset = TRANSLATION_PROVIDER_PRESETS.get(provider)
    if preset is not None:
        return preset
    if PROVIDERS.has("translation", provider):
        return PROVIDERS.spec("translation", provider).defaults
    return {}


def validate_translation_api_base_url(value, provider):
    provider = validate_translation_provider(provider)
    if provider == "notebook":
        return ""
    preset = _translation_provider_defaults(provider)
    if value not in (None, "") and not isinstance(value, str):
        raise ValueError("Base URL API không hợp lệ.")
    normalized = (value or preset.get("base_url", "")).strip().rstrip("/")
    if not normalized:
        raise ValueError("Hãy nhập Base URL cho API dịch.")
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    local_http = parsed.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme != "https" and not local_http:
        raise ValueError("Base URL API phải dùng HTTPS; HTTP chỉ được phép với localhost.")
    if not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Base URL API không hợp lệ.")
    return normalized


def validate_translation_api_model(value, provider):
    provider = validate_translation_provider(provider)
    if provider == "notebook":
        return ""
    preset = _translation_provider_defaults(provider)
    if value not in (None, "") and not isinstance(value, str):
        raise ValueError("Tên model API không hợp lệ.")
    normalized = (value or preset.get("model", "")).strip()
    if not normalized:
        raise ValueError("Hãy nhập tên model API dùng để dịch.")
    if len(normalized) > 200 or any(ord(character) < 32 for character in normalized):
        raise ValueError("Tên model API không hợp lệ.")
    return normalized


def validate_translation_api_key(value, allow_empty=True):
    if value in (None, "") and allow_empty:
        return ""
    if not isinstance(value, str):
        raise ValueError("API key không hợp lệ.")
    normalized = value.strip()
    if not normalized and allow_empty:
        return ""
    if not normalized or len(normalized) > 4096 or any(ord(character) < 32 for character in normalized):
        raise ValueError("API key không hợp lệ.")
    return normalized


validate_ocr_lang = ocr_videocr.validate_ocr_lang


validate_ocr_model_mode = ocr_videocr.validate_ocr_model_mode


validate_ocr_frames_to_skip = ocr_videocr.validate_ocr_frames_to_skip


def validate_output_dir(value):
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Thư mục xuất không hợp lệ.")
    expanded = os.path.expandvars(os.path.expanduser(value.strip()))
    if not os.path.isabs(expanded):
        raise ValueError("Thư mục xuất phải là đường dẫn tuyệt đối.")
    return os.path.abspath(expanded)


validate_crop_coords = ocr_videocr.validate_crop_coords


def validate_video_resolution(value, allow_none=True):
    if value is None and allow_none:
        return None
    if not isinstance(value, dict):
        raise ValueError("Độ phân giải video không hợp lệ.")
    try:
        width = int(value["width"])
        height = int(value["height"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Độ phân giải video phải có chiều rộng và chiều cao.")
    if not 16 <= width <= 16384 or not 16 <= height <= 16384:
        raise ValueError("Độ phân giải video nằm ngoài giới hạn hỗ trợ.")
    return width, height


def sanitize_project_name(value, fallback="Du an Douyin"):
    if value is not None and not isinstance(value, str):
        raise ValueError("Tên bộ file không hợp lệ.")
    raw_name = (value or "").strip() or fallback
    name = unicodedata.normalize("NFKC", raw_name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = unicodedata.normalize("NFKC", fallback or "Du an Douyin")
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", name)
        name = re.sub(r"\s+", " ", name).strip(" .") or "Du an Douyin"
    if len(name) > MAX_PROJECT_NAME_LENGTH:
        name = name[:MAX_PROJECT_NAME_LENGTH].rstrip(" .")
    if name.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
        name = f"Video {name}"
    return name


def detect_video_source(text):
    """SourceRequest for the first supported video link in pasted text; ValueError otherwise."""
    return source_registry.detect_source(text)


def source_type_for_url(url, default="douyin"):
    try:
        return detect_video_source(url).site
    except ValueError:
        return default


def stop_process(proc, name):
    """Stop a child process and, on Windows, every process it started.

    Popen.terminate() and kill() only end the direct child on Windows, so
    VideOCR or FFmpeg helpers could keep running and hold the GPU or files.
    A child that ignores the request is logged instead of raising, so the
    original error (cancel, timeout) is not replaced.
    """
    if not proc or proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                [TASKKILL_EXE, "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                creationflags=NO_WINDOW_FLAGS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        log_to_app(f"Tiến trình {name} chưa thoát sau khi đã yêu cầu dừng.", "error")
        return
    log_to_app(f"Đã dừng tiến trình {name}.")


def register_active_process(name, proc):
    if getattr(workflow_context, "detached", False):
        return
    with active_process_lock:
        active_processes[name] = proc


def unregister_active_process(name, proc=None):
    if getattr(workflow_context, "detached", False):
        return
    with active_process_lock:
        if proc is None or active_processes.get(name) is proc:
            active_processes.pop(name, None)


def cancel_requested():
    event = getattr(workflow_context, "cancel_event", None) or cancel_event
    return event.is_set() or shutdown_event.is_set()


def check_cancel_requested():
    if shutdown_event.is_set():
        raise WorkflowCancelled("App đang đóng nên job đã dừng; mở lại app rồi bấm Chạy lại.")
    if cancel_requested():
        raise WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.")


def queue_worker_active():
    worker = queue_worker_thread
    return bool(worker and worker.is_alive())


def prefetch_active():
    thread = prefetch_thread
    return bool(thread and thread.is_alive())


def request_workflow_cancel():
    # current_job_id is read without queue_state_lock: this runs from HTTP threads
    # while the worker may hold that lock, and the read of a str is atomic.
    job_starting = bool(current_job_id) and queue_worker_active()
    # A preview download holds preview_lock; its downloader checks cancel_event too.
    preview_downloading = preview_lock.locked()
    if not workflow_lock.locked() and not job_starting and not preview_downloading:
        return False
    cancel_event.set()
    with active_process_lock:
        processes = list(active_processes.items())
    for name, proc in processes:
        try:
            stop_process(proc, name)
        except Exception:
            pass
    return True

def acquire_instance_lock():
    global instance_lock_handle
    if instance_lock_handle is not None:
        return True
    os.makedirs(CONFIG_DIR, exist_ok=True)
    handle = open(INSTANCE_LOCK_PATH, "a+b")
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
        instance_lock_handle = handle
        return True
    except (OSError, BlockingIOError):
        handle.close()
        return False


def release_instance_lock():
    global instance_lock_handle
    handle = instance_lock_handle
    if handle is None:
        return
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        handle.close()
        instance_lock_handle = None


def request_app_shutdown():
    if shutdown_event.is_set():
        return
    shutdown_event.set()
    cancel_event.set()
    prefetch_cancel_event.set()
    EVENTS.close()      # ends every open /api/events stream
    bridge = mcp_bridge
    if bridge is not None:
        bridge.stop(config_dir=CONFIG_DIR)
    adapter = editor_api
    if adapter:
        adapter.jobs.shutdown()
    upload = uploader_api
    if upload:
        upload.shutdown()
    v4_adapter = v4_api
    if v4_adapter:
        v4_adapter.shutdown()
    with active_process_lock:
        processes = list(active_processes.items())
    for name, proc in processes:
        try:
            stop_process(proc, name)
        except Exception:
            pass
    current = current_thread()
    thread = prefetch_thread
    if thread and thread.is_alive() and thread is not current:
        thread.join(timeout=5)
    OCR_WORKER.stop(timeout=10)
    # The worker checks shutdown_event before claiming another job; wait for it so a
    # job that starts during shutdown cannot leave VideOCR running.
    worker = queue_worker_thread
    if worker and worker.is_alive() and worker is not current:
        worker.join(timeout=15)
    with pipeline_state_lock:
        pub_threads = [th for th in pipeline_publish_threads if th.is_alive() and th is not current]
    for th in pub_threads:
        th.join(timeout=5)
    # Ownership/PID/profile/CDP checks stay in the browser cleanup helper. CDP
    # teardown can stall, so a closing GUI waits only a bounded extra interval.
    def cleanup_browser():
        if not shutdown_automation_browser():
            log_to_app("Trình duyệt của app còn bận; bỏ qua đóng lúc thoát, không tác động trình duyệt cá nhân.", "error")

    cleanup = Thread(target=cleanup_browser, name="browser-shutdown", daemon=True)
    cleanup.start()
    cleanup.join(timeout=2)
    if cleanup.is_alive():
        log_to_app("Đóng trình duyệt của app chưa phản hồi; không tiếp tục chờ khi thoát.", "error")
    # Last: every worker that could still record a task has been joined or abandoned above.
    close_job_store()


# DPAPI on Windows. Elsewhere secrets are not stored at all (legacy plain: values still load).
SECRET_STORE = desktop_secrets.default_secret_store()


def protect_config_secret(secret):
    secret = validate_translation_api_key(secret, allow_empty=True)
    return protect_text_secret(secret)


def protect_text_secret(secret):
    """Encrypt any secret text (API key, Douyin cookie) for the current Windows user."""
    if not secret:
        return ""
    redaction.register_secret(secret)
    return SECRET_STORE.protect(secret)


def unprotect_config_secret(protected):
    if not protected:
        return ""
    if not isinstance(protected, str):
        raise ValueError("API key đã lưu không hợp lệ.")
    text = SECRET_STORE.unprotect(protected)
    redaction.register_secret(text)
    return text


def url_origin(url):
    parsed = urlparse(str(url or "").strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}".lower()


def translation_api_key_slot(provider, base_url):
    return f"{provider}|{url_origin(base_url)}"


def configured_translation_api_slot(config):
    """Key slot for the provider and base URL origin currently in the settings."""
    provider = validate_translation_provider(config.get("translation_provider"))
    if provider == "notebook":
        return ""
    raw_base_url = config.get("translation_api_base_url", "")
    if (
        provider not in TRANSLATION_PROVIDER_PRESETS
        and not str(raw_base_url or "").strip()
        and not _translation_provider_defaults(provider).get("base_url")
    ):
        return ""
    base_url = validate_translation_api_base_url(raw_base_url, provider)
    return translation_api_key_slot(provider, base_url)


def legacy_translation_api_slot(config):
    """Slot for a key saved before v1.5.4, when one key served every provider."""
    try:
        if validate_translation_provider(config.get("translation_provider")) != "notebook":
            return configured_translation_api_slot(config)
    except ValueError:
        return ""
    base_url = str(config.get("translation_api_base_url") or "").strip()
    origin = url_origin(base_url)
    if not origin:
        return ""
    for provider, preset in TRANSLATION_PROVIDER_PRESETS.items():
        if preset.get("base_url") and url_origin(preset["base_url"]) == origin:
            return translation_api_key_slot(provider, base_url)
    return translation_api_key_slot("custom", base_url)


def get_translation_api_key(config):
    """Return the key saved for the configured provider and base URL origin only.

    A key never follows a switch to another provider or host, so it cannot be sent
    to a gateway it was not created for.
    """
    slot = configured_translation_api_slot(config)
    if not slot:
        return ""
    keys = config.get("translation_api_keys_protected")
    if isinstance(keys, dict) and keys.get(slot):
        return validate_translation_api_key(unprotect_config_secret(keys[slot]), allow_empty=True)
    if (config.get("translation_api_key_protected") or config.get("translation_api_key")) and (
        slot == legacy_translation_api_slot(config)
    ):
        protected = config.get("translation_api_key_protected", "")
        if protected:
            return validate_translation_api_key(unprotect_config_secret(protected), allow_empty=True)
        # Development configs created before DPAPI storage kept the key in plain text.
        plain_key = validate_translation_api_key(config.get("translation_api_key", ""), allow_empty=True)
        redaction.register_secret(plain_key)
        return plain_key
    return ""


def migrate_legacy_translation_api_key(config):
    """Bind a pre-v1.5.4 single key to the provider it was saved for, then drop it."""
    legacy_protected = config.get("translation_api_key_protected", "") or ""
    legacy_plain = config.get("translation_api_key", "") or ""
    if not legacy_protected and not legacy_plain:
        return
    try:
        slot = legacy_translation_api_slot(config)
    except ValueError:
        slot = ""
    if not slot:
        # Keep the old key untouched until it can be tied to a provider.
        return
    config.pop("translation_api_key_protected", None)
    config.pop("translation_api_key", None)
    keys = config.get("translation_api_keys_protected")
    keys = dict(keys) if isinstance(keys, dict) else {}
    if slot not in keys:
        keys[slot] = legacy_protected or protect_config_secret(legacy_plain)
    config["translation_api_keys_protected"] = keys


def read_text_file(path):
    # utf-8-sig accepts files saved with a UTF-8 BOM by Notepad and other editors.
    with open(path, "r", encoding="utf-8-sig") as handle:
        return handle.read()


def read_text_file_with_retry(path, attempts=3, delay_seconds=0.25):
    """Read a state file, retrying short locks held by antivirus, backup or OneDrive."""
    for attempt in range(1, attempts + 1):
        try:
            return read_text_file(path)
        except FileNotFoundError:
            raise
        except OSError:
            if attempt >= attempts:
                raise
            time.sleep(delay_seconds * attempt)
    raise OSError(f"Không đọc được file: {path}")


def validate_workbench_layout(value):
    """Validate the versioned UI layout; null clears the saved layout preference."""
    if value is None:
        return None
    fields = {"version", "sidebar_ratio", "console_ratio", "console_collapsed"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("Bố cục workbench không hợp lệ.")
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("Phiên bản bố cục workbench không được hỗ trợ.")
    for field in ("sidebar_ratio", "console_ratio"):
        ratio = value[field]
        if type(ratio) not in (int, float) or not 0 < ratio < 1 or not math.isfinite(ratio):
            raise ValueError("Tỷ lệ khung workbench phải là số hữu hạn lớn hơn 0 và nhỏ hơn 1.")
    if type(value["console_collapsed"]) is not bool:
        raise ValueError("Trạng thái thu gọn console không hợp lệ.")
    return dict(value)


VFX_INTENSITY_CHOICES = ("full", "balanced", "minimal")


def validate_vfx_intensity(value):
    """Validate the Sakuga VFX intensity level."""
    if not isinstance(value, str) or value not in VFX_INTENSITY_CHOICES:
        raise ValueError("Mức hiệu ứng VFX chỉ nhận: full, balanced hoặc minimal.")
    return value


def workbench_settings_fields(config):
    """Expose safe preferences without rewriting malformed or older saved settings."""
    enabled = config.get("sakuga_vfx_enabled", True)
    raw_intensity = config.get("vfx_intensity", "full")
    intensity = raw_intensity if isinstance(raw_intensity, str) and raw_intensity in VFX_INTENSITY_CHOICES else "full"
    try:
        layout = validate_workbench_layout(config.get("workbench_layout"))
    except ValueError:
        layout = None
    return {
        "sakuga_vfx_enabled": enabled if type(enabled) is bool else True,
        "vfx_intensity": intensity,
        "workbench_layout": layout,
    }


def load_app_config(strict=False):
    """Return the saved settings merged over defaults.

    A file that exists but cannot be read right now is never treated as corrupt.
    With strict=True that case raises OSError, so read-modify-write callers never
    save defaults over the real settings. Only invalid JSON is quarantined.
    """
    default_config = {
        "notebook_url": "",
        "translation_provider": "notebook",
        "translation_api_base_url": "",
        "translation_api_model": "",
        "translation_api_keys_protected": {},
        "translation_instructions": "",
        "ocr_lang": "ch",
        "ocr_model_mode": "auto",
        "ocr_frames_to_skip": None,
        "output_dir": "",
        "crop_coords": None,
        "edge_background": True,
        "sakuga_vfx_enabled": True,
        "vfx_intensity": "full",
        "workbench_layout": None,
        "browser_kind": browser_source.DEFAULT_KIND,
        "browser_path": "",
        "desktop_shortcut_initialized": False,
        "source_cookies_protected": {},
        "cookies_file": "",
        "videocr_path": "",
        "mcp_bridge_enabled": False,
        "mcp_bridge_port": mcp_bridge_service.DEFAULT_BRIDGE_PORT,
    }
    read_error = None
    with config_write_lock:
        if not os.path.exists(CONFIG_PATH):
            return default_config
        try:
            text = read_text_file_with_retry(CONFIG_PATH)
        except FileNotFoundError:
            return default_config
        except OSError as error:
            if strict:
                raise
            read_error = error
        else:
            try:
                saved_config = json.loads(text)
                if not isinstance(saved_config, dict):
                    raise ValueError("Cấu hình phải là một JSON object.")
            except ValueError:
                # json.JSONDecodeError and UnicodeDecodeError are both ValueError subclasses.
                quarantine_corrupt_file(CONFIG_PATH)
                return default_config
    if read_error is not None:
        log_to_app(f"Chưa đọc được file cấu hình, tạm dùng giá trị mặc định: {read_error}", "error")
        return default_config
    merged_config = {**default_config, **saved_config}
    return merged_config

def legacy_write_options(path):
    """Options that keep the v2.1.0 behaviour of this module's own writers in fsio.

    They use a visible "<name>.<random>.tmp" sibling and never fsync: the queue file
    is rewritten on every job change.
    """
    return {"prefix": os.path.basename(path) + ".", "fsync": False}


def legacy_write_json(path, value, *, make_parents=True):
    # newline=None and allow_nan=True reproduce json.dump() into a text-mode file.
    fsio.write_json_atomic(path, value, allow_nan=True, newline=None, make_parents=make_parents,
                           **legacy_write_options(path))


def save_app_config(config):
    with config_write_lock:
        legacy_write_json(CONFIG_PATH, config)


def is_packaged_app():
    return os.name == "nt" and bool(getattr(sys, "frozen", False))


def detect_install_mode():
    packaged = is_packaged_app()
    return app_updater.detect_install_mode(
        is_frozen=packaged,
        executable_path=sys.executable,
        platform_name="nt" if packaged else os.name,
    )


def supports_in_place_update():
    return detect_install_mode() in app_updater.AUTO_UPDATE_INSTALL_MODES


def get_windows_known_folder(csidl, label):
    if os.name != "nt":
        raise RuntimeError(f"Thư mục {label} chỉ hỗ trợ Windows.")
    import ctypes

    folder_path = ctypes.create_unicode_buffer(32768)
    result = ctypes.windll.shell32.SHGetFolderPathW(
        None,
        csidl,
        None,
        0,
        folder_path,
    )
    if result != 0 or not folder_path.value:
        raise OSError(result, f"Không xác định được thư mục {label} của Windows.")
    return os.path.abspath(folder_path.value)


def get_desktop_directory():
    # CSIDL_DESKTOPDIRECTORY also follows redirected OneDrive desktops.
    return get_windows_known_folder(0x0010, "Desktop")


def get_documents_directory():
    # CSIDL_PERSONAL follows the user's redirected Documents directory.
    return get_windows_known_folder(0x0005, "Documents")


def is_cloud_synced_path(path):
    if not path:
        return False
    for env_name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        root = os.environ.get(env_name)
        if root and path_is_within(path, root):
            return True
    return "onedrive" in os.path.normcase(os.path.abspath(path))


def get_default_output_directory():
    try:
        base_directory = get_documents_directory()
    except (OSError, RuntimeError):
        try:
            base_directory = get_desktop_directory()
        except (OSError, RuntimeError):
            base_directory = os.path.expanduser("~")
    return os.path.abspath(os.path.join(base_directory, "VietSub Studio"))


def desktop_shortcut_path():
    return os.path.join(get_desktop_directory(), "VietSub Studio.lnk")


def create_desktop_shortcut():
    if not is_packaged_app():
        raise RuntimeError("Shortcut chỉ được tạo từ bản VietSub Studio EXE.")

    target_path = os.path.abspath(sys.executable)
    if not os.path.isfile(target_path):
        raise FileNotFoundError("Không tìm thấy file VietSub Studio.exe hiện tại.")
    shortcut_path = desktop_shortcut_path()
    if not os.path.isdir(os.path.dirname(shortcut_path)):
        raise FileNotFoundError("Không tìm thấy thư mục Desktop của Windows.")

    shortcut_env = os.environ.copy()
    shortcut_env.update({
        "VIETSUB_SHORTCUT_PATH": shortcut_path,
        "VIETSUB_SHORTCUT_TARGET": target_path,
        "VIETSUB_SHORTCUT_WORKDIR": os.path.dirname(target_path),
        "VIETSUB_SHORTCUT_ICON": f"{target_path},0",
    })
    powershell_script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        "$shortcut = $shell.CreateShortcut($env:VIETSUB_SHORTCUT_PATH); "
        "$shortcut.TargetPath = $env:VIETSUB_SHORTCUT_TARGET; "
        "$shortcut.WorkingDirectory = $env:VIETSUB_SHORTCUT_WORKDIR; "
        "$shortcut.IconLocation = $env:VIETSUB_SHORTCUT_ICON; "
        "$shortcut.Description = 'VietSub Studio'; "
        "$shortcut.WindowStyle = 1; "
        "$shortcut.Save()"
    )
    completed = subprocess.run(
        [
            POWERSHELL_EXE,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            powershell_script,
        ],
        env=shortcut_env,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if completed.returncode != 0 or not os.path.isfile(shortcut_path):
        details = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(details or "Windows không thể tạo shortcut ngoài Desktop.")
    return shortcut_path


def ensure_initial_desktop_shortcut():
    # An instance with an explicit config folder (a smoke test, CI, a side-by-side copy) starts with a
    # fresh config; it must not repoint the user's desktop shortcut at itself. Inno Setup installer and
    # onedir builds manage their own shortcuts, so skip automatic creation there too. Settings can still create one.
    if (
        not is_packaged_app()
        or detect_install_mode() != app_updater.INSTALL_MODE_PORTABLE
        or CONFIG_DIR_OVERRIDE
    ):
        return ""
    try:
        config = load_app_config(strict=True)
    except OSError as error:
        log_to_app(f"Chưa đọc được cấu hình nên tạm bỏ qua shortcut ngoài Desktop: {error}", "error")
        return ""
    if config.get("desktop_shortcut_initialized"):
        return ""
    try:
        shortcut_path = create_desktop_shortcut()
        config["desktop_shortcut_initialized"] = True
        save_app_config(config)
        return shortcut_path
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        log_to_app(f"Chưa thể tạo shortcut ngoài Desktop: {error}", "error")
        return ""


parse_update_checksum = app_updater.parse_update_checksum
parse_update_signature = app_updater.parse_update_signature
find_update_executable_member = app_updater.find_update_executable_member


def download_release_asset(url, destination, max_bytes):
    return app_updater.download_release_asset(
        url, destination, max_bytes, current_version=APP_VERSION
    )


def prepare_update_executable(payload, *, include_prereleases=None):
    use_prereleases = (
        update_prereleases_enabled() if include_prereleases is None else bool(include_prereleases)
    )
    return app_updater.prepare_update_executable(
        payload,
        current_version=APP_VERSION,
        supports_update=supports_in_place_update,
        current_executable=sys.executable,
        download_asset=download_release_asset,
        include_prereleases=use_prereleases,
        install_mode=detect_install_mode,
    )


def launch_update_helper(update_package):
    return app_updater.launch_update_helper(
        update_package,
        popen=subprocess.Popen,
        powershell_exe=POWERSHELL_EXE,
    )


def schedule_app_exit(delay_seconds=1.5, shutdown_timeout=10.0):
    def exit_after_response():
        time.sleep(delay_seconds)
        cleanup = Thread(target=request_app_shutdown, name="update-shutdown", daemon=True)
        cleanup.start()
        cleanup.join(timeout=shutdown_timeout)
        os._exit(0)

    Thread(target=exit_after_response, daemon=True).start()


def write_durable_log(message):
    try:
        with log_file_lock:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) >= MAX_LOG_FILE_BYTES:
                oldest = f"{LOG_PATH}.{MAX_LOG_BACKUPS}"
                if os.path.exists(oldest):
                    os.remove(oldest)
                for index in range(MAX_LOG_BACKUPS - 1, 0, -1):
                    source = f"{LOG_PATH}.{index}"
                    if os.path.exists(source):
                        os.replace(source, f"{LOG_PATH}.{index + 1}")
                os.replace(LOG_PATH, f"{LOG_PATH}.1")
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
            # One entry per line: text from APIs or tools cannot fake extra log entries.
            safe_message = redaction.redact_text(message).replace("\r", "\\r").replace("\n", "\\n")
            with open(LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(f"{timestamp} {safe_message}\n")
    except OSError:
        pass


def log_to_app(msg, log_type="system", *, durable=True, quiet=None):
    """Show a line in the app console; durable=False keeps it out of the log file.

    quiet=None takes the flag of this thread's workflow context (True for the prefetch).
    """
    quiet = getattr(workflow_context, "quiet", False) if quiet is None else bool(quiet)
    safe_msg = redaction.redact_text(msg, redact_paths=(log_type == "error"))
    prefix = "[PREFETCH] " if quiet else ""
    console_message = f"{prefix}[{log_type.upper()}] {safe_msg}"
    if durable:
        write_durable_log(console_message)
    if sys.stdout is not None:
        try:
            print(console_message, flush=True)
        except (OSError, UnicodeError):
            # A legacy Windows console can reject Vietnamese output; logging must not stop a job.
            encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
            safe_message = console_message.encode(encoding, errors="backslashreplace").decode(encoding)
            try:
                print(safe_message, flush=True)
            except (OSError, UnicodeError):
                pass
    if quiet:
        return
    with status_lock:
        if log_type == "system":
            progress_status["logs"].append(f"[*] {safe_msg}")
        elif log_type == "ocr":
            progress_status["logs"].append(f"[VideOCR] {safe_msg}")
        elif log_type == "error":
            progress_status["logs"].append(f"[!] {safe_msg}")
        overflow = len(progress_status["logs"]) - MAX_LOG_LINES
        if overflow > 0:
            del progress_status["logs"][:overflow]
            progress_status["log_base_index"] += overflow
    EVENTS.bump()

from vietsub.sources.browser_lifecycle import BrowserLifecycle, HeadedBrowserRequired

# Browser work is serialized, including manual verification. The timer cannot
# close or restart a browser while a page, cookie export or translation owns it.
browser_lifecycle = BrowserLifecycle(lambda instance: close_owned_browser(instance))
browser_session_cookies = {}
browser_operation_state = local()


def browser_automation(function):
    """Retry visibly once, then restore headless at the outer successful boundary.

    Nested decorators share the override and let the outermost call handle the
    challenge: no browser restart can happen while an outer Playwright scope is
    still live. A failed/cancelled/login-needed retry stays visible.
    """
    from functools import wraps

    @wraps(function)
    def run(*args, **kwargs):
        with browser_lifecycle.lease():
            if getattr(browser_operation_state, "operation", None) is not None:
                return function(*args, **kwargs)
            browser_lifecycle.clear_manual_login()
            previous = getattr(browser_operation_state, "headless", None)
            operation = {"explicit_headed": previous is False, "opening_challenge": False}
            browser_operation_state.operation = operation
            try:
                try:
                    return function(*args, **kwargs)
                except HeadedBrowserRequired as challenge:
                    check_cancel_requested()
                    log_to_app("Trang yêu cầu xác minh; mở lại cùng profile để bạn thao tác trong trình duyệt.")
                    browser_operation_state.headless = False
                    operation["opening_challenge"] = True
                    try:
                        ensure_browser_running(background=False, headless=False, start_url=challenge.url)
                    finally:
                        operation["opening_challenge"] = False
                    result = function(*args, **kwargs)
                    # Function return unwound every page/context first. Do not hide
                    # a login failure, a timeout/empty result, or a pending cancel.
                    if result and not cancel_requested() and not operation["explicit_headed"]:
                        browser_operation_state.headless = previous
                        try:
                            if bool(load_app_config().get("edge_background", True)) and browser_verification_finished():
                                ensure_browser_running(headless=True)
                        except Exception as error:
                            # The captured/downloaded result remains valid even if
                            # Chrome cannot restart; report it rather than retry it.
                            log_to_app(f"Đã hoàn tất thao tác nhưng chưa trở lại headless: {error}", "error")
                    return result
            finally:
                browser_operation_state.headless = previous
                browser_operation_state.operation = None
    return run


def browser_verification_finished():
    """Fail closed before hiding a successful retry that may still show login UI.

    Some compatibility helpers return a URL even on a challenge timeout. A
    truthy return alone therefore cannot prove that verification was completed.
    This read-only check has its own short-lived Playwright scope, fully unwound
    before the caller restarts the same persistent profile.
    """
    instance = browser_lifecycle.instance or {}
    if instance.get("headless") or not instance.get("session"):
        return False
    with get_sync_playwright()() as playwright:
        browser = playwright.chromium.connect_over_cdp(instance["session"])
        if not browser.contexts or not browser.contexts[0].pages:
            return False
        for page in browser.contexts[0].pages:
            if page.url in BLANK_PAGE_URLS:
                continue
            probe = page.evaluate(browser_capture.ATTENTION_PROBE_SCRIPT)
            douyin_probe = page.evaluate(douyin_source.CAPTCHA_PROBE_SCRIPT)
            host = (urlparse(page.url).hostname or "").lower()
            google_login = (host == "gemini.google.com" or host == "accounts.google.com"
                            or host.endswith(".accounts.google.com")) and edge_page_needs_login(page)
            if (not isinstance(probe, dict) or not isinstance(douyin_probe, dict)
                    or browser_capture.is_attention_probe(probe)
                    or douyin_source.is_captcha_probe(douyin_probe)
                    or douyin_source.is_login_probe(douyin_probe)
                    or google_login):
                return False
    return True


def require_visible_browser(context, page):
    """Unwind headless page work before a same-profile restart for manual input."""
    if (browser_lifecycle.instance or {}).get("headless"):
        raise HeadedBrowserRequired(page.url)
    # Captures release their tab in finally, including login/error/timeouts.
    # Keep the visible verification tab until the successful outer boundary.
    try:
        page._vietsub_manual_verification = True
    except (AttributeError, TypeError):
        pass  # Compatibility test doubles may not expose Playwright attributes.
    if not set_browser_window_visibility(context, page, True):
        try:
            page.bring_to_front()
        except Exception:
            pass


def shutdown_automation_browser():
    """CLI/shutdown cleanup of the verified automation browser only."""
    try:
        return browser_lifecycle.shutdown()
    except Exception:
        return False


# Chromium writes the port it picked for --remote-debugging-port=0 into this file of
# its --user-data-dir. Browsers started by v2.1.0 and older used the fixed legacy port.
DEVTOOLS_ACTIVE_PORT_FILE = "DevToolsActivePort"


def read_devtools_active_port(profile):
    """Port of the browser running on this app-owned profile, or None."""
    try:
        with open(os.path.join(profile, DEVTOOLS_ACTIVE_PORT_FILE), "r", encoding="ascii", errors="replace") as handle:
            first_line = handle.readline().strip()
    except OSError:
        return None
    return int(first_line) if first_line.isdigit() and 0 < int(first_line) < 65536 else None


def clear_devtools_active_port(profile):
    """Forget a previous run's port before a new browser starts on the profile."""
    try:
        os.remove(os.path.join(profile, DEVTOOLS_ACTIVE_PORT_FILE))
    except FileNotFoundError:
        pass


def get_browser_debug_port():
    """Random port of the app's own browser; the legacy fixed port when none is recorded."""
    try:
        port = read_devtools_active_port(browser_profile_dir(get_browser_kind()))
    except (OSError, ValueError):
        port = None
    return port or BROWSER_DEBUG_PORT


def browser_debug_url(path=""):
    return f"http://127.0.0.1:{get_browser_debug_port()}{path}"


def get_browser_kind(config=None):
    config = load_app_config() if config is None else config
    try:
        return browser_source.validate_kind(config.get("browser_kind"))
    except ValueError:
        return browser_source.DEFAULT_KIND


def browser_label(kind=None, *, short=False):
    labels = browser_source.SHORT_LABELS if short else browser_source.LABELS
    return labels[kind or get_browser_kind()]


def browser_profile_dir(kind=None):
    """Profile folder of the automation browser: one per browser kind, inside CONFIG_DIR."""
    return browser_source.profile_dir(CONFIG_DIR, kind or get_browser_kind())


def resolve_chrome_executable():
    # PATH is searched last and only in absolute directories, never the current folder.
    return browser_source.find_chrome(path_lookup=resolve_path_executable)


def resolve_browser_executable(config=None):
    """Executable of the selected automation browser, or "" when it is not installed."""
    config = load_app_config() if config is None else config
    kind = get_browser_kind(config)
    if kind == "edge":
        return resolve_edge_executable()
    if kind == "custom":
        try:
            return browser_source.validate_custom_executable(config.get("browser_path") or "")
        except ValueError:
            return ""
    return resolve_chrome_executable()


def missing_browser_message(kind):
    if kind == "custom":
        return "Chưa chọn file .exe hợp lệ cho trình duyệt tuỳ chọn trong Thiết lập."
    other = "Microsoft Edge" if kind == "chrome" else "Google Chrome"
    return (
        f"Không tìm thấy {browser_label(kind)} trên máy. Hãy cài {browser_label(kind)} hoặc chọn {other} "
        "hay một file .exe khác ở mục Trình duyệt tự động hoá trong Thiết lập."
    )


def is_valid_browser_debug_payload(payload, kind=None):
    return browser_source.is_valid_debug_payload(payload, kind, get_browser_debug_port())


# The debug endpoint is on this machine: never send it through a system or VPN proxy.
LOCAL_URL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def read_debug_payload():
    """The /json/version answer on the debug port, or None when nothing answers."""
    if not debug_port_listening():
        return None
    try:
        with LOCAL_URL_OPENER.open(browser_debug_url("/json/version"), timeout=1.5) as response:
            payload = json.load(response)
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def split_windows_command_line(command_line):
    if os.name != "nt" or not command_line:
        return []
    import ctypes

    argument_count = ctypes.c_int()
    command_line_to_argv = ctypes.windll.shell32.CommandLineToArgvW
    command_line_to_argv.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    command_line_to_argv.restype = ctypes.POINTER(ctypes.c_wchar_p)
    arguments = command_line_to_argv(command_line, ctypes.byref(argument_count))
    if not arguments:
        return []
    try:
        return [arguments[index] for index in range(argument_count.value)]
    finally:
        local_free = ctypes.windll.kernel32.LocalFree
        local_free.argtypes = [ctypes.c_void_p]
        local_free.restype = ctypes.c_void_p
        local_free(ctypes.cast(arguments, ctypes.c_void_p))


def command_line_profile(command_line):
    """The single --user-data-dir of a browser command line, or "" (none, empty or several)."""
    values = []
    arguments = split_windows_command_line(command_line)
    index = 1
    while index < len(arguments):
        lowered = arguments[index].lower()
        if lowered == "--user-data-dir":
            if index + 1 >= len(arguments):
                return ""
            values.append(arguments[index + 1])
            index += 2
            continue
        if lowered.startswith("--user-data-dir="):
            values.append(arguments[index].split("=", 1)[1])
        index += 1
    if len(values) != 1 or not values[0]:
        return ""
    return os.path.abspath(os.path.normpath(values[0]))


def same_path(left, right):
    if not left or not right:
        return False
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def browser_command_line_uses_profile(command_line, expected_profile):
    return same_path(command_line_profile(command_line), expected_profile)


def browser_owner_matches(owner, executable, profile):
    """True when the process owning the debug port is this browser with this profile."""
    if not isinstance(owner, dict) or not executable:
        return False
    return (
        str(owner.get("name") or "").lower() == os.path.basename(executable).lower()
        and same_path(str(owner.get("path") or ""), executable)
        and browser_command_line_uses_profile(owner.get("command_line"), profile)
    )


def native_listening_pid(port):
    """PID listening on 127.0.0.1:port (or 0.0.0.0:port) from the Windows TCP table, else None."""
    import ctypes
    from ctypes import wintypes

    class TcpRow(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in (
            "state", "local_addr", "local_port", "remote_addr", "remote_port", "pid")]

    iphlpapi = ctypes.WinDLL("iphlpapi")
    for _ in range(3):
        size = wintypes.DWORD(0)
        # AF_INET (2) and TCP_TABLE_OWNER_PID_LISTENER (3).
        iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, 2, 3, 0)
        table = ctypes.create_string_buffer(max(size.value, 4) + 1024)
        size.value = len(table)
        result = iphlpapi.GetExtendedTcpTable(table, ctypes.byref(size), False, 2, 3, 0)
        if result == 0:
            break
        # ERROR_INSUFFICIENT_BUFFER (122): the table grew between the two calls.
        if result != 122:
            raise OSError(f"GetExtendedTcpTable failed ({result})")
    else:
        raise OSError("GetExtendedTcpTable failed")
    count = wintypes.DWORD.from_buffer(table).value
    rows = ctypes.cast(ctypes.addressof(table) + ctypes.sizeof(wintypes.DWORD), ctypes.POINTER(TcpRow))
    return next(
        (
            rows[index].pid for index in range(count)
            if ((rows[index].local_port & 0xFF) << 8 | (rows[index].local_port >> 8) & 0xFF) == port
            and rows[index].local_addr in (0x0100007F, 0)
        ),
        None,
    )


def debug_port_listening():
    """False only when the Windows TCP table shows no listener on the debug port.

    A refused connection to 127.0.0.1 takes about 2 s on Windows (it retries the SYN), so
    status checks and cold-start polling read the TCP table first (about 1 ms).
    """
    if os.name != "nt":
        return True
    try:
        return native_listening_pid(get_browser_debug_port()) is not None
    except Exception:
        return True


def native_debug_port_owner(port):
    """Process that listens on 127.0.0.1:port, read with the Windows API (about 2 ms)."""
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = [("length", wintypes.USHORT), ("maximum", wintypes.USHORT), ("buffer", ctypes.c_void_p)]

    kernel32 = ctypes.WinDLL("kernel32")
    ntdll = ctypes.WinDLL("ntdll")
    pid = native_listening_pid(port)
    if pid is None:
        return None
    # PROCESS_QUERY_LIMITED_INFORMATION is enough for a process of the same user.
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return {"pid": pid, "name": "", "path": "", "command_line": ""}
    try:
        path_buffer = ctypes.create_unicode_buffer(32768)
        path_length = wintypes.DWORD(len(path_buffer))
        kernel32.QueryFullProcessImageNameW(handle, 0, path_buffer, ctypes.byref(path_length))
        needed = wintypes.ULONG(0)
        # ProcessCommandLineInformation (60), Windows 8.1 and later.
        ntdll.NtQueryInformationProcess(handle, 60, None, 0, ctypes.byref(needed))
        command_line = ""
        if needed.value:
            buffer = ctypes.create_string_buffer(needed.value)
            if ntdll.NtQueryInformationProcess(handle, 60, buffer, needed, ctypes.byref(needed)) == 0:
                text = UnicodeString.from_buffer(buffer)
                command_line = ctypes.wstring_at(text.buffer, text.length // 2) if text.buffer else ""
    finally:
        kernel32.CloseHandle(handle)
    path = path_buffer.value
    return {"pid": pid, "name": os.path.basename(path), "path": path, "command_line": command_line}


def powershell_debug_port_owner(port):
    script = (
        f"$connection = Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 "
        f"-LocalPort {int(port)} -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "if (-not $connection) { exit 1 }; "
        "$process = Get-CimInstance Win32_Process -Filter "
        "(\"ProcessId=\" + $connection.OwningProcess) -ErrorAction SilentlyContinue; "
        "if (-not $process.CommandLine) { exit 1 }; "
        "[PSCustomObject]@{ ProcessId = $process.ProcessId; Name = $process.Name; "
        "ExecutablePath = $process.ExecutablePath; CommandLine = $process.CommandLine } | ConvertTo-Json -Compress"
    )
    try:
        completed = subprocess.run(
            [POWERSHELL_EXE, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, errors="replace", timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        metadata = json.loads(completed.stdout or "")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None
    if completed.returncode != 0 or not isinstance(metadata, dict):
        return None
    return {
        "pid": int(metadata.get("ProcessId") or 0),
        "name": str(metadata.get("Name") or ""),
        "path": str(metadata.get("ExecutablePath") or ""),
        "command_line": str(metadata.get("CommandLine") or ""),
    }


def get_debug_port_owner():
    """{"pid", "name", "path", "command_line"} of the debug port's owner, or None."""
    if os.name != "nt":
        return None
    port = get_browser_debug_port()
    try:
        return native_debug_port_owner(port)
    except Exception:
        # PowerShell and WMI are slower (about 1 s) but work where the Windows API call fails.
        return powershell_debug_port_owner(port)


def browser_debug_owner_uses_profile(config=None):
    config = load_app_config() if config is None else config
    kind = get_browser_kind(config)
    return browser_owner_matches(
        get_debug_port_owner(), resolve_browser_executable(config), browser_profile_dir(kind)
    )


def reset_browser_status_cache():
    with browser_status_lock:
        browser_status_cache.clear()


def check_browser_status(fresh=False):
    """True when the selected browser, started with the app's own profile, owns the debug port.

    Status polling from the UI reuses the owner check while the same browser session
    (webSocketDebuggerUrl) keeps answering; automation passes fresh=True.
    """
    payload = read_debug_payload()
    kind = get_browser_kind()
    if not is_valid_browser_debug_payload(payload, kind):
        reset_browser_status_cache()
        return False
    session_key = f"{kind}|{payload.get('webSocketDebuggerUrl')}"
    now = time.monotonic()
    with browser_status_lock:
        cached = dict(browser_status_cache)
    if (
        not fresh
        and cached.get("session_key") == session_key
        and now - float(cached.get("checked_at") or 0.0) < BROWSER_OWNER_CACHE_SECONDS
    ):
        return bool(cached.get("owner_ok"))
    try:
        owner_ok = bool(browser_debug_owner_uses_profile())
    except Exception:
        owner_ok = False
    with browser_status_lock:
        browser_status_cache.update({"session_key": session_key, "owner_ok": owner_ok, "checked_at": now})
    return owner_ok


def edge_executable_candidates():
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    if LOCALAPPDATA:
        candidates.append(
            os.path.join(LOCALAPPDATA, "Microsoft", "Edge", "Application", "msedge.exe")
        )
    return candidates


def resolve_edge_executable():
    return next(
        (
            os.path.abspath(candidate)
            for candidate in edge_executable_candidates()
            if os.path.isfile(candidate)
        ),
        "",
    )


def browser_profile_in_use(profile):
    """True while a browser runs with this profile: Chromium keeps its lockfile open."""
    lock_path = os.path.join(profile, "lockfile")
    if not os.path.exists(lock_path):
        return False
    try:
        with open(lock_path, "rb"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def is_app_browser_profile(profile):
    """A profile this app created: one per browser kind, plus the v1.6.0 Edge profile."""
    managed = [browser_source.profile_dir(CONFIG_DIR, kind) for kind in browser_source.KINDS]
    return any(same_path(profile, item) for item in managed + [USER_DATA_DIR_DEBUG])


def owned_browser_instance(config=None):
    """Capture both process and CDP identity; a profile path alone grants no ownership."""
    config = load_app_config() if config is None else config
    kind = get_browser_kind(config)
    executable = resolve_browser_executable(config)
    profile = browser_profile_dir(kind)
    owner = get_debug_port_owner()
    payload = read_debug_payload()
    if not browser_owner_matches(owner, executable, profile) or not is_valid_browser_debug_payload(payload, kind):
        return None
    arguments = split_windows_command_line(owner.get("command_line"))
    return {
        "pid": owner["pid"], "executable": executable, "profile": profile,
        "session": payload["webSocketDebuggerUrl"],
        "headless": any(arg == "--headless" or arg.startswith("--headless=") for arg in arguments),
    }


def close_owned_browser(instance):
    """Gracefully close an identity-checked app browser, retaining session cookies.

    A changed PID, profile, executable or CDP session means the browser has gone
    away. Never terminate a process by name, or send Browser.close to its successor.
    """
    owner = get_debug_port_owner()
    payload = read_debug_payload()
    if (
        not owner or owner.get("pid") != instance.get("pid")
        or not browser_owner_matches(owner, instance["executable"], instance["profile"])
        or not is_app_browser_profile(instance["profile"])
        or not payload or payload.get("webSocketDebuggerUrl") != instance.get("session")
    ):
        return True
    with get_sync_playwright()() as playwright:
        browser = playwright.chromium.connect_over_cdp(instance["session"])
        # Session cookies may otherwise be discarded on a clean Chrome exit.
        # Keep them only in memory; the persistent profile stores the rest.
        if browser.contexts:
            pending = browser_session_cookies.get(instance["profile"])
            if pending:
                browser.contexts[0].add_cookies(pending)
            browser_session_cookies[instance["profile"]] = browser.contexts[0].cookies()
        session = browser.new_browser_cdp_session()
        try:
            session.send("Browser.close")
        except Exception:
            # Chrome can close the transport before replying to Browser.close.
            pass
    deadline = time.monotonic() + browser_source.COLD_START_SECONDS
    for _ in range(BROWSER_COLD_START_POLLS):
        current = read_debug_payload()
        if (not current or current.get("webSocketDebuggerUrl") != instance["session"]) and not browser_profile_in_use(instance["profile"]):
            process = instance.get("process")
            if process is not None:
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    return False
            reset_browser_status_cache()
            return True
        if time.monotonic() >= deadline:
            break
        time.sleep(browser_source.POLL_SECONDS)
    return False


def close_debug_browser(owner):
    """Close a verified older app browser gracefully; never kill a personal browser."""
    profile = command_line_profile(owner.get("command_line"))
    executable = str(owner.get("path") or "")
    current = get_debug_port_owner()
    payload = read_debug_payload()
    known_executable = (
        os.path.basename(executable).lower() in ("chrome.exe", "msedge.exe", "chromium.exe")
        or same_path(executable, resolve_browser_executable())
    )
    if (
        not known_executable or not is_app_browser_profile(profile)
        or not browser_owner_matches(current, executable, profile)
        or current.get("pid") != owner.get("pid")
        or not is_valid_browser_debug_payload(payload)
    ):
        raise BrowserStartError("Không thể xác minh trình duyệt cũ thuộc app; giữ nguyên tiến trình đó.")
    instance = {"pid": current["pid"], "executable": executable, "profile": profile,
                "session": payload["webSocketDebuggerUrl"]}
    if not close_owned_browser(instance):
        raise BrowserStartError("Trình duyệt của app chưa đóng xong; hãy thử lại.")


def wait_for_debug_port(accept, polls):
    """Poll /json/version every POLL_SECONDS until accept(payload) is true.

    False after polls tries or polls * POLL_SECONDS of wall time, whichever comes first,
    so slow answers can never stretch the wait past its limit.
    """
    polls = int(polls)
    deadline = time.monotonic() + polls * browser_source.POLL_SECONDS
    for attempt in range(polls):
        check_cancel_requested()
        if accept(read_debug_payload()):
            return True
        if attempt + 1 >= polls or time.monotonic() >= deadline:
            break
        time.sleep(browser_source.POLL_SECONDS)
    return False


def minimize_browser_window():
    try:
        with get_sync_playwright()() as playwright:
            browser = playwright.chromium.connect_over_cdp(browser_debug_url())
            context = browser.contexts[0] if browser.contexts else None
            if context and context.pages:
                set_browser_window_visibility(context, context.pages[0], False)
    except Exception:
        pass


def make_room_on_debug_port(port):
    """Close an older automation browser of this app that still answers on the port.

    Anything else there is left alone: the new browser picks its own free port, so
    another program's DevTools endpoint (for example on the legacy fixed port) is
    neither needed nor touched.
    """
    owner = get_debug_port_owner()
    profile = command_line_profile((owner or {}).get("command_line"))
    if not (owner and profile and is_app_browser_profile(profile)):
        return
    log_to_app(f"Đóng trình duyệt tự động hoá cũ ({owner.get('name') or 'không rõ'}) đang giữ cổng {port}...")
    close_debug_browser(owner)
    if not wait_for_debug_port(lambda payload: payload is None, round(5 / browser_source.POLL_SECONDS)):
        raise BrowserStartError(f"Không đóng được trình duyệt tự động hoá cũ đang giữ cổng {port}.")


@browser_lifecycle.leased()
def ensure_browser_running(background=None, config=None, *, headless=None, start_url="about:blank"):
    """Lazily start or switch the dedicated browser; automation defaults to headless.

    Explicit background=False retains the login-button API for a visible window.
    Mode changes run under the operation lease and reuse the same profile.
    """
    check_cancel_requested()
    browser_lifecycle.clear_manual_login()
    operation = getattr(browser_operation_state, "operation", None)
    if operation is not None and not operation["opening_challenge"]:
        if headless is False or (headless is None and background is False):
            operation["explicit_headed"] = True
    config = load_app_config() if config is None else config
    kind = get_browser_kind(config)
    label = browser_label(kind)
    port = get_browser_debug_port()
    if headless is None:
        override = getattr(browser_operation_state, "headless", None)
        headless = override if override is not None else (
            bool(config.get("edge_background", True)) if background is None else bool(background)
        )
    if operation is not None and not bool(config.get("edge_background", True)):
        operation["explicit_headed"] = True
    with browser_launch_lock:
        if check_browser_status(fresh=True):
            instance = owned_browser_instance(config)
            if instance is None:
                # A successful status probe is not an ownership snapshot: the
                # port may have changed hands between the two reads. Fail closed.
                browser_lifecycle.forget()
                raise BrowserStartError(f"Không thể xác minh chủ sở hữu {label} trên cổng {port}; giữ nguyên trình duyệt đó.")
            previous_instance = browser_lifecycle.instance or {}
            if previous_instance.get("session") == instance["session"]:
                instance["initial_page_pending"] = previous_instance.get("initial_page_pending", False)
                instance["process"] = previous_instance.get("process")
            browser_lifecycle.remember(instance)
            if instance["headless"] == headless:
                return True
            if not close_owned_browser(instance):
                raise BrowserStartError(f"Chưa đóng được {label} để đổi chế độ; hãy thử lại.")
            browser_lifecycle.forget()
        if read_debug_payload() is not None:
            make_room_on_debug_port(port)
        executable = resolve_browser_executable(config)
        if not executable:
            raise BrowserStartError(missing_browser_message(kind))
        profile = browser_profile_dir(kind)
        if browser_profile_in_use(profile):
            raise BrowserStartError(
                f"{label} của VietSub Studio đang mở nhưng app không kết nối được cổng điều khiển của nó. "
                f"Hãy đóng cửa sổ {label} đó rồi thử lại."
            )
        if background is None:
            background = bool(config.get("edge_background", True))
        os.makedirs(profile, exist_ok=True)
        clear_devtools_active_port(profile)
        log_to_app(f"Đang mở {label} {'headless' if headless else 'hiển thị'} với profile riêng của app: {profile}")
        process = subprocess.Popen(
            # Port 0: the browser picks a free loopback port and records it in its profile.
            browser_source.launch_command(executable, profile, port=0, background=background,
                                          headless=headless, start_url=start_url),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            close_fds=True,
        )
        if not wait_for_debug_port(lambda payload: read_devtools_active_port(profile) is not None
                                   and is_valid_browser_debug_payload(payload, kind),
                                   BROWSER_COLD_START_POLLS):
            raise BrowserStartError(
                f"{label} đã mở nhưng cổng điều khiển không phản hồi sau "
                f"{browser_source.COLD_START_SECONDS} giây. Hãy đóng cửa sổ {label} của app rồi thử lại."
            )
        port = get_browser_debug_port()
        if not check_browser_status(fresh=True):
            raise BrowserStartError(f"Cổng {port} đã phản hồi nhưng không thuộc {label} của VietSub Studio.")
        instance = owned_browser_instance(config)
        if instance is None:
            browser_lifecycle.forget()
            raise BrowserStartError(f"Không thể xác minh chủ sở hữu {label} vừa mở trên cổng {port}.")
        instance["initial_page_pending"] = True
        instance["process"] = process
        browser_lifecycle.remember(instance)
        if background and not headless:
            minimize_browser_window()
        log_to_app(f"Đã mở {label} và kết nối cổng điều khiển {port}.")
        return True


def set_browser_window_visibility(context, page, visible):
    # Capture callbacks also run their "attention ended" cleanup on timeout or
    # cancellation. Keep a headed retry visible until the successful outer
    # boundary verifies it, rather than minimizing an unfinished login/challenge.
    if (not visible and getattr(browser_operation_state, "operation", None) is not None
            and getattr(browser_operation_state, "headless", None) is False):
        return True
    try:
        session = context.new_cdp_session(page)
        window_id = session.send("Browser.getWindowForTarget")["windowId"]
        if visible:
            session.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"windowState": "normal"}},
            )
            session.send(
                "Browser.setWindowBounds",
                {
                    "windowId": window_id,
                    "bounds": {"left": 80, "top": 60, "width": 1280, "height": 900},
                },
            )
            page.bring_to_front()
        else:
            session.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"windowState": "minimized"}},
            )
        session.detach()
        return True
    except Exception:
        return False


BLANK_PAGE_URLS = browser_source.BLANK_PAGE_URLS


def reuse_blank_page(context):
    """The browser's empty start tab when there is one, else a new tab."""
    return browser_source.reuse_page(context)


GEMINI_INPUT_SELECTORS = (
    "div.ql-editor",
    "div[contenteditable='true']",
    "[role='textbox']",
    "textarea",
)

GEMINI_LOGIN_SELECTORS = (
    "button:has-text('Đăng nhập')",
    "button:has-text('Sign in')",
    "a:has-text('Đăng nhập')",
    "a:has-text('Sign in')",
    "[role='button']:has-text('Đăng nhập')",
    "[role='button']:has-text('Sign in')",
)


first_visible_locator = translate_gemini.first_visible_locator
edge_page_needs_login = translate_gemini.edge_page_needs_login
wait_for_gemini_prompt = translate_gemini.wait_for_gemini_prompt


def get_sync_playwright():
    # Imported lazily so app startup does not pay the playwright import cost.
    from playwright.sync_api import sync_playwright
    return sync_playwright


def browser_context(playwright):
    """The persistent context of the automation browser (its own profile)."""
    endpoint = (browser_lifecycle.instance or {}).get("session") or browser_debug_url()
    browser = playwright.chromium.connect_over_cdp(endpoint)
    if not browser.contexts:
        raise BrowserStartError(f"Không tìm thấy profile {browser_label()} của app đang hoạt động.")
    context = browser.contexts[0]
    instance = browser_lifecycle.instance
    if instance and instance["profile"] in browser_session_cookies:
        cookies = browser_session_cookies[instance["profile"]]
        context.add_cookies(cookies)
        browser_session_cookies.pop(instance["profile"], None)
        for page in context.pages:
            if page.url not in BLANK_PAGE_URLS:
                try:
                    page.reload(wait_until="domcontentloaded", timeout=15000)
                except Exception:
                    pass
    if instance and instance.pop("initial_page_pending", False) and context.pages:
        context._vietsub_initial_page = context.pages[0]
    return context


@browser_lifecycle.leased()
def show_edge_for_login(notebook_url):
    """Show Gemini Notebook in the automation browser so the user can sign in to Google."""
    notebook_url = validate_notebook_url(notebook_url)
    ensure_browser_running(background=False, start_url=notebook_url)
    browser_lifecycle.grant_manual_login()
    with get_sync_playwright()() as playwright:
        context = browser_context(playwright)
        notebook_id = urlparse(notebook_url).path.rstrip("/").rsplit("/", 1)[-1]
        page = browser_source.reuse_page(context, notebook_url, matches=lambda item: notebook_id in item.url)
        if notebook_id not in page.url:
            page.goto(notebook_url)
        if not set_browser_window_visibility(context, page, True):
            page.bring_to_front()
    return True



def queue_process_output(stream, output_queue):
    try:
        for line in iter(stream.readline, ""):
            try:
                output_queue.put(line, timeout=0.1)
            except Full:
                try:
                    output_queue.get_nowait()
                except Empty:
                    pass
                try:
                    output_queue.put_nowait(line)
                except Full:
                    pass
    finally:
        stream.close()


def resolve_video_file_path(stored_path):
    if not isinstance(stored_path, str) or not stored_path.strip():
        raise FileNotFoundError("Bản ghi Douzy không có đường dẫn video hợp lệ.")
    stored_path = os.path.abspath(stored_path)
    if os.path.isfile(stored_path) and stored_path.lower().endswith(".mp4"):
        return stored_path

    folder_name = os.path.basename(os.path.normpath(stored_path))
    expected_file = os.path.join(stored_path, folder_name + ".mp4")
    if os.path.isfile(expected_file):
        return expected_file
    if os.path.isdir(stored_path):
        mp4_files = [
            os.path.join(stored_path, name)
            for name in os.listdir(stored_path)
            if name.lower().endswith(".mp4") and os.path.isfile(os.path.join(stored_path, name))
        ]
        if len(mp4_files) == 1:
            return mp4_files[0]
        matching = [
            path for path in mp4_files
            if os.path.splitext(os.path.basename(path))[0] == folder_name
            or os.path.splitext(os.path.basename(path))[0].startswith(
                tuple(f"{folder_name}{separator}" for separator in (".", "_", "-"))
            )
        ]
        if len(matching) == 1:
            return matching[0]
        if len(matching) > 1:
            raise FileNotFoundError("Douzy trả về nhiều file MP4 không thể xác định duy nhất.")
    return expected_file


def get_video_title(video_id):
    if not os.path.exists(DOUZY_DB):
        return ""
    try:
        conn = sqlite3.connect(DOUZY_DB, timeout=2)
        try:
            row = conn.execute(
                "SELECT title FROM aweme WHERE aweme_id = ? ORDER BY download_time DESC LIMIT 1",
                (video_id,),
            ).fetchone()
        finally:
            conn.close()
        return str(row[0] or "").strip() if row else ""
    except (OSError, sqlite3.Error):
        return ""


def find_douzy_thumbnail_file(video_path):
    if not isinstance(video_path, str) or not video_path:
        return ""
    video_path = os.path.abspath(video_path)
    video_dir = os.path.dirname(video_path)
    video_stem = os.path.splitext(os.path.basename(video_path))[0]
    if not os.path.isdir(video_dir):
        return ""

    for suffix in ("_cover", "_thumbnail", "_thumb"):
        for extension in ALLOWED_THUMBNAIL_EXTENSIONS:
            candidate = os.path.join(video_dir, video_stem + suffix + extension)
            if os.path.isfile(candidate) and os.path.getsize(candidate) > 0:
                return candidate
    return ""


def validate_douzy_thumbnail_url(value):
    if not isinstance(value, str) or not value.strip():
        return ""
    parsed = urlparse(value.strip())
    host = (parsed.hostname or "").lower()
    allowed_host = any(
        host == domain or host.endswith("." + domain)
        for domain in ("douyinpic.com", "douyincdn.com")
    )
    if parsed.scheme != "https" or not allowed_host:
        return ""
    return value.strip()


def get_douzy_thumbnail_url(video_id):
    if not os.path.exists(DOUZY_DB):
        return ""
    try:
        conn = sqlite3.connect(DOUZY_DB, timeout=2)
        try:
            row = conn.execute(
                "SELECT metadata FROM aweme WHERE aweme_id = ? ORDER BY download_time DESC LIMIT 1",
                (video_id,),
            ).fetchone()
        finally:
            conn.close()
        metadata = json.loads(row[0]) if row and row[0] else {}
        video = metadata.get("video") if isinstance(metadata, dict) else {}
        if not isinstance(video, dict):
            return ""
        for key in ("cover_original_scale", "origin_cover", "cover"):
            cover = video.get(key)
            urls = cover.get("url_list") if isinstance(cover, dict) else []
            if not isinstance(urls, list):
                continue
            for url in urls:
                validated = validate_douzy_thumbnail_url(url)
                if validated:
                    return validated
    except (OSError, sqlite3.Error, UnicodeError, json.JSONDecodeError):
        pass
    return ""


def thumbnail_extension(data):
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    return ""


def download_thumbnail(url, destination_without_extension):
    url = validate_douzy_thumbnail_url(url)
    if not url:
        raise ValueError("URL thumbnail không thuộc máy chủ ảnh Douyin hợp lệ.")
    request_headers = {"User-Agent": "Mozilla/5.0 VietSub-Studio"}
    request_object = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request_object, timeout=20) as response:
        final_url = response.geturl() if hasattr(response, "geturl") else url
        if not validate_douzy_thumbnail_url(final_url):
            raise ValueError("Thumbnail chuyển hướng ra ngoài máy chủ ảnh Douyin.")
        declared_size = response.headers.get("Content-Length")
        if declared_size and int(declared_size) > MAX_THUMBNAIL_BYTES:
            raise ValueError("Thumbnail vượt quá giới hạn 20 MB.")
        data = response.read(MAX_THUMBNAIL_BYTES + 1)
        if len(data) > MAX_THUMBNAIL_BYTES:
            raise ValueError("Thumbnail vượt quá giới hạn 20 MB.")
        extension = thumbnail_extension(data)
    if not data or not extension:
        raise ValueError("Dữ liệu thumbnail không phải ảnh JPG, PNG hoặc WebP hợp lệ.")

    destination = destination_without_extension + extension
    temporary_path = f"{destination}.{uuid.uuid4().hex}.tmp"
    try:
        with open(temporary_path, "wb") as handle:
            handle.write(data)
        os.replace(temporary_path, destination)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)
    return destination


def validate_local_thumbnail_file(path):
    size = os.path.getsize(path)
    if size <= 0 or size > MAX_THUMBNAIL_BYTES:
        raise ValueError("Thumbnail local trống hoặc vượt quá giới hạn 20 MB.")
    with open(path, "rb") as handle:
        header = handle.read(16)
    detected_extension = thumbnail_extension(header)
    if not detected_extension:
        raise ValueError("Thumbnail local không phải ảnh JPG, PNG hoặc WebP hợp lệ.")
    return detected_extension


def prepare_project_thumbnail(source_video, video_id, project_dir, project_name):
    source_thumbnail = find_douzy_thumbnail_file(source_video)
    destination_base = os.path.join(project_dir, project_name + ".thumbnail")
    try:
        if source_thumbnail:
            detected_extension = validate_local_thumbnail_file(source_thumbnail)
            destination = destination_base + detected_extension
            shutil.copy2(source_thumbnail, destination)
            log_to_app(f"Đã thêm thumbnail vào bộ kết quả: {destination}")
            return destination

        thumbnail_url = get_douzy_thumbnail_url(video_id)
        if thumbnail_url:
            destination = download_thumbnail(thumbnail_url, destination_base)
            log_to_app(f"Đã tải thumbnail vào bộ kết quả: {destination}")
            return destination
    except (OSError, ValueError, urllib.error.URLError, TimeoutError) as error:
        log_to_app(f"Không thể lấy thumbnail, tiếp tục xử lý video: {error}", "error")
    return ""


def allocate_project_directory(output_root, project_name):
    os.makedirs(output_root, exist_ok=True)
    for suffix in range(1, 1000):
        final_name = project_name if suffix == 1 else f"{project_name} ({suffix})"
        project_dir = os.path.join(output_root, final_name)
        try:
            os.mkdir(project_dir)
            return final_name, project_dir
        except FileExistsError:
            continue
    raise FileExistsError("Có quá nhiều bộ file trùng tên trong thư mục kết quả.")


def try_hardlink_video(source_path, destination_path):
    # An app-managed upload is immutable, so a same-volume hard link replaces a
    # full data copy with an instant metadata operation.
    try:
        os.link(source_path, destination_path)
        return True
    except OSError:
        return False


def copy_file_atomic(source_path, destination_path):
    temporary_path = f"{destination_path}.{uuid.uuid4().hex}.part"
    total_size = max(os.path.getsize(source_path), 1)
    copied_size = 0
    last_reported_bucket = 0
    try:
        with open(source_path, "rb") as source, open(temporary_path, "wb") as destination:
            while True:
                check_cancel_requested()
                chunk = source.read(4 * 1024 * 1024)
                if not chunk:
                    break
                destination.write(chunk)
                copied_size += len(chunk)
                bucket = min(10, int(copied_size * 10 / total_size))
                if bucket > last_reported_bucket:
                    last_reported_bucket = bucket
                    log_to_app(f"Sao chép video: {bucket * 10}%")
        shutil.copystat(source_path, temporary_path)
        os.replace(temporary_path, destination_path)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)


def move_file_safely(source_path, destination_path):
    source_path = os.path.abspath(source_path)
    destination_path = os.path.abspath(destination_path)
    if os.path.normcase(source_path) == os.path.normcase(destination_path):
        return destination_path

    os.makedirs(os.path.dirname(destination_path), exist_ok=True)
    try:
        os.replace(source_path, destination_path)
    except OSError:
        copy_file_atomic(source_path, destination_path)
        os.remove(source_path)
    return destination_path


def files_have_same_content(first_path, second_path):
    if os.path.getsize(first_path) != os.path.getsize(second_path):
        return False
    first_hash = hashlib.sha256()
    second_hash = hashlib.sha256()
    with open(first_path, "rb") as first, open(second_path, "rb") as second:
        while True:
            first_chunk = first.read(1024 * 1024)
            second_chunk = second.read(1024 * 1024)
            if first_chunk != second_chunk:
                return False
            if not first_chunk:
                break
            first_hash.update(first_chunk)
            second_hash.update(second_chunk)
    return first_hash.digest() == second_hash.digest()


def path_is_within(path, directory):
    if not path or not directory:
        return False
    try:
        common = os.path.commonpath((os.path.abspath(path), os.path.abspath(directory)))
        return os.path.normcase(common) == os.path.normcase(os.path.abspath(directory))
    except (OSError, ValueError):
        return False


def get_download_cache_dir(config=None):
    """Folder where downloaded videos wait until their project is finished.

    It sits inside the output directory, so moving a finished video into its project
    folder is a rename on the same drive rather than a multi-GB copy.
    """
    if DOWNLOAD_DIR_OVERRIDE:
        return os.path.abspath(DOWNLOAD_DIR_OVERRIDE)
    config = load_app_config() if config is None else config
    try:
        output_root = validate_output_dir(config.get("output_dir", ""))
    except ValueError:
        output_root = ""
    return os.path.join(output_root or get_default_output_directory(), DOWNLOAD_CACHE_DIRNAME)


def should_move_downloaded_source(source_video):
    """True for a video VietSub Studio downloaded itself: it moves into the project at the end."""
    if not source_video:
        return False
    source_dir = os.path.dirname(os.path.abspath(source_video))
    return (
        path_is_within(source_video, get_download_cache_dir())
        and not os.path.isfile(os.path.join(source_dir, "project.json"))
    )


def project_asset_destination(source_path, source_video, project):
    filename = os.path.basename(source_path)
    stem, extension = os.path.splitext(filename)
    source_stem = os.path.splitext(os.path.basename(source_video))[0]
    project_name = project["project_name"]

    if os.path.normcase(source_path) == os.path.normcase(source_video):
        return project["video_destination"]
    if stem.startswith(source_stem):
        asset_name = stem[len(source_stem):].strip(" ._-").lower()
        if (
            asset_name in {"cover", "origin_cover", "thumbnail", "thumb"}
            and extension.lower() in ALLOWED_THUMBNAIL_EXTENSIONS
        ):
            normalized_extension = ".jpg" if extension.lower() == ".jpeg" else extension.lower()
            return os.path.join(project["project_dir"], project_name + ".thumbnail" + normalized_extension)
        if asset_name:
            safe_asset_name = sanitize_project_name(asset_name, fallback="asset").replace(" ", "-")
            destination = os.path.join(
                project["project_dir"], f"{project_name}.{safe_asset_name}{extension.lower()}"
            )
            reserved_paths = {
                os.path.normcase(project["raw_srt"]),
                os.path.normcase(project["translated_srt"]),
                os.path.normcase(os.path.join(project["project_dir"], "project.json")),
            }
            if os.path.normcase(destination) in reserved_paths:
                destination = os.path.join(
                    project["project_dir"],
                    f"{project_name}.douzy-{safe_asset_name}{extension.lower()}",
                )
            return destination
    return os.path.join(project["project_dir"], filename)


def replace_source_video_references(old_path, new_path):
    old_path = os.path.abspath(old_path)
    with preview_registry_lock:
        for preview in preview_registry.values():
            if os.path.normcase(str(preview.get("source_video") or "")) == os.path.normcase(old_path):
                preview["source_video"] = new_path
    with queue_state_lock:
        candidate_jobs = copy.deepcopy(workflow_jobs)
        for job in candidate_jobs:
            if os.path.normcase(str(job.get("source_video") or "")) == os.path.normcase(old_path):
                job["source_video"] = new_path
        try:
            commit_queue_jobs_locked(candidate_jobs)
        except OSError as error:
            log_to_app(f"Chưa thể lưu đường dẫn video mới vào hàng đợi: {error}", "error")


def finalize_project_assets(project, video_id=""):
    if not project.get("move_source_video"):
        return project

    source_video = os.path.abspath(project["video"])
    destination_video = os.path.abspath(project["video_destination"])
    if not os.path.isfile(source_video):
        if os.path.isfile(destination_video):
            project.update({
                "video": destination_video,
                "source_video": destination_video,
                "move_source_video": False,
            })
            return project
        raise FileNotFoundError("Video đã tải không còn tồn tại để chuyển vào thư mục dự án.")

    source_dir = os.path.dirname(source_video)
    source_stem = os.path.splitext(os.path.basename(source_video))[0]
    candidates = []
    source_norm = os.path.normcase(source_video)
    for name in os.listdir(source_dir):
        candidate = os.path.join(source_dir, name)
        if not os.path.isfile(candidate):
            continue
        candidate_norm = os.path.normcase(candidate)
        candidate_stem = os.path.splitext(name)[0]
        related_name = (
            candidate_stem == source_stem
            or candidate_stem.startswith(tuple(f"{source_stem}{separator}" for separator in (".", "_", "-")))
        )
        if candidate_norm == source_norm or related_name:
            candidates.append(candidate)

    # Preflight destinations before moving anything to prevent accidental overwrite.
    planned_destinations = {}
    for candidate in candidates:
        destination = os.path.abspath(project_asset_destination(candidate, source_video, project))
        destination_key = os.path.normcase(destination)
        previous = planned_destinations.get(destination_key)
        if previous and os.path.normcase(previous) != os.path.normcase(candidate):
            raise FileExistsError(f"Hai file đi kèm có cùng đích: {os.path.basename(candidate)}")
        planned_destinations[destination_key] = candidate
        if os.path.exists(destination) and os.path.normcase(destination) != os.path.normcase(candidate):
            if not files_have_same_content(candidate, destination):
                raise FileExistsError(f"Đích asset đã tồn tại và khác nội dung: {destination}")

    # Move the large MP4 last so an ancillary-asset error leaves the retry source intact.
    candidates.sort(key=lambda path: os.path.normcase(path) == source_norm)
    log_to_app("Đang chuyển video và các file đi kèm vào thư mục dự án...")
    moved_video = ""
    for candidate in candidates:
        destination = os.path.abspath(project_asset_destination(candidate, source_video, project))
        if os.path.exists(destination) and os.path.normcase(destination) != os.path.normcase(candidate):
            os.remove(candidate)
            moved_path = destination
        else:
            moved_path = move_file_safely(candidate, destination)
        if os.path.normcase(candidate) == source_norm:
            moved_video = moved_path
        elif ".thumbnail" in os.path.basename(moved_path).lower():
            project["thumbnail"] = moved_path

    if not moved_video:
        moved_video = move_file_safely(source_video, destination_video)
    try:
        os.rmdir(source_dir)
    except OSError:
        pass

    project["original_source_video"] = source_video
    project["video"] = moved_video
    project["source_video"] = moved_video
    project["move_source_video"] = False
    replace_source_video_references(source_video, moved_video)
    log_to_app(f"Đã gom video và các file đi kèm vào: {project['project_dir']}")
    return project


def prepare_project_files(
    source_video,
    requested_name,
    video_id,
    video_title="",
    output_dir="",
    defer_video_move=False,
    include_thumbnail=False,
):
    check_cancel_requested()
    if not os.path.isfile(source_video) or os.path.getsize(source_video) <= 0:
        raise FileNotFoundError(f"Không tìm thấy file video hoàn chỉnh: {source_video}")
    fallback_name = video_title or f"Douyin {video_id}"
    sanitized_name = sanitize_project_name(requested_name, fallback=fallback_name)
    default_root = get_default_output_directory()
    output_root = validate_output_dir(output_dir) or default_root
    project_name, project_dir = allocate_project_directory(output_root, sanitized_name)
    # Keep the container of the source: an MKV picked on this computer stays .mkv.
    video_extension = os.path.splitext(source_video)[1].lower()
    if video_extension not in local_source.LOCAL_VIDEO_EXTENSIONS:
        video_extension = ".mp4"
    video_destination = os.path.join(project_dir, project_name + video_extension)
    video_path = os.path.abspath(source_video) if defer_video_move else video_destination
    raw_srt_path = os.path.join(project_dir, project_name + ".raw.srt")
    translated_srt_path = os.path.join(project_dir, project_name + ".vi.srt")

    log_to_app(f"Tạo bộ file đồng bộ với tên: {project_name}")
    try:
        check_cancel_requested()
        if defer_video_move:
            log_to_app("Dùng video vừa tải trong lúc xử lý; sẽ chuyển vào dự án sau khi dịch xong.")
        elif try_hardlink_video(source_video, video_path):
            # Same drive: the project gets a hard link, so no second copy of a large video.
            log_to_app("Đã liên kết video vào thư mục kết quả (hard link), không cần sao chép lại.")
        else:
            log_to_app("Đang sao chép video vào thư mục kết quả...")
            copy_file_atomic(source_video, video_path)
        thumbnail_path = (
            prepare_project_thumbnail(source_video, video_id, project_dir, project_name)
            if include_thumbnail else ""
        )
    except Exception:
        try:
            os.rmdir(project_dir)
        except OSError:
            pass
        raise

    return {
        "project_name": project_name,
        "project_dir": project_dir,
        "video": video_path,
        "source_video": os.path.abspath(source_video),
        "video_destination": video_destination,
        "move_source_video": bool(defer_video_move),
        "thumbnail": thumbnail_path,
        "raw_srt": raw_srt_path,
        "translated_srt": translated_srt_path,
    }


def write_project_manifest(project, *, video_id, source_url, status, error="", reset_manual_srt=False):
    safe_error = redaction.redact_error(error) if error else ""
    manifest_path = os.path.join(project["project_dir"], "project.json")
    manifest = {
        "project_name": project["project_name"],
        "video_id": video_id,
        "source_url": source_url,
        "status": status,
        "error": safe_error,
        "video": project["video"],
        "source_video": project["source_video"],
        "original_source_video": project.get("original_source_video", ""),
        "video_destination": project.get("video_destination", project["video"]),
        "move_source_video": bool(project.get("move_source_video")),
        "thumbnail": project.get("thumbnail", ""),
        "raw_srt": project["raw_srt"],
        "translated_srt": project["translated_srt"],
        "publish_metadata": project.get("publish_metadata", ""),
        "source_video_deleted": project.get("source_video_deleted", False),
        "source_cleanup_bytes": project.get("source_cleanup_bytes", 0),
        "source_cleanup_errors": project.get("source_cleanup_errors", []),
        "crop_coords": project.get("crop_coords"),
        "video_resolution": project.get("video_resolution"),
        "updated_at": int(time.time()),
    }
    legacy_write_json(manifest_path, manifest, make_parents=False)
    # Add the inter-workspace sidecar without changing the legacy export contract.
    # A locked/corrupt newer sidecar must not turn a valid VietSub export into a failure.
    try:
        target, _ = project_manifest.save_project(
            project,
            video_id=video_id,
            source_url=source_url,
            status=status,
            error=safe_error,
            reset_manual_srt=reset_manual_srt,
        )
        project["project_manifest"] = target
    except (OSError, ValueError) as manifest_error:
        log_to_app(f"Bộ file VietSub được giữ nguyên; chưa lưu được manifest Workbench: {manifest_error}", "error")


read_videocr_gui_settings = ocr_runner.read_videocr_gui_settings


videocr_ini_flag = ocr_videocr.videocr_ini_flag


get_videocr_crop_coords = ocr_runner.get_videocr_crop_coords
get_saved_crop_coords = ocr_runner.get_saved_crop_coords

def resolve_path_executable(name):
    """Find a tool in absolute PATH directories only.

    shutil.which on Windows searches the current directory before PATH, so a
    file such as Downloads\\ffprobe.exe would run instead of the real tool.
    """
    file_names = [name]
    if os.name == "nt" and not name.lower().endswith(".exe"):
        file_names = [name + ".exe"]
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        directory = directory.strip().strip('"')
        if not directory or not os.path.isabs(directory):
            continue
        for file_name in file_names:
            candidate = os.path.abspath(os.path.join(directory, file_name))
            if os.path.isfile(candidate) and (os.name == "nt" or os.access(candidate, os.X_OK)):
                return candidate
    return ""


def resolve_ffprobe_executable():
    return resolve_path_executable("ffprobe")


def resolve_ffmpeg_executable():
    return resolve_path_executable("ffmpeg")


from vietsub.media_cache import cached_media


@cached_media()
def get_video_resolution(video_path):
    ffprobe_path = resolve_ffprobe_executable()
    if not ffprobe_path:
        return None
    cmd = [
        ffprobe_path, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0",
        video_path
    ]
    try:
        out = subprocess.check_output(
            cmd,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW_FLAGS,
        ).strip()
        parts = out.split("x")
        if len(parts) == 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return None


def positive_media_number(value):
    """Parse optional FFprobe scalars without accepting booleans, NaN or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def parse_video_frame_rate(value):
    if isinstance(value, str) and "/" in value:
        numerator, _, denominator = value.partition("/")
        numerator = positive_media_number(numerator)
        denominator = positive_media_number(denominator)
        return positive_media_number(numerator / denominator) if numerator and denominator else None
    return positive_media_number(value)


@cached_media()
def get_video_metadata(video_path):
    """Optional preview telemetry; failure must never prevent preparing or OCRing a video."""
    ffprobe_path = resolve_ffprobe_executable()
    if not ffprobe_path:
        return None
    try:
        data = json.loads(subprocess.check_output(
            [ffprobe_path, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=duration,avg_frame_rate,r_frame_rate,bit_rate:format=duration,bit_rate",
             "-of", "json", video_path],
            text=True, encoding="utf-8", timeout=15,
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW_FLAGS,
        ))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(data, dict):
        return None
    streams = data.get("streams")
    stream = streams[0] if isinstance(streams, list) and streams and isinstance(streams[0], dict) else {}
    container = data.get("format") if isinstance(data.get("format"), dict) else {}
    bit_rate = positive_media_number(stream.get("bit_rate")) or positive_media_number(container.get("bit_rate"))
    metadata = {
        "duration": positive_media_number(stream.get("duration")) or positive_media_number(container.get("duration")),
        "frame_rate": parse_video_frame_rate(stream.get("avg_frame_rate")) or parse_video_frame_rate(stream.get("r_frame_rate")),
        "bit_rate": (int(bit_rate) or None) if bit_rate is not None else None,
    }
    return metadata if any(value is not None for value in metadata.values()) else None


@cached_media()
def get_video_duration_seconds(video_path):
    ffprobe_path = resolve_ffprobe_executable()
    if not ffprobe_path:
        return None
    cmd = [
        ffprobe_path, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", video_path,
    ]
    try:
        duration = float(subprocess.check_output(
            cmd,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            creationflags=NO_WINDOW_FLAGS,
        ).strip())
        return duration if math.isfinite(duration) and duration > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


format_videocr_time = ocr_videocr.format_videocr_time


format_srt_timestamp = srt_utils.format_timestamp_clamped


align_crop_for_h264 = ocr_videocr.align_crop_for_h264


build_videocr_normalization_filter = ocr_videocr.build_videocr_normalization_filter


build_videocr_command = ocr_runner.build_videocr_command
videocr_candidate_paths = ocr_runner.videocr_candidate_paths
validate_videocr_path = ocr_runner.validate_videocr_path
resolve_videocr_cli = ocr_runner.resolve_videocr_cli
videocr_settings_fields = ocr_runner.videocr_settings_fields


videocr_timeout_seconds = ocr_videocr.videocr_timeout_seconds
videocr_progress = ocr_videocr.videocr_progress


write_process_failure_tail = ocr_runner.write_process_failure_tail
execute_videocr_command = ocr_runner.execute_videocr_command
transcode_videocr_chunk = ocr_runner.transcode_videocr_chunk
read_videocr_srt_entries = ocr_runner.read_videocr_srt_entries
write_merged_videocr_srt = ocr_runner.write_merged_videocr_srt
plan_videocr = ocr_runner.plan_videocr
videocr_plan_geometry = ocr_runner.videocr_plan_geometry
videocr_plan_key = ocr_runner.videocr_plan_key
execute_videocr_plan = ocr_runner.execute_videocr_plan
run_videocr = ocr_runner.run_videocr
# One OCR worker for the session: it OCRs the next queued video while the running job translates.
OCR_WORKER = ocr_ahead.create_worker()
start_ocr_worker = ocr_ahead.start_worker

@browser_automation
def resolve_url_via_browser(short_url, notebook_url=""):
    """Follow a share link in the automation browser when the HTTP resolution failed."""
    check_cancel_requested()
    label = browser_label(short=True)
    try:
        ensure_browser_running()
    except BrowserStartError as error:
        log_to_app(f"Không mở được {label} để giải mã link share: {error}", "error")
        return None

    log_to_app(f"Giải mã link share bằng {label}: {short_url}")
    try:
        with get_sync_playwright()() as p:
            context = browser_context(p)
            page = browser_source.reuse_page(context, short_url)
            try:
                page.goto(short_url, wait_until="domcontentloaded", timeout=15000)
                # Poll for the redirect; extend only an actual manual challenge.
                deadline = time.monotonic() + 5
                attention = False
                while time.monotonic() < deadline:
                    check_cancel_requested()
                    if browser_capture.page_needs_attention(page):
                        require_visible_browser(context, page)
                        if not attention:
                            attention = True
                            deadline = time.monotonic() + 180
                    elif re.search(r"/(?:video|note)/\d+", urlparse(page.url).path):
                        break
                    page.wait_for_timeout(250)
                resolved_url = page.url
                log_to_app(f"Trình duyệt giải mã thành: {resolved_url}")
                return resolved_url
            finally:
                browser_source.release_page(context, page)
    except (WorkflowCancelled, HeadedBrowserRequired):
        raise
    except Exception as e:
        log_to_app(f"Lỗi giải mã link share qua {label}: {e}", "error")
        return None

SRT_TIMECODE_PATTERN = srt_utils.TIMECODE_PATTERN
SRT_TIMECODE_LINE_PATTERN = srt_utils.TIMECODE_LINE_PATTERN


TRANSLATION_DEFAULT_INSTRUCTIONS = translate_prompts.TRANSLATION_DEFAULT_INSTRUCTIONS

# Optional preset for Delta Force game videos (the v1.5.3 default glossary).
TRANSLATION_PRESET_DELTA_FORCE = """\
Bạn là chuyên gia dịch phụ đề Trung sang Việt, đặc biệt am hiểu ngữ cảnh game,
phim hành động khoa học viễn tưởng và video cốt truyện.

QUY TẮC BẮT BUỘC:
- Dịch tự nhiên, mượt mà, bám sát ngữ cảnh; không dịch word-by-word.
- Chọn đại từ nhân xưng theo quan hệ và sắc thái nhân vật (tôi/cậu, tao/mày,
  ngài/tôi, sếp/tôi...). Giữ cách xưng hô nhất quán trong đoạn.
- Giữ nguyên tuyệt đối số thứ tự và timestamp của từng block.
- Chỉ được tạo đúng một block SRT ở phần trả lời; không chèn lời giải thích vào block.
- Sau block code, liệt kê ngắn gọn các tên riêng/địa danh, thuật ngữ và đại từ
  nhân xưng đã dùng để hậu kiểm. Phần liệt kê này nằm ngoài block SRT.

TỪ ĐIỂN THUẬT NGỮ VÀ TÊN RIÊNG:
- Nhân vật: Saeed (赛伊德), Kami (卡米), Tiến sĩ Prometheus (罗米修斯博士),
  Zoya (佐娅), Alexei (阿列克谢), Reyes (雷斯), Claire (克莱尔), Raven (渡鸦),
  Luna (露娜), Kai (凯), Landon (兰登), Carl (卡尔), Pete (比特),
  Desmoulin (德穆兰), Hudson (哈德森), Hamuk (哈姆克), Vô Danh (无名),
  T-Boy (T 仔), Echo (回响), Vương Vũ Hạo (王宇昊), Lina (莉娜).
- Thế lực/tổ chức: Haavk (哈夫克), Ahsahra (阿萨拉), G.T.I, Delta (三角洲),
  Vệ binh Ahsahra (阿萨拉卫队), Ổ Chuột Đỏ (红鼠窝), Đội Tăng Tốc (加速部队),
  Lực lượng phản ứng nhanh (快反部队), Phi đội Cánh Đỏ / Red Wing (红翼中队).
- Hệ thống/công nghệ: Thiết bị não bộ Relink (RE LINK 脑机), Alpha (A I pha),
  Skynet (天网), Khối Mandel (曼德尔砖 / 曼德尔单元), Hệ thống Thủy Triều
  (潮汐系统), Thủy Triều Phong Tỏa (潮汐封锁), Hệ thống Cicada (鸣蝉系统),
  Lăng Tiêu (凌霄), Uy Long (威龙), Khóa lượng tử (量子密钥).
- Kế hoạch/vật phẩm: Kế hoạch [Sao Đen] (【暗星】计划), Nhiên liệu Sao Đen
  (暗星燃料), Trái Tim Châu Phi (非洲之心).
- Địa danh: HA AVK CITY, Khách sạn Diamond (钻石酒店), Thung lũng Longbow
  (长弓溪谷), Nhà tù Thủy Triều (潮汐监狱), Đập Zero (零号大坝), Thành phố
  Không gian (航天城), Trạm không gian số 36 (36 号空间站), Kênh đào Urmus
  (鸟姆斯运河), Phòng Xanh (蓝室), Phòng Đen (黑室).
- Meta: Vũ Trụ Tốc Lăng (速凌宇宙), Đột Kích (穿越火线), Ngũ Hiệp Đau Trứng
  (蛋疼五侠), Tư Lệnh (司令).
""".strip()


TRANSLATION_INSTRUCTION_PRESETS = {
    "default": {
        "label": "Mặc định (dùng cho mọi loại video)",
        "instructions": TRANSLATION_DEFAULT_INSTRUCTIONS,
    },
    "delta_force": {
        "label": "Game Delta Force (từ điển tên riêng và xưng hô)",
        "instructions": TRANSLATION_PRESET_DELTA_FORCE,
    },
}


validate_translation_instructions = translate_prompts.validate_translation_instructions


SOURCE_LANGUAGE_NAMES = translate_prompts.SOURCE_LANGUAGE_NAMES


source_language_name = translate_prompts.source_language_name


build_translation_task_rules = translate_prompts.build_translation_task_rules


build_translation_prompt = translate_prompts.build_translation_prompt


build_translation_system_prompt = translate_prompts.build_translation_system_prompt


def get_translation_runtime_config(config=None, require_ready=False, *, glossary_id=None):
    config = load_app_config() if config is None else config
    provider = validate_translation_provider(config.get("translation_provider"))
    translation_instructions = validate_translation_instructions(
        config.get("translation_instructions")
    )
    active_glossary = translation_glossary.get_active_glossary(CONFIG_DIR, override_id=glossary_id)
    glossary_hash = translation_glossary.fingerprint(active_glossary)
    if provider == "notebook":
        notebook_url = validate_notebook_url(
            config.get("notebook_url", ""),
            allow_empty=not require_ready,
        )
        return {
            "provider": provider,
            "label": "Gemini Notebook",
            "notebook_url": notebook_url,
            "translation_instructions": translation_instructions,
            "glossary": active_glossary,
            "glossary_hash": glossary_hash,
        }

    spec = PROVIDERS.spec("translation", provider)
    preset = TRANSLATION_PROVIDER_PRESETS.get(provider)
    if preset is None:
        defaults = spec.defaults
        raw_base_url = config.get("translation_api_base_url", "")
        raw_model = config.get("translation_api_model", "")
        has_base_url = not (
            raw_base_url in (None, "") or (isinstance(raw_base_url, str) and not raw_base_url.strip())
        )
        has_model = not (
            raw_model in (None, "") or (isinstance(raw_model, str) and not raw_model.strip())
        )
        base_url = (
            validate_translation_api_base_url(raw_base_url, provider)
            if has_base_url or defaults.get("base_url")
            else ""
        )
        model = (
            validate_translation_api_model(raw_model, provider)
            if has_model or defaults.get("model")
            else ""
        )
        api_key = get_translation_api_key(config)
        requires_key = bool(defaults.get("requires_key", False))
        label = spec.label
    else:
        base_url = validate_translation_api_base_url(
            config.get("translation_api_base_url", ""),
            provider,
        )
        model = validate_translation_api_model(
            config.get("translation_api_model", ""),
            provider,
        )
        api_key = get_translation_api_key(config)
        requires_key = bool(preset.get("requires_key", False))
        label = preset.get("label") or spec.label
    if require_ready and requires_key and not api_key:
        raise ValueError(f"{label} chưa có API key.")
    rate_limit = builtin_providers.translation_rate_limit(spec, base_url, model)
    runtime = {
        "provider": provider,
        "label": label,
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "requires_key": requires_key,
        "translation_instructions": translation_instructions,
        "glossary": active_glossary,
        "glossary_hash": glossary_hash,
        "max_concurrency": rate_limit.max_concurrency,
        "requests_per_minute": rate_limit.requests_per_minute,
    }
    if preset is None and spec.defaults:
        runtime = {**dict(spec.defaults), **runtime}
    return runtime


def get_translation_browser_url(config=None):
    config = load_app_config() if config is None else config
    provider = validate_translation_provider(config.get("translation_provider"))
    if provider != "notebook":
        return ""
    return validate_notebook_url(config.get("notebook_url", ""), allow_empty=True)


chat_completions_url = translate_api_client.chat_completions_url
extract_chat_completion_content = translate_api_client.extract_chat_completion_content
TranslationApiError = translate_api_client.TranslationApiError
RefuseRedirectHandler = translate_api_client.RefuseRedirectHandler


TRANSLATION_API_OPENER = urllib.request.build_opener(RefuseRedirectHandler)


open_translation_api_request = translate_api_client.open_translation_api_request
parse_retry_after_seconds = translate_api_client.parse_retry_after_seconds
translation_http_error = translate_api_client.translation_http_error
read_streaming_chat_completion = translate_api_client.read_streaming_chat_completion
call_openai_compatible_api = translate_api_client.call_openai_compatible_api


extract_api_translated_srt = translate_validation.extract_api_translated_srt


format_srt_blocks = srt_utils.format_blocks


split_srt_for_translation = translate_chunking.split_srt_for_translation


validate_translated_srt = translate_validation.validate_translated_srt


CJK_CHAR_PATTERN = translate_validation.CJK_CHAR_PATTERN
KANA_CHAR_PATTERN = translate_validation.KANA_CHAR_PATTERN
HANGUL_CHAR_PATTERN = translate_validation.HANGUL_CHAR_PATTERN
VIETNAMESE_DIACRITIC_PATTERN = translate_validation.VIETNAMESE_DIACRITIC_PATTERN


translation_language_stats = translate_validation.translation_language_stats


validate_translation_language = translate_validation.validate_translation_language


parse_srt_blocks = srt_utils.parse_blocks


srt_timestamp_milliseconds = srt_utils.timecode_ms


validate_srt_structure = srt_utils.validate_blocks


srt_block_times = srt_utils.block_times


normalize_translated_srt = translate_validation.normalize_translated_srt


def validate_project_result(result, *, allow_manual_srt=True):
    if not isinstance(result, dict):
        raise ValueError("Dữ liệu bộ file kết quả không hợp lệ.")

    project_dir = str(result.get("project_dir") or "")
    if not os.path.isdir(project_dir):
        raise FileNotFoundError("Thư mục kết quả chưa được tạo đầy đủ.")

    required_files = {
        "video": "video dự án",
        "raw_srt": "file sub OCR",
        "translated_srt": "file sub Việt",
    }
    if result.get("source_video_deleted") is True:
        required_files.pop("video")
    for key, label in required_files.items():
        path = str(result.get(key) or "")
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            raise FileNotFoundError(f"Không tìm thấy {label} hoàn chỉnh: {path or '(trống)'}")

    if allow_manual_srt:
        manually_edited = False
        try:
            with project_manifest.LOCK:
                manifest_path = project_manifest.path_for(result)
                if storage.safe_regular(manifest_path):
                    manifest_data = project_manifest._read_json(manifest_path)
                    manually_edited = manifest_data.get("srt_manually_edited") is True
        except (OSError, ValueError, TypeError):
            manually_edited = False
        if manually_edited:
            # Manually edited SRT may add/delete/split/merge cues or retain glossary terms;
            # validate its standalone SRT structure strictly instead of enforcing raw parity.
            srt_utils.read_srt_file(result["translated_srt"])
            return True

    with open(result["raw_srt"], "r", encoding="utf-8-sig") as source_file:
        source_srt = source_file.read().strip()
    with open(result["translated_srt"], "r", encoding="utf-8-sig") as translated_file:
        translated_srt = translated_file.read().strip()

    validate_translated_srt(source_srt, translated_srt)
    source_blocks = parse_srt_blocks(source_srt)
    translated_blocks = parse_srt_blocks(translated_srt)
    if not source_blocks or len(source_blocks) != len(translated_blocks):
        raise ValueError("File sub Việt chưa đầy đủ số đoạn so với sub OCR.")
    if [block[0] for block in source_blocks] != [block[0] for block in translated_blocks]:
        raise ValueError("File sub Việt đã thay đổi số thứ tự đoạn; không thể báo hoàn thành.")
    return True


def project_result_ready(result):
    try:
        return validate_project_result(result)
    except (OSError, UnicodeError, TypeError, ValueError):
        return False


def project_files_present(result):
    # Cheap stat-only check for polling hot paths; full validation runs once at job success.
    if not isinstance(result, dict):
        return False
    return all(
        os.path.isfile(str(result.get(key) or ""))
        for key in (("raw_srt", "translated_srt") if result.get("source_video_deleted") is True
                    else ("video", "raw_srt", "translated_srt"))
    )


find_last_response = translate_gemini.find_last_response
is_gemini_generating = translate_gemini.is_gemini_generating
stop_gemini_generation = translate_gemini.stop_gemini_generation


extract_gemini_translated_srt = translate_validation.extract_gemini_translated_srt


translate_gemini_chunk = translate_gemini.translate_gemini_chunk


infer_translation_video_path = translate_api.infer_translation_video_path
translation_output_path = translate_api.translation_output_path


def write_text_atomic(path, content):
    fsio.write_text_atomic(os.path.abspath(path), content, **legacy_write_options(path))


translate_api_chunk = translate_api.translate_api_chunk


close_quietly = translate_api_client.close_quietly
close_in_background = translate_api_client.close_in_background
run_cancellable = translate_api_client.run_cancellable
request_translation_completion = translate_api_client.request_translation_completion


translation_cache_fingerprint = translate_api.translation_cache_fingerprint
read_cached_chunk = translate_api.read_cached_chunk
translate_chunks_in_parallel = translate_api.translate_chunks_in_parallel
translate_pending_chunks = translate_api.translate_pending_chunks
translate_srt_via_api = translate_api.translate_srt_via_api


translate_srt_via_gemini_edge = translate_gemini.translate_srt_via_gemini_edge

def resolve_douyin_aweme_id(request, notebook_url=""):
    """aweme ID of a Douyin SourceRequest: from the URL, over HTTP, or in the browser as a last resort."""
    if request.video_id:
        return request.video_id
    try:
        aweme_id = douyin_source.resolve_short_link(request.url)
        log_to_app(f"Đã giải mã link share Douyin thành video {aweme_id}.")
        return aweme_id
    except SourceError as error:
        log_to_app(
            f"Giải mã link share qua HTTP chưa được ({error}); thử lại bằng {browser_label(short=True)}.",
            "error",
        )
    resolved = resolve_url_via_browser(request.url, notebook_url)
    previous_page = " ".join(parse_qs(urlparse(resolved or "").query).get("previous_page", []))
    if "404" in previous_page:
        # Douyin sends guests from a video it will not show them to the feed, with
        # another video in the modal; that video is not the one the link points to.
        raise ValueError(
            "Douyin không mở được video của link share này (video đã bị xoá, ở chế độ riêng tư "
            "hoặc cần đăng nhập để xem)."
        )
    found = douyin_source.extract_aweme_id(resolved or "")
    if not found:
        raise ValueError("Không thể giải mã link share Douyin thành link video.")
    return found[1]


def get_js_runtime():
    """yt-dlp js_runtimes setting for Deno or Node 22+ in PATH (cached for 10 minutes)."""
    now = time.monotonic()
    if js_runtime_cache["checked_at"] and now - js_runtime_cache["checked_at"] < JS_RUNTIME_CACHE_SECONDS:
        return js_runtime_cache["value"]
    value = ytdlp_source.find_js_runtime(resolve_path_executable)
    js_runtime_cache.update({"checked_at": now, "value": value})
    return value


def saved_source_cookies(config):
    saved = config.get("source_cookies_protected")
    return dict(saved) if isinstance(saved, dict) else {}


def get_source_manual_cookie(site, config=None):
    """Cookie header pasted in Settings for one platform, decrypted; "" when none or unreadable."""
    config = load_app_config() if config is None else config
    protected = saved_source_cookies(config).get(site) or ""
    if not protected:
        return ""
    try:
        return cookie_utils.normalize_cookie_header(unprotect_config_secret(protected))
    except (OSError, UnicodeError, ValueError):
        return ""


def get_douyin_manual_cookie(config=None):
    return get_source_manual_cookie("douyin", config)


def source_cookies_set(config):
    saved = saved_source_cookies(config)
    return {key: bool(saved.get(key)) for key in SESSION_SITES}


def apply_source_cookie_updates(config, updates):
    """Encrypt the Cookie headers posted for each platform; None or "" removes one."""
    if not isinstance(updates, dict):
        raise ValueError("Cookie theo nền tảng phải là một JSON object.")
    saved = saved_source_cookies(config)
    for site, value in updates.items():
        if site not in SESSION_SITES:
            raise ValueError(f"Nền tảng không hỗ trợ cookie thủ công: {site}")
        if value is not None and not isinstance(value, str):
            raise ValueError(f"Cookie {SESSION_SITES[site].label} không hợp lệ.")
        normalized = cookie_utils.normalize_cookie_header(value or "")
        if normalized:
            saved[site] = protect_text_secret(normalized)
        else:
            saved.pop(site, None)
    config["source_cookies_protected"] = saved


def validate_cookies_file_setting(value):
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("Đường dẫn cookies.txt không hợp lệ.")
    expanded = os.path.expandvars(os.path.expanduser(value.strip()))
    if not os.path.isabs(expanded):
        raise ValueError("Đường dẫn cookies.txt phải là đường dẫn tuyệt đối.")
    path = os.path.abspath(expanded)
    cookie_utils.load_cookie_file(path)
    return path


def get_cookies_file(config=None):
    config = load_app_config() if config is None else config
    try:
        return validate_cookies_file_setting(config.get("cookies_file") or "")
    except ValueError as error:
        log_to_app(f"Bỏ qua file cookies.txt trong Thiết lập: {error}", "error")
        return ""


@browser_lifecycle.leased(activity=False)
def read_browser_cookies(urls):
    """Cookies of the automation browser's profile for these URLs (context.cookies() over CDP).

    The browser must already run; yt-dlp never reads a browser cookie store itself, because
    Chrome's App-Bound Encryption makes --cookies-from-browser fail on Windows.
    """
    with get_sync_playwright()() as playwright:
        browser = playwright.chromium.connect_over_cdp(browser_debug_url())
        if not browser.contexts:
            return []
        return list(browser.contexts[0].cookies(list(urls)))


def prepare_ytdlp_cookie_file(site, *, manual_cookie=""):
    """(cookie file path or None, cleanup) for a yt-dlp download of this site.

    A cookies.txt chosen in Settings wins. Otherwise the site's cookies are exported from
    the running automation browser (context.cookies()) into a temporary Netscape file,
    except for YouTube, and a Cookie header pasted for the platform replaces the cookies
    with the same name.
    yt-dlp writes its cookie jar back to the file when it closes, so it always gets
    a temporary file and the user's cookies.txt is never modified.
    """
    configured = get_cookies_file()
    if configured:
        folder = tempfile.mkdtemp(prefix="vietsub-cookies-")
        path = os.path.join(folder, "cookies.txt")
        try:
            shutil.copyfile(configured, path)
            return path, lambda: shutil.rmtree(folder, ignore_errors=True)
        except OSError as error:
            # Same as an unreadable file in get_cookies_file: fall back to the browser cookies.
            shutil.rmtree(folder, ignore_errors=True)
            log_to_app(f"Bỏ qua file cookies.txt trong Thiết lập: {error}", "error")
    browser_cookies = []
    if site in SOURCE_COOKIE_URLS and check_browser_status():
        try:
            browser_cookies = read_browser_cookies(list(SOURCE_COOKIE_URLS[site]))
        except Exception as error:
            log_to_app(
                f"Không đọc được cookie từ {browser_label(short=True)}, tải không kèm cookie: {error}", "error"
            )
    if not browser_cookies and site in SOURCE_COOKIE_URLS:
        # Idle shutdown must not turn the next yt-dlp download into a guest request.
        with browser_lifecycle.lease(activity=False):
            browser_cookies = session_sites.cookies_for_urls(
                browser_session_cookies.get(browser_profile_dir(), []), SOURCE_COOKIE_URLS[site]
            )
    if manual_cookie and site in SESSION_SITES:
        overrides = cookie_utils.browser_cookies_from_header(manual_cookie, SESSION_SITES[site].cookie_domain)
        names = {item["name"] for item in overrides}
        browser_cookies = [item for item in browser_cookies if item.get("name") not in names] + overrides
    if not browser_cookies:
        return None, lambda: None
    folder = tempfile.mkdtemp(prefix="vietsub-cookies-")
    path = os.path.join(folder, "cookies.txt")
    cookie_utils.write_netscape_cookie_file(browser_cookies, path)
    return path, lambda: shutil.rmtree(folder, ignore_errors=True)


def find_cached_download(site, video_id, cache_dir=None):
    """A finished download of this video in the download folder, with its saved title."""
    if not video_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(video_id)):
        return None
    cache_dir = cache_dir or get_download_cache_dir()
    stem = f"{site}-{video_id}"
    folder = os.path.join(cache_dir, stem)
    for extension in local_source.LOCAL_VIDEO_EXTENSIONS:
        candidate = os.path.join(folder, stem + extension)
        if os.path.isfile(candidate) and local_source.sniff_container(candidate) in ("mp4", "mkv"):
            title = ""
            try:
                metadata = json.loads(read_text_file(os.path.join(folder, stem + "_data.json")))
                title = str(metadata.get("title") or "") if isinstance(metadata, dict) else ""
            except (OSError, ValueError):
                pass
            return {"source_video": candidate, "video_title": title}
    return None


def find_legacy_douzy_video(aweme_id):
    """Path of this video in an old Douzy library, so it is reused instead of downloaded."""
    if not aweme_id or not os.path.isfile(DOUZY_DB):
        return ""
    try:
        connection = sqlite3.connect(DOUZY_DB, timeout=2)
        try:
            row = connection.execute(
                "SELECT file_path FROM aweme WHERE aweme_id = ? ORDER BY download_time DESC LIMIT 1",
                (aweme_id,),
            ).fetchone()
        finally:
            connection.close()
        if not row:
            return ""
        path = resolve_video_file_path(row[0])
        return path if os.path.isfile(path) else ""
    except (OSError, sqlite3.Error):
        return ""


def save_douyin_assets(video, target_path, source_url):
    """Write <stem>_data.json and <stem>_cover.<ext> next to the MP4; failures are only logged."""
    stem = os.path.splitext(target_path)[0]
    metadata = {
        "site": "douyin",
        "video_id": video.aweme_id,
        "title": video.title,
        "author": video.author,
        "duration": video.duration_seconds,
        "source_url": source_url,
        "downloaded_at": int(time.time()),
    }
    try:
        write_text_atomic(stem + "_data.json", json.dumps(metadata, ensure_ascii=False, indent=2))
    except OSError as error:
        log_to_app(f"Chưa lưu được metadata video: {error}", "error")
    for url in video.cover_urls:
        if not validate_douzy_thumbnail_url(url):
            continue
        try:
            download_thumbnail(url, stem + "_cover")
            return
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as error:
            log_to_app(f"Chưa tải được ảnh bìa: {error}", "error")


def raise_if_download_cancelled(error):
    check_cancel_requested()
    raise WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.") from error


def douyin_login_notice(config=None):
    browser = browser_label(get_browser_kind(config) if config is not None else None, short=True)
    return (
        "Douyin yêu cầu đăng nhập để tải video này. "
        f"Hãy bấm 'Mở Douyin trên {browser}' trong Thiết lập, đăng nhập 1 lần rồi thử lại."
    )


def douyin_captcha_notice():
    return douyin_source.CAPTCHA_NOTICE.format(browser=browser_label(short=True))


def browser_attention_notice():
    return browser_capture.ATTENTION_NOTICE.format(browser=browser_label(short=True))


def douyin_download_result(aweme_id, path, title):
    return {
        "source_url": douyin_source.canonical_video_url(aweme_id),
        "video_id": aweme_id,
        "source_video": path,
        "video_title": title,
        "source_type": "douyin",
    }


def stream_douyin_video(video, target_path, headers, cookie_jar):
    set_download_progress(phase="download", notice="", connections=None)
    if getattr(video, "play_label", ""):
        log_to_app(f"Chọn bản {video.play_label} (đủ nét cho OCR, nhẹ hơn bản bitrate cao).")
    on_progress, on_notice = bound_download_callbacks()
    started = time.monotonic()
    try:
        result = http_download.stream_download(
            video.play_urls,
            target_path,
            headers=headers,
            cookie_jar=cookie_jar,
            on_progress=on_progress,
            on_notice=on_notice,
            on_connections=bound_download_connections_callback(),
            is_cancelled=cancel_requested,
            validate=local_source.require_mp4_header,
        )
    except DownloadCancelledError as error:
        raise_if_download_cancelled(error)
    except SourceError as error:
        raise VideoDownloadError(str(error)) from error
    log_download_summary(result, started, "video Douyin")


def download_douyin_via_share_page(aweme_id, target_path):
    """Tier 1: the public share page over HTTP with an iPhone User-Agent; no browser is started."""
    set_download_progress(phase="capture", notice="")
    log_to_app("Đọc trang chia sẻ Douyin qua HTTP (chưa cần mở trình duyệt)...")
    cookie_jar = cookie_utils.jar_from_browser_cookies([])
    try:
        video = douyin_source.video_from_share_page(aweme_id, cookie_jar=cookie_jar)
    except douyin_source.ImagePostError as error:
        raise PostHasNoVideo(str(error)) from error
    except SourceError as error:
        raise VideoDownloadError(str(error)) from error
    headers = {
        "User-Agent": douyin_source.MOBILE_USER_AGENT,
        "Referer": douyin_source.SHARE_REFERER,
        "Accept": "*/*",
    }
    log_to_app(f"Trang chia sẻ có địa chỉ video: {video.title}. Đang tải file MP4 không watermark...")
    stream_douyin_video(video, target_path, headers, cookie_jar)
    save_douyin_assets(video, target_path, douyin_source.canonical_video_url(aweme_id))
    log_to_app(f"Đã tải xong video Douyin: {target_path}")
    return douyin_download_result(aweme_id, target_path, video.title)


@browser_automation
def download_douyin_via_browser(aweme_id, target_path, notebook_url="", *, quiet):
    """Tier 2: Douyin's own page signs its API calls in the automation browser; the app
    reads the video data that page receives and streams the clean MP4.

    A redirect away from the video or a lasting login popup ends the wait at once with
    SourceLoginRequired, instead of waiting for the deadline.
    """
    config = load_app_config()
    edge_background = bool(config.get("edge_background", True))
    manual_cookie = get_douyin_manual_cookie(config)
    label = browser_label(get_browser_kind(config), short=True)
    page_url = douyin_source.jingxuan_url(aweme_id)
    set_download_progress(phase="capture", notice="")
    try:
        ensure_browser_running(config=config)
    except BrowserStartError as error:
        raise VideoDownloadError(str(error)) from error
    log_to_app(f"Mở video trong {label} để đọc dữ liệu: {page_url}")
    notice = douyin_captcha_notice()
    with get_sync_playwright()() as playwright:
        context = browser_context(playwright)
        if manual_cookie:
            # The cookie pasted in Settings replaces the matching cookies of the app's profile.
            context.add_cookies(cookie_utils.browser_cookies_from_header(manual_cookie))

        def on_captcha(active, page):
            if active:
                require_visible_browser(context, page)
                set_download_progress(phase="captcha", notice=notice)
                log_to_app(f"{notice} (app chờ tối đa 3 phút).", "error")
            else:
                set_download_progress(phase="capture", notice="")
                log_to_app("Đã qua bước xác minh; tiếp tục đọc dữ liệu video.")
                if edge_background:
                    set_browser_window_visibility(context, page, False)

        try:
            capture = douyin_source.capture_video_from_page(
                context,
                aweme_id,
                url=page_url,
                is_cancelled=cancel_requested,
                on_captcha=on_captcha,
                allow_captcha_wait=not quiet,
            )
        except DownloadCancelledError as error:
            raise_if_download_cancelled(error)
        except douyin_source.LoginRequiredError as error:
            log_to_app(f"{error} Dừng chờ ngay.", "error")
            raise SourceLoginRequired(douyin_login_notice(config)) from error
        browser_cookies = context.cookies([DOUYIN_HOME_URL])

    if capture.detail is not None:
        try:
            video = douyin_source.parse_aweme_detail(capture.detail)
        except douyin_source.ImagePostError as error:
            raise PostHasNoVideo(str(error)) from error
    else:
        video = douyin_source.DouyinVideo(
            aweme_id=aweme_id,
            title=douyin_source.title_from_page(capture.page_title, aweme_id),
            play_urls=list(capture.dom_urls),
        )
    cookie_jar = cookie_utils.jar_from_browser_cookies(browser_cookies)
    if manual_cookie:
        cookie_utils.add_header_cookies(cookie_jar, manual_cookie)
    headers = {
        "User-Agent": capture.user_agent or douyin_source.DEFAULT_USER_AGENT,
        "Referer": douyin_source.DOUYIN_REFERER,
        "Accept": "*/*",
    }
    log_to_app(f"Đã đọc dữ liệu video: {video.title}. Đang tải file MP4 không watermark...")
    stream_douyin_video(video, target_path, headers, cookie_jar)
    save_douyin_assets(video, target_path, douyin_source.canonical_video_url(aweme_id))
    log_to_app(f"Đã tải xong video Douyin: {target_path}")
    return douyin_download_result(aweme_id, target_path, video.title)


def run_ytdlp_download(url, site, cache_dir, *, manual_cookie="", cache_id=None):
    set_download_progress(connections=None)
    cookie_file, cleanup = prepare_ytdlp_cookie_file(site, manual_cookie=manual_cookie)
    kwargs = {}
    if cache_id:
        kwargs["cache_id"] = cache_id
    try:
        return ytdlp_source.download_with_ytdlp(
            url,
            cache_dir,
            site=site,
            cookie_file=cookie_file,
            ffmpeg_path=resolve_ffmpeg_executable(),
            js_runtimes=get_js_runtime(),
            on_progress=report_download_progress,
            is_cancelled=cancel_requested,
            log=lambda message: log_to_app(message, "error"),
            **kwargs,
        )
    except DownloadCancelledError as error:
        raise_if_download_cancelled(error)
    finally:
        cleanup()


def download_douyin_via_ytdlp(aweme_id, cache_dir):
    """Tier 3: yt-dlp with fresh cookies exported from the automation browser through CDP
    (or the pasted cookie / cookies.txt), handed over in a temporary Netscape file."""
    canonical_url = douyin_source.canonical_video_url(aweme_id)
    log_to_app(f"Thử tải Douyin bằng yt-dlp với cookie xuất từ {browser_label(short=True)}...")
    try:
        result = run_ytdlp_download(
            canonical_url, "douyin", cache_dir, manual_cookie=get_douyin_manual_cookie()
        )
    except SourceError as error:
        raise VideoDownloadError(str(error)) from error
    return {
        "source_url": canonical_url,
        "video_id": result["video_id"] or aweme_id,
        "source_video": result["path"],
        "video_title": result["title"] or f"Douyin {aweme_id}",
        "source_type": "douyin",
    }


def download_douyin_video(request, notebook_url):
    """Cache, old Douzy library, then the share page (HTTP), the browser page, and yt-dlp."""
    aweme_id = resolve_douyin_aweme_id(request, notebook_url)
    cache_dir = get_download_cache_dir()
    cached = find_cached_download("douyin", aweme_id, cache_dir)
    if cached:
        log_to_app("Video này đã có trong thư mục tải tạm; dùng lại, không tải lại.")
        return douyin_download_result(
            aweme_id, cached["source_video"], cached["video_title"] or f"Douyin {aweme_id}"
        )
    legacy_video = find_legacy_douzy_video(aweme_id)
    if legacy_video:
        log_to_app("Tìm thấy video này trong thư viện Douzy cũ; dùng lại file đã có.")
        return douyin_download_result(
            aweme_id, legacy_video, get_video_title(aweme_id) or f"Douyin {aweme_id}"
        )
    target_path = os.path.join(cache_dir, f"douyin-{aweme_id}", f"douyin-{aweme_id}.mp4")
    quiet = bool(getattr(workflow_context, "quiet", False))
    tiers = (
        ("HTTP", lambda: download_douyin_via_share_page(aweme_id, target_path)),
        (browser_label(short=True), lambda: download_douyin_via_browser(aweme_id, target_path, notebook_url, quiet=quiet)),
    )
    errors = []
    login_wall = None
    for name, attempt in tiers:
        try:
            return attempt()
        except (WorkflowCancelled, PostHasNoVideo):
            raise
        except SourceLoginRequired as error:
            check_cancel_requested()
            login_wall = error
            break
        except Exception as error:
            check_cancel_requested()
            errors.append(f"{name}: {error}")
            if name == "HTTP":
                # Expected for most videos today: the share page loads its data with JavaScript.
                log_to_app(f"Chưa tải được qua HTTP ({error}); chuyển sang {browser_label(short=True)}.")
            else:
                log_to_app(f"Chưa tải được qua {name} ({error}); thử cách tiếp theo.", "error")
    if login_wall is not None and not (get_douyin_manual_cookie() or get_cookies_file()):
        # yt-dlp would get the same guest cookies; only a pasted login cookie can help.
        raise login_wall
    try:
        return download_douyin_via_ytdlp(aweme_id, cache_dir)
    except WorkflowCancelled:
        raise
    except Exception as error:
        check_cancel_requested()
        errors.append(f"yt-dlp: {error}")
    if login_wall is not None:
        raise SourceLoginRequired(f"{login_wall} ({errors[-1]})")
    raise VideoDownloadError("Không tải được video Douyin. " + " | ".join(errors))


def save_source_metadata(video_path, *, site, video_id, title, source_url, duration=None):
    """<stem>_data.json next to a download: the title survives a cache hit and goes into the project."""
    metadata = {
        "site": site,
        "video_id": video_id,
        "title": title,
        "duration": duration,
        "source_url": source_url,
        "downloaded_at": int(time.time()),
    }
    try:
        write_text_atomic(
            os.path.splitext(video_path)[0] + "_data.json",
            json.dumps(metadata, ensure_ascii=False, indent=2),
        )
    except OSError as error:
        log_to_app(f"Chưa lưu được metadata video: {error}", "error")


@browser_automation
def download_via_browser_capture(request, target_path, notebook_url, *, quiet):
    """Open the post in the automation browser's profile and stream the video file the page plays."""
    site = SESSION_SITES.get(request.site)
    label = SOURCE_LABELS.get(request.site, request.site)
    home_url = site.home_url if site else request.url
    config = load_app_config()
    edge_background = bool(config.get("edge_background", True))
    manual_cookie = get_source_manual_cookie(request.site, config) if site else ""
    browser = browser_label(get_browser_kind(config), short=True)
    set_download_progress(phase="capture", notice="")
    try:
        ensure_browser_running(config=config)
    except BrowserStartError as error:
        raise VideoDownloadError(str(error)) from error
    log_to_app(f"Mở trang {label} trong {browser} để tìm file video: {request.url}")
    notice = browser_attention_notice()
    with get_sync_playwright()() as playwright:
        context = browser_context(playwright)
        if manual_cookie:
            context.add_cookies(cookie_utils.browser_cookies_from_header(manual_cookie, site.cookie_domain))

        def on_attention(active, page):
            if active:
                require_visible_browser(context, page)
                set_download_progress(phase="captcha", notice=notice)
                log_to_app(f"{notice} (app chờ tối đa 3 phút).", "error")
            else:
                set_download_progress(phase="capture", notice="")
                if edge_background:
                    set_browser_window_visibility(context, page, False)

        try:
            capture = browser_capture.capture_media_from_page(
                context,
                request.url,
                is_cancelled=cancel_requested,
                on_attention=on_attention,
                allow_attention_wait=not quiet,
                require_attention_signal=True,
            )
        except DownloadCancelledError as error:
            raise_if_download_cancelled(error)
        cookie_urls = list(site.cookie_urls) if site else [request.url]
        browser_cookies = context.cookies(cookie_urls)

    resolved = request
    if request.short_link and capture.final_url:
        try:
            resolved = web_source.parse_web_url(capture.final_url)
        except ValueError:
            resolved = request
    cookie_jar = cookie_utils.jar_from_browser_cookies(browser_cookies)
    if manual_cookie:
        cookie_utils.add_header_cookies(cookie_jar, manual_cookie, site.cookie_domain)
    headers = {
        "User-Agent": capture.user_agent or douyin_source.DEFAULT_USER_AGENT,
        "Referer": home_url,
        "Accept": "*/*",
    }
    log_to_app(f"Đã tìm thấy file video trên trang {label}. Đang tải...")
    set_download_progress(phase="download", notice="", connections=None)
    on_progress, on_notice = bound_download_callbacks()
    started = time.monotonic()
    try:
        result = http_download.stream_download(
            capture.media_urls,
            target_path,
            headers=headers,
            cookie_jar=cookie_jar,
            on_progress=on_progress,
            on_notice=on_notice,
            on_connections=bound_download_connections_callback(),
            is_cancelled=cancel_requested,
            validate=local_source.require_mp4_header,
        )
    except DownloadCancelledError as error:
        raise_if_download_cancelled(error)
    except SourceError as error:
        raise VideoDownloadError(str(error)) from error
    log_download_summary(result, started, f"video {label}")
    video_id = resolved.video_id or request.video_id
    title = capture.title or f"{label} {video_id}"
    save_source_metadata(target_path, site=request.site, video_id=video_id, title=title, source_url=resolved.url)
    log_to_app(f"Đã tải xong video {label}: {target_path}")
    return {
        "source_url": resolved.url,
        "video_id": video_id,
        "source_video": target_path,
        "video_title": title,
        "source_type": request.site,
    }


def short_link_code(url):
    """Last path segment of a share link, used to name its download folder."""
    code = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return code if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code or "") else uuid.uuid4().hex[:12]


def download_web_video(request, notebook_url=""):
    """TikTok, YouTube, Bilibili and Xiaohongshu through yt-dlp; Kuaishou (and the
    Xiaohongshu fallback) through the post's page in the automation browser."""
    label = SOURCE_LABELS.get(request.site, request.site)
    if request.short_link:
        try:
            request = web_source.resolve_short_link(request)
        except SourceError as error:
            log_to_app(f"Giải mã link share {label} qua HTTP chưa được ({error}); mở thẳng link.", "error")
    cache_dir = get_download_cache_dir()
    cache_id = web_source.cache_video_id(request.site, request.video_id, request.url) if request.video_id else ""
    if cache_id:
        cached = find_cached_download(request.site, cache_id, cache_dir)
        if cached:
            log_to_app("Video này đã có trong thư mục tải tạm; dùng lại, không tải lại.")
            return {
                "source_url": request.url,
                "video_id": request.video_id,
                "source_video": cached["source_video"],
                "video_title": cached["video_title"] or f"{label} {request.video_id}",
                "source_type": request.site,
            }
    errors = []
    for tier in WEB_DOWNLOAD_STRATEGY.get(request.site, ("ytdlp",)):
        try:
            if tier == "browser":
                folder_id = cache_id or short_link_code(request.url)
                stem = f"{request.site}-{folder_id}"
                target_path = os.path.join(cache_dir, stem, stem + ".mp4")
                quiet = bool(getattr(workflow_context, "quiet", False))
                return download_via_browser_capture(request, target_path, notebook_url, quiet=quiet)
            log_to_app(f"Đang tải video {label} bằng yt-dlp: {request.url}")
            extra_ytdlp = {"cache_id": cache_id} if cache_id and cache_id != request.video_id else {}
            result = run_ytdlp_download(
                request.url,
                request.site,
                cache_dir,
                manual_cookie=get_source_manual_cookie(request.site) if request.site in SESSION_SITES else "",
                **extra_ytdlp,
            )
            video_id = result["video_id"] or request.video_id
            title = result["title"] or f"{label} {video_id}"
            save_source_metadata(
                result["path"], site=request.site, video_id=video_id, title=title,
                source_url=request.url, duration=result.get("duration"),
            )
            return {
                "source_url": request.url,
                "video_id": video_id,
                "source_video": result["path"],
                "video_title": title,
                "source_type": request.site,
            }
        except WorkflowCancelled:
            raise
        except Exception as error:
            # Playwright errors are not RuntimeError subclasses; any failure moves to the next tier.
            check_cancel_requested()
            message = str(error)
            if tier == "ytdlp" and request.site == "youtube" and not get_js_runtime():
                message += " YouTube cần Deno 2.3+ hoặc Node 22+ trong PATH; hãy cài một trong hai rồi chạy lại."
            if tier == "ytdlp" and request.site == "xiaohongshu" and NO_VIDEO_PATTERN.search(message):
                raise VideoDownloadError(
                    "Ghi chú Xiaohongshu này không có video (bài đăng ảnh); không có gì để OCR."
                ) from error
            method = browser_label(short=True) if tier == "browser" else "yt-dlp"
            errors.append(f"{method}: {message}")
            log_to_app(f"Chưa tải được bằng {method}: {message}", "error")
    if len(errors) == 1:
        raise VideoDownloadError(errors[0].split(": ", 1)[1])
    raise VideoDownloadError(f"Không tải được video {label}. " + " | ".join(errors))


def download_video_source(video_url, notebook_url):
    """Prepare the video for a link: {source_url, video_id, source_video, video_title, source_type}.

    Douyin tries the cache, the public share page over HTTP, the video page in the
    automation browser (Chrome by default, with its own profile), then yt-dlp;
    Kuaishou is captured in the browser; TikTok, YouTube, Bilibili and Xiaohongshu
    use yt-dlp, with the browser as the Xiaohongshu fallback.
    """
    request = detect_video_source(video_url)
    if request.site == "douyin":
        return download_douyin_video(request, notebook_url)
    return download_web_video(request, notebook_url)


def prune_download_cache(referenced_paths=None, cache_dir=None):
    """Delete stale, unreferenced download folders; only folders this app names are touched."""
    cache_dir = cache_dir or get_download_cache_dir()
    if not os.path.isdir(cache_dir):
        return 0
    referenced = {
        os.path.normcase(os.path.abspath(path))
        for path in (referenced_paths or [])
        if path
    }
    with preview_registry_lock:
        referenced.update(
            os.path.normcase(os.path.abspath(preview["source_video"]))
            for preview in preview_registry.values()
            if preview.get("source_video")
        )
    cutoff = time.time() - PREVIEW_TTL_SECONDS
    removed = 0
    for name in os.listdir(cache_dir):
        folder = os.path.join(cache_dir, name)
        if not os.path.isdir(folder) or not DOWNLOAD_FOLDER_PATTERN.fullmatch(name):
            continue
        try:
            files = [os.path.join(folder, item) for item in os.listdir(folder)]
            if any(path.endswith(".vietsub-keep") or os.path.normcase(os.path.abspath(path)) in referenced for path in files):
                continue
            newest = max((os.path.getmtime(path) for path in files), default=os.path.getmtime(folder))
        except OSError:
            continue
        if newest >= cutoff:
            continue
        shutil.rmtree(folder, ignore_errors=True)
        if not os.path.exists(folder):
            removed += 1
    return removed


def prune_video_previews():
    cutoff = time.time() - PREVIEW_TTL_SECONDS
    expired_sources = []
    with preview_registry_lock:
        expired = [key for key, item in preview_registry.items() if item["created_at"] < cutoff]
        for key in expired:
            preview = preview_registry.pop(key, None)
            if preview and preview.get("managed_source"):
                expired_sources.append(preview.get("source_video"))
    for source_path in expired_sources:
        remove_managed_source_if_unused(source_path)


def get_video_preview(preview_id):
    prune_video_previews()
    with preview_registry_lock:
        preview = preview_registry.get(preview_id)
        return dict(preview) if preview else None


def ensure_preview_admission_locked():
    """Raise when a preview must not start; call while holding operation_admission_lock.

    Between two jobs workflow_lock is free while the worker waits for the
    prefetch download, so the worker and prefetch threads are checked too.
    Otherwise a preview could start a second download and clear a cancel.
    """
    if shutdown_event.is_set():
        raise RuntimeError("Ứng dụng đang đóng; không thể tạo preview mới.")
    if update_install_lock.locked():
        raise RuntimeError("Ứng dụng đang chuẩn bị cập nhật; không thể tạo preview mới.")
    if workflow_lock.locked() or queue_worker_active() or prefetch_active():
        raise RuntimeError("Hãy chờ hàng đợi hiện tại chạy xong trước khi tạo preview mới.")
    if not preview_lock.acquire(blocking=False):
        raise RuntimeError("Một preview khác đang được chuẩn bị.")


def preview_payload(preview, resolution=None):
    payload = {
        "id": preview["id"],
        "source_url": preview["source_url"],
        "video_id": preview["video_id"],
        "video_title": preview["video_title"],
        "crop_coords": preview["crop_coords"],
        "source_type": preview["source_type"],
        "video_url": f"/api/previews/{preview['id']}/video",
        "video_metadata": preview.get("video_metadata"),
    }
    if preview.get("original_name"):
        payload["original_name"] = preview["original_name"]
    if resolution:
        # Lets a video the WebView cannot play (H.265, some MKV) still join the queue.
        payload["video_resolution"] = {"width": int(resolution[0]), "height": int(resolution[1])}
    return payload


def create_video_preview(video_url):
    with operation_admission_lock:
        ensure_preview_admission_locked()
    cancel_event.clear()
    try:
        config = load_app_config()
        notebook_url = get_translation_browser_url(config)
        reset_download_progress(source_type_for_url(video_url))
        try:
            preview = download_video_source(video_url, notebook_url)
        finally:
            clear_download_progress()
        preview_id = uuid.uuid4().hex
        preview.update({
            "id": preview_id,
            "created_at": time.time(),
            "crop_coords": get_saved_crop_coords(),
            "source_type": preview.get("source_type", "douyin"),
            "managed_source": False,
        })
        preview["video_metadata"] = get_video_metadata(preview["source_video"])
        with preview_registry_lock:
            preview_registry[preview_id] = preview
        return preview_payload(preview, get_video_resolution(preview["source_video"]))
    finally:
        cancel_event.clear()
        preview_lock.release()


def create_local_path_preview(path):
    """Preview a video picked in the native file dialog. The file is used where it is:
    nothing is uploaded or copied to %TEMP% or the app cache."""
    info = local_source.validate_local_video_path(path)
    with operation_admission_lock:
        ensure_preview_admission_locked()
    try:
        preview_id = uuid.uuid4().hex
        preview = {
            "id": preview_id,
            "created_at": time.time(),
            "source_url": f"local://{preview_id}",
            "video_id": f"local-{preview_id[:12]}",
            "source_video": info["path"],
            "video_title": info["title"],
            "original_name": info["name"],
            "crop_coords": get_saved_crop_coords(),
            "source_type": "local",
            "managed_source": False,
        }
        preview["video_metadata"] = get_video_metadata(preview["source_video"])
        with preview_registry_lock:
            preview_registry[preview_id] = preview
        return preview_payload(preview, get_video_resolution(info["path"]))
    finally:
        preview_lock.release()


def validate_local_mp4_file(path):
    size = os.path.getsize(path)
    if size <= 0:
        raise ValueError("File video đang trống hoặc không đọc được.")
    if size > MAX_LOCAL_VIDEO_BYTES:
        raise ValueError("File MP4 vượt quá giới hạn 8 GiB của ứng dụng.")
    with open(path, "rb") as handle:
        header = handle.read(12)
    if len(header) < 12 or header[4:8] != b"ftyp":
        raise ValueError("File đã chọn không có cấu trúc MP4 hợp lệ.")
    return size


def create_local_video_preview(upload):
    with operation_admission_lock:
        ensure_preview_admission_locked()
    try:
        original_name = os.path.basename((upload.filename or "").replace("\\", "/"))
        extension = os.path.splitext(original_name)[1].lower()
        if extension not in local_source.LOCAL_VIDEO_EXTENSIONS:
            raise ValueError("Hiện tại video trên máy phải là file MP4 hoặc MKV.")

        preview_id = uuid.uuid4().hex
        os.makedirs(LOCAL_VIDEO_DIR, exist_ok=True)
        destination = os.path.join(LOCAL_VIDEO_DIR, f"{preview_id}{extension}")
        temporary_path = f"{destination}.{uuid.uuid4().hex}.part"
        try:
            upload.save(temporary_path)
            if not os.path.isfile(temporary_path):
                raise ValueError("File video đang trống hoặc không đọc được.")
            if extension == ".mp4":
                validate_local_mp4_file(temporary_path)
            elif local_source.sniff_container(temporary_path) != "mkv":
                raise ValueError("File đã chọn không có cấu trúc MKV hợp lệ.")
            elif os.path.getsize(temporary_path) > MAX_LOCAL_VIDEO_BYTES:
                raise ValueError("Video vượt quá giới hạn 8 GiB.")
            os.replace(temporary_path, destination)
        finally:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

        preview = {
            "id": preview_id,
            "created_at": time.time(),
            "source_url": f"local://{preview_id}",
            "video_id": f"local-{preview_id[:12]}",
            "source_video": destination,
            "video_title": os.path.splitext(original_name)[0] or "Video local",
            "original_name": original_name,
            "crop_coords": get_saved_crop_coords(),
            "source_type": "local",
            "managed_source": True,
        }
        preview["video_metadata"] = get_video_metadata(preview["source_video"])
        with preview_registry_lock:
            preview_registry[preview_id] = preview
        return preview_payload(preview)
    finally:
        preview_lock.release()


get_job_retry_step = workflow_queue.get_job_retry_step
job_disk_bytes = workflow_queue.job_disk_bytes


# A queue snapshot used to walk the files of every job on every change: about 0.5 s
# for 500 jobs. Finished jobs now reuse their sizes while their files look unchanged.
# The time limit covers what the key cannot see, such as hard-link counts.
DISK_USAGE_CACHE = TtlCache(30.0)
DISK_USAGE_PATH_KEYS = (*storage.VIDEO_KEYS, "raw_srt", "translated_srt")


job_disk_cache_key = workflow_queue.job_disk_cache_key
job_disk_sizes = workflow_queue.job_disk_sizes


_reserve_pipeline_job = workflow_pipeline._reserve_pipeline_job
_release_pipeline_job = workflow_pipeline._release_pipeline_job
pipeline_uses_job = workflow_pipeline.pipeline_uses_job
pipeline_any_active = workflow_pipeline.pipeline_any_active
pipeline_protected_paths = workflow_pipeline.pipeline_protected_paths
editor_uses_job = workflow_pipeline.editor_uses_job
editor_protected_paths = workflow_pipeline.editor_protected_paths


bulk_delete_jobs = workflow_queue.bulk_delete_jobs
serialize_job = workflow_queue.serialize_job


PERSISTED_JOB_KEYS = (
    "id", "source_url", "video_id", "video_title", "source_video", "project_name",
    "ocr_lang", "crop_coords", "video_resolution", "preview_id", "use_saved_crop",
    "source_type", "managed_source", "status", "step", "error", "error_code", "result", "result_ready",
    "needs_edge_login", "resume_step", "channel_preset_id", "channel_preset_pinned", "pipeline",
    "created_at", "started_at", "finished_at",
)


persisted_job = workflow_queue.persisted_job
write_queue_file = workflow_queue.write_queue_file
persist_queue_state_locked = workflow_queue.persist_queue_state_locked
replace_queue_jobs_locked = workflow_queue.replace_queue_jobs_locked
commit_queue_jobs_locked = workflow_queue.commit_queue_jobs_locked
normalize_persisted_job = workflow_queue.normalize_persisted_job
quarantine_corrupt_file = workflow_queue.quarantine_corrupt_file
load_queue_file = workflow_queue.load_queue_file
is_managed_local_video = workflow_queue.is_managed_local_video
remove_managed_source_if_unused = workflow_queue.remove_managed_source_if_unused
prune_orphaned_local_videos = workflow_queue.prune_orphaned_local_videos
initialize_queue_state = workflow_queue.initialize_queue_state
queue_snapshot = workflow_queue.queue_snapshot
queue_paging = workflow_queue.queue_paging
queue_filter = workflow_queue.queue_filter
queue_page = workflow_queue.queue_page
enqueue_workflow = workflow_queue.enqueue_workflow
queue_workflow = workflow_queue.queue_workflow


run_single_workflow = workflow_worker.run_single_workflow
run_prefetch_worker = workflow_worker.run_prefetch_worker
start_prefetch_thread = workflow_worker.start_prefetch_thread
coordinate_prefetch_before_job = workflow_worker.coordinate_prefetch_before_job
missing_runtime_dependencies = workflow_worker.missing_runtime_dependencies
start_workflow_queue = workflow_worker.start_workflow_queue
run_queue_worker = workflow_worker.run_queue_worker


remove_queued_job = workflow_queue.remove_queued_job
clear_finished_jobs = workflow_queue.clear_finished_jobs
retry_queue_job = workflow_queue.retry_queue_job
update_current_job_metadata = workflow_queue.update_current_job_metadata


generate_publish_pack = workflow_pipeline.generate_publish_pack
auto_cleanup_source_video = workflow_pipeline.auto_cleanup_source_video
_update_pipeline_status = workflow_pipeline._update_pipeline_status
maybe_trigger_auto_pipeline = workflow_pipeline.maybe_trigger_auto_pipeline


run_workflow_thread = workflow_runner.run_workflow_thread

def local_request_host_allowed():
    host = (request.host or "").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        end = host.find("]")
        if end == -1:
            return False
        hostname = host[1:end]
        rest = host[end + 1:]
        if rest and (not rest.startswith(":") or not rest[1:].isascii() or not rest[1:].isdigit()):
            return False
        return hostname == "::1"
    hostname, sep, port = host.partition(":")
    if sep and (not port.isascii() or not port.isdigit()):
        return False
    return hostname in {"127.0.0.1", "localhost"}


def api_request_authorized():
    if app.config.get("TESTING"):
        return True
    supplied_token = request.headers.get(API_TOKEN_HEADER, "")
    # Compare bytes: compare_digest raises TypeError on non-ASCII str values.
    if not secrets.compare_digest(
        supplied_token.encode("utf-8", "surrogateescape"),
        API_TOKEN.encode("ascii"),
    ):
        return False
    origin = request.headers.get("Origin")
    if origin:
        parsed_origin = urlparse(origin)
        if parsed_origin.scheme != "http" or parsed_origin.netloc.lower() != request.host.lower():
            return False
    fetch_site = request.headers.get("Sec-Fetch-Site", "")
    return fetch_site in {"", "none", "same-origin", "same-site"}


@app.before_request
def protect_local_control_plane():
    if not local_request_host_allowed():
        return jsonify({"error": "Host cục bộ không hợp lệ."}), 403
    if app.config.get("TESTING"):
        return None
    if not request.path.startswith("/api/") or request.endpoint in {
        "vietsub.stream_preview_video",
        "vietsub.stream_project_video",
        "editor.stream_output",
        "uploader.media_video",
        "uploader.screenshot",
        "uploader.session_screenshot",
        "uploader.trace",
    }:
        return None
    if not api_request_authorized():
        return jsonify({"error": "Yêu cầu không được ứng dụng VietSub Studio xác thực."}), 403
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        content_type = (request.content_type or "").lower()
        if request.endpoint not in {"vietsub.prepare_local_preview", "editor.upload_watermark", "uploader.upload_media", "settings.channel_preset_watermark"} and "application/json" not in content_type:
            return jsonify({"error": "API thay đổi trạng thái yêu cầu JSON body."}), 415
    return None


@app.after_request
def add_response_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
        "style-src 'self'; script-src 'self'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
    )
    return response


def api_error(message, status_code=400):
    return jsonify({"error": redaction.redact_error(message)}), status_code


@app.errorhandler(QueuePersistenceError)
def handle_queue_persistence_error(error):
    message = str(error)
    prefix = "Không thể lưu trạng thái hàng đợi"
    if not message.startswith(prefix):
        message = f"{prefix}: {message}"
    return api_error(message, 503)


@app.errorhandler(HTTPException)
def handle_api_http_error(error):
    if not request.path.startswith("/api/"):
        return error
    if error.code == 413:
        message = "File tải lên vượt quá giới hạn 8 GiB của ứng dụng."
    else:
        message = f"Yêu cầu không hợp lệ (HTTP {error.code}: {error.name})."
    return api_error(message, error.code)


@app.errorhandler(InternalServerError)
def handle_api_internal_error(error):
    if not request.path.startswith("/api/"):
        return error
    original = getattr(error, "original_exception", None)
    detail = f" ({type(original).__name__}: {original})" if original else ""
    safe_detail = redaction.redact_error(detail) if detail else ""
    log_to_app(f"Lỗi máy chủ cục bộ ở {request.path}{safe_detail}", "error")
    return api_error(f"Lỗi nội bộ của VietSub Studio{safe_detail}.", 500)


# The web routes live in blueprints (vietsub/api/routes_*.py), one per area of the app.
app.register_blueprint(routes_system.bp)
app.register_blueprint(routes_settings.bp)
app.register_blueprint(routes_vietsub.bp)
app.register_blueprint(routes_audio.bp)
update_check_enabled = routes_system.update_check_enabled
update_prereleases_enabled = routes_system.update_prereleases_enabled


def project_for_job(job_id):
    """Resolve only a known queue result; no filesystem paths are accepted from HTTP."""
    job = next((item for item in workflow_jobs if item["id"] == job_id), None)
    if job is None:
        raise KeyError("Không tìm thấy dự án trong hàng đợi / lịch sử.")
    result = copy.deepcopy(job.get("result") or {})
    if not result.get("project_dir"):
        raise RuntimeError("Job chưa tạo bộ file dự án.")
    return job, result


def project_geometry_fallback(job):
    # Requested coordinates of use_saved_crop jobs may differ from what OCR used.
    if job.get("use_saved_crop"):
        return {}
    return {key: copy.deepcopy(job[key]) for key in ("crop_coords", "video_resolution")
            if job.get(key) is not None}


def project_media_signature(job_id, path):
    message = f"project-video|{job_id}|{os.path.normcase(os.path.abspath(path))}".encode("utf-8")
    return hmac.new(API_TOKEN.encode("ascii"), message, hashlib.sha256).hexdigest()


def project_handoff_payload(job, project, manifest, workspace=None):
    video = manifest["assets"].get("edited_video") if workspace == "uploader" else ""
    video = video or manifest["assets"]["video"]
    available = {
        "video": bool(video and storage.safe_regular(video) and os.path.getsize(video) > 0),
        "translated_srt": bool(manifest["assets"]["translated_srt"]
                               and storage.safe_regular(manifest["assets"]["translated_srt"])),
    }
    signature = project_media_signature(job["id"], video) if available["video"] else ""
    stale_raw = manifest.get("srt_stale_assets") if isinstance(manifest.get("srt_stale_assets"), dict) else {}
    srt_stale_assets = {
        "edited_video": bool(stale_raw.get("edited_video")),
        "tts_audio": bool(stale_raw.get("tts_audio")),
    }
    return {
        "workspace": workspace, "job_id": job["id"], "manifest": manifest,
        "manifest_path": project_manifest.path_for(project), "availability": available,
        "srt_stale_assets": srt_stale_assets,
        "ready": (job.get("status") == "success" and bool(job.get("result_ready"))
                  and job["id"] not in {current_job_id, prefetch_job_id} and all(available.values())),
        "video_url": (f"/api/projects/{job['id']}/video?signature={signature}"
                      f"&asset={'edited' if video == manifest['assets'].get('edited_video') else 'source'}") if signature else "",
    }


apply_videocr_setting = routes_settings.apply_videocr_setting
apply_browser_settings = routes_settings.apply_browser_settings
browser_settings_fields = routes_settings.browser_settings_fields
storage_settings_fields = routes_settings.storage_settings_fields
pipeline_settings_fields = routes_settings.pipeline_settings_fields
apply_settings_update = routes_settings.apply_settings_update
_uploader_profiles_for_presets = routes_settings._uploader_profiles_for_presets
_channel_presets_response = routes_settings._channel_presets_response


def get_source_session_status():
    """Login state of each platform in the automation browser's profile; cookie values never leave.

    Reading the state never starts the browser: it is only read while the browser runs.
    """
    config = load_app_config()
    manual = source_cookies_set(config)
    browser = browser_label(get_browser_kind(config), short=True)
    status = {
        "browser_connected": False,
        "browser": browser,
        "cookies_file": bool(config.get("cookies_file")),
        "sites": {
            key: {"label": site.label, "logged_in": None, "has_cookies": False, "manual_cookie": manual[key]}
            for key, site in SESSION_SITES.items()
        },
    }
    if not check_browser_status():
        return status
    status["browser_connected"] = True
    try:
        browser_cookies = read_browser_cookies(session_sites.all_cookie_urls())
    except Exception as error:
        status["error"] = f"Không đọc được cookie từ {browser}: {redaction.redact_error(error)}"
        return status
    for key in SESSION_SITES:
        site_cookies = session_sites.cookies_of_site(key, browser_cookies)
        status["sites"][key]["has_cookies"] = bool(site_cookies)
        status["sites"][key]["logged_in"] = session_sites.login_state(key, site_cookies)
    return status


@browser_lifecycle.leased()
def open_source_in_browser(site_key):
    """Show the platform in the automation browser's own profile so the user can sign in once."""
    site = SESSION_SITES[site_key]
    ensure_browser_running(background=False, start_url=site.home_url)
    browser_lifecycle.grant_manual_login()
    domain = site.cookie_domain.lstrip(".")
    with get_sync_playwright()() as playwright:
        context = browser_context(playwright)
        page = browser_source.reuse_page(
            context, site.home_url,
            matches=lambda item: url_host(item.url) == domain or url_host(item.url).endswith("." + domain),
        )
        if url_host(page.url) != domain and not url_host(page.url).endswith("." + domain):
            try:
                page.goto(site.home_url, wait_until="domcontentloaded", timeout=30000)
            except Exception:
                pass
        if not set_browser_window_visibility(context, page, True):
            page.bring_to_front()
    return True


def open_job_store():
    """The durable job store (jobs.sqlite3 in the config folder), opened on first use.

    The VietSub queue and the Auto Edit task history live in it. Raises OSError,
    RuntimeError or sqlite3.Error when the database cannot be opened.
    """
    global JOB_STORE
    with job_store_lock:
        if JOB_STORE is None:
            JOB_STORE = JobStore(os.path.join(CONFIG_DIR, "jobs.sqlite3"))
        return JOB_STORE


def initialize_editor_history():
    """Keep the Auto Edit task history in the durable job store.

    Called by the run_* entry points only, so a test that uses the editor under a
    temporary config folder never leaves a database handle open there.
    """
    if editor_api is None:
        return
    try:
        store = open_job_store()
    except (OSError, RuntimeError, sqlite3.Error) as error:
        log_to_app(f"Không mở được kho lịch sử tác vụ; app vẫn chạy nhưng lịch sử Auto Edit sẽ không được lưu: {error}", "error")
        return
    if editor_api.jobs.store is store:
        return
    editor_api.jobs.attach_store(
        store,
        on_error=lambda error: log_to_app(f"Ngừng lưu lịch sử Auto Edit vì kho dữ liệu lỗi: {error}", "error"),
    )
    interrupted = editor_api.jobs.recover_store()
    if interrupted:
        log_to_app(f"[Auto Edit] {len(interrupted)} tác vụ của lần chạy trước bị gián đoạn khi app đóng.", "system")


def close_job_store():
    global JOB_STORE
    with job_store_lock:
        store, JOB_STORE = JOB_STORE, None
    if editor_api is not None:
        editor_api.jobs.attach_store(None)
    if store is not None:
        store.close()


def initialize_uploader_state():
    adapter = uploader_api
    if adapter:
        try:
            adapter.initialize()
        except (OSError, ValueError, RuntimeError) as error:
            log_to_app(f'Không nạp được Publish Hub; giữ nguyên dữ liệu: {error}', 'error')


def initialize_mcp_bridge():
    """Start the opt-in Local MCP Bridge on startup if enabled, or remove stale state."""
    bridge = mcp_bridge
    if bridge is None:
        return
    with config_write_lock:
        config = load_app_config()
        if config.get("mcp_bridge_enabled") is not True:
            bridge.stop(config_dir=CONFIG_DIR)
            return
        port = mcp_bridge_service.configured_port(config)
        try:
            token, mutated = mcp_bridge_service.ensure_bridge_token(
                config,
                protect=protect_config_secret,
                unprotect=unprotect_config_secret,
            )
            if mutated:
                save_app_config(config)
        except (OSError, ValueError, RuntimeError) as error:
            log_to_app(f"[MCP Bridge] Chưa khởi tạo được token: {error}", "error")
            return
    try:
        bridge.start(port=port, token=token, config_dir=CONFIG_DIR, app_version=APP_VERSION)
    except (OSError, ValueError, RuntimeError) as error:
        log_to_app(f"[MCP Bridge] Không thể khởi động khi mở app: {error}", "error")


def get_mcp_bridge_status():
    config = load_app_config()
    return mcp_bridge.status(config)


def update_mcp_bridge(*, enabled=None, port=None, rotate_token=False):
    if enabled is not None and type(enabled) is not bool:
        raise ValueError("Trường enabled phải là true hoặc false.")
    if rotate_token is not None and type(rotate_token) is not bool:
        raise ValueError("Trường rotate_token phải là true hoặc false.")
    validated_port = mcp_bridge_service.validate_bridge_port(port) if port is not None else None
    with config_write_lock:
        config = load_app_config(strict=True)
        next_enabled = (config.get("mcp_bridge_enabled") is True) if enabled is None else enabled
        next_port = mcp_bridge_service.configured_port(config) if validated_port is None else validated_port
        config["mcp_bridge_enabled"] = next_enabled
        config["mcp_bridge_port"] = next_port
        bridge_secret = None
        if next_enabled or rotate_token:
            bridge_secret, _ = mcp_bridge_service.ensure_bridge_token(
                config,
                protect=protect_config_secret,
                unprotect=unprotect_config_secret,
                rotate=bool(rotate_token),
            )
        if next_enabled:
            mcp_bridge.start(port=next_port, token=bridge_secret, config_dir=CONFIG_DIR, app_version=APP_VERSION)
            try:
                save_app_config(config)
            except BaseException:
                mcp_bridge.stop(config_dir=CONFIG_DIR)
                raise
        else:
            save_app_config(config)
            mcp_bridge.stop(config_dir=CONFIG_DIR)
        return mcp_bridge.status(config)


def get_mcp_bridge_client_snippets():
    with config_write_lock:
        config = load_app_config(strict=True)
        if config.get("mcp_bridge_enabled") is not True:
            raise ValueError("Hãy bật Cầu nối MCP cục bộ trước khi sao chép cấu hình.")
        token, mutated = mcp_bridge_service.ensure_bridge_token(
            config,
            protect=protect_config_secret,
            unprotect=unprotect_config_secret,
        )
        if mutated:
            save_app_config(config)
        status = mcp_bridge.status(config)
    return mcp_bridge_service.build_client_snippets(url=status["url"], token=token)


def run_web_server():
    initialize_queue_state()
    initialize_uploader_state()
    initialize_editor_history()
    initialize_mcp_bridge()
    log_to_app("Mở local web server tại http://127.0.0.1:5000...")
    try:
        app.run(host="127.0.0.1", port=5000, debug=False)
    finally:
        request_app_shutdown()


def run_browser_app():
    """Serve the UI in the user's browser when embedded WebView2 is unavailable."""
    initialize_queue_state()
    initialize_uploader_state()
    initialize_editor_history()
    initialize_mcp_bridge()
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    url = f"http://127.0.0.1:{port}"
    log_to_app(f"Mở giao diện trên trình duyệt tại {url}...")
    try:
        if not webbrowser.open(url, new=2):
            raise RuntimeError("Không thể mở trình duyệt mặc định.")
        # Keep the local service alive while the browser window is in use.
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        request_app_shutdown()
        server.server_close()


def native_window_watchdog(window, ready_event, failed_event, timeout=20):
    if ready_event.wait(timeout):
        return
    failed_event.set()
    log_to_app("Native WebView không tải giao diện đúng hạn; đang chuyển sang trình duyệt.", "error")
    try:
        window.destroy()
    except Exception:
        pass


class DesktopApi:
    def __init__(self, webview_module):
        # pywebview inspects public bridge attributes recursively. Keeping the
        # module and window private prevents WebView2 startup from deadlocking.
        self._webview = webview_module
        self._window = None

    def get_api_token(self):
        """The per-launch token for the page in the native window (see static/api-token.js)."""
        return API_TOKEN

    def select_output_directory(self, initial_directory=""):
        directory = ""
        try:
            validated = validate_output_dir(initial_directory)
            if validated and os.path.isdir(validated):
                directory = validated
        except ValueError:
            pass
        if not directory:
            directory = get_default_output_directory()
            if not os.path.isdir(directory):
                directory = os.path.dirname(directory)
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.FOLDER,
            directory=directory,
            allow_multiple=False,
        )
        return os.path.abspath(selected[0]) if selected else ""

    def select_videocr_directory(self, initial_directory=""):
        directory = initial_directory if isinstance(initial_directory, str) and os.path.isdir(initial_directory) else ""
        if not directory:
            directory = os.path.dirname(resolve_videocr_cli())
            if not os.path.isdir(directory):
                directory = os.environ.get("ProgramFiles") or ""
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.FOLDER,
            directory=directory,
            allow_multiple=False,
        )
        return os.path.abspath(selected[0]) if selected else ""

    def choose_local_video(self):
        """Native file dialog: the chosen MP4/MKV is previewed in place (no upload, no copy)."""
        try:
            selected = self._window.create_file_dialog(
                self._webview.FileDialog.OPEN,
                allow_multiple=False,
                file_types=LOCAL_VIDEO_FILE_TYPES,
            )
        except Exception as error:
            return {"error": f"Không mở được hộp thoại chọn file: {error}"}
        if not selected:
            return None
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        try:
            return create_local_path_preview(str(path))
        except (OSError, RuntimeError, ValueError) as error:
            return {"error": str(error)}

    def choose_cookies_file(self):
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=COOKIE_FILE_TYPES,
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        return os.path.abspath(str(path))

    def choose_browser_executable(self):
        """Native dialog for a Chromium-based browser .exe (the custom automation browser)."""
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=BROWSER_FILE_TYPES,
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        return os.path.abspath(str(path))

    def choose_clone_ref_audio(self):
        """Native dialog to pick a reference voice clip (.wav/.mp3/.flac) for zero-shot voice cloning."""
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Audio (*.wav;*.mp3;*.flac;*.m4a)", "Tất cả file (*.*)"),
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        return os.path.abspath(str(path))

    def choose_style_preset_file(self):
        """Native dialog to import a portable v4 style_preset.json file."""
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("VietSub Style Preset (*.json)", "Tất cả file (*.*)"),
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        return os.path.abspath(str(path))

    def save_style_preset_file(self, suggested_name="style_preset.json", content=""):
        """Native save dialog to export a portable v4 style_preset.json file."""
        safe_name = os.path.basename(str(suggested_name or "style_preset.json")) or "style_preset.json"
        selected = self._window.create_file_dialog(
            self._webview.FileDialog.SAVE,
            save_filename=safe_name,
            file_types=("VietSub Style Preset (*.json)", "Tất cả file (*.*)"),
        )
        if not selected:
            return ""
        path = selected[0] if isinstance(selected, (list, tuple)) else selected
        target = os.path.abspath(str(path))
        if isinstance(content, str) and content:
            fsio.write_text_atomic(target, content)
        return target

    def open_output_folder(self, path=""):
        """Open an output folder or reveal a rendered MP4 in Windows Explorer safely."""
        candidate = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path or "").strip())))
        if not candidate or not os.path.exists(candidate):
            return False
        if os.name == "nt":
            if os.path.isfile(candidate):
                subprocess.Popen([EXPLORER_EXE, f"/select,{candidate}"], creationflags=NO_WINDOW_FLAGS)
            else:
                subprocess.Popen([EXPLORER_EXE, candidate], creationflags=NO_WINDOW_FLAGS)
            return True
        return False


def run_desktop_app():
    ensure_initial_desktop_shortcut()
    initialize_queue_state()
    initialize_uploader_state()
    initialize_editor_history()
    initialize_mcp_bridge()
    try:
        import webview
    except ImportError as error:
        raise RuntimeError("Không tìm thấy pywebview. Hãy cài lại ứng dụng.") from error

    global desktop_bridge_token
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    desktop_bridge_token = True
    server_started = False
    try:
        Thread(target=server.serve_forever, daemon=True).start()
        server_started = True
        desktop_api = DesktopApi(webview)
        window = webview.create_window(
            "VietSub Studio",
            f"http://127.0.0.1:{port}",
            js_api=desktop_api,
            width=1320,
            height=880,
            min_size=(960, 680),
            background_color=WINDOW_BACKGROUND_COLOR,
        )
        desktop_api._window = window
        native_ready = Event()
        native_failed = Event()

        def mark_native_ready(*_args):
            native_ready.set()

        window.events.loaded += mark_native_ready
        Thread(
            target=native_window_watchdog,
            args=(window, native_ready, native_failed),
            daemon=True,
        ).start()
        webview.start(
            gui="edgechromium",
            debug=False,
            icon=ICON_PATH if os.path.isfile(ICON_PATH) else None,
        )
        if native_failed.is_set():
            raise RuntimeError("Native WebView không tải được giao diện trong 20 giây.")
    finally:
        try:
            try:
                request_app_shutdown()
            finally:
                if server_started:
                    server.shutdown()
                server.server_close()
        finally:
            desktop_bridge_token = False


def main():
    if "--self-check-crypto" in sys.argv:
        out_path = ""
        idx = sys.argv.index("--self-check-crypto")
        if idx + 1 < len(sys.argv) and not sys.argv[idx + 1].startswith("-"):
            out_path = sys.argv[idx + 1]
        try:
            from vietsub import updater as _release_updater
            _release_updater.self_check_ed25519()
            trusted_keys = _release_updater.load_trusted_public_keys()
            message = f"Ed25519 RFC 8032 OK (keys={','.join(sorted(trusted_keys))})"
            if out_path:
                with open(out_path, "w", encoding="utf-8") as handle:
                    handle.write(message + "\n")
            if sys.stdout is not None:
                print(message)
            return 0
        except Exception as error:
            message = f"Ed25519 self-check failed: {error}"
            if out_path:
                try:
                    with open(out_path, "w", encoding="utf-8") as handle:
                        handle.write(message + "\n")
                except OSError:
                    pass
            if sys.stderr is not None:
                print(message, file=sys.stderr)
            return 1
    if not acquire_instance_lock():
        log_to_app("VietSub Studio đang chạy ở một tiến trình khác.", "error")
        return 2
    try:
        if "--server" in sys.argv:
            run_web_server()
        elif "--browser" in sys.argv:
            run_browser_app()
        else:
            try:
                run_desktop_app()
            except Exception as error:
                log_to_app(f"Native WebView không khởi động được, chuyển sang trình duyệt: {error}", "error")
                shutdown_event.clear()
                cancel_event.clear()
                prefetch_cancel_event.clear()
                EVENTS.reopen()
                # Desktop fallback reopens the local app session, not a permanently
                # closed editor queue from the failed embedded window cleanup.
                from vietsub.editor.jobs import EditorJobs
                editor_api.jobs = EditorJobs()
                run_browser_app()
    finally:
        release_instance_lock()
    return 0


def request_notebook_completion(config, prompt):
    """Ask the user's Gemini Notebook through this module's browser automation."""
    return publish.request_notebook(sys.modules[__name__], config, prompt)


# The feature APIs see the host only through these pairs (AppContext member, name in this
# module). Members are resolved on every access, so they follow later changes.
CONTEXT_MEMBERS = (
    ("config_dir", "CONFIG_DIR"), ("resource_dir", "RESOURCE_DIR"), ("api_token", "API_TOKEN"), ("flask_app", "app"),
    ("operation_admission_lock", "operation_admission_lock"), ("queue_state_lock", "queue_state_lock"),
    ("workflow_lock", "workflow_lock"), ("preview_lock", "preview_lock"), ("config_write_lock", "config_write_lock"),
    ("update_install_lock", "update_install_lock"), ("shutdown_event", "shutdown_event"), ("cancel_event", "cancel_event"),
    ("workflow_context", "workflow_context"), ("current_job_id", "current_job_id"), ("prefetch_job_id", "prefetch_job_id"),
    ("log", "log_to_app"), ("ffmpeg", "resolve_ffmpeg_executable"), ("ffprobe", "resolve_ffprobe_executable"),
    ("browser_executable", "resolve_browser_executable"), ("browser_automation", "browser_automation"),
    ("load_config", "load_app_config"), ("save_config", "save_app_config"), ("protect_secret", "protect_text_secret"),
    ("unprotect_secret", "unprotect_config_secret"), ("project_for_job", "project_for_job"), ("project_handoff_payload", "project_handoff_payload"),
    ("project_geometry_fallback", "project_geometry_fallback"), ("validate_project_result", "validate_project_result"),
    ("validate_local_mp4", "validate_local_mp4_file"), ("read_text_file", "read_text_file"), ("translation_runtime_config", "get_translation_runtime_config"),
    ("call_translation_api", "call_openai_compatible_api"), ("request_translation_completion", "request_translation_completion"),
    ("request_notebook", "request_notebook_completion"), ("translation_api_error", "TranslationApiError"),
    ("close_quietly", "close_quietly"), ("close_in_background", "close_in_background"), ("providers", "PROVIDERS"),
    ("editor_api", "editor_api"), ("uploader_api", "uploader_api"),
)
APP_CONTEXT = LateBoundContext(globals(), dict(CONTEXT_MEMBERS))

# Editor, Uploader, and Studio v4 are separate queues/blueprints; imports are stdlib/FFmpeg-only.
from vietsub.editor.api import register as register_editor_api
from vietsub.uploader.api import register as register_uploader_api
from vietsub.v4.api import register as register_v4_api

editor_api = register_editor_api(APP_CONTEXT)
uploader_api = register_uploader_api(APP_CONTEXT)
v4_api = register_v4_api(APP_CONTEXT)


def _create_live_mcp_server():
    from vietsub.mcp.backend import DirectBackend
    from vietsub.mcp.tools import create_server

    live_v4 = v4_api.runtime().mcp_runtime if v4_api is not None else None
    return create_server(
        DirectBackend(app_module=sys.modules[__name__]),
        version=APP_VERSION,
        v4_runtime=live_v4,
    )


mcp_bridge = mcp_bridge_service.LocalMcpBridge(_create_live_mcp_server, log=log_to_app)


if __name__ == '__main__':
    sys.exit(main())
