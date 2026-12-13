"""The OpenAPI description is generated from the route table and the committed copy stays current."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.api.openapi import AUTH_HEADER, build_document

ROOT = Path(__file__).resolve().parents[1]


class OpenApiTests(unittest.TestCase):
    def setUp(self):
        self.document = build_document(app.app, app.APP_VERSION)
        self.operations = [(path, method, operation) for path, item in self.document["paths"].items()
                           for method, operation in item.items()]

    def test_every_api_route_and_method_is_described_once(self):
        expected = set()
        for rule in app.app.url_map.iter_rules():
            if rule.rule.startswith("/api/"):
                path = re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", r"{\1}", rule.rule)
                expected |= {(path, method.lower()) for method in rule.methods - {"HEAD", "OPTIONS"}}
        self.assertEqual({(path, method) for path, method, _ in self.operations}, expected)
        self.assertGreater(len(expected), 80)
        self.assertFalse([path for path in self.document["paths"] if not path.startswith("/api/")])
        identifiers = [operation["operationId"] for _, _, operation in self.operations]
        self.assertEqual(len(identifiers), len(set(identifiers)), "operationId must be unique")

    def test_path_parameters_tags_and_the_token_header_are_declared(self):
        for path, method, operation in self.operations:
            with self.subTest(path=path, method=method):
                declared = [parameter["name"] for parameter in operation.get("parameters", [])]
                self.assertEqual(declared, re.findall(r"\{([^}]+)\}", path))
                self.assertIn(operation["tags"][0], ("VietSub", "Auto Edit", "Publish Hub", "Studio v4"))
                self.assertTrue(operation["summary"])
        export = self.document["paths"]["/api/editor/projects/{job_id}/srt/export"]["post"]
        self.assertEqual((export["tags"], export["parameters"][0]["schema"]), (["Auto Edit"], {"type": "string"}))
        self.assertEqual(self.document["paths"]["/api/uploader/queue"]["get"]["tags"], ["Publish Hub"])
        scheme = self.document["components"]["securitySchemes"]["apiToken"]
        self.assertEqual((scheme["in"], scheme["name"], self.document["security"]), ("header", AUTH_HEADER, [{"apiToken": []}]))
        self.assertEqual((self.document["openapi"], self.document["info"]["version"]), ("3.1.0", app.APP_VERSION))

    def test_the_app_serves_the_same_document(self):
        with patch.dict(app.app.config, TESTING=True):
            response = app.app.test_client().get("/api/openapi.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), self.document)

    def test_the_committed_copy_is_current(self):
        saved = json.loads((ROOT / "docs" / "openapi.json").read_text(encoding="utf-8"))
        saved["info"].pop("version")
        current = json.loads(json.dumps(self.document))
        current["info"].pop("version")
        self.assertEqual(saved, current, "run: python tools/generate_openapi.py")

    def test_the_generator_check_mode_agrees(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "generate_openapi.py"), "--check"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                                check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_settings_body_declares_all_persisted_fields_and_resets_update_cache_after_save(self):
        props = self.document["paths"]["/api/settings"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
        for field in (
            "auto_delete_source_video",
            "generate_publish_metadata",
            "auto_edit_after_translate",
            "auto_queue_publish",
            "browser_kind",
            "browser_path",
            "videocr_path",
        ):
            self.assertIn(field, props, f"/api/settings POST schema missing {field}")

        events = []
        with (
            patch.dict(app.app.config, TESTING=True),
            patch.object(app, "load_app_config", return_value={"update_include_prereleases": False}),
            patch.object(app, "save_app_config", side_effect=OSError("disk full")),
            patch.object(app, "reset_update_cache", side_effect=lambda: events.append("reset")),
        ):
            failed = app.app.test_client().post("/api/settings", json={"update_include_prereleases": True})
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(events, [], "reset_update_cache must not run if saving config fails")

        with (
            patch.dict(app.app.config, TESTING=True),
            patch.object(app, "load_app_config", return_value={"update_include_prereleases": False}),
            patch.object(app, "save_app_config", side_effect=lambda _cfg: events.append("save")),
            patch.object(app, "reset_update_cache", side_effect=lambda: events.append("reset")),
        ):
            ok = app.app.test_client().post("/api/settings", json={"update_include_prereleases": True})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(events, ["save", "reset"])


if __name__ == "__main__":
    unittest.main()
