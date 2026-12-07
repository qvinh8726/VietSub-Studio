"""Plugin SDK tests: manifest validation, permissions, safe loading, rollback, sample plugin, and host wiring."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation
except ImportError:
    import _isolation  # noqa: F401

import app
from vietsub.core import srt_utils
from vietsub.editor import options as editor_options
from vietsub.editor import providers as editor_providers
from vietsub.plugins import (
    DEFAULT_ALLOWED_PERMISSIONS,
    MANIFEST_FILENAME,
    SDK_API_VERSION,
    PluginLoadError,
    PluginManager,
    PluginManifest,
    PluginManifestError,
    PluginPermissionError,
    ProviderRegistry,
    load_manifest,
    parse_manifest,
)
from vietsub.plugins import host as plugin_host
from vietsub.services.asr import registry as asr_registry

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PLUGIN_DIR = ROOT / "docs" / "examples" / "plugins" / "sample_echo_translator"


def _write_plugin(root: Path, folder_name: str, manifest: dict, code: str, module_path: str = "plugin.py") -> Path:
    plugin_dir = root / folder_name
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / MANIFEST_FILENAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    target = plugin_dir / module_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(code, encoding="utf-8")
    return plugin_dir


def _base_manifest(**overrides) -> dict:
    data = {
        "id": "demo_plugin",
        "name": "Demo Plugin",
        "version": "1.0.0",
        "api_version": SDK_API_VERSION,
        "entry_point": "plugin:register",
        "provider_kinds": ["translation"],
        "permissions": ["filesystem_read", "filesystem_write"],
    }
    data.update(overrides)
    return data


class ManifestTests(unittest.TestCase):
    def test_valid_manifest_roundtrips_cleanly(self):
        manifest = parse_manifest(_base_manifest(
            description="Sample description",
            author="Tester",
            homepage="https://example.test/plugin",
            min_app_version="2.1.0",
        ))
        self.assertEqual(manifest.id, "demo_plugin")
        self.assertEqual(manifest.provider_kinds, ("translation",))
        self.assertEqual(manifest.permissions, frozenset({"filesystem_read", "filesystem_write"}))
        self.assertEqual(manifest.to_dict()["homepage"], "https://example.test/plugin")

    def test_invalid_manifests_are_rejected_with_clear_errors(self):
        cases = (
            ("not-a-dict", "JSON object"),
            (_base_manifest(extra="nope"), "Unknown manifest field"),
            (_base_manifest(id="Bad ID"), "Plugin id"),
            (_base_manifest(id="x"), "Plugin id"),
            (_base_manifest(name="  "), "cannot be empty"),
            (_base_manifest(version="1.0"), "semver"),
            (_base_manifest(api_version=99), "Unsupported plugin api_version"),
            (_base_manifest(api_version=True), "must be an integer"),
            (_base_manifest(entry_point="plugin_without_colon"), "module:callable"),
            (_base_manifest(entry_point="../escape:register"), "Invalid module path"),
            (_base_manifest(entry_point="plugin:bad-func"), "Invalid callable"),
            (_base_manifest(provider_kinds=[]), "non-empty list"),
            (_base_manifest(provider_kinds=["unknown_kind"]), "Unknown provider kind"),
            (_base_manifest(permissions="network"), "list of permission"),
            (_base_manifest(permissions=["root_shell"]), "Unknown permission"),
            (_base_manifest(homepage="http://insecure.example"), "https://"),
            (_base_manifest(enabled_by_default="yes"), "boolean"),
            (_base_manifest(description="bad\x07bell"), "control characters"),
        )
        for payload, pattern in cases:
            with self.subTest(pattern=pattern), self.assertRaisesRegex(PluginManifestError, pattern):
                parse_manifest(payload)

    def test_load_manifest_rejects_missing_corrupt_and_oversized_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(PluginManifestError):
                load_manifest(root)
            bad_json = root / MANIFEST_FILENAME
            bad_json.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(PluginManifestError, "Invalid JSON"):
                load_manifest(root)
            bad_json.write_text(" " * (70 * 1024), encoding="utf-8")
            with self.assertRaisesRegex(PluginManifestError, "exceeds"):
                load_manifest(root)
        # Dataclass direct checks also reject invalid fields.
        with self.assertRaises(PluginManifestError):
            PluginManifest(id="demo_ok", name="Demo", version="1.0.0", api_version=1,
                           entry_point="plugin:register", provider_kinds=("translation",),
                           permissions=frozenset({"bogus"}))


class SamplePluginAndLoaderTests(unittest.TestCase):
    def test_sample_echo_translator_loads_and_translates_srt_end_to_end(self):
        self.assertTrue(SAMPLE_PLUGIN_DIR.is_dir(), "sample plugin directory must exist")
        registry = ProviderRegistry()
        logs: list[tuple[str, str]] = []
        manager = PluginManager(registry, logger=lambda msg, lvl: logs.append((msg, lvl)))

        loaded = manager.load_plugin(SAMPLE_PLUGIN_DIR, settings={"prefix": "[DEMO]"})
        self.assertEqual(loaded.manifest.id, "sample_echo_translator")
        self.assertEqual([spec.id for spec in loaded.providers], ["sample_echo"])
        self.assertTrue(registry.has("translation", "sample_echo"))

        with tempfile.TemporaryDirectory() as tmp:
            raw_srt = Path(tmp) / "raw.srt"
            out_srt = Path(tmp) / "out.srt"
            raw_srt.write_text("1\n00:00:00,000 --> 00:00:01,500\n你好世界\n\n", encoding="utf-8")
            provider = registry.translation("sample_echo")
            written = provider.translate_srt(str(raw_srt), {}, output_srt=str(out_srt), source_lang="ch")
            self.assertEqual(written, str(out_srt))
            cues = srt_utils.parse_srt_text(out_srt.read_text(encoding="utf-8"))
            self.assertEqual(len(cues), 1)
            self.assertEqual(cues[0]["text"], "[DEMO] 你好世界")

        self.assertTrue(any("sample_echo_translator" in msg for msg, _ in logs))
        self.assertTrue(manager.unload("sample_echo_translator"))
        self.assertFalse(registry.has("translation", "sample_echo"))
        self.assertFalse(manager.unload("sample_echo_translator"))

    def test_permissions_are_enforced_at_load_and_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code = """
