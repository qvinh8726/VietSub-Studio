"""The interface language is a saved setting; the page is rendered in it, and ?lang= renders a switch in progress."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation  # python -m unittest tests.test_ui_language
except ImportError:
    import _isolation  # noqa: F401  (python -m unittest discover -s tests)

import app
from vietsub.core import ui_language


class UiLanguageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-ui-language-")
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.dict(app.app.config, TESTING=True))
        self.enterContext(patch.object(app, "CONFIG_PATH", str(Path(directory.name) / "app_config.json")))
        self.client = app.app.test_client()

    def saved(self):
        return self.client.get("/api/settings").get_json()["ui_language"]

    def page(self, query=""):
        html = self.client.get(f"/{query}").get_data(as_text=True)
        return re.search(r'<html lang="([^"]*)"', html).group(1), re.search(r'data-i18n-pending="([^"]*)"', html).group(1)

    def test_vietnamese_until_another_language_is_saved(self):
        self.assertEqual(self.saved(), "vi")
        self.assertEqual(self.page(), ("vi", "false"), "Vietnamese markup needs no catalog pass")
        self.assertEqual(self.client.post("/api/settings", json={"ui_language": "en"}).status_code, 200)
        self.assertEqual(self.saved(), "en")
        self.assertEqual(self.page(), ("en", "true"), "the Vietnamese markup stays hidden until the English catalog is applied")

    def test_lang_in_the_address_renders_that_language_without_saving_it(self):
        self.assertEqual(self.page("?lang=en"), ("en", "true"))
        self.assertEqual(self.saved(), "vi", "a GET never changes the setting")
        self.assertEqual(self.page("?lang=fr")[0], "vi", "an unknown language falls back to the saved one")

    def test_an_unknown_language_is_rejected_and_a_bad_saved_value_reads_as_the_default(self):
        for value in ("fr", "", "EN", 1, None):
            with self.subTest(value=value):
                self.assertEqual(self.client.post("/api/settings", json={"ui_language": value}).status_code, 400)
        self.assertEqual(self.saved(), "vi")
        self.assertEqual(ui_language.saved({"ui_language": "klingon"}), "vi")
        self.assertEqual(ui_language.choose(None, {"ui_language": "en"}), "en")

    def test_the_runtime_and_a_catalog_for_every_language_are_served(self):
        for name in ["i18n.js", *(f"locales/{language}.js" for language in ui_language.LANGUAGES)]:
            with self.subTest(name=name), self.client.get(f"/static/{name}") as response:
                self.assertEqual(response.status_code, 200)
                self.assertIn("javascript", response.mimetype)
