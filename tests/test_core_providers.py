"""Provider registry: specs are checked, lookups are by kind and id, and the built-in providers keep the old behaviour."""
import unittest
from unittest.mock import patch

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401

import app
from vietsub.core.providers import (
    OcrProvider,
    ProviderRegistry,
    ProviderSpec,
    TranslationProvider,
    UnknownProvider,
)
from vietsub.core.ratelimit import RateLimit
from vietsub.services import providers as builtin


class EchoTranslation:
    def __init__(self, provider_id="echo"):
        self.spec = ProviderSpec(kind="translation", id=provider_id, label=provider_id.title())

    def translate_srt(self, srt_path, config, *, output_srt, source_lang):
        return output_srt


class SpecTests(unittest.TestCase):
    def test_a_spec_needs_a_known_kind_a_plain_id_and_a_label(self):
        for kind, provider_id, label in (("ocr2", "videocr", "VideOCR"), ("ocr", "Video OCR", "VideOCR"),
                                         ("ocr", "", "VideOCR"), ("ocr", "videocr", "  ")):
            with self.subTest(kind=kind, provider_id=provider_id, label=label), self.assertRaises(ValueError):
                ProviderSpec(kind=kind, id=provider_id, label=label)

    def test_capabilities_and_defaults_cannot_be_changed_after_registration(self):
        defaults = {"model": "m1"}
        spec = ProviderSpec(kind="translation", id="api", label="API", capabilities={"chat_completions"},
                            defaults=defaults)
        defaults["model"] = "changed later"
        self.assertEqual(spec.defaults["model"], "m1")
        self.assertIsInstance(spec.capabilities, frozenset)
        with self.assertRaises(TypeError):
            spec.defaults["model"] = "m2"

    def test_rate_limits_are_bounded(self):
        self.assertEqual(RateLimit(), RateLimit(1, 0.0))
        for concurrency, per_minute in ((0, 0), (17, 0), (True, 0), (2.0, 0), (1, -1), (1, float("inf")),
                                        (1, True), (1, "20")):
            with self.subTest(concurrency=concurrency, per_minute=per_minute), self.assertRaises(ValueError):
                RateLimit(concurrency, per_minute)


class RegistryTests(unittest.TestCase):
    def test_providers_are_found_by_kind_and_id_in_registration_order(self):
        registry = ProviderRegistry()
        first, second = EchoTranslation("echo"), EchoTranslation("mirror")
        registry.register(first)
        registry.register(second)
        self.assertIs(registry.translation("mirror"), second)
        self.assertEqual(registry.ids("translation"), ("echo", "mirror"))
        self.assertEqual(registry.ids("ocr"), ())
        self.assertIs(registry.spec("translation", "echo"), first.spec)
        self.assertIsInstance(first, TranslationProvider)
        self.assertNotIsInstance(first, OcrProvider)

    def test_an_id_is_registered_once_and_a_missing_or_mismatched_provider_is_an_error(self):
        registry = ProviderRegistry()
        registry.register(EchoTranslation())
        self.assertTrue(registry.has("translation", "echo"))
        self.assertFalse(registry.has("ocr", "echo"))
        self.assertEqual([spec.id for spec in registry.all_specs()], ["echo"])
        with self.assertRaisesRegex(ValueError, "already registered"):
            registry.register(EchoTranslation())
        with self.assertRaises(UnknownProvider):
            registry.translation("openai")
        with self.assertRaises(UnknownProvider):
            registry.ocr("echo")
        with self.assertRaisesRegex(TypeError, "does not implement OcrProvider"):
            registry.get("translation", "echo", OcrProvider)
        self.assertTrue(registry.unregister("translation", "echo"))
        self.assertFalse(registry.unregister("translation", "echo"))
        self.assertFalse(registry.has("translation", "echo"))