from vietsub.plugins import ProviderSpec

class NetTranslator:
    spec = ProviderSpec(kind="translation", id="net_tr", label="Net Translator")
    def __init__(self, ctx):
        self.ctx = ctx
    def translate_srt(self, srt_path, config, *, output_srt, source_lang):
        return self.ctx.get_secret("api_key") + ":" + output_srt

def register(ctx):
    ctx.register_provider(NetTranslator(ctx))
"""
            plugin_dir = _write_plugin(
                root,
                "net_plugin",
                _base_manifest(id="net_plugin", permissions=["network", "secrets"]),
                code,
            )
            registry = ProviderRegistry()
            manager = PluginManager(
                registry,
                secret_resolver=lambda pid, key: f"secret-{pid}-{key}",
            )
            # Default policy denies network and secrets.
            with self.assertRaisesRegex(PluginPermissionError, "network, secrets"):
                manager.load_plugin(plugin_dir)
            self.assertFalse(registry.has("translation", "net_tr"))

            # Explicitly granting both permissions allows load and scoped secret access.
            loaded = manager.load_plugin(plugin_dir, allow_permissions=("network", "secrets"))
            self.assertEqual(loaded.granted_permissions, frozenset({"network", "secrets"}))
            result = registry.translation("net_tr").translate_srt("a.srt", {}, output_srt="b.srt", source_lang="en")
            self.assertEqual(result, "secret-net_plugin-api_key:b.srt")
            manager.unload("net_plugin")

    def test_undeclared_kind_and_wrong_protocol_roll_back_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Plugin declares translation only, registers one valid provider, then attempts OCR.
            code = """
from vietsub.plugins import ProviderSpec

class GoodTranslation:
    spec = ProviderSpec(kind="translation", id="partial_tr", label="Partial")
    def translate_srt(self, srt_path, config, *, output_srt, source_lang):
        return output_srt

class SneakyOcr:
    spec = ProviderSpec(kind="ocr", id="sneaky_ocr", label="Sneaky")
    def recognize(self, video_path, *, ocr_lang, output_srt, crop_coords, use_saved_crop, video_resolution):
        return output_srt

def register(ctx):
    ctx.register_provider(GoodTranslation())
    ctx.register_provider(SneakyOcr())
