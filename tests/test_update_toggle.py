"""The automatic update check and Beta (pre-release) update channel settings."""
import io
import json
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.desktop import updater as app_updater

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
        self.status.assert_called_once_with(force=True)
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


class BetaUpdateChannelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-update-beta-")
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(Path(directory.name) / "app_config.json")))
        app.reset_update_cache()
        self.addCleanup(app.reset_update_cache)
        self.client = app.app.test_client()

    def _release(self, version, *, prerelease=False, draft=False):
        return {
            "tag_name": f"v{version}",
            "name": f"VietSub Studio v{version}",
            "html_url": f"https://github.com/qvinh8726/VietSub-Studio/releases/tag/v{version}",
            "prerelease": prerelease,
            "draft": draft,
            "assets": [],
        }

    def test_beta_setting_defaults_to_false_persists_and_rejects_non_booleans(self):
        self.assertFalse(self.client.get("/api/settings").get_json()["update_include_prereleases"])
        self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": True}).status_code, 200)
        self.assertTrue(self.client.get("/api/settings").get_json()["update_include_prereleases"])
        for bad in ("true", 1, None, "beta"):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": bad}).status_code, 400)
        self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": False}).status_code, 200)
        self.assertFalse(self.client.get("/api/settings").get_json()["update_include_prereleases"])

    def test_select_latest_release_respects_prerelease_and_skips_drafts(self):
        releases = [
            self._release("3.1.0-alpha.1", prerelease=True, draft=True),
            self._release("3.0.0-beta.1", prerelease=True),
            self._release("3.0.0-beta.2", prerelease=True),
            self._release("2.1.0", prerelease=False),
            {"tag_name": "not-semver", "prerelease": False, "draft": False},
        ]
        stable = app_updater.select_latest_release(releases, include_prereleases=False)
        self.assertEqual(stable["tag_name"], "v2.1.0")
        beta = app_updater.select_latest_release(releases, include_prereleases=True)
        self.assertEqual(beta["tag_name"], "v3.0.0-beta.2")

        # Final release beats pre-release of the same version.
        with_final = [*releases, self._release("3.0.0", prerelease=False)]
        self.assertEqual(
            app_updater.select_latest_release(with_final, include_prereleases=True)["tag_name"],
            "v3.0.0",
        )

    def test_fetch_latest_release_payload_uses_expected_endpoint_per_channel(self):
        seen_urls = []
        stable_release = self._release("2.1.0")
        beta_list = [
            self._release("3.0.0-beta.1", prerelease=True),
            stable_release,
        ]

        def fake_urlopen(req, timeout=10):
            seen_urls.append(req.full_url)
            body = beta_list if "per_page=" in req.full_url else stable_release
            return io.BytesIO(json.dumps(body).encode("utf-8"))

        stable = app_updater.fetch_latest_release_payload(
            current_version="2.1.0", include_prereleases=False, urlopen=fake_urlopen
        )
        beta = app_updater.fetch_latest_release_payload(
            current_version="2.1.0", include_prereleases=True, urlopen=fake_urlopen
        )
        self.assertEqual(seen_urls, [app_updater.LATEST_RELEASE_API, app_updater.RELEASES_API])
        self.assertEqual(stable["tag_name"], "v2.1.0")
        self.assertEqual(beta["tag_name"], "v3.0.0-beta.1")

    def test_switching_channel_invalidates_cache_and_reports_beta_status(self):
        stable_payload = self._release(app.APP_VERSION, prerelease=False)
        beta_payload = self._release("9.0.0-beta.1", prerelease=True)

        def fake_fetch(*, current_version, include_prereleases=False, api_url=None, urlopen=None):
            return beta_payload if include_prereleases else stable_payload

        with patch.object(app.app_updater, "fetch_latest_release_payload", side_effect=fake_fetch):
            first = self.client.get("/api/update").get_json()
            self.assertEqual(first["channel"], "stable")
            self.assertFalse(first["is_prerelease"])
            self.assertFalse(first["update_available"])

            self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": True}).status_code, 200)
            second = self.client.get("/api/update").get_json()
            self.assertEqual(second["channel"], "beta")
            self.assertTrue(second["is_prerelease"])
            self.assertTrue(second["update_available"])
            self.assertEqual(second["latest_version"], "9.0.0-beta.1")

            self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": False}).status_code, 200)
            third = self.client.get("/api/update").get_json()
            self.assertEqual(third["channel"], "stable")
            self.assertFalse(third["update_available"])

    def test_cache_isolates_channel_directly_in_updater(self):
        cache = {}
        lock = threading.Lock()
        calls = []

        def make_fetch(tag, prerelease):
            def _fetch():
                calls.append(tag)
                return self._release(tag, prerelease=prerelease)
            return _fetch

        s1 = app_updater.get_update_status(
            cache=cache, cache_lock=lock, current_version="2.1.0",
            fetch_payload=make_fetch("2.1.0", False), supports_update=lambda: False, include_prereleases=False,
        )
        s2 = app_updater.get_update_status(
            cache=cache, cache_lock=lock, current_version="2.1.0",
            fetch_payload=make_fetch("3.0.0-beta.1", True), supports_update=lambda: False, include_prereleases=True,
        )
        self.assertEqual(calls, ["2.1.0", "3.0.0-beta.1"])
        self.assertEqual((s1["channel"], s1["update_available"]), ("stable", False))
        self.assertEqual((s2["channel"], s2["is_prerelease"], s2["update_available"]), ("beta", True, True))

    def test_explicit_stable_query_while_beta_enabled_does_not_poison_stable_cache(self):
        stable_payload = self._release(app.APP_VERSION, prerelease=False)
        beta_payload = self._release("9.0.0-beta.1", prerelease=True)
        seen = []

        def fake_fetch(*, current_version, include_prereleases=False, api_url=None, urlopen=None):
            seen.append(include_prereleases)
            return beta_payload if include_prereleases else stable_payload

        self.assertEqual(self.client.post("/api/settings", json={"update_include_prereleases": True}).status_code, 200)
        with patch.object(app.app_updater, "fetch_latest_release_payload", side_effect=fake_fetch):
            stable = app.get_update_status(force=True, include_prereleases=False)
        self.assertEqual(seen, [False])
        self.assertEqual(stable["channel"], "stable")
        self.assertFalse(stable["is_prerelease"])
        self.assertEqual(stable["latest_version"], app.APP_VERSION)
        self.assertEqual(app.update_cache["status"]["channel"], "stable")
        self.assertFalse(app.update_cache["include_prereleases"])


if __name__ == "__main__":
    unittest.main()
