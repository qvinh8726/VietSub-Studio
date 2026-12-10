"""Tests for atomic v4 storage engines, v3 migration on load, and symlink refusal."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.interfaces.storage import (
    IProjectV4Repository,
    ISeriesProfileRepository,
    IStylePresetRepository,
)
from vietsub.v4.mocks.fixtures import (
    sample_project_v4,
    sample_series_profile_v4,
    sample_style_preset_v4,
    sample_v3_manifest,
)
from vietsub.v4.qc_mcp.storage import (
    BatchCheckpointStore,
    SeriesProfileStore,
    StylePresetStore,
    V4ProjectStore,
)


class StorageEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_v4_project_store_atomic_crud_and_open_tabs(self) -> None:
        store = V4ProjectStore(self.root / "projects")
        self.assertIsInstance(store, IProjectV4Repository)

        p1 = sample_project_v4("proj_ep01")
        p2 = sample_project_v4("proj_ep02")
        p2.episode_number = 2
        p2.project_name = "Đấu Phá Thương Khung - Tập 2"

        saved1 = store.save(p1)
        saved2 = store.save(p2)
        self.assertEqual(saved1.project_id, "proj_ep01")
        self.assertTrue(store.project_path("proj_ep01").is_file())
        self.assertEqual(len(store.list_all()), 2)
        self.assertEqual(len(store.list_summaries()), 2)
        self.assertEqual({item.project_id for item in store.list_open_projects()}, {"proj_ep01", "proj_ep02"})

        self.assertTrue(store.close_tab("proj_ep01"))
        self.assertEqual([item.project_id for item in store.list_open_projects()], ["proj_ep02"])
        store.mark_open("proj_ep01")
        self.assertEqual({item.project_id for item in store.list_open_projects()}, {"proj_ep01", "proj_ep02"})

        # Fresh store instance reads persisted atomic JSON from disk.
        reopened = V4ProjectStore(self.root / "projects")
        loaded = reopened.get("proj_ep02")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.episode_number if loaded else None, 2)
        self.assertEqual(saved2.project_name, loaded.project_name if loaded else "")

        self.assertTrue(reopened.delete("proj_ep01"))
        self.assertIsNone(reopened.get("proj_ep01"))
        self.assertFalse(reopened.delete("proj_ep01"))

    def test_v4_project_store_auto_migrates_v3_files_non_destructively(self) -> None:
        store = V4ProjectStore(self.root / "projects")
        legacy_dir = self.root / "projects" / "legacy_ep1"
        legacy_dir.mkdir(parents=True)

        manifest, _, _ = sample_v3_manifest()
        manifest["project_id"] = "legacy_ep1"
        manifest_file = legacy_dir / "ep1.project.json"
        original_manifest = json.dumps(manifest, ensure_ascii=False, indent=2)
        manifest_file.write_text(original_manifest, encoding="utf-8")
        (legacy_dir / "ep1.raw.srt").write_text(
            "1\n00:00:01,000 --> 00:00:03,500\n你好世界\n\n"
            "2\n00:00:04,000 --> 00:00:07,000\n开始修炼\n",
            encoding="utf-8",
        )
        (legacy_dir / "ep1.vi.srt").write_text(
            "1\n00:00:01,000 --> 00:00:03,500\nXin chào thế giới\n\n"
            "2\n00:00:04,000 --> 00:00:07,000\nBắt đầu tu luyện\n",
            encoding="utf-8",
        )

        # Transparent read via get() and load_from_path()
        migrated = store.get("legacy_ep1")
        self.assertIsNotNone(migrated)
        self.assertEqual(migrated.version if migrated else "", "4.0")
        self.assertEqual(len(migrated.cues if migrated else []), 2)
        self.assertEqual(migrated.cues[0].raw_text if migrated else "", "你好世界")
        self.assertEqual(migrated.cues[0].translated_text if migrated else "", "Xin chào thế giới")

        from_file = store.load_from_path(manifest_file)
        self.assertEqual(from_file.project_id, "legacy_ep1")
        self.assertEqual(len(from_file.cues), 2)

        # v3 manifest on disk must remain strictly untouched (non-destructive).
        self.assertEqual(manifest_file.read_text(encoding="utf-8"), original_manifest)
        self.assertFalse((legacy_dir / "project.vss.json").exists())

    def test_series_profile_and_style_preset_and_checkpoint_stores(self) -> None:
        series_store = SeriesProfileStore(self.root / "series")
        style_store = StylePresetStore(self.root / "styles")
        ckpt_store = BatchCheckpointStore(self.root / "checkpoints")

        self.assertIsInstance(series_store, ISeriesProfileRepository)
        self.assertIsInstance(style_store, IStylePresetRepository)

        profile = sample_series_profile_v4("series_doupo")
        series_store.save(profile)
        self.assertIsNotNone(series_store.get("series_doupo"))
        self.assertIsNotNone(series_store.find_by_name("đấu phá thương khung"))
        self.assertEqual(len(series_store.list_summaries()), 1)

        # Migrate v3 channel preset helper
        v3_preset = {
            "id": "chan_legacy",
            "name": "Kênh Tiên Hiệp",
            "editor_options": {"font": "Anton", "font_size": 52, "audio_mode": "instrumental"},
        }
        migrated_profile = series_store.load_or_migrate_v3_preset(v3_preset, persist=True)
        self.assertEqual(migrated_profile.profile_id, "chan_legacy")
        self.assertEqual(len(series_store.list_all()), 2)
        self.assertTrue(series_store.delete("chan_legacy"))

        preset = sample_style_preset_v4("preset_gold")
        style_store.save(preset)
        self.assertIsNotNone(style_store.get("preset_gold"))
        self.assertEqual(len(style_store.list_all()), 1)
        self.assertTrue(style_store.delete("preset_gold"))

        ckpt_store.save("batch_001", {"job_id": "batch_001", "status": "running", "updated_at": "2026-12-10T10:00:00+00:00"})
        loaded_ckpt = ckpt_store.load("batch_001")
        self.assertIsNotNone(loaded_ckpt)
        self.assertEqual(loaded_ckpt["status"] if loaded_ckpt else "", "running")
        self.assertEqual(len(ckpt_store.list_all()), 1)
        self.assertTrue(ckpt_store.delete("batch_001"))

    def test_rejects_invalid_ids_and_symlinks(self) -> None:
        store = V4ProjectStore(self.root / "projects")
        with self.assertRaises(ContractValidationError):
            store.get("../escape")
        with self.assertRaises(ContractValidationError):
            store.project_path("bad/id")

        real_file = self.root / "real.json"
        real_file.write_text("{}", encoding="utf-8")
        with (
            patch("os.path.islink", side_effect=lambda p: str(p) == str(real_file)),
            self.assertRaises(ContractValidationError),
        ):
            store.load_from_path(real_file)


if __name__ == "__main__":
    unittest.main()