class BuiltinProviderTests(unittest.TestCase):
    def test_the_app_registers_videocr_and_the_four_translation_backends(self):
        self.assertEqual(app.PROVIDERS.ids("ocr"), ("videocr",))
        self.assertEqual(app.PROVIDERS.ids("translation"), ("notebook", "deepseek", "openrouter", "custom"))
        self.assertEqual(app.SUPPORTED_TRANSLATION_PROVIDERS, {"notebook", "deepseek", "openrouter", "custom"})
        self.assertIs(app.APP_CONTEXT.providers, app.PROVIDERS)

    def test_the_settings_presets_are_unchanged(self):
        self.assertEqual(app.TRANSLATION_PROVIDER_PRESETS, {
            "deepseek": {"label": "DeepSeek API", "base_url": "https://api.deepseek.com",
                         "model": "deepseek-v4-pro", "requires_key": True},
            "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                           "model": "deepseek/deepseek-chat", "requires_key": True},
            "custom": {"label": "API OpenAI-compatible khác", "base_url": "", "model": "", "requires_key": False},
        })
        self.assertEqual(list(app.TRANSLATION_PROVIDER_PRESETS), ["deepseek", "openrouter", "custom"])

    def test_rate_limit_follows_the_provider_the_host_and_the_model(self):
        cases = (
            (builtin.DEEPSEEK, "https://api.deepseek.com", "deepseek-v4-pro", RateLimit(4)),
            (builtin.OPENROUTER, "https://openrouter.ai/api/v1", "deepseek/deepseek-chat", RateLimit(4)),
            (builtin.OPENROUTER, "https://openrouter.ai/api/v1", "qwen/qwen3:free", RateLimit(2, 20)),
            (builtin.CUSTOM, "https://api.example.test/v1", "model", RateLimit(2)),
            (builtin.CUSTOM, "http://127.0.0.1:11434/v1", "qwen3", RateLimit(1)),
            (builtin.CUSTOM, "http://localhost:1234/v1", "qwen3", RateLimit(1)),
        )
        for spec, base_url, model, expected in cases:
            with self.subTest(provider=spec.id, base_url=base_url, model=model):
                self.assertEqual(builtin.translation_rate_limit(spec, base_url, model), expected)

    def test_the_runtime_config_carries_the_rate_limit_of_the_provider(self):
        config = {"translation_provider": "openrouter", "translation_api_model": "qwen/qwen3:free"}
        with patch.object(app, "get_translation_api_key", return_value="sk-test"):
            runtime = app.get_translation_runtime_config(config, require_ready=True)
        self.assertEqual((runtime["max_concurrency"], runtime["requests_per_minute"]), (2, 20))
        with patch.object(app, "get_translation_api_key", return_value="sk-test"):
            runtime = app.get_translation_runtime_config({"translation_provider": "deepseek"})
        self.assertEqual((runtime["max_concurrency"], runtime["requests_per_minute"]), (4, 0.0))

    def test_plugin_translation_provider_not_in_presets_avoids_key_error(self):
        class OfflinePluginTranslator:
            spec = ProviderSpec(
                kind="translation",
                id="offline_plugin_demo",
                label="Offline Plugin Demo",
                capabilities=frozenset({"offline"}),
                rate_limit=RateLimit(1),
                defaults={"prefix": "[VI]"},
            )

            def translate_srt(self, srt_path, config, *, output_srt, source_lang):
                return output_srt

        class KeyedPluginTranslator:
            spec = ProviderSpec(
                kind="translation",
                id="keyed_plugin_demo",
                label="Keyed Plugin Demo",
                capabilities=frozenset({"custom_api"}),
                rate_limit=RateLimit(2),
                defaults={"requires_key": True},
            )

            def translate_srt(self, srt_path, config, *, output_srt, source_lang):
                return output_srt

        app.PROVIDERS.register(OfflinePluginTranslator())
        app.PROVIDERS.register(KeyedPluginTranslator())
        app.SUPPORTED_TRANSLATION_PROVIDERS.update({"offline_plugin_demo", "keyed_plugin_demo"})
        try:
            self.assertNotIn("offline_plugin_demo", app.TRANSLATION_PROVIDER_PRESETS)
            runtime = app.get_translation_runtime_config(
                {"translation_provider": "offline_plugin_demo"},
                require_ready=True,
            )
            self.assertEqual(runtime["provider"], "offline_plugin_demo")
            self.assertEqual(runtime["label"], "Offline Plugin Demo")
            self.assertEqual(runtime["base_url"], "")
            self.assertEqual(runtime["model"], "")
            self.assertEqual(runtime["prefix"], "[VI]")
            self.assertFalse(runtime["requires_key"])
            self.assertEqual(runtime["max_concurrency"], 1)

            with self.assertRaisesRegex(ValueError, "Keyed Plugin Demo chưa có API key"):
                app.get_translation_runtime_config(
                    {"translation_provider": "keyed_plugin_demo"},
                    require_ready=True,
                )
        finally:
            app.PROVIDERS.unregister("translation", "offline_plugin_demo")
            app.PROVIDERS.unregister("translation", "keyed_plugin_demo")
            app.SUPPORTED_TRANSLATION_PROVIDERS.discard("offline_plugin_demo")
            app.SUPPORTED_TRANSLATION_PROVIDERS.discard("keyed_plugin_demo")

    def test_notebook_translation_calls_gemini_like_before(self):
        config = {"provider": "notebook", "notebook_url": "https://notebooklm.google.com/notebook/abc",
                  "translation_instructions": "Giữ tên riêng", "glossary": {"a": "b"}, "glossary_hash": ""}
        provider = app.PROVIDERS.translation("notebook")
        with patch.object(app, "translate_srt_via_gemini_edge", return_value="out.srt") as gemini:
            self.assertEqual(provider.translate_srt("raw.srt", config, output_srt="out.srt", source_lang="ja"),
                             "out.srt")
            provider.translate_srt("raw.srt", {**config, "glossary_hash": "h1"}, output_srt="out.srt", source_lang="ja")
        first, second = gemini.call_args_list
        self.assertEqual(first.args, ("raw.srt", "https://notebooklm.google.com/notebook/abc"))
        self.assertEqual(first.kwargs, {"output_srt": "out.srt", "translation_instructions": "Giữ tên riêng",
                                        "source_lang": "ja"})
        self.assertEqual(second.kwargs["glossary"], {"a": "b"})

    def test_api_translation_and_videocr_delegate_to_the_host_functions(self):
        with (patch.object(app, "translate_srt_via_api", return_value="vi.srt") as api,
              patch.object(app, "run_videocr", return_value="raw.srt") as ocr):
            app.PROVIDERS.translation("custom").translate_srt("raw.srt", {"provider": "custom"}, output_srt="vi.srt",
                                                              source_lang="ch")
            app.PROVIDERS.ocr("videocr").recognize("v.mp4", ocr_lang="ch", output_srt="raw.srt", crop_coords=None,
                                                   use_saved_crop=True, video_resolution=None)
        api.assert_called_once_with("raw.srt", {"provider": "custom"}, output_srt="vi.srt", source_lang="ch")
        ocr.assert_called_once_with("v.mp4", ocr_lang="ch", output_srt="raw.srt", crop_coords=None,
                                    use_saved_crop=True, video_resolution=None)


if __name__ == "__main__":
    unittest.main()
