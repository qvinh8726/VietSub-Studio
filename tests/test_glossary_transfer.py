"""Glossaries can be exported to a file and imported on another machine without touching existing ones."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from vietsub import glossary

ENTRIES = [{"source": "青云宗", "target": "Thanh Vân Tông"}, {"source": "掌门", "target": "chưởng môn"}]


class GlossaryTransferTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-glossary-transfer-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source, self.target = self.root / "máy A", self.root / "máy B"
        self.source.mkdir()
        self.target.mkdir()
        glossary.create_glossary(self.source, name="Tiên hiệp", style_note="Xưng ta - ngươi", entries=ENTRIES)
        glossary.create_glossary(self.source, name="Chỉ ghi chú", style_note="Giữ tên riêng")
        glossary.create_glossary(self.source, name="Rỗng")

    def names(self, config_dir):
        return [profile["name"] for profile in glossary.list_glossaries(config_dir)["profiles"]]

    def test_only_glossaries_with_content_are_exported_without_ids(self):
        bundle = glossary.export_profiles(self.source)
        self.assertEqual((bundle["format"], bundle["version"]), ("vietsub-glossaries", 1))
        self.assertEqual([profile["name"] for profile in bundle["profiles"]], ["Tiên hiệp", "Chỉ ghi chú"])
        self.assertEqual(set(bundle["profiles"][0]), {"name", "style_note", "entries"})
        self.assertEqual([(entry["source"], entry["target"]) for entry in bundle["profiles"][0]["entries"]],
                         [("青云宗", "Thanh Vân Tông"), ("掌门", "chưởng môn")])

    def test_import_adds_new_profiles_renames_duplicates_and_keeps_existing_ones(self):
        bundle = json.loads(json.dumps(glossary.export_profiles(self.source)))
        existing = glossary.create_glossary(self.target, name="tiên hiệp", entries=[{"source": "旧", "target": "cũ"}])
        created = glossary.import_profiles(self.target, bundle)
        self.assertEqual([profile["name"] for profile in created], ["Tiên hiệp (2)", "Chỉ ghi chú"])
        self.assertEqual(self.names(self.target), ["Mặc định", "tiên hiệp", "Tiên hiệp (2)", "Chỉ ghi chú"])
        self.assertEqual(glossary.get_glossary(self.target, existing["id"])["entries"][0]["target"], "cũ")
        self.assertEqual(glossary.get_glossary(self.target, created[0]["id"])["entries"][0]["target"], "Thanh Vân Tông")
        self.assertEqual(glossary.list_glossaries(self.target)["active_id"], "default")
        again = glossary.import_profiles(self.target, bundle)
        self.assertEqual([profile["name"] for profile in again], ["Tiên hiệp (3)", "Chỉ ghi chú (2)"])

    def test_import_is_all_or_nothing(self):
        good = glossary.export_profiles(self.source)
        many = [{"name": f"bộ {number}", "style_note": "x", "entries": []} for number in range(50)]
        cases = {
            "not an export": {"profiles": good["profiles"]},
            "wrong version": {**good, "version": 2},
            "empty": {**good, "profiles": []},
            "bad second profile": {**good, "profiles": [good["profiles"][0], {"name": "", "entries": []}]},
            "unknown field": {**good, "profiles": [{**good["profiles"][0], "id": "0123456789abcdef"}]},
            "bad entry": {**good, "profiles": [{"name": "x", "entries": [{"source": "", "target": "y"}]}]},
            "too many": {**good, "profiles": many},
            "not a json object": [1, 2],
        }
        for label, payload in cases.items():
            with self.subTest(label), self.assertRaises(ValueError):
                glossary.import_profiles(self.target, payload)
        self.assertEqual(self.names(self.target), ["Mặc định"])

    def test_a_long_duplicate_name_still_fits_the_limit(self):
        long_name = "T" * 80
        glossary.create_glossary(self.target, name=long_name, style_note="x")
        bundle = {"format": "vietsub-glossaries", "version": 1,
                  "profiles": [{"name": long_name, "style_note": "y", "entries": []}]}
        created = glossary.import_profiles(self.target, bundle)
        self.assertEqual((len(created[0]["name"]), created[0]["name"][-4:]), (80, " (2)"))

    def test_the_routes_write_a_file_and_import_it_back(self):
        client = app.app.test_client()
        with patch.dict(app.app.config, TESTING=True), patch.object(app, "CONFIG_DIR", str(self.source)):
            self.assertEqual(client.post("/api/glossaries/export", json={"path": "C:/x.json"}).status_code, 400)
            exported = client.post("/api/glossaries/export", json={})
            self.assertEqual(exported.status_code, 200, exported.get_data(as_text=True))
            path = Path(exported.get_json()["path"])
            self.assertEqual((path.parent, exported.get_json()["profiles"]), (self.source / "exports", 2))
            payload = json.loads(path.read_text(encoding="utf-8"))
        with patch.dict(app.app.config, TESTING=True), patch.object(app, "CONFIG_DIR", str(self.target)):
            self.assertEqual(client.post("/api/glossaries/export", json={}).status_code, 400, "nothing to export yet")
            imported = client.post("/api/glossaries/import", json=payload)
            self.assertEqual(imported.status_code, 200, imported.get_data(as_text=True))
            answer = imported.get_json()
            self.assertEqual([(item["name"], item["entries"]) for item in answer["imported"]],
                             [("Tiên hiệp", 2), ("Chỉ ghi chú", 0)])
            self.assertEqual(len(answer["glossaries"]["profiles"]), 3)
            self.assertEqual(client.post("/api/glossaries/import", json={"profiles": []}).status_code, 400)
            broken = client.post("/api/glossaries/import", data="không phải json", content_type="application/json")
            self.assertEqual(broken.status_code, 400)


if __name__ == "__main__":
    unittest.main()
