"""CLI automation tests for automate.py: legacy compatibility plus v3 queue, progress, ASR, TTS, plugins, MCP, health."""
import http.server
import io
import json
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401

import app
import automate
from vietsub.core import jobstore

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PLUGIN_DIR = ROOT / "docs" / "examples" / "plugins" / "sample_echo_translator"


def _run_cli(argv):
    stdout = io.StringIO()
    stderr = io.StringIO()
    with patch.object(automate, "configure_console_encoding"), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
        code = automate.main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class LegacyAndRunCliTests(unittest.TestCase):
    def test_legacy_url_flag_remains_backward_compatible(self):
        result = {
            "status": "success",
            "error": "",
            "result": {"video": "v.mp4", "raw_srt": "v.raw.srt", "translated_srt": "v.vi.srt"},
        }
        with (
            patch.object(sys, "argv", ["automate.py", "--url", "https://www.douyin.com/video/42", "-l", "ja", "-n", "ep1"]),
            patch.object(automate, "acquire_instance_lock", return_value=True),
            patch.object(automate, "run_single_workflow", return_value=result) as runner,
            patch.object(automate, "shutdown_automation_browser") as close_browser,
            patch.object(automate, "release_instance_lock") as unlock,
            patch.object(automate, "configure_console_encoding"),
            patch("sys.stdout", io.StringIO()) as out,
        ):
            code = automate.main()
        self.assertEqual(code, 0)
        runner.assert_called_once_with("https://www.douyin.com/video/42", "ja", "ep1")
        close_browser.assert_called_once()
        unlock.assert_called_once()
        self.assertIn("Video gốc: v.mp4", out.getvalue())

    def test_run_subcommand_supports_json_output_and_error_exit(self):
        with (
            patch.object(automate, "acquire_instance_lock", return_value=True),
            patch.object(automate, "run_single_workflow", return_value={"status": "error", "error": "boom", "result": {}}),
            patch.object(automate, "shutdown_automation_browser"),
            patch.object(automate, "release_instance_lock"),
        ):
            code, stdout, _ = _run_cli(["run", "--url", "https://www.douyin.com/video/9", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stdout)["error"], "boom")


class QueueAndProgressCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="automate-queue-")
        self.addCleanup(temp.cleanup)
        self.db_path = Path(temp.name) / "jobs.sqlite3"
        with jobstore.JobStore(self.db_path) as store:
            store.save_job("vietsub", "j1", "queued", {
                "id": "j1", "source_url": "https://www.douyin.com/video/100", "video_id": "100",
                "project_name": "Tiên Hiệp Tập 1", "source_type": "douyin", "status": "queued", "step": "resolve",
            })
            store.save_job("vietsub", "j2", "error", {
                "id": "j2", "source_url": "https://www.youtube.com/watch?v=xyz", "video_id": "xyz",
                "project_name": "Hướng Dẫn Python", "source_type": "youtube", "status": "error", "error": "timeout",
            })
            store.record_step("vietsub", "j2", "translate", "error", percent=60.0, detail="HTTP 503")
            store.save_job("editor", "e1", "success", {
                "id": "e1", "job_id": "j1", "action": "render", "status": "success", "phase": "done",
                "percent": 100, "output_path": r"C:\private\out.mp4",
            })

    def test_queue_list_filter_summary_show_and_progress(self):
        code, stdout, _ = _run_cli(["queue", "list", "--db", str(self.db_path), "-q", "tien hiep", "--status", "queued", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(stdout)
        self.assertEqual([item["id"] for item in data["jobs"]], ["j1"])

        code, stdout, _ = _run_cli(["queue", "summary", "--db", str(self.db_path), "--json"])
        self.assertEqual(code, 0)
        summary = json.loads(stdout)
        self.assertEqual(summary["totals"]["vietsub"], 2)
        self.assertEqual(summary["totals"]["editor"], 1)

        code, stdout, _ = _run_cli(["queue", "show", "j2", "--db", str(self.db_path), "--json"])
        self.assertEqual(code, 0)
        detail = json.loads(stdout)
        self.assertEqual(detail["steps"][0]["name"], "translate")

        # Editor list does not leak private output_path.
        code, stdout, _ = _run_cli(["queue", "list", "--kind", "editor", "--db", str(self.db_path), "--json"])
        self.assertEqual(code, 0)
        self.assertNotIn("out.mp4", stdout)

        code, stdout, _ = _run_cli(["progress", "--db", str(self.db_path), "--json"])
        self.assertEqual(code, 0)
        prog = json.loads(stdout)
        self.assertIn("recent_jobs", prog)
        self.assertEqual(prog["queue_counts"]["vietsub"]["error"], 1)

        code, stdout, _ = _run_cli(["progress", "--job-id", "j2", "--db", str(self.db_path), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["job"]["id"], "j2")

    def test_queue_mutations_add_retry_delete_and_start(self):
        fake_job = {"id": "added-1", "source_type": "douyin", "status": "queued"}
        with (
            patch.object(automate, "acquire_instance_lock", return_value=True),
            patch.object(automate, "shutdown_automation_browser"),
            patch.object(automate, "release_instance_lock"),
            patch.object(app, "initialize_queue_state"),
            patch.object(app, "enqueue_workflow", return_value=fake_job) as enqueue,
            patch.object(app, "retry_queue_job", return_value={"id": "j2", "status": "queued"}) as retry,
            patch.object(app, "bulk_delete_jobs", return_value={"deleted_ids": ["j2"], "freed_bytes": 0, "failures": []}) as delete,
            patch.object(app, "start_workflow_queue", return_value=None) as start_q,
            patch.object(app, "queue_snapshot", return_value=[fake_job]),
        ):
            code, stdout, _ = _run_cli(["queue", "add", "--url", "https://www.douyin.com/video/1", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout)["job"]["id"], "added-1")
            enqueue.assert_called_once()

            code, stdout, _ = _run_cli(["queue", "retry", "j2", "--json"])
            self.assertEqual(code, 0)
            retry.assert_called_once_with("j2")

            code, stdout, _ = _run_cli(["queue", "delete", "j2", "--dry-run", "--json"])
            self.assertEqual(code, 0)
            delete.assert_called_once_with(["j2"], delete_files=False, keep_srt=True, dry_run=True)

            code, stdout, _ = _run_cli(["queue", "start", "--json"])
            self.assertEqual(code, 0)
            start_q.assert_called_once()


class AsrTtsPluginAndMcpCliTests(unittest.TestCase):
    def test_asr_status_and_transcribe_cli(self):
        fake_engine = MagicMock()
        fake_engine.availability.return_value = {"available": True, "runtime": "python"}
        with patch.object(automate.asr_registry, "create", return_value=fake_engine):
            code, stdout, _ = _run_cli(["asr", "status", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(stdout)["availability"]["available"])

        with patch.object(
            automate.asr_service,
            "transcribe_media",
            return_value={"path": "out.srt", "cues": 12, "language": "zh", "elapsed": 1.2},
        ) as transcribe:
            code, stdout, _ = _run_cli([
                "asr", "transcribe", "-i", "in.mp4", "-o", "out.srt",
                "--model", "base", "--language", "zh", "--no-vad", "--json",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["cues"], 12)
        kwargs = transcribe.call_args.kwargs
        self.assertEqual(kwargs["settings"].model, "base")
        self.assertFalse(kwargs["settings"].vad_filter)

    def test_tts_providers_voices_and_synthesize_cli(self):
        code, stdout, _ = _run_cli(["tts", "providers", "--json"])
        self.assertEqual(code, 0)
        names = [item["name"] for item in json.loads(stdout)["providers"]]
        self.assertIn("elevenlabs", names)
        self.assertIn("azure_speech", names)

        fake_service = MagicMock()
        fake_service.voices.return_value = [{"id": "vi-VN-HoaiMyNeural", "name": "HoaiMy", "language": "vi-VN"}]
        fake_service.synthesize.return_value = {"path": "out.wav", "provider": "edge_tts"}
        fake_service.synthesize_srt.return_value = {"path": "track.wav", "provider": "edge_tts", "cues": []}
        with patch.object(automate.tts_providers, "service", return_value=fake_service):
            code, stdout, _ = _run_cli(["tts", "voices", "--provider", "edge_tts", "--language", "vi", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(len(json.loads(stdout)["voices"]), 1)

            code, stdout, _ = _run_cli([
                "tts", "synthesize", "--text", "Xin chào", "-o", "out.wav",
                "--provider", "edge_tts", "--voice", "vi-VN-HoaiMyNeural", "--json",
            ])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout)["path"], "out.wav")

            code, stdout, _ = _run_cli([
                "tts", "synthesize", "--srt", "in.srt", "-o", "track.wav",
                "--provider", "edge_tts", "--voice", "vi-VN-HoaiMyNeural", "--json",
            ])
            self.assertEqual(code, 0)
            fake_service.synthesize_srt.assert_called_once()

    def test_plugins_health_and_mcp_cli(self):
        code, stdout, _ = _run_cli(["plugins", "inspect", str(SAMPLE_PLUGIN_DIR), "--load", "--json"])
        self.assertEqual(code, 0)
        inspected = json.loads(stdout)
        self.assertTrue(inspected["loaded"])
        self.assertEqual(inspected["providers"][0]["id"], "sample_echo")

        code, stdout, _ = _run_cli(["plugins", "list", "--dir", str(SAMPLE_PLUGIN_DIR.parent), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["plugins"][0]["manifest"]["id"], "sample_echo_translator")

        code, stdout, _ = _run_cli(["plugins", "providers", "--kind", "translation", "--json"])
        self.assertEqual(code, 0)
        self.assertIn("deepseek", [item["id"] for item in json.loads(stdout)["providers"]["translation"]])

        code, stdout, _ = _run_cli(["health", "--json"])
        self.assertEqual(code, 0)
        self.assertIn("checks", json.loads(stdout))

        with patch.object(automate.mcp_cli, "main", return_value=0) as mcp_main:
            code, _, _ = _run_cli(["mcp", "--transport", "stdio"])
        self.assertEqual(code, 0)
        mcp_main.assert_called_once_with(["--transport", "stdio"])

    def test_progress_api_url_honors_job_id_and_kind(self):
        requests_seen = []

        class StubApiHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _reply(self, status, data):
                body = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                requests_seen.append(self.path)
                if self.path == "/api/projects/j1":
                    self._reply(200, {"job_id": "j1", "ready": True, "manifest": {"status": "success"}})
                elif self.path.startswith("/api/editor/history"):
                    self._reply(200, {"available": True, "total": 1, "tasks": [{"id": "e1", "status": "success", "phase": "done"}]})
                elif self.path.startswith("/api/progress"):
                    self._reply(200, {"status": "running", "step": "translate", "logs": []})
                else:
                    self._reply(404, {"error": "not found"})

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StubApiHandler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{httpd.server_port}"
            code, stdout, _ = _run_cli(["progress", "--api-url", base, "--api-token", "tok-123", "--job-id", "j1", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout)["job_id"], "j1")

            code, stdout, _ = _run_cli([
                "progress", "--api-url", base, "--api-token", "tok-123", "--job-id", "e1", "--kind", "editor", "--json"
            ])
            self.assertEqual(code, 0)
            payload = json.loads(stdout)
            self.assertEqual(payload["kind"], "editor")
            self.assertEqual(payload["job"]["id"], "e1")

            # Without --job-id, --kind editor fetches recent editor tasks.
            code, stdout, _ = _run_cli([
                "progress", "--api-url", base, "--api-token", "tok-123", "--kind", "editor", "--json"
            ])
            self.assertEqual(code, 0)
            prog = json.loads(stdout)
            self.assertEqual(prog["status"], "running")
            self.assertEqual([item["id"] for item in prog["recent_jobs"]], ["e1"])
            self.assertTrue(any(p.startswith("/api/editor/history?offset=0&limit=5") for p in requests_seen))

            # Human-readable output for /api/projects/<id> does not crash.
            code, stdout, _ = _run_cli(["progress", "--api-url", base, "--api-token", "tok-123", "--job-id", "j1"])
            self.assertEqual(code, 0)
            self.assertIn("Job j1 (vietsub): success", stdout)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_plugins_providers_loads_from_config_dir_and_unloads_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp)
            plugins_dir = cfg_dir / "plugins"
            plugins_dir.mkdir()
            shutil.copytree(SAMPLE_PLUGIN_DIR, plugins_dir / "sample_echo_translator")

            with patch.object(app, "CONFIG_DIR", str(cfg_dir)):
                code, stdout, stderr = _run_cli(["plugins", "providers", "--kind", "translation", "--json"])
            self.assertEqual(code, 0, stderr)
            data = json.loads(stdout)
            ids = [item["id"] for item in data["providers"]["translation"]]
            self.assertIn("sample_echo", ids)
            self.assertIn("deepseek", ids)
            self.assertEqual([p["id"] for p in data["plugins"]], ["sample_echo_translator"])
            # Provider must be unloaded cleanly after command completes.
            self.assertFalse(app.PROVIDERS.has("translation", "sample_echo"))

        # Explicit --dir flag also works symmetrically with `plugins list --dir`.
        code, stdout, _ = _run_cli([
            "plugins", "providers", "--dir", str(SAMPLE_PLUGIN_DIR.parent), "--kind", "translation", "--json"
        ])
        self.assertEqual(code, 0)
        self.assertIn("sample_echo", [item["id"] for item in json.loads(stdout)["providers"]["translation"]])
        self.assertFalse(app.PROVIDERS.has("translation", "sample_echo"))

    def test_json_errors_emit_clean_json_and_strip_keyerror_quotes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "jobs.sqlite3"
            with jobstore.JobStore(db_path):
                pass
            code, stdout, stderr = _run_cli(["queue", "show", "missing-id", "--db", str(db_path), "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(stderr, "")
            err_json = json.loads(stdout)
            self.assertFalse(err_json["ok"])
            self.assertEqual(err_json["error"], "Job 'missing-id' (vietsub) not found.")

            # Non-JSON mode also strips outer KeyError repr quotes.
            code, stdout, stderr = _run_cli(["queue", "show", "missing-id", "--db", str(db_path)])
            self.assertEqual(code, 1)
            self.assertEqual(stdout, "")
            self.assertEqual(stderr.strip(), "Lỗi: Job 'missing-id' (vietsub) not found.")

            # PluginError with --json also emits structured error JSON.
            code, stdout, stderr = _run_cli(["plugins", "inspect", str(Path(tmp) / "nope"), "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(stderr, "")
            err_json = json.loads(stdout)
            self.assertFalse(err_json["ok"])
            self.assertIn("Missing plugin manifest", err_json["error"])

    def test_tts_providers_requires_azure_region_and_plugin_json_suppresses_teardown_stdout(self):
        cfg_no_region = {"tts_api_keys_protected": {"azure_speech": "enc:secret1234567890"}}
        with (
            patch.object(app, "load_app_config", return_value=cfg_no_region),
            patch.object(app, "unprotect_config_secret", return_value="secret1234567890"),
        ):
            code, stdout, _ = _run_cli(["tts", "providers", "--json"])
            self.assertEqual(code, 0)
            items = {item["name"]: item for item in json.loads(stdout)["providers"]}
            self.assertFalse(items["azure_speech"]["configured"])
            code_v, stdout_v, _ = _run_cli(["tts", "voices", "--provider", "azure_speech", "--json"])
            self.assertEqual(code_v, 1)
            self.assertIn("region", json.loads(stdout_v)["error"].lower())

        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "noisy"
            pdir.mkdir()
            (pdir / "vietsub-plugin.json").write_text(json.dumps({
                "id": "noisy_cli_plugin",
                "name": "Noisy",
                "version": "1.0.0",
                "api_version": 1,
                "entry_point": "plugin:register",
                "provider_kinds": ["source"],
                "permissions": [],
            }), encoding="utf-8")
            (pdir / "plugin.py").write_text(
                "from vietsub.core.providers import ProviderSpec\n"
                "class S:\n"
                "    spec = ProviderSpec(kind='source', id='noisy_cli_src', label='Noisy')\n"
                "def register(ctx):\n"
                "    print('NOISE_REGISTER')\n"
                "    ctx.register_provider(S())\n"
                "    ctx.on_unload(lambda: print('NOISE_UNLOAD'))\n",
                encoding="utf-8",
            )
            code_p, stdout_p, stderr_p = _run_cli(["plugins", "providers", "--dir", tmp, "--json"])
            self.assertEqual(code_p, 0, stderr_p)
            self.assertIn("noisy_cli_src", [item["id"] for item in json.loads(stdout_p)["providers"]["source"]])
            self.assertIn("NOISE_UNLOAD", stderr_p)

            code_i, stdout_i, stderr_i = _run_cli(["plugins", "inspect", str(pdir), "--load", "--json"])
            self.assertEqual(code_i, 0, stderr_i)
            self.assertTrue(json.loads(stdout_i)["loaded"])
            self.assertIn("NOISE_REGISTER", stderr_i)
            self.assertIn("NOISE_UNLOAD", stderr_i)


if __name__ == "__main__":
    unittest.main()
