"""The automatic update check can be switched off; "check now" still works."""
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import app

STATUS = {"current_version": app.APP_VERSION, "latest_version": "9.9.9", "update_available": True,
          "release_url": app.LATEST_RELEASE_URL, "automatic_update_supported": False}


class UpdateToggleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-update-toggle-")
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(Path(directory.name) / "app_config.json")))
        self.status = self.enterContext(patch.object(app, "get_update_status", return_value=dict(STATUS)))
        self.client = app.app.test_client()

    def set_enabled(self, value):
        return self.client.post("/api/settings", json={"check_updates_on_start": value})

    def test_by_default_the_app_checks_and_reports_what_github_says(self):
        self.assertTrue(self.client.get("/api/settings").get_json()["check_updates_on_start"])
        self.assertEqual(self.client.get("/api/update").get_json(), STATUS)
        self.status.assert_called_once()

    def test_switched_off_the_app_does_not_contact_github_until_asked(self):
        self.assertEqual(self.set_enabled(False).status_code, 200)
        self.assertFalse(self.client.get("/api/settings").get_json()["check_updates_on_start"])
        answer = self.client.get("/api/update").get_json()
        self.assertEqual(answer, {"current_version": app.APP_VERSION, "latest_version": "", "update_available": False,
                                  "check_disabled": True})
        self.status.assert_not_called()
        self.assertEqual(self.client.get("/api/update?force=1").get_json(), STATUS)
        self.status.assert_called_once()
        self.assertEqual(self.set_enabled(True).status_code, 200)
        self.assertEqual(self.client.get("/api/update").get_json(), STATUS)

    def test_a_failed_forced_check_is_reported_as_failed_not_as_up_to_date(self):
        self.set_enabled(False)
        self.status.side_effect = urllib.error.URLError("offline")
        answer = self.client.get("/api/update?force=1").get_json()
        self.assertEqual((answer["update_available"], answer.get("check_failed")), (False, True))

    def test_the_setting_must_be_a_boolean(self):
        for value in ("false", 0, None):
            with self.subTest(value=value):
                self.assertEqual(self.set_enabled(value).status_code, 400)
        self.assertTrue(self.client.get("/api/settings").get_json()["check_updates_on_start"])


if __name__ == "__main__":
    unittest.main()