"""
            plugin_dir = _write_plugin(root, "sneaky", _base_manifest(id="sneaky_plugin"), code)
            registry = ProviderRegistry()
            manager = PluginManager(registry)
            with self.assertRaisesRegex(PluginPermissionError, "only declares"):
                manager.load_plugin(plugin_dir)
            # First registered provider must have been rolled back atomically.
            self.assertFalse(registry.has("translation", "partial_tr"))
            self.assertEqual(manager.list_loaded(), ())

            # Wrong protocol for declared kind.
            bad_proto_dir = _write_plugin(
                root,
                "bad_proto",
                _base_manifest(id="bad_proto", provider_kinds=["ocr"]),
                """
from vietsub.plugins import ProviderSpec

class NotAnOcr:
    spec = ProviderSpec(kind="ocr", id="broken_ocr", label="Broken")

def register(ctx):
    ctx.register_provider(NotAnOcr())
""",
            )
            with self.assertRaisesRegex(PluginLoadError, "must implement OcrProvider"):
                manager.load_plugin(bad_proto_dir)

    def test_directory_discovery_loading_nested_package_and_teardown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            teardown_calls: list[str] = []
            # Nested package plugin returning a teardown hook + factory providers for ASR/TTS.
            _write_plugin(
                root,
                "pkg_plugin",
                _base_manifest(
                    id="pkg_plugin",
                    entry_point="my_pkg.entry:setup",
                    provider_kinds=["asr", "tts"],
                    permissions=[],
                ),
                """
from vietsub.plugins import Factory, ProviderSpec

def setup(ctx):
    asr_spec = ProviderSpec(kind="asr", id="mock_asr", label="Mock ASR", capabilities=frozenset({"local"}))
    tts_spec = ProviderSpec(kind="tts", id="mock_tts", label="Mock TTS", defaults={"workers": 1, "max_workers": 2})
    ctx.register_provider(Factory(asr_spec, lambda **kw: {"kind": "asr", **kw}))
    ctx.register_provider(Factory(tts_spec, lambda **kw: {"kind": "tts", **kw}))
    def cleanup():
        ctx.settings["teardown_hook"]("cleaned")
    return cleanup
""",
                module_path="my_pkg/entry.py",
            )
            _write_plugin(
                root,
                "disabled_plugin",
                _base_manifest(id="disabled_plugin", enabled_by_default=False, permissions=[]),
                "def register(ctx): pass\n",
            )
            broken_dir = root / "broken_plugin"
            broken_dir.mkdir()
            (broken_dir / MANIFEST_FILENAME).write_text("{broken", encoding="utf-8")
            # Hidden directory should be ignored.
            (root / ".hidden").mkdir()

            registry = ProviderRegistry()
            asr_reg = ProviderRegistry()
            tts_reg = ProviderRegistry()
            manager = PluginManager(registry, registries={"asr": asr_reg, "tts": tts_reg})

            discovered = manager.discover(root)
            self.assertEqual(len(discovered), 3)
            report = manager.load_directory(
                root,
                settings_by_plugin={"pkg_plugin": {"teardown_hook": teardown_calls.append}},
            )
            self.assertEqual([item.manifest.id for item in report.loaded], ["pkg_plugin"])
            self.assertEqual(report.skipped, (("disabled_plugin", "disabled by default"),))
            self.assertEqual(len(report.errors), 1)
            self.assertTrue(asr_reg.has("asr", "mock_asr"))
            self.assertTrue(tts_reg.has("tts", "mock_tts"))
            self.assertEqual(len(manager.describe()), 1)

            # Duplicate load is refused.
            with self.assertRaisesRegex(PluginLoadError, "already loaded"):
                manager.load_plugin(root / "pkg_plugin")

            # Unload runs teardown, removes providers and private sys.modules entries.
            self.assertTrue(manager.unload("pkg_plugin"))
            self.assertEqual(teardown_calls, ["cleaned"])
            self.assertFalse(asr_reg.has("asr", "mock_asr"))
            self.assertFalse(tts_reg.has("tts", "mock_tts"))
            self.assertFalse(any(name.startswith("_vietsub_plugin_pkg_plugin") for name in sys.modules))

    def test_empty_registration_and_missing_entry_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            empty_dir = _write_plugin(root, "empty_p", _base_manifest(id="empty_p", permissions=[]), "def register(ctx): pass\n")
            missing_dir = _write_plugin(root, "missing_p", _base_manifest(id="missing_p", entry_point="nope:register", permissions=[]), "")
            manager = PluginManager(ProviderRegistry(), allowed_permissions=DEFAULT_ALLOWED_PERMISSIONS)
            with self.assertRaisesRegex(PluginLoadError, "did not register any providers"):
                manager.load_plugin(empty_dir)
            with self.assertRaisesRegex(PluginLoadError, "not found"):
                manager.load_plugin(missing_dir)


class HostIntegrationTests(unittest.TestCase):
    def test_host_loader_wires_translation_and_tts_plugins_and_cleans_up_on_unload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Copy sample translator + add a dynamic TTS plugin into temp plugins dir.
            _write_plugin(
                root,
                "host_combo",
                _base_manifest(
                    id="host_combo",
                    provider_kinds=["translation", "tts"],
                    permissions=["filesystem_read", "filesystem_write"],
                ),
                """
