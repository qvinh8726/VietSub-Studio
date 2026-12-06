"""The diagnostics bundle: built from an allow-list, redacted, and never a place where secrets end up."""
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.core import redaction
from vietsub.services import diagnostics

SECRET_KEY = "sk-live-0123456789abcdefghijklmnop"
COOKIE = "sessionid=abcdef0123456789abcdef; ttwid=zzzzzzzzzzzzzzzz"


class SummaryTests(unittest.TestCase):
    def test_only_allow_listed_settings_are_copied(self):
        config = {"translation_provider": "deepseek", "translation_api_model": "deepseek-chat", "ocr_lang": "ch",
                  "notebook_url": "https://notebooklm.google.com/notebook/private-id", "output_dir": "C:/Users/vinh/Videos",
                  "translation_api_base_url": "https://llm.internal.example/v1", "cookies_file": "",
                  "translation_api_keys_protected": {"deepseek|api.deepseek.com": "dpapi:AAAA"},
                  "source_cookies_protected": {"douyin": "dpapi:BBBB"}, "some_future_secret": SECRET_KEY}
        summary = diagnostics.summarize_settings(config)
        self.assertEqual(summary["translation_provider"], "deepseek")
        self.assertEqual((summary["notebook_url"], summary["output_dir"], summary["translation_api_base_url"], summary["cookies_file"]),
                         ("set", "set", "set", "not set"))
        self.assertEqual(summary["source_cookies_protected"], ["douyin"])
        text = json.dumps(summary)
        for leaked in ("private-id", "vinh", "internal.example", "dpapi:", SECRET_KEY, "some_future_secret"):
            self.assertNotIn(leaked, text)

    def test_the_log_tail_starts_at_a_line_boundary(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "app.log"
            self.assertEqual(diagnostics.read_log_tail(path), "")
            path.write_bytes("".join(f"dòng {number:04d}\n" for number in range(1000)).encode("utf-8"))
            tail = diagnostics.read_log_tail(path, max_bytes=100)
            self.assertTrue(tail.startswith("dòng 0"))
            self.assertTrue(tail.endswith("dòng 0999\n"))
            self.assertLessEqual(len(tail.encode("utf-8")), 100)
            self.assertEqual(len(diagnostics.read_log_tail(path).splitlines()), 1000)


class ExportRouteTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-diagnostics-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.log = self.root / "vietsub-studio.log"
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_DIR", str(self.root)))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(self.root / "app_config.json")))
        self.enterContext(patch.object(app, "LOG_PATH", str(self.log)))
        self.enterContext(patch.object(app, "log_to_app"))
        self.popen = self.enterContext(patch.object(app.subprocess, "Popen"))
        self.client = app.app.test_client()

    def export(self, body=None):
        return self.client.post("/api/diagnostics/export", json={} if body is None else body)

    def read(self, path):
        with zipfile.ZipFile(path) as archive:
            return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}

    def test_the_bundle_has_versions_settings_and_a_redacted_log_but_no_secrets(self):
        home = os.path.expanduser("~")
        (self.root / "app_config.json").write_text(json.dumps({
            "translation_provider": "deepseek", "notebook_url": "https://notebooklm.google.com/notebook/private-id",
            "translation_api_keys_protected": {"deepseek|api.deepseek.com": "dpapi:" + "A" * 40}}), encoding="utf-8")
        redaction.register_secret(SECRET_KEY)
        self.log.write_text(f"[INFO] gọi API với Authorization: Bearer {SECRET_KEY}\n[INFO] Cookie: {COOKIE}\n"
                            f"[INFO] lưu vào {os.path.join(home, 'Videos', 'clip.mp4')}\n[INFO] xong video Tập 12\n", encoding="utf-8")
        response = self.export()
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        answer = response.get_json()
        target = Path(answer["path"])
        self.assertEqual((target.parent, answer["revealed"], answer["bytes"]), (self.root / "diagnostics", False, target.stat().st_size))
        self.assertRegex(target.name, r"^vietsub-diagnostics-\d{8}-\d{6}\.zip$")
        files = self.read(target)
        self.assertEqual(sorted(files), ["README.txt", "editor-history.json", "log.txt", "summary.json"])
        summary = json.loads(files["summary.json"])
        self.assertEqual((summary["app_version"], summary["settings"]["translation_provider"], summary["settings"]["notebook_url"]),
                         (app.APP_VERSION, "deepseek", "set"))
        self.assertIn("health", summary)
        everything = "\n".join(files.values())
        for leaked in (SECRET_KEY, "abcdef0123456789abcdef", "private-id", "dpapi:AAAA", home):
            self.assertNotIn(leaked, everything)
        self.assertIn("xong video Tập 12", files["log.txt"])
        self.assertIn("<USER_HOME>", files["log.txt"])
        self.popen.assert_not_called()

    def test_reveal_opens_explorer_on_windows_and_old_bundles_are_pruned(self):
        folder = self.root / "diagnostics"
        folder.mkdir()
        for index in range(7):
            old = folder / f"vietsub-diagnostics-2020010{index}-000000.zip"
            old.write_bytes(b"old")
            os.utime(old, (1_600_000_000 + index, 1_600_000_000 + index))
        (folder / "ghi-chu-cua-toi.txt").write_text("giữ nguyên", encoding="utf-8")
        answer = self.export({"reveal": True}).get_json()
        self.assertEqual(answer["revealed"], os.name == "nt")
        if os.name == "nt":
            self.assertEqual(self.popen.call_args.args[0][1], f"/select,{answer['path']}")
        names = sorted(path.name for path in folder.iterdir())
        self.assertEqual(len([name for name in names if name.endswith(".zip")]), diagnostics.KEEP_BUNDLES)
        self.assertIn(Path(answer["path"]).name, names)
        self.assertIn("ghi-chu-cua-toi.txt", names)
        self.assertNotIn("vietsub-diagnostics-20200100-000000.zip", names)

    def test_malformed_requests_are_refused(self):
        for body in ({"reveal": "yes"}, {"path": "C:/x.zip"}, []):
            with self.subTest(body=body):
                self.assertEqual(self.export(body).status_code, 400)
        self.assertFalse((self.root / "diagnostics").exists())

    def test_the_stamp_cannot_escape_the_folder(self):
        with self.assertRaises(ValueError):
            diagnostics.build_bundle(self.root, "../evil", summary={}, log_path=self.log, editor_history=[], redact=str)
        self.assertEqual(list(self.root.glob("*.zip")), [])


if __name__ == "__main__":
    unittest.main()
