"""Code moved out of app.py stays reachable under its old app.* name and respects the layering."""
import ast
import unittest
from pathlib import Path

import app
from vietsub.services.ocr import videocr
from vietsub.services.translate import chunking, prompts, validation

ROOT = Path(__file__).resolve().parents[1]
MOVED = {
    validation: ("translation_language_stats", "validate_translation_language", "validate_translated_srt",
                 "normalize_translated_srt", "extract_api_translated_srt", "extract_gemini_translated_srt"),
    chunking: ("split_srt_for_translation", "TRANSLATION_CHUNK_MAX_BLOCKS", "TRANSLATION_CHUNK_MAX_CHARS"),
    prompts: ("validate_translation_instructions", "build_translation_prompt", "build_translation_system_prompt",
              "TRANSLATION_DEFAULT_INSTRUCTIONS"),
    videocr: ("validate_ocr_lang", "validate_crop_coords", "align_crop_for_h264", "videocr_timeout_seconds",
              "build_videocr_normalization_filter", "SUPPORTED_OCR_LANGS"),
}


def imported_modules(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(("." * node.level) + node.module)
    return names


def host_names(path):
    """Names a module reads or rebinds on the host: every ``host.<name>`` of a module that imports HOST."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports_host = any(
        isinstance(node, ast.ImportFrom) and node.module == "vietsub.core.context"
        and any((alias.name, alias.asname) == ("HOST", "host") for alias in node.names)
        for node in tree.body)
    if not imports_host:
        return set()
    return {node.attr for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "host"}


class HostSurfaceTests(unittest.TestCase):
    def test_every_host_name_used_by_moved_code_is_defined_by_the_application(self):
        users = 0
        for path in sorted((ROOT / "vietsub").rglob("*.py")):
            names = host_names(path)
            users += bool(names)
            for name in sorted(names):
                with self.subTest(file=path.relative_to(ROOT).as_posix(), name=name):
                    self.assertTrue(hasattr(app, name), "a typo here would only fail when the line runs")
        self.assertGreaterEqual(users, 3)

    def test_the_web_routes_live_in_blueprints_and_app_py_only_registers_them(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("@app.route(", source)
        owners = {rule.endpoint.split(".")[0] for rule in app.app.url_map.iter_rules() if "." in rule.endpoint}
        self.assertEqual(owners, {"system", "settings", "vietsub", "editor", "uploader"})
        self.assertFalse([rule.endpoint for rule in app.app.url_map.iter_rules() if "." not in rule.endpoint],
                         "every route belongs to a blueprint")
        for name in ("system", "settings", "vietsub"):
            self.assertTrue((ROOT / "vietsub" / "api" / f"routes_{name}.py").is_file())


class ServicesLayoutTests(unittest.TestCase):
    def test_app_names_are_aliases_of_the_moved_objects(self):
        for module, names in MOVED.items():
            for name in names:
                with self.subTest(module=module.__name__, name=name):
                    self.assertIs(getattr(app, name), getattr(module, name))

    def test_core_and_services_do_not_reach_up_into_flask_or_the_host(self):
        for package, forbidden in (("vietsub/core", ("flask", "app", "vietsub.services", "vietsub.desktop", "vietsub.editor",
                                                      "vietsub.uploader", "vietsub.sources")),
                                   ("vietsub/services", ("flask", "app", "vietsub.desktop"))):
            for path in sorted((ROOT / package).rglob("*.py")):
                for module in imported_modules(path):
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), module=module):
                        self.assertFalse(any(module == name or module.startswith(name + ".") for name in forbidden))

    def test_a_long_srt_is_still_chunked_and_checked_through_the_old_names(self):
        blocks = "\n\n".join(f"{n}\n00:{n // 60:02d}:{n % 60:02d},000 --> 00:{n // 60:02d}:{n % 60:02d},800\n第{n}句"
                             for n in range(1, 901)) + "\n"
        chunks, was_split = app.split_srt_for_translation(blocks)
        self.assertTrue(was_split)
        self.assertGreater(len(chunks), 1)
        self.assertEqual(sum(len(app.parse_srt_blocks(chunk)) for chunk in chunks), 900)
        self.assertEqual(app.validate_ocr_lang("ch"), "ch")
        with self.assertRaises(ValueError):
            app.validate_ocr_lang("xx")


if __name__ == "__main__":
    unittest.main()