from vietsub.plugins import Factory, ProviderSpec

class CustomApiTranslator:
    spec = ProviderSpec(
        kind="translation",
        id="host_demo_api",
        label="Host Demo API",
        capabilities=frozenset({"chat_completions"}),
        defaults={"base_url": "https://api.example.test/v1", "model": "demo-1", "requires_key": False},
    )
    def translate_srt(self, srt_path, config, *, output_srt, source_lang):
        return output_srt

def register(ctx):
    ctx.register_provider(CustomApiTranslator())
    tts_spec = ProviderSpec(kind="tts", id="host_demo_tts", label="Host Demo TTS", defaults={"workers": 2, "max_workers": 4})
    ctx.register_provider(Factory(tts_spec, lambda **kw: object()))
""",
            )
            manager = None
            try:
                manager, report = plugin_host.load_host_plugins(app, plugins_dir=root)
                self.assertEqual([item.manifest.id for item in report.loaded], ["host_combo"])
                self.assertIn("host_demo_api", app.SUPPORTED_TRANSLATION_PROVIDERS)
                self.assertIn("host_demo_api", app.TRANSLATION_PROVIDER_PRESETS)
                # TTS plugin is dynamically accepted by editor options & workers helper.
                self.assertEqual(editor_options.normalize({"tts_provider": "host_demo_tts"})["tts_provider"], "host_demo_tts")
                self.assertEqual(editor_providers.configured_workers(editor_providers.tts_spec("host_demo_tts"), {}), 2)
                snapshot = plugin_host.list_all_providers(app)
                self.assertIn("host_demo_api", [item["id"] for item in snapshot["translation"]])
                self.assertIn("host_demo_tts", [item["id"] for item in snapshot["tts"]])
                self.assertIn(asr_registry.DEFAULT_PROVIDER, [item["id"] for item in snapshot["asr"]])
            finally:
                if manager is not None:
                    plugin_host.unload_host_plugin(app, manager, "host_combo")

            self.assertNotIn("host_demo_api", app.SUPPORTED_TRANSLATION_PROVIDERS)
            self.assertNotIn("host_demo_api", app.TRANSLATION_PROVIDER_PRESETS)
            self.assertFalse(editor_providers.TTS_PROVIDERS.has("tts", "host_demo_tts"))

    def test_host_secret_resolver_reads_only_plugin_bucket(self):
        config = {"plugin_secrets_protected": {"sec_plugin": {"token": "enc:abc123"}}}
        with (
            patch.object(app, "load_app_config", return_value=config),
            patch.object(app, "unprotect_config_secret", side_effect=lambda raw: raw.removeprefix("enc:")),
        ):
            manager = plugin_host.create_host_manager(app, allowed_permissions=("secrets",))
            with tempfile.TemporaryDirectory() as tmp:
                plugin_dir = _write_plugin(
                    Path(tmp),
                    "sec_plugin",
                    _base_manifest(id="sec_plugin", permissions=["secrets"], provider_kinds=["source"]),
                    """
from vietsub.plugins import ProviderSpec

class SecSource:
    spec = ProviderSpec(kind="source", id="sec_src", label="Sec Source")
    def __init__(self, secret):
        self.secret = secret

def register(ctx):
    ctx.register_provider(SecSource(ctx.get_secret("token")))
""",
                )
                try:
                    manager.load_plugin(plugin_dir)
                    provider = app.PROVIDERS.get("source", "sec_src", object)
                    self.assertEqual(provider.secret, "abc123")
                finally:
                    manager.unload("sec_plugin")


if __name__ == "__main__":
    unittest.main()
