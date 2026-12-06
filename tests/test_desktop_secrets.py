"""SecretStore: DPAPI on Windows, and no plaintext storage anywhere else."""
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub.desktop import platform_win, secrets


class SecretStoreTests(unittest.TestCase):
    def test_the_store_follows_the_operating_system(self):
        self.assertIsInstance(secrets.default_secret_store("nt"), secrets.DpapiSecretStore)
        self.assertIsInstance(secrets.default_secret_store("posix"), secrets.UnavailableSecretStore)
        expected = secrets.DpapiSecretStore if os.name == "nt" else secrets.UnavailableSecretStore
        self.assertIsInstance(secrets.default_secret_store(), expected)
        self.assertIsInstance(app.SECRET_STORE, expected)

    def test_without_a_secret_store_nothing_is_written_but_legacy_values_still_load(self):
        store = secrets.UnavailableSecretStore()
        with self.assertRaisesRegex(OSError, "văn bản thường"):
            store.protect("sk-secret")
        legacy = "plain:" + base64.b64encode("sk-cũ".encode()).decode("ascii")
        self.assertEqual(store.unprotect(legacy), "sk-cũ")
        self.assertEqual(secrets.DpapiSecretStore().unprotect(legacy), "sk-cũ")
        for unreadable in ("dpapi:AAAA", "sk-raw-value", "unknown:AAAA"):
            with self.subTest(unreadable=unreadable), self.assertRaises(ValueError):
                store.unprotect(unreadable)
        with self.assertRaises(ValueError):
            store.unprotect("plain:not base64!")

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_dpapi_round_trip_and_tamper_detection(self):
        store = secrets.DpapiSecretStore()
        secret = "sk-Việt-" + "x" * 40
        protected = store.protect(secret)
        self.assertTrue(protected.startswith("dpapi:"))
        self.assertNotIn(secret, protected)
        self.assertNotIn(base64.b64encode(secret.encode()).decode("ascii"), protected)
        self.assertEqual(store.unprotect(protected), secret)
        self.assertNotEqual(store.protect(secret), protected, "DPAPI output is salted")
        blob = bytearray(base64.b64decode(protected[6:]))
        blob[-1] ^= 0xFF
        with self.assertRaisesRegex(OSError, "giải mã"):
            store.unprotect("dpapi:" + base64.b64encode(bytes(blob)).decode("ascii"))
        with self.assertRaises(ValueError):
            store.unprotect("sk-raw-value")
        self.assertIsNone(platform_win.dpapi_unprotect(b"not a dpapi blob"))

    @unittest.skipIf(os.name == "nt", "checks the non-Windows failure")
    def test_dpapi_primitives_fail_cleanly_off_windows(self):
        with self.assertRaises(OSError):
            platform_win.dpapi_protect(b"x")


class HostSecretTests(unittest.TestCase):
    def test_empty_values_and_wrong_types_keep_their_old_behaviour(self):
        self.assertEqual(app.protect_text_secret(""), "")
        self.assertEqual(app.unprotect_config_secret(""), "")
        with self.assertRaisesRegex(ValueError, "không hợp lệ"):
            app.unprotect_config_secret(123)

    @unittest.skipIf(os.name == "nt", "the refusing store is the default only off Windows")
    def test_off_windows_the_running_app_itself_refuses_new_secrets_and_still_reads_old_ones(self):
        # Runs on the Linux and macOS jobs of CI with the store the app really picked, nothing patched.
        self.assertIsInstance(app.SECRET_STORE, secrets.UnavailableSecretStore)
        with self.assertRaises(OSError):
            app.protect_text_secret("sk-must-not-be-stored-1234567890")
        legacy = secrets.LEGACY_PLAIN_PREFIX + base64.b64encode("giữ nguyên".encode()).decode("ascii")
        self.assertEqual(app.unprotect_config_secret(legacy), "giữ nguyên")
        with tempfile.TemporaryDirectory() as temporary:
            config_path = str(Path(temporary) / "app_config.json")
            with patch.object(app, "CONFIG_PATH", config_path):
                response = app.app.test_client().post("/api/settings", json={
                    "translation_provider": "deepseek", "translation_api_key": "sk-must-not-be-stored-1234567890"})
            self.assertGreaterEqual(response.status_code, 400)
            saved = Path(config_path).read_text(encoding="utf-8") if Path(config_path).exists() else ""
            self.assertNotIn("sk-must-not-be-stored", saved)

    def test_settings_refuse_to_save_an_api_key_when_no_secret_store_exists(self):
        with tempfile.TemporaryDirectory() as temporary:
            config_path = str(Path(temporary) / "app_config.json")
            client = app.app.test_client()
            with (patch.object(app, "CONFIG_PATH", config_path),
                  patch.object(app, "SECRET_STORE", secrets.UnavailableSecretStore())):
                response = client.post("/api/settings", json={
                    "translation_provider": "deepseek", "translation_api_key": "sk-must-not-be-stored-1234567890"})
            self.assertGreaterEqual(response.status_code, 400)
            saved = Path(config_path).read_text(encoding="utf-8") if Path(config_path).exists() else ""
            self.assertNotIn("sk-must-not-be-stored", saved)
            self.assertNotIn(base64.b64encode(b"sk-must-not-be-stored-1234567890").decode("ascii"), saved)
            if saved:
                self.assertFalse(json.loads(saved).get("translation_api_keys_protected"))


if __name__ == "__main__":
    unittest.main()
