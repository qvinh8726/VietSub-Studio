"""Real Playwright Chromium E2E coverage for Phase 3 UI workflows.

Covers:
1. Interface language switching (vi <-> en) from Settings without raw i18n keys or console errors.
2. Queue search, status filtering, pagination and filter reset.
3. ASR (faster-whisper) runtime status, subtitle_source toggle, and official TTS (ElevenLabs /
   Azure AI Speech) API key & default voice persistence without ever exposing saved keys in DOM.
4. Auto Edit official TTS providers loaded from capabilities.tts_providers, ElevenLabs voice_id
   input, and the ``asr`` action progress + downloadable SRT link (without loading into media tags).
5. Virtualized SRT editor with 800 cues: bounded DOM nodes, scrolling to the bottom, editing and
   saving with accurate state synchronization.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from werkzeug.serving import make_server

_REAL_LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")
if os.name == "nt" and _REAL_LOCALAPPDATA and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(_REAL_LOCALAPPDATA) / "ms-playwright")

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401

import app

_RAW_I18N_KEY_RE = re.compile(r"\b(?:shell|vietsub|editor|uploader|settings|app|workbench)\.[a-z0-9_]+\b")
_UNFILLED_PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")


def _protect_secret(secret: str) -> str:
    return "enc:" + secret[::-1]


def _unprotect_secret(protected: str) -> str:
    if not protected.startswith("enc:"):
        raise ValueError("not an encrypted test secret")
    return protected[4:][::-1]


def _make_snapshot(job_id: str, project_name: str = "Phase 3 Demo") -> dict:
    return {
        "job_id": job_id,
        "workspace": "editor",
        "ready": True,
        "availability": {"video": True, "translated_srt": True},
        "video_url": "",
        "manifest": {
            "schema_version": 1,
            "project_id": f"proj-{job_id}",
            "project_name": project_name,
            "crop_box": {"x": 0.04, "y": 0.64, "width": 0.92, "height": 0.30},
            "source_resolution": {"width": 1920, "height": 1080},
            "assets": {
                "video": f"D:/projects/{job_id}/clip.mp4",
                "translated_srt": f"D:/projects/{job_id}/clip.vi.srt",
            },
            "metadata": {"title": project_name},
            "stages": {"vietsub": {"status": "success"}},
        },
    }


def _default_capabilities(tts_providers: list[dict] | None = None) -> dict:
    providers = tts_providers if tts_providers is not None else [
        {"name": "capcut_internal", "label": "CapCut", "official": False, "requires_key": False, "configured": True, "default_voice": ""},
        {"name": "edge_tts", "label": "Edge TTS", "official": False, "requires_key": False, "configured": True, "default_voice": ""},
        {"name": "elevenlabs", "label": "ElevenLabs", "official": True, "requires_key": True, "configured": False, "default_voice": ""},
        {"name": "azure_speech", "label": "Azure AI Speech", "official": True, "requires_key": True, "configured": False, "default_voice": ""},
    ]
    return {
        "ffmpeg": True,
        "ffprobe": True,
        "encoders": {"libx264": True, "h264_nvenc": False},
        "optional": {
            "edge_tts": {"available": True, "detail": "ready", "install_command": "python -m pip install edge-tts"},
            "audio_separator": {"available": False, "detail": "not installed", "install_command": "python -m pip install audio-separator"},
        },
        "presets": ["standard", "anime", "social"],
        "fonts": ["Be Vietnam Pro"],
        "tts_providers": providers,
    }


def _default_api_fixtures() -> dict[str, object]:
    return {
        "/api/health": {
            "ready_local": True,
            "ready_douyin": True,
            "sources": {
                "local": True,
                "douyin": True,
                "youtube": True,
                "tiktok": True,
                "bilibili": True,
                "xiaohongshu": True,
                "kuaishou": True,
            },
            "checks": {},
        },
        "/api/update": {"current_version": app.APP_VERSION, "update_available": False},
        "/api/check-edge": {"connected": False, "browser": "Chrome"},
        "/api/history": [],
        "/api/sources/sessions": {"browser_connected": False, "sites": {}},
        "/api/queue": {
            "jobs": [],
            "total": 0,
            "matched": 0,
            "offset": 0,
            "limit": 50,
            "counts": {},
            "source_counts": {},
            "queued_sources": [],
            "revision": 1,
            "running": False,
            "current_job_id": "",
        },
        "/api/progress": {
            "status": "idle",
            "step": "resolve",
            "logs": [],
            "next_log_index": 0,
            "download": {"active": False},
        },
        "/api/glossaries": {
            "active_id": "default",
            "profiles": [{"id": "default", "name": "Mặc định", "style_note": "", "entries": []}],
        },
        "/api/channel-presets": {"active_id": "", "presets": [], "resolved_warnings": {}},
        "/api/uploader/profiles": {"profiles": []},
        "/api/uploader/queue": {"jobs": []},
        "/api/uploader/capabilities": {
            "browser_available": False,
            "timezone": "Asia/Saigon",
            "scheduling": "local",
            "default_upload_mode": "assisted",
            "youtube_api_supported": False,
            "platforms": [],
        },
        "/api/editor/capabilities": _default_capabilities(),
        "/api/asr/status": {
            "available": False,
            "installed": False,
            "reason": "Chưa cài faster-whisper.",
            "install_command": "python -m pip install faster-whisper",
        },
    }


class Phase3E2EDomPlaywrightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright

        cls._testing_patch = patch.dict(app.app.config, TESTING=False)
        cls._testing_patch.start()
        cls.server = make_server("127.0.0.1", 0, app.app, threaded=True)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

        cls._pw_manager = sync_playwright()
        cls._pw = cls._pw_manager.start()
        try:
            cls.browser = cls._pw.chromium.launch(headless=True)
        except PlaywrightError as exc:
            cls._cleanup_class_resources()
            if "Executable doesn't exist" in str(exc) and os.environ.get("VIETSUB_REQUIRE_BROWSER_TESTS") != "1":
                raise unittest.SkipTest("Playwright Chromium browser binary is not installed in this environment.") from exc
            raise

    @classmethod
    def _cleanup_class_resources(cls) -> None:
        browser = getattr(cls, "browser", None)
        if browser is not None:
            browser.close()
            cls.browser = None
        pw = getattr(cls, "_pw", None)
        if pw is not None:
            pw.stop()
            cls._pw = None
            cls._pw_manager = None
        server = getattr(cls, "server", None)
        if server is not None:
            server.shutdown()
            server.server_close()
            cls.server = None
        thread = getattr(cls, "thread", None)
        if thread is not None:
            thread.join(5)
            cls.thread = None
        testing_patch = getattr(cls, "_testing_patch", None)
        if testing_patch is not None:
            testing_patch.stop()
            cls._testing_patch = None

    @classmethod
    def tearDownClass(cls) -> None:
        cls._cleanup_class_resources()

    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory(prefix="vietsub-v3-e2e-")
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.config_path = self.root / "app_config.json"
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root)))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(self.config_path)))
        self.enterContext(patch.object(app, "protect_text_secret", side_effect=_protect_secret))
        self.enterContext(patch.object(app, "unprotect_config_secret", side_effect=_unprotect_secret))

        self.context = self.browser.new_context(
            viewport={"width": 1280, "height": 720},
            reduced_motion="reduce",
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page_errors: list[str] = []
        self.console_errors: list[str] = []
        self.page.on("pageerror", lambda err: self.page_errors.append(str(err)))
        self.page.on(
            "console",
            lambda msg: self.console_errors.append(msg.text) if msg.type == "error" else None,
        )

    def _assert_clean_console(self) -> None:
        self.assertEqual(self.page_errors, [], f"Unexpected pageerror(s): {self.page_errors}")
        self.assertEqual(self.console_errors, [], f"Unexpected console.error(s): {self.console_errors}")

    def _install_api_router(self, custom_handler=None) -> None:
        fixtures = _default_api_fixtures()

        def route_api(route) -> None:
            parsed = urlsplit(route.request.url)
            path = parsed.path
            if path == "/api/events":
                route.fulfill(
                    status=200,
                    content_type="text/event-stream",
                    body=": keep-alive\n\n",
                )
                return
            if custom_handler is not None and custom_handler(route, path, parsed) is True:
                return
            if path in fixtures and route.request.method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(fixtures[path]),
                )
                return
            route.continue_()

        self.page.route("**/api/**", route_api)

    def _goto_ready(self, expected_lang: str = "vi") -> None:
        self.page.goto(self.base_url, wait_until="load")
        self.page.wait_for_selector(
            f"html[lang='{expected_lang}'][data-i18n-pending='false'][data-app-ready='1']",
            state="attached",
        )
        self.page.wait_for_function(
            "() => typeof VietSubWorkbench !== 'undefined' && typeof VietSubEditor !== 'undefined' && typeof VietSubI18n !== 'undefined'"
        )

    def _assert_no_raw_i18n_keys(self) -> None:
        samples = self.page.evaluate(
            """() => {
                const items = [];
                for (const el of document.querySelectorAll('[data-i18n]')) {
                    for (const node of el.childNodes) {
                        if (node.nodeType === 3 && node.nodeValue.trim()) {
                            items.push(node.nodeValue.trim());
                        }
                    }
                }
                for (const el of document.querySelectorAll('[data-i18n-attr]')) {
                    const spec = el.getAttribute('data-i18n-attr') || '';
                    for (const pair of spec.split(';')) {
                        const name = pair.split(':')[0];
                        if (name) {
                            const val = el.getAttribute(name);
                            if (val) items.push(val);
                        }
                    }
                }
                return items;
            }"""
        )
        self.assertGreater(len(samples), 50)
        raw_hits = [text for text in samples if _RAW_I18N_KEY_RE.search(text) or "key.missing" in text]
        self.assertEqual(raw_hits, [], f"Found untranslated raw i18n keys: {raw_hits[:10]}")
        placeholder_hits = [text for text in samples if _UNFILLED_PLACEHOLDER_RE.search(text)]
        self.assertEqual(placeholder_hits, [], f"Found unfilled i18n placeholders: {placeholder_hits[:10]}")

    def test_ui_language_switch_vi_en_roundtrip(self) -> None:
        self._install_api_router()
        self._goto_ready(expected_lang="vi")

        # 1. Verify Vietnamese text on main tabs, source tabs, action buttons and Settings drawer.
        self.assertEqual(self.page.locator("#settings-open-btn").inner_text().strip(), "Thiết lập")
        self.assertEqual(self.page.locator("#workspace-uploader-tab").inner_text().strip(), "Đăng")
        self.assertEqual(self.page.locator("#workspace-uploader-tab").get_attribute("aria-label"), "Đăng đa nền tảng")
        self.assertEqual(self.page.locator("#source-link-tab").inner_text().strip(), "Dán link")
        self.assertEqual(self.page.locator("#source-local-tab").inner_text().strip(), "File nội bộ")
        self.assertEqual(self.page.locator("#prepare-btn").inner_text().strip(), "Tải preview")
        self.assertEqual(self.page.locator("#batch-queue-btn").inner_text().strip(), "Thêm nhiều link")
        self.assertEqual(self.page.locator("#add-queue-btn").inner_text().strip(), "Thêm vào hàng đợi →")
        self.assertEqual(self.page.locator("#start-queue-btn").inner_text().strip(), "Chạy hàng đợi")

        self.page.locator("#settings-open-btn").click()
        self.assertFalse(self.page.locator("#settings-drawer").is_hidden())
        self.assertEqual(self.page.locator("#settings-title").inner_text().strip(), "Thiết lập")
        self.assertEqual(self.page.locator("#settings-general-tab").inner_text().strip(), "Chung & Hệ thống")
        self.assertEqual(self.page.locator("#settings-translation-tab").inner_text().strip(), "Dịch thuật & Từ điển")
        self.assertEqual(self.page.locator("#settings-presets-tab").inner_text().strip(), "Hồ sơ kênh")
        self.assertEqual(self.page.locator("#setting-ui-language").input_value(), "vi")
        self._assert_no_raw_i18n_keys()

        # 2. Switch language directly from Settings (vi -> en); page reloads with ?lang=en and persists it.
        with (
            self.page.expect_navigation(wait_until="load"),
            self.page.expect_response(
                lambda resp: resp.url.endswith("/api/settings") and resp.request.method == "POST" and resp.status == 200
            ),
        ):
            self.page.locator("#setting-ui-language").select_option("en")

        self.page.wait_for_selector(
            "html[lang='en'][data-i18n-pending='false'][data-app-ready='1']",
            state="attached",
        )
        self.page.wait_for_function("() => window.location.search === ''")

        # Main tabs, source tabs and action buttons update immediately to English.
        self.assertEqual(self.page.locator("#settings-open-btn").inner_text().strip(), "Settings")
        self.assertEqual(self.page.locator("#workspace-uploader-tab").inner_text().strip(), "Publish")
        self.assertEqual(self.page.locator("#workspace-uploader-tab").get_attribute("aria-label"), "Publish Hub")
        self.assertIn("Subtitle recognition", self.page.locator("#workspace-vietsub-tab").get_attribute("title") or "")
        self.assertIn("Project handover", self.page.locator("#workspace-editor-tab").get_attribute("title") or "")
        self.assertEqual(self.page.locator("#source-link-tab").inner_text().strip(), "Paste link")
        self.assertEqual(self.page.locator("#source-local-tab").inner_text().strip(), "Local file")
        self.assertEqual(self.page.locator("#prepare-btn").inner_text().strip(), "Load preview")
        self.assertEqual(self.page.locator("#batch-queue-btn").inner_text().strip(), "Add multiple links")
        self.assertEqual(self.page.locator("#add-queue-btn").inner_text().strip(), "Add to queue →")
        self.assertEqual(self.page.locator("#start-queue-btn").inner_text().strip(), "Run queue")

        # Auto Edit tab labels and buttons are also translated cleanly.
        self.page.locator("#workspace-editor-tab").click()
        self.assertEqual(self.page.locator("#editor-save-btn").inner_text().strip(), "Save settings")
        self.assertEqual(self.page.locator("#editor-inspector-frame-tab").inner_text().strip(), "Frame & mask")
        self.assertEqual(self.page.locator("#editor-inspector-audio-tab").inner_text().strip(), "Audio & TTS")
        self.assertEqual(self.page.locator("#editor-inspector-subtitle-tab").inner_text().strip(), "Subtitles & logo")
        self.assertEqual(self.page.locator("#editor-inspector-export-tab").inner_text().strip(), "Publishing")
        self.page.locator("#editor-inspector-audio-tab").click()
        self.assertEqual(self.page.locator("#editor-asr-btn").inner_text().strip(), "Transcribe speech (ASR → SRT)")

        # Settings drawer renders in English with saved ui_language = "en".
        self.page.locator("#workspace-vietsub-tab").click()
        self.page.locator("#settings-open-btn").click()
        self.assertEqual(self.page.locator("#settings-title").inner_text().strip(), "Settings")
        self.assertEqual(self.page.locator("#settings-general-tab").inner_text().strip(), "General & system")
        self.assertEqual(self.page.locator("#settings-translation-tab").inner_text().strip(), "Translation & glossary")
        self.assertEqual(self.page.locator("#settings-presets-tab").inner_text().strip(), "Channel profiles")
        self.assertEqual(self.page.locator('label[for="setting-ui-language"]').inner_text().strip(), "Interface language")
        self.assertEqual(self.page.locator("#setting-ui-language").input_value(), "en")
        self._assert_no_raw_i18n_keys()

        # Reloading without ?lang= preserves English from saved config.
        self.page.reload(wait_until="load")
        self.page.wait_for_selector(
            "html[lang='en'][data-i18n-pending='false'][data-app-ready='1']",
            state="attached",
        )
        self.assertEqual(self.page.locator("#settings-open-btn").inner_text().strip(), "Settings")

        # 3. Switch back (en -> vi) right on Settings and confirm full Vietnamese restoration.
        self.page.locator("#settings-open-btn").click()
        with (
            self.page.expect_navigation(wait_until="load"),
            self.page.expect_response(
                lambda resp: resp.url.endswith("/api/settings") and resp.request.method == "POST" and resp.status == 200
            ),
        ):
            self.page.locator("#setting-ui-language").select_option("vi")

        self.page.wait_for_selector(
            "html[lang='vi'][data-i18n-pending='false'][data-app-ready='1']",
            state="attached",
        )
        self.page.wait_for_function("() => window.location.search === ''")
        self.assertEqual(self.page.locator("#settings-open-btn").inner_text().strip(), "Thiết lập")
        self.assertEqual(self.page.locator("#workspace-uploader-tab").inner_text().strip(), "Đăng")
        self.assertEqual(self.page.locator("#prepare-btn").inner_text().strip(), "Tải preview")
        self.page.locator("#settings-open-btn").click()
        self.assertEqual(self.page.locator("#settings-general-tab").inner_text().strip(), "Chung & Hệ thống")
        self.assertEqual(self.page.locator("#setting-ui-language").input_value(), "vi")
        self._assert_no_raw_i18n_keys()

        self._assert_clean_console()

    def test_queue_search_status_filter_and_pagination(self) -> None:
        jobs: list[dict] = [
            {
                "id": "th-1",
                "position": 1,
                "status": "success",
                "project_name": "Tiên Hiệp Tập 1",
                "source_type": "douyin",
                "video_id": "dy-th-1",
                "step": "done",
                "ocr_lang": "ch",
                "result": {"translated_srt": "th1.vi.srt"},
                "result_ready": True,
            },
            {
                "id": "th-2",
                "position": 2,
                "status": "error",
                "project_name": "Tiên Hiệp Tập 2",
                "source_type": "youtube",
                "video_id": "yt-th-2",
                "step": "ocr",
                "ocr_lang": "ch",
                "error": "VideOCR timeout",
                "result": {},
            },
            {
                "id": "th-3",
                "position": 3,
                "status": "queued",
                "project_name": "Tiên Hiệp Tập 3",
                "source_type": "douyin",
                "video_id": "dy-th-3",
                "step": "resolve",
                "ocr_lang": "ch",
                "result": {},
            },
            {
                "id": "th-4",
                "position": 4,
                "status": "cancelled",
                "project_name": "Tiên Hiệp Tập 4",
                "source_type": "local",
                "video_id": "local-th-4",
                "step": "translate",
                "ocr_lang": "ch",
                "result": {},
            },
            {
                "id": "run-1",
                "position": 5,
                "status": "running",
                "project_name": "Kiếm Lai Đang Chạy",
                "source_type": "tiktok",
                "video_id": "tt-run-1",
                "step": "ocr",
                "ocr_lang": "ch",
                "result": {},
            },
        ]
        statuses_cycle = ("queued", "success", "error", "cancelled")
        sources_cycle = ("douyin", "youtube", "local", "tiktok")
        for idx in range(6, 66):
            st = statuses_cycle[(idx - 6) % len(statuses_cycle)]
            src = sources_cycle[(idx - 6) % len(sources_cycle)]
            jobs.append(
                {
                    "id": f"job-{idx:03d}",
                    "position": idx,
                    "status": st,
                    "project_name": f"Đấu La Tập {idx:02d}",
                    "source_type": src,
                    "video_id": f"vid-{idx:03d}",
                    "step": "done" if st == "success" else "resolve",
                    "ocr_lang": "ch",
                    "result": {"translated_srt": f"j{idx}.vi.srt"} if st == "success" else {},
                    "result_ready": st == "success",
                }
            )

        counts: dict[str, int] = {}
        source_counts: dict[str, int] = {}
        queued_sources_set: set[str] = set()
        for job in jobs:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
            source_counts[job["source_type"]] = source_counts.get(job["source_type"], 0) + 1
            if job["status"] == "queued":
                queued_sources_set.add(job["source_type"])

        queue_requests: list[dict[str, str]] = []

        def handle_api(route, path, parsed) -> bool:
            if path == "/api/queue" and route.request.method == "GET":
                params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                queue_requests.append(params)
                text = params.get("q", "").strip().lower()
                status_filter = params.get("status", "")
                source_filter = params.get("source", "")
                offset = int(params.get("offset", "0"))
                limit = int(params.get("limit", "50"))
                matching = [
                    job
                    for job in jobs
                    if (
                        not text
                        or text in job["project_name"].lower()
                        or text in job["video_id"].lower()
                    )
                    and (not status_filter or job["status"] == status_filter)
                    and (not source_filter or job["source_type"] == source_filter)
                ]
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "jobs": matching[offset : offset + limit],
                            "total": len(jobs),
                            "matched": len(matching),
                            "offset": offset,
                            "limit": limit,
                            "counts": counts,
                            "source_counts": source_counts,
                            "queued_sources": sorted(queued_sources_set),
                            "revision": 10,
                            "running": True,
                            "current_job_id": "run-1",
                        }
                    ),
                )
                return True
            return False

        self._install_api_router(handle_api)
        self._goto_ready(expected_lang="vi")

        # 1. Initial load: 65 total jobs across 2 pages (50 on page 1).
        self.assertFalse(self.page.locator("#queue-filter-bar").is_hidden())
        self.assertTrue(self.page.locator("#queue-filter-clear").is_hidden())
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "65")
        self.assertEqual(self.page.locator("#queue-list .queue-item").count(), 50)
        self.assertFalse(self.page.locator("#queue-pager").is_hidden())
        self.assertEqual(self.page.locator("#queue-page-label").inner_text().strip(), "Trang 1/2 · 65 job")
        self.assertTrue(self.page.locator("#queue-page-prev").is_disabled())
        self.assertFalse(self.page.locator("#queue-page-next").is_disabled())

        # Status select reflects whole-queue counts per status.
        error_opt_text = self.page.locator('#queue-filter-status option[value="error"]').inner_text()
        self.assertIn(f"({counts['error']})", error_opt_text)

        # 2. Pagination: go to page 2 (15 items) and back to page 1 (50 items).
        self.page.locator("#queue-page-next").click()
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 15")
        self.assertEqual(self.page.locator("#queue-page-label").inner_text().strip(), "Trang 2/2 · 65 job")
        self.assertFalse(self.page.locator("#queue-page-prev").is_disabled())
        self.assertTrue(self.page.locator("#queue-page-next").is_disabled())
        self.assertEqual(queue_requests[-1].get("offset"), "50")

        self.page.locator("#queue-page-prev").click()
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 50")
        self.assertEqual(self.page.locator("#queue-page-label").inner_text().strip(), "Trang 1/2 · 65 job")

        # Move to page 2 again, then apply a search filter -> must reset back to page 1 (offset=0).
        self.page.locator("#queue-page-next").click()
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 15")

        # 3. Search input (debounced input event) filters list accurately.
        self.page.locator("#queue-search").fill("Tiên Hiệp")
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 4")
        self.assertEqual(queue_requests[-1].get("q"), "Tiên Hiệp")
        self.assertEqual(queue_requests[-1].get("offset"), "0")
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "4/65")
        self.assertFalse(self.page.locator("#queue-filter-clear").is_hidden())
        self.assertTrue(self.page.locator("#queue-pager").is_hidden())
        rendered_names = self.page.locator("#queue-list .queue-name").all_inner_texts()
        self.assertEqual(
            rendered_names,
            ["Tiên Hiệp Tập 1", "Tiên Hiệp Tập 2", "Tiên Hiệp Tập 3", "Tiên Hiệp Tập 4"],
        )

        # 4. Combine with status filter ("error") -> narrows down to 1 matching error job.
        self.page.locator("#queue-filter-status").select_option("error")
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 1")
        self.assertEqual(queue_requests[-1].get("q"), "Tiên Hiệp")
        self.assertEqual(queue_requests[-1].get("status"), "error")
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "1/65")
        self.assertEqual(self.page.locator("#queue-list .queue-item").first.get_attribute("data-job-id"), "th-2")

        # 5. Non-matching search shows the empty-match panel while keeping filter bar visible.
        self.page.locator("#queue-search").fill("khong-ton-tai-xyz")
        self.page.wait_for_selector("#queue-list .queue-no-match")
        self.assertFalse(self.page.locator("#queue-filter-bar").is_hidden())
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "0/65")

        # 6. Clear filters restores full 65-item paginated queue cleanly.
        self.page.locator("#queue-filter-clear").click()
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 50")
        self.assertEqual(self.page.locator("#queue-search").input_value(), "")
        self.assertEqual(self.page.locator("#queue-filter-status").input_value(), "")
        self.assertEqual(self.page.locator("#queue-filter-source").input_value(), "")
        self.assertTrue(self.page.locator("#queue-filter-clear").is_hidden())
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "65")
        self.assertFalse(self.page.locator("#queue-pager").is_hidden())
        self.assertEqual(self.page.locator("#queue-page-label").inner_text().strip(), "Trang 1/2 · 65 job")

        # 7. Status-only filter ("success") updates to exact success count, then clear restores all.
        self.page.locator("#queue-filter-status").select_option("success")
        self.page.wait_for_function(
            f"() => document.querySelectorAll('#queue-list .queue-item').length === {counts['success']}"
        )
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), f"{counts['success']}/65")
        self.page.locator("#queue-filter-clear").click()
        self.page.wait_for_function("() => document.querySelectorAll('#queue-list .queue-item').length === 50")
        self.assertEqual(self.page.locator("#queue-count").inner_text().strip(), "65")

        self._assert_clean_console()

    def test_asr_and_official_tts_settings_hide_saved_keys(self) -> None:
        el_secret = "sk_live_elevenlabs_secret_9876543210abcdef"
        az_secret = "az_speech_secret_key_0123456789fedcba"
        asr_state = {
            "available": False,
            "installed": False,
            "reason": "Chưa cài faster-whisper trong runtime",
            "install_command": "python -m pip install faster-whisper",
        }
        audio_response_bodies: list[str] = []

        def handle_api(route, path, _parsed) -> bool:
            if path == "/api/asr/status" and route.request.method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(asr_state),
                )
                return True
            # Let /api/audio/settings hit the real Flask server so encryption & view logic run end-to-end.
            return False

        self._install_api_router(handle_api)
        self._goto_ready(expected_lang="vi")

        # 1. Open Settings -> verify /api/asr/status renders unavailable, then ready after re-check.
        with self.page.expect_response(lambda r: urlsplit(r.url).path == "/api/asr/status" and r.status == 200):
            self.page.locator("#settings-open-btn").click()
        self.page.wait_for_function(
            "() => document.getElementById('setting-asr-status-pill').textContent.trim() === 'Chưa cài đặt'"
        )
        self.assertEqual(
            self.page.locator("#setting-asr-status-detail").inner_text().strip(),
            "Chưa cài faster-whisper trong runtime",
        )

        asr_state.update(
            {
                "available": True,
                "installed": True,
                "reason": "faster-whisper 1.1.0 ready (CUDA)",
            }
        )
        with self.page.expect_response(lambda r: urlsplit(r.url).path == "/api/asr/status" and r.status == 200):
            self.page.locator("#check-asr-status-btn").click()
        self.page.wait_for_function(
            "() => document.getElementById('setting-asr-status-pill').textContent.trim() === 'Sẵn sàng'"
        )
        self.assertEqual(
            self.page.locator("#setting-asr-status-detail").inner_text().strip(),
            "faster-whisper 1.1.0 ready (CUDA)",
        )

        # 2. Toggle subtitle_source OCR -> ASR -> OCR -> ASR and verify persistence.
        self.assertEqual(self.page.locator("#setting-subtitle-source").input_value(), "ocr")
        for target_source in ("asr", "ocr", "asr"):
            with self.page.expect_response(
                lambda r: urlsplit(r.url).path == "/api/audio/settings"
                and r.request.method == "POST"
                and r.status == 200
            ):
                self.page.locator("#setting-subtitle-source").select_option(target_source)
            self.assertEqual(self.page.locator("#setting-subtitle-source").input_value(), target_source)

        # 3. Save ElevenLabs API key and default voice_id.
        self.assertEqual(self.page.locator("#elevenlabs-key-status").inner_text().strip(), "Chưa cấu hình")
        self.assertTrue(self.page.locator("#elevenlabs-key-clear-btn").is_disabled())
        self.page.locator("#elevenlabs-key-edit-btn").click()
        self.assertFalse(self.page.locator("#elevenlabs-key-editor").is_hidden())
        self.assertEqual(self.page.locator("#setting-elevenlabs-api-key").get_attribute("type"), "password")
        self.page.locator("#setting-elevenlabs-api-key").fill(el_secret)
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "POST"
            and r.status == 200
        ) as el_key_resp:
            self.page.locator("#elevenlabs-key-save-btn").click()
        audio_response_bodies.append(el_key_resp.value.text())

        self.page.wait_for_function("() => document.getElementById('elevenlabs-key-editor').hidden === true")
        self.assertEqual(self.page.locator("#setting-elevenlabs-api-key").input_value(), "")
        self.assertEqual(self.page.locator("#elevenlabs-key-status").inner_text().strip(), "Đã cấu hình")
        self.assertEqual(self.page.locator("#elevenlabs-key-edit-btn").inner_text().strip(), "Cập nhật API key")
        self.assertFalse(self.page.locator("#elevenlabs-key-clear-btn").is_disabled())

        self.page.locator("#setting-elevenlabs-voice-id").fill("JBFqnCBsd6RMkjVDRZzb")
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "POST"
            and r.status == 200
        ) as el_voice_resp:
            self.page.locator("#setting-elevenlabs-voice-id").dispatch_event("change")
        audio_response_bodies.append(el_voice_resp.value.text())

        # 4. Switch official TTS panel to Azure AI Speech and save API key, region & default voice.
        self.page.locator("#setting-tts-provider").select_option("azure_speech")
        self.assertTrue(self.page.locator("#elevenlabs-tts-settings").is_hidden())
        self.assertFalse(self.page.locator("#azure-tts-settings").is_hidden())
        self.assertEqual(self.page.locator("#azure-key-status").inner_text().strip(), "Chưa cấu hình")

        self.page.locator("#azure-key-edit-btn").click()
        self.assertFalse(self.page.locator("#azure-key-editor").is_hidden())
        self.assertEqual(self.page.locator("#setting-azure-api-key").get_attribute("type"), "password")
        self.page.locator("#setting-azure-api-key").fill(az_secret)
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "POST"
            and r.status == 200
        ) as az_key_resp:
            self.page.locator("#azure-key-save-btn").click()
        audio_response_bodies.append(az_key_resp.value.text())

        self.page.wait_for_function("() => document.getElementById('azure-key-editor').hidden === true")
        self.assertEqual(self.page.locator("#setting-azure-api-key").input_value(), "")
        self.assertEqual(self.page.locator("#azure-key-status").inner_text().strip(), "Đã cấu hình")
        self.assertFalse(self.page.locator("#azure-key-clear-btn").is_disabled())

        self.page.locator("#setting-azure-region").fill("southeastasia")
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "POST"
            and r.status == 200
        ) as az_region_resp:
            self.page.locator("#setting-azure-region").dispatch_event("change")
        audio_response_bodies.append(az_region_resp.value.text())

        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "POST"
            and r.status == 200
        ) as az_voice_resp:
            self.page.locator("#setting-azure-voice").select_option("vi-VN-NamMinhNeural")
        audio_response_bodies.append(az_voice_resp.value.text())
        self.assertEqual(self.page.locator("#setting-tts-provider-status").inner_text().strip(), "Đã cấu hình")

        # 5. Close Settings, reload the entire page, reopen Settings, and verify NO plain-text keys leak.
        self.page.locator("#settings-close-btn").click()
        self.page.reload(wait_until="load")
        self.page.wait_for_selector("html[data-app-ready='1']", state="attached")

        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/audio/settings"
            and r.request.method == "GET"
            and r.status == 200
        ) as reload_get_resp:
            self.page.locator("#settings-open-btn").click()
        audio_response_bodies.append(reload_get_resp.value.text())
        self.assertEqual(len(audio_response_bodies), 6)

        self.page.wait_for_function(
            "() => document.getElementById('elevenlabs-key-status').textContent.trim() === 'Đã cấu hình'"
        )
        self.assertEqual(self.page.locator("#setting-subtitle-source").input_value(), "asr")
        self.assertEqual(self.page.locator("#setting-elevenlabs-voice-id").input_value(), "JBFqnCBsd6RMkjVDRZzb")
        self.assertEqual(self.page.locator("#setting-elevenlabs-api-key").input_value(), "")

        # Even opening the key update editor must leave the password input completely blank.
        self.page.locator("#elevenlabs-key-edit-btn").click()
        self.assertEqual(self.page.locator("#setting-elevenlabs-api-key").input_value(), "")
        self.page.locator("#elevenlabs-key-cancel-btn").click()

        self.page.locator("#setting-tts-provider").select_option("azure_speech")
        self.assertEqual(self.page.locator("#azure-key-status").inner_text().strip(), "Đã cấu hình")
        self.assertEqual(self.page.locator("#setting-tts-provider-status").inner_text().strip(), "Đã cấu hình")
        self.assertEqual(self.page.locator("#setting-azure-region").input_value(), "southeastasia")
        self.assertEqual(self.page.locator("#setting-azure-voice").input_value(), "vi-VN-NamMinhNeural")
        self.assertEqual(self.page.locator("#setting-azure-api-key").input_value(), "")
        self.page.locator("#azure-key-edit-btn").click()
        self.assertEqual(self.page.locator("#setting-azure-api-key").input_value(), "")
        self.page.locator("#azure-key-cancel-btn").click()

        dom_snapshot = self.page.evaluate(
            """() => ({
                html: document.documentElement.outerHTML,
                values: Array.from(document.querySelectorAll('input, textarea')).map(el => el.value || ''),
            })"""
        )
        saved_config_text = self.config_path.read_text(encoding="utf-8")
        for secret in (el_secret, az_secret):
            self.assertNotIn(secret, dom_snapshot["html"], "Saved API key leaked into DOM HTML!")
            self.assertFalse(
                any(secret in val for val in dom_snapshot["values"]),
                "Saved API key leaked into an input/textarea value!",
            )
            self.assertFalse(
                any(secret in body for body in audio_response_bodies),
                "Saved API key leaked in /api/audio/settings response!",
            )
            self.assertNotIn(secret, saved_config_text, "Saved API key stored as plain text in config file!")

        self._assert_clean_console()

    def test_auto_edit_official_tts_providers_and_asr_action(self) -> None:
        state = {"elevenlabs_configured": False, "asr_polls": 0}
        submitted_jobs: list[dict] = []
        snapshot = _make_snapshot("job-asr", "Clip ASR & TTS")

        def current_caps() -> dict:
            return _default_capabilities(
                tts_providers=[
                    {
                        "name": "capcut_internal",
                        "label": "CapCut",
                        "official": False,
                        "requires_key": False,
                        "configured": True,
                        "default_voice": "",
                    },
                    {
                        "name": "edge_tts",
                        "label": "Edge TTS",
                        "official": False,
                        "requires_key": False,
                        "configured": True,
                        "default_voice": "",
                    },
                    {
                        "name": "elevenlabs",
                        "label": "ElevenLabs",
                        "official": True,
                        "requires_key": True,
                        "configured": state["elevenlabs_configured"],
                        "default_voice": "JBFqnCBsd6RMkjVDRZzb",
                    },
                    {
                        "name": "azure_speech",
                        "label": "Azure AI Speech",
                        "official": True,
                        "requires_key": True,
                        "configured": True,
                        "default_voice": "vi-VN-NamMinhNeural",
                    },
                ]
            )

        def handle_api(route, path, _parsed) -> bool:
            method = route.request.method
            if path == "/api/editor/capabilities" and method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(current_caps()),
                )
                return True
            if path == "/api/editor/projects/job-asr" and method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "snapshot": snapshot,
                            "options": {
                                "mask_mode": "boxblur",
                                "crop_box": snapshot["manifest"]["crop_box"],
                                "tts_provider": "capcut_internal",
                                "tts_voice": "",
                            },
                            "active_task": None,
                            "last_render": None,
                        }
                    ),
                )
                return True
            if path == "/api/editor/projects/job-asr/srt" and method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "job_id": "job-asr",
                            "cues": [
                                {"index": 1, "start_ms": 0, "end_ms": 2000, "text": "Xin chào", "raw_text": "你好"},
                            ],
                            "has_raw": True,
                            "has_backup": False,
                            "locked": False,
                        }
                    ),
                )
                return True
            if path == "/api/editor/jobs" and method == "POST":
                body = json.loads(route.request.post_data or "{}")
                submitted_jobs.append(body)
                route.fulfill(
                    status=202,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "id": "asr-task-1",
                            "job_id": body.get("job_id", "job-asr"),
                            "action": body.get("action", "asr"),
                            "status": "queued",
                            "phase": "prepare",
                            "percent": 0,
                            "fps": None,
                            "error": "",
                            "warnings": [],
                            "output_url": "",
                            "output_kind": "subtitle",
                            "output_path": "",
                        }
                    ),
                )
                return True
            if path == "/api/editor/jobs/asr-task-1" and method == "GET":
                state["asr_polls"] += 1
                poll_no = state["asr_polls"]
                if poll_no == 1:
                    payload = {
                        "id": "asr-task-1",
                        "job_id": "job-asr",
                        "action": "asr",
                        "status": "running",
                        "phase": "asr_model",
                        "percent": 25,
                        "fps": None,
                        "message": "Đang nạp model Whisper...",
                        "error": "",
                        "warnings": [],
                        "output_url": "",
                        "output_kind": "subtitle",
                        "output_path": "",
                    }
                elif poll_no == 2:
                    payload = {
                        "id": "asr-task-1",
                        "job_id": "job-asr",
                        "action": "asr",
                        "status": "running",
                        "phase": "asr",
                        "percent": 70,
                        "fps": None,
                        "message": "Đang nhận dạng giọng nói: 18 đoạn (70%).",
                        "error": "",
                        "warnings": [],
                        "output_url": "",
                        "output_kind": "subtitle",
                        "output_path": "",
                    }
                else:
                    payload = {
                        "id": "asr-task-1",
                        "job_id": "job-asr",
                        "action": "asr",
                        "status": "success",
                        "phase": "asr_done",
                        "percent": 100,
                        "fps": None,
                        "message": "",
                        "error": "",
                        "warnings": [],
                        "output_kind": "subtitle",
                        "output_path": "D:/projects/job-asr/clip.asr.20261208.srt",
                        "output_url": "/api/editor/jobs/asr-task-1/output?signature=valid-sig",
                        "cues": 18,
                        "language": "zh",
                    }
                route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))
                return True
            return False

        self._install_api_router(handle_api)
        self._goto_ready(expected_lang="vi")

        # Open Auto Edit, receive project, switch inspector to Audio & TTS.
        self.page.locator("#workspace-editor-tab").click()
        self.page.evaluate("(snap) => VietSubWorkbench.projectReceived('editor', snap)", snapshot)
        self.page.wait_for_function(
            "() => !VietSubEditor.state().loading && !document.getElementById('editor-options-fieldset').disabled"
        )
        self.page.locator("#editor-inspector-audio-tab").click()

        # 1. Provider list is populated from capabilities.tts_providers.
        provider_options = self.page.evaluate(
            """() => Array.from(document.getElementById('editor-tts-provider').options).map(o => ({
                value: o.value,
                text: o.textContent.trim(),
            }))"""
        )
        self.assertEqual(
            [opt["value"] for opt in provider_options],
            ["capcut_internal", "edge_tts", "elevenlabs", "azure_speech"],
        )
        self.assertIn("chưa cấu hình", provider_options[2]["text"])
        self.assertIn("chính thức", provider_options[3]["text"])

        # 2. Selecting ElevenLabs reveals voice_id input, prefills default_voice, and gates unconfigured TTS.
        self.page.locator("#editor-tts-provider").select_option("elevenlabs")
        self.assertFalse(self.page.locator("#editor-tts-voice-id-wrap").is_hidden())
        self.assertEqual(self.page.locator("#editor-tts-voice-id").input_value(), "JBFqnCBsd6RMkjVDRZzb")
        self.assertEqual(
            self.page.evaluate("() => VietSubEditor.state().options.tts_voice"),
            "JBFqnCBsd6RMkjVDRZzb",
        )
        self.assertTrue(self.page.locator("#editor-tts-generate-btn").is_disabled())

        # Direct voice_id typing syncs into Auto Edit state.
        self.page.locator("#editor-tts-voice-id").fill("CustomVoiceId99999")
        self.assertEqual(
            self.page.evaluate("() => VietSubEditor.state().options.tts_voice"),
            "CustomVoiceId99999",
        )

        # Once ElevenLabs is configured, capabilities refresh enables TTS generation.
        state["elevenlabs_configured"] = True
        with self.page.expect_response(lambda r: urlsplit(r.url).path == "/api/editor/capabilities" and r.status == 200):
            self.page.evaluate("() => document.dispatchEvent(new CustomEvent('vietsub:audio-settings-updated'))")
        self.page.wait_for_function("() => !document.getElementById('editor-tts-generate-btn').disabled")
        el_label = self.page.locator('#editor-tts-provider option[value="elevenlabs"]').inner_text()
        self.assertIn("chính thức", el_label)

        # 3. Selecting Azure AI Speech hides ElevenLabs voice_id field and prefills Azure default_voice.
        self.page.locator("#editor-tts-provider").select_option("azure_speech")
        self.assertTrue(self.page.locator("#editor-tts-voice-id-wrap").is_hidden())
        self.assertEqual(self.page.locator("#editor-tts-voice").input_value(), "vi-VN-NamMinhNeural")
        self.assertEqual(
            self.page.evaluate("() => VietSubEditor.state().options.tts_voice"),
            "vi-VN-NamMinhNeural",
        )
        self.assertFalse(self.page.locator("#editor-tts-generate-btn").is_disabled())

        # 4. Clicking ASR button sends action="asr", displays live progress, and exposes SRT link only.
        self.assertFalse(self.page.locator("#editor-asr-btn").is_disabled())
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/editor/jobs" and r.request.method == "POST"
        ):
            self.page.locator("#editor-asr-btn").click()

        self.assertEqual(len(submitted_jobs), 1)
        self.assertEqual(submitted_jobs[0]["job_id"], "job-asr")
        self.assertEqual(submitted_jobs[0]["action"], "asr")

        # Observe intermediate ASR progress before completion.
        self.page.wait_for_function(
            "() => document.getElementById('editor-task-stage').textContent.includes('Đang nạp model Whisper')"
        )
        self.assertEqual(self.page.locator("#editor-task-percent").inner_text().strip(), "25%")

        self.page.wait_for_function(
            "() => document.getElementById('editor-task-stage').textContent.includes('18 đoạn (70%)')"
        )
        self.assertEqual(self.page.locator("#editor-task-percent").inner_text().strip(), "70%")

        # Wait for completion and inspect SRT download output vs media elements.
        self.page.wait_for_function(
            "() => document.getElementById('editor-task-stage').textContent.trim() === 'Hoàn tất' && !document.getElementById('editor-output').hidden"
        )
        self.assertEqual(self.page.locator("#editor-task-percent").inner_text().strip(), "100%")
        output_link = self.page.locator("#editor-output-link")
        self.assertFalse(output_link.is_hidden())
        self.assertEqual(output_link.inner_text().strip(), "Tải file SRT ↗")
        self.assertTrue(
            (output_link.get_attribute("href") or "").endswith("/api/editor/jobs/asr-task-1/output?signature=valid-sig")
        )
        output_path_text = self.page.locator("#editor-output-path").inner_text()
        self.assertIn("clip.asr.20261208.srt", output_path_text)
        self.assertIn("18 câu · zh", output_path_text)

        # Subtitle output must NEVER be loaded into <video> or <audio>.
        self.assertTrue(self.page.locator("#editor-output-video").is_hidden())
        self.assertIsNone(self.page.locator("#editor-output-video").get_attribute("src"))
        self.assertTrue(self.page.locator("#editor-output-audio").is_hidden())
        self.assertIsNone(self.page.locator("#editor-output-audio").get_attribute("src"))

        self._assert_clean_console()

    def test_virtualized_srt_editor_large_list_scroll_and_edit_sync(self) -> None:
        total_cues = 800
        cues = [
            {
                "index": i + 1,
                "start_ms": i * 1500,
                "end_ms": i * 1500 + 1200,
                "text": f"Phụ đề dòng thứ {i + 1}",
                "raw_text": f"台词 {i + 1}",
            }
            for i in range(total_cues)
        ]
        snapshot = _make_snapshot("job-srt", "Large Virtualized SRT")
        saved_payloads: list[dict] = []

        def handle_api(route, path, _parsed) -> bool:
            method = route.request.method
            if path == "/api/editor/projects/job-srt" and method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "snapshot": snapshot,
                            "options": {
                                "mask_mode": "boxblur",
                                "crop_box": snapshot["manifest"]["crop_box"],
                            },
                            "active_task": None,
                            "last_render": None,
                        }
                    ),
                )
                return True
            if path == "/api/editor/projects/job-srt/srt" and method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "job_id": "job-srt",
                            "cues": cues,
                            "has_raw": True,
                            "has_backup": False,
                            "locked": False,
                        }
                    ),
                )
                return True
            if path == "/api/editor/projects/job-srt/srt" and method == "PUT":
                payload = json.loads(route.request.post_data or "{}")
                saved_payloads.append(payload)
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps(
                        {
                            "job_id": "job-srt",
                            "cues": payload.get("cues", []),
                            "has_raw": True,
                            "has_backup": True,
                            "locked": False,
                        }
                    ),
                )
                return True
            return False

        self._install_api_router(handle_api)
        self._goto_ready(expected_lang="vi")

        self.page.locator("#workspace-editor-tab").click()
        self.page.evaluate("(snap) => VietSubWorkbench.projectReceived('editor', snap)", snapshot)
        self.page.wait_for_function(
            f"() => !VietSubEditor.state().loading && VietSubEditor.state().srtCount === {total_cues}"
        )

        # 1. Verify virtualization at the top: bounded DOM nodes, large bottom spacer, last cue absent.
        self.assertFalse(self.page.locator("#editor-srt-card").is_hidden())
        self.assertEqual(self.page.locator("#editor-srt-count").inner_text().strip(), f"{total_cues} câu")
        top_metrics = self.page.evaluate(
            """() => {
                const list = document.getElementById('editor-srt-list');
                const rows = Array.from(list.querySelectorAll('.editor-srt-row'));
                return {
                    domRows: rows.length,
                    firstIdx: rows[0]?.dataset.cueIndex ?? null,
                    firstPos: rows[0]?.getAttribute('aria-posinset') ?? null,
                    firstSetSize: rows[0]?.getAttribute('aria-setsize') ?? null,
                    hasLast: Boolean(list.querySelector('.editor-srt-row[data-cue-index="799"]')),
                    spaceAbove: parseFloat(list.style.getPropertyValue('--srt-space-above')) || 0,
                    spaceBelow: parseFloat(list.style.getPropertyValue('--srt-space-below')) || 0,
                };
            }"""
        )
        self.assertGreater(top_metrics["domRows"], 0)
        self.assertLess(top_metrics["domRows"], 80, f"SRT list is not virtualized: {top_metrics}")
        self.assertEqual(top_metrics["firstIdx"], "0")
        self.assertEqual(top_metrics["firstPos"], "1")
        self.assertEqual(top_metrics["firstSetSize"], str(total_cues))
        self.assertFalse(top_metrics["hasLast"])
        self.assertEqual(top_metrics["spaceAbove"], 0)
        self.assertGreater(top_metrics["spaceBelow"], 10000)

        # 2. Scroll to the very bottom of #editor-srt-list and verify virtualized window slides cleanly.
        def scroll_to_bottom() -> None:
            for _ in range(5):
                self.page.evaluate(
                    """() => {
                        const list = document.getElementById('editor-srt-list');
                        list.scrollTop = list.scrollHeight;
                    }"""
                )
                self.page.wait_for_timeout(80)
                if self.page.locator('#editor-srt-list .editor-srt-row[data-cue-index="799"]').count() > 0:
                    break
            self.page.wait_for_selector('#editor-srt-list .editor-srt-row[data-cue-index="799"]', state="attached")

        scroll_to_bottom()
        bottom_metrics = self.page.evaluate(
            """() => {
                const list = document.getElementById('editor-srt-list');
                const rows = Array.from(list.querySelectorAll('.editor-srt-row'));
                const last = list.querySelector('.editor-srt-row[data-cue-index="799"]');
                return {
                    domRows: rows.length,
                    hasFirst: Boolean(list.querySelector('.editor-srt-row[data-cue-index="0"]')),
                    lastPos: last?.getAttribute('aria-posinset') ?? null,
                    lastSetSize: last?.getAttribute('aria-setsize') ?? null,
                    spaceAbove: parseFloat(list.style.getPropertyValue('--srt-space-above')) || 0,
                    spaceBelow: parseFloat(list.style.getPropertyValue('--srt-space-below')) || 0,
                };
            }"""
        )
        self.assertGreater(bottom_metrics["domRows"], 0)
        self.assertLess(bottom_metrics["domRows"], 80, f"Bottom SRT window grew unbounded: {bottom_metrics}")
        self.assertFalse(bottom_metrics["hasFirst"])
        self.assertEqual(bottom_metrics["lastPos"], str(total_cues))
        self.assertEqual(bottom_metrics["lastSetSize"], str(total_cues))
        self.assertGreater(bottom_metrics["spaceAbove"], 10000)
        self.assertEqual(bottom_metrics["spaceBelow"], 0)

        # 3. Edit the last cue (#800, data-cue-index="799") and verify state sync across scroll detach/reattach.
        edited_text = "Dòng cuối 800 đã chỉnh sửa trên trình duyệt thật"
        last_textarea = self.page.locator(
            '#editor-srt-list .editor-srt-row[data-cue-index="799"] textarea[data-srt-field="text"]'
        )
        last_textarea.scroll_into_view_if_needed()
        last_textarea.fill(edited_text)
        self.assertTrue(self.page.evaluate("() => VietSubEditor.state().srtDirty"))
        self.assertFalse(self.page.locator("#editor-srt-save-btn").is_disabled())

        # Scroll back to top (detaching row 799) and return to bottom -> edited text must persist.
        self.page.evaluate("() => { document.getElementById('editor-srt-list').scrollTop = 0; }")
        self.page.wait_for_selector('#editor-srt-list .editor-srt-row[data-cue-index="0"]', state="attached")
        self.assertEqual(self.page.locator('#editor-srt-list .editor-srt-row[data-cue-index="799"]').count(), 0)

        scroll_to_bottom()
        self.assertEqual(
            self.page.locator(
                '#editor-srt-list .editor-srt-row[data-cue-index="799"] textarea[data-srt-field="text"]'
            ).input_value(),
            edited_text,
        )

        # 4. Save SRT and verify PUT payload has all 800 cues with cue #800 synchronized accurately.
        with self.page.expect_response(
            lambda r: urlsplit(r.url).path == "/api/editor/projects/job-srt/srt"
            and r.request.method == "PUT"
            and r.status == 200
        ):
            self.page.locator("#editor-srt-save-btn").click()
        self.page.wait_for_function("() => !VietSubEditor.state().srtDirty")

        self.assertEqual(len(saved_payloads), 1)
        saved_cues = saved_payloads[0]["cues"]
        self.assertEqual(len(saved_cues), total_cues)
        self.assertEqual(saved_cues[0]["text"], "Phụ đề dòng thứ 1")
        self.assertEqual(saved_cues[798]["text"], "Phụ đề dòng thứ 799")
        self.assertEqual(saved_cues[799]["text"], edited_text)

        self._assert_clean_console()

    def test_round2_floating_tooltips_edit_settings_and_sakuga_showcase(self) -> None:
        motion_ctx = self.browser.new_context(
            viewport={"width": 1280, "height": 720},
            reduced_motion="no-preference",
        )
        self.addCleanup(motion_ctx.close)
        page = motion_ctx.new_page()
        page_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )

        self.config_path.write_text(
            json.dumps(
                {
                    "crop_coords": {
                        "crop_x": 0.05,
                        "crop_y": 0.72,
                        "crop_width": 0.9,
                        "crop_height": 0.2,
                    }
                }
            ),
            encoding="utf-8",
        )
        fixtures = _default_api_fixtures()
        fixtures["/api/sources/sessions"] = {
            "browser_connected": True,
            "sites": {
                "bilibili": {"label": "Bilibili", "logged_in": True},
                "douyin": {"label": "Douyin", "logged_in": False},
                "kuaishou": {"label": "Kuaishou", "logged_in": False},
                "xiaohongshu": {"label": "Xiaohongshu", "logged_in": True},
            },
        }

        def route_api(route) -> None:
            path = urlsplit(route.request.url).path
            if path == "/api/events":
                route.fulfill(status=200, content_type="text/event-stream", body=": keep-alive\n\n")
                return
            if path in fixtures and route.request.method == "GET":
                route.fulfill(status=200, content_type="application/json", body=json.dumps(fixtures[path]))
                return
            route.continue_()

        page.route("**/api/**", route_api)
        page.goto(self.base_url, wait_until="load")
        page.wait_for_selector("html[lang='vi'][data-i18n-pending='false'][data-app-ready='1']", state="attached")
        page.wait_for_function("() => document.documentElement.dataset.motion === 'on'")

        # 1. Floating tooltip in Nguồn sidebar must never clip or overflow viewport edges at 1280x720.
        tip_trigger = page.locator("#source-link-panel .help-tip").first
        tip_trigger.hover()
        page.wait_for_selector("#floating-help-tip.is-visible", state="visible")
        tip_box = page.evaluate(
            """() => {
                const tip = document.getElementById('floating-help-tip');
                const sidebar = document.getElementById('sidebar');
                const tr = tip.getBoundingClientRect();
                const sr = sidebar.getBoundingClientRect();
                return {
                    left: tr.left, right: tr.right, top: tr.top, bottom: tr.bottom,
                    width: tr.width, height: tr.height,
                    vw: window.innerWidth, vh: window.innerHeight,
                    text: tip.textContent.trim(),
                    sidebarRight: sr.right,
                    position: getComputedStyle(tip).position,
                };
            }"""
        )
        self.assertEqual(tip_box["position"], "fixed")
        self.assertGreater(len(tip_box["text"]), 10)
        self.assertGreaterEqual(tip_box["left"], 8)
        self.assertLessEqual(tip_box["right"], tip_box["vw"] - 8)
        self.assertGreaterEqual(tip_box["top"], 8)
        self.assertLessEqual(tip_box["bottom"], tip_box["vh"] - 8)
        page.keyboard.press("Escape")

        # 2. Auto Edit: 4 uniform-height inspector tabs with sliding pill + polished empty state CTA.
        page.locator("#workspace-editor-tab").click()
        page.wait_for_selector("#workspace-editor:not([hidden])", state="visible")
        edit_metrics = page.evaluate(
            """() => {
                const tabs = [...document.querySelectorAll('#editor-inspector-tabs .inspector-tab')];
                const heights = tabs.map(el => Math.round(el.getBoundingClientRect().height));
                const placeholder = document.getElementById('editor-video-placeholder');
                const backBtn = document.getElementById('editor-empty-back-btn');
                return {
                    count: tabs.length,
                    minH: Math.min(...heights),
                    maxH: Math.max(...heights),
                    pillReady: document.getElementById('editor-inspector-tabs').dataset.pillReady,
                    emptyVisible: !placeholder.hidden && placeholder.getBoundingClientRect().height > 60,
                    backVisible: backBtn.getBoundingClientRect().height >= 26,
                };
            }"""
        )
        self.assertEqual(edit_metrics["count"], 4)
        self.assertLessEqual(edit_metrics["maxH"] - edit_metrics["minH"], 1, f"Uneven inspector tabs: {edit_metrics}")
        self.assertEqual(edit_metrics["pillReady"], "1")
        self.assertTrue(edit_metrics["emptyVisible"])
        self.assertTrue(edit_metrics["backVisible"])
        page.locator("#editor-empty-back-btn").click()
        page.wait_for_selector("#workbench:not([hidden])", state="visible")

        # 3. Settings modal: widened drawer, segmented pill, 4 crop badges + collapsed JSON, 2x2 sessions, VFX showcase.
        page.locator("#settings-open-btn").click()
        page.wait_for_selector("#settings-drawer:not([hidden])", state="visible")
        page.wait_for_selector("#source-sessions .source-session-row", state="attached")
        settings_metrics = page.evaluate(
            """() => {
                const drawer = document.getElementById('settings-drawer');
                const tabs = document.getElementById('settings-tabs');
                const cropAdv = document.getElementById('setting-crop-advanced');
                const sessions = [...document.querySelectorAll('#source-sessions .source-session-row')];
                const cols = new Set(sessions.map(el => Math.round(el.getBoundingClientRect().left)));
                const tiers = [...document.querySelectorAll('#vfx-intensity-cards .vfx-tier-card')];
                return {
                    drawerWidth: Math.round(drawer.getBoundingClientRect().width),
                    tabsPillReady: tabs.dataset.pillReady,
                    cropOpen: cropAdv.open,
                    cropBadges: ['x', 'y', 'w', 'h'].map(k => document.getElementById(`setting-crop-badge-${k}`).textContent),
                    sessionCount: sessions.length,
                    sessionCols: cols.size,
                    tierCount: tiers.length,
                };
            }"""
        )
        self.assertGreaterEqual(settings_metrics["drawerWidth"], 640)
        self.assertEqual(settings_metrics["tabsPillReady"], "1")
        self.assertFalse(settings_metrics["cropOpen"], "Raw JSON crop field should start collapsed")
        self.assertEqual(settings_metrics["cropBadges"], ["5%", "72%", "90%", "20%"])
        self.assertEqual(settings_metrics["sessionCount"], 4)
        self.assertEqual(settings_metrics["sessionCols"], 2, "Source sessions must render as a 2x2 grid")
        self.assertEqual(settings_metrics["tierCount"], 3)

        # 4. Clicking 'Thử hiệu ứng' (Showcase) activates Sakuga VFX canvas above modal (z-index 9999) and settles to idle.
        page.locator("#vfx-showcase-btn").click()
        vfx_live = page.evaluate(
            """() => {
                const canvas = document.querySelector('canvas.sakuga-fx');
                return {
                    pending: window.VietSubVFX.pending,
                    exists: Boolean(canvas),
                    hidden: canvas ? canvas.hidden : true,
                    zIndex: canvas ? Number(getComputedStyle(canvas).zIndex) : 0,
                    drawerZ: Number(getComputedStyle(document.getElementById('settings-drawer')).zIndex),
                    width: canvas ? canvas.width : 0,
                };
            }"""
        )
        self.assertTrue(vfx_live["exists"])
        self.assertFalse(vfx_live["hidden"])
        self.assertGreater(vfx_live["pending"], 5)
        self.assertGreater(vfx_live["zIndex"], vfx_live["drawerZ"])
        self.assertGreater(vfx_live["width"], 0)
        page.wait_for_function("() => window.VietSubVFX.pending === 0", timeout=5000)
        self.assertTrue(page.evaluate("() => document.querySelector('canvas.sakuga-fx').hidden"))

        self.assertEqual(page_errors, [], f"Unexpected pageerror(s): {page_errors}")
        self.assertEqual(console_errors, [], f"Unexpected console.error(s): {console_errors}")

    def _assert_pill_aligned(self, page, pill_sel: str, tab_sel: str, label: str) -> None:
        metrics = page.evaluate(
            """([pillSel, tabSel]) => {
                const pill = document.querySelector(pillSel);
                const tab = document.querySelector(tabSel);
                if (!pill || !tab) return {missing: true};
                const pr = pill.getBoundingClientRect();
                const tr = tab.getBoundingClientRect();
                return {
                    missing: false,
                    dx: Math.abs(pr.left - tr.left),
                    dy: Math.abs(pr.top - tr.top),
                    dw: Math.abs(pr.width - tr.width),
                    dh: Math.abs(pr.height - tr.height),
                    overflowX: document.documentElement.scrollWidth - window.innerWidth,
                    pr: {l: pr.left, t: pr.top, w: pr.width, h: pr.height},
                    tr: {l: tr.left, t: tr.top, w: tr.width, h: tr.height},
                };
            }""",
            [pill_sel, tab_sel],
        )
        self.assertFalse(metrics.get("missing"), f"[{label}] Missing pill/tab: {pill_sel} / {tab_sel}")
        for axis in ("dx", "dy", "dw", "dh"):
            self.assertLessEqual(
                metrics[axis],
                2.0,
                f"[{label}] Pill drift {axis}={metrics[axis]:.2f}px > 2px (pill={metrics['pr']}, tab={metrics['tr']})",
            )
        self.assertLessEqual(metrics["overflowX"], 1, f"[{label}] Unexpected horizontal overflow: {metrics['overflowX']}px")

    def test_round3_transition_audit_pills_and_alignment(self) -> None:
        motion_ctx = self.browser.new_context(
            viewport={"width": 1280, "height": 720},
            reduced_motion="no-preference",
        )
        self.addCleanup(motion_ctx.close)
        page = motion_ctx.new_page()
        page_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )

        fixtures = _default_api_fixtures()

        def route_api(route) -> None:
            path = urlsplit(route.request.url).path
            if path == "/api/events":
                route.fulfill(status=200, content_type="text/event-stream", body=": keep-alive\n\n")
                return
            if path in fixtures and route.request.method == "GET":
                route.fulfill(status=200, content_type="application/json", body=json.dumps(fixtures[path]))
                return
            route.continue_()

        page.route("**/api/**", route_api)
        page.goto(self.base_url, wait_until="load")
        page.wait_for_selector("html[lang='vi'][data-i18n-pending='false'][data-app-ready='1']", state="attached")
        page.wait_for_function("() => document.documentElement.dataset.motion === 'on'")
        page.wait_for_timeout(350)

        # 1. VietSub: source sub-tabs + rail expand/collapse ("Thu gọn") + dock collapse/expand.
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-vietsub-tab", "vietsub-init-rail")
        self._assert_pill_aligned(page, "#source-tab-pill", "#source-link-tab", "vietsub-init-source")
        page.locator("#source-local-tab").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#source-tab-pill", "#source-local-tab", "vietsub-local-source")
        page.locator("#rail-toggle-btn").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-vietsub-tab", "vietsub-rail-expanded")
        self._assert_pill_aligned(page, "#source-tab-pill", "#source-local-tab", "vietsub-rail-expanded-source")
        page.locator("#rail-toggle-btn").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-vietsub-tab", "vietsub-rail-collapsed")
        self._assert_pill_aligned(page, "#source-tab-pill", "#source-local-tab", "vietsub-rail-collapsed-source")
        page.locator("#console-toggle-btn").click()
        page.wait_for_timeout(340)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-vietsub-tab", "vietsub-dock-collapsed")
        page.locator("#console-toggle-btn").click()
        page.wait_for_timeout(340)

        # 2. Edit (Auto Edit): all 4 inspector tabs + rail expand/collapse while on non-first tab.
        page.locator("#workspace-editor-tab").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-editor-tab", "editor-init-rail")
        for tab_name in ("audio", "subtitle", "export", "frame", "export"):
            page.locator(f"#editor-inspector-{tab_name}-tab").click()
            page.wait_for_timeout(380)
            self._assert_pill_aligned(page, "#editor-inspector-pill", f"#editor-inspector-{tab_name}-tab", f"editor-tab-{tab_name}")
        for state_label in ("editor-rail-expanded", "editor-rail-collapsed"):
            page.locator("#rail-toggle-btn").click()
            page.wait_for_timeout(380)
            self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-editor-tab", f"{state_label}-rail")
            self._assert_pill_aligned(page, "#editor-inspector-pill", "#editor-inspector-export-tab", f"{state_label}-insp")

        # 3. Uploader (Đăng): both inspector tabs + rail toggle.
        page.locator("#workspace-uploader-tab").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-uploader-tab", "uploader-init-rail")
        page.locator("#uploader-inspector-publish-tab").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#uploader-inspector-pill", "#uploader-inspector-publish-tab", "uploader-publish")
        page.locator("#rail-toggle-btn").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#uploader-inspector-pill", "#uploader-inspector-publish-tab", "uploader-rail-exp")
        page.locator("#rail-toggle-btn").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#uploader-inspector-pill", "#uploader-inspector-publish-tab", "uploader-rail-col")

        # 4. Settings modal: all 3 tabs pill alignment.
        page.locator("#settings-open-btn").click()
        page.wait_for_timeout(340)
        for stab in ("general", "translation", "presets", "general"):
            page.locator(f"#settings-{stab}-tab").click()
            page.wait_for_timeout(360)
            self._assert_pill_aligned(page, "#settings-tab-pill", f"#settings-{stab}-tab", f"settings-tab-{stab}")
        page.locator("#settings-close-btn").click()
        page.wait_for_timeout(240)

        # 5. Resize 1280x720 -> 1920x1080 on Edit/Export: uniform select widths, balanced empty stage, pill lock.
        page.locator("#workspace-editor-tab").click()
        page.wait_for_timeout(360)
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.wait_for_timeout(420)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-editor-tab", "1920-rail")
        self._assert_pill_aligned(page, "#editor-inspector-pill", "#editor-inspector-export-tab", "1920-insp")
        wide_check = page.evaluate(
            """() => {
                const h = document.getElementById('editor-output-height').getBoundingClientRect();
                const e = document.getElementById('editor-encoder').getBoundingClientRect();
                const col = document.querySelector('.editor-preview-column').getBoundingClientRect();
                const card = document.querySelector('.editor-preview-column > .handoff-preview').getBoundingClientRect();
                return {
                    selectWidthDiff: Math.abs(h.width - e.width),
                    heightW: h.width,
                    encoderW: e.width,
                    cardFillRatio: card.height / Math.max(1, col.height),
                };
            }"""
        )
        self.assertLessEqual(wide_check["selectWidthDiff"], 1.0, f"Output height & encoder widths differ: {wide_check}")
        self.assertGreaterEqual(wide_check["cardFillRatio"], 0.92, f"Empty stage left dark void on 1920x1080: {wide_check}")

        # Toggle rail at 1920x1080 and resize back to 1280x720.
        page.locator("#rail-toggle-btn").click()
        page.wait_for_timeout(380)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-editor-tab", "1920-rail-expanded")
        self._assert_pill_aligned(page, "#editor-inspector-pill", "#editor-inspector-export-tab", "1920-rail-expanded-insp")
        page.locator("#rail-toggle-btn").click()
        page.set_viewport_size({"width": 1280, "height": 720})
        page.wait_for_timeout(420)
        self._assert_pill_aligned(page, "#workspace-rail-pill", "#workspace-editor-tab", "back-1280-rail")
        self._assert_pill_aligned(page, "#editor-inspector-pill", "#editor-inspector-export-tab", "back-1280-insp")

        self.assertEqual(page_errors, [], f"Unexpected pageerror(s): {page_errors}")
        self.assertEqual(console_errors, [], f"Unexpected console.error(s): {console_errors}")


if __name__ == "__main__":
    unittest.main()
