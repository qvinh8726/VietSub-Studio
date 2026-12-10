"""Tests for backward-compatible ``migrate_v3_to_v4()`` and related v3->v4 upgraders."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from vietsub.v4.contracts import (
    SCHEMA_VERSION,
    ContractValidationError,
    ProjectV4,
    migrate_v3_channel_preset_to_series_profile,
    migrate_v3_editor_options_to_style_preset,
    migrate_v3_project_dir,
    migrate_v3_to_v4,
)
from vietsub.v4.mocks.fixtures import sample_project_v4, sample_v3_manifest


class MigrationV3ToV4Tests(unittest.TestCase):
    def test_migrate_v3_manifest_and_paired_cues(self) -> None:
        manifest, raw_cues, vi_cues = sample_v3_manifest()
        project = migrate_v3_to_v4(
            manifest,
            raw_cues=raw_cues,
            translated_cues=vi_cues,
            series_profile_id="series_doupo",
            episode_number=1,
        )
        self.assertEqual(project.version, SCHEMA_VERSION)
        self.assertEqual(project.project_id, "a1b2c3d4e5f60718")
        self.assertEqual(project.series_profile_id, "series_doupo")
        self.assertEqual(project.episode_number, 1)
        self.assertEqual(project.source_video_path, "C:/Videos/ep1.mp4")
        self.assertEqual((project.video_meta.width, project.video_meta.height), (1920, 1080))

        self.assertEqual(len(project.ocr_zones), 1)
        self.assertEqual(project.ocr_zones[0].id, "ocr_legacy_main")
        self.assertAlmostEqual(project.ocr_zones[0].y, 0.78)

        self.assertEqual(len(project.blur_zones), 1)
        self.assertEqual(project.blur_zones[0].mask_type, "boxblur")
        self.assertEqual(project.blur_zones[0].padding_px, 12)
        self.assertAlmostEqual(project.blur_zones[0].blur_sigma, 10.0)

        self.assertEqual(len(project.cues), 2)
        self.assertEqual(project.cues[0].raw_text, "你好世界")
        self.assertEqual(project.cues[0].translated_text, "Xin chào thế giới")
        self.assertEqual(project.cues[1].formatted_lines, ["Bắt đầu tu luyện", "ngay bây giờ"])

        self.assertIn("DEFAULT", project.voice_cast)
        self.assertEqual(project.voice_cast["DEFAULT"].voice_id, "vi-VN-NamMinhNeural")
        self.assertEqual(project.voice_cast["DEFAULT"].provider, "edge_tts")
        self.assertEqual(project.subtitle_style_preset.font, "Be Vietnam Pro")
        self.assertEqual(project.subtitle_style_preset.size, 50)
        self.assertEqual(project.subtitle_style_preset.alignment, 2)
        self.assertEqual(project.subtitle_style_preset.pop_in_animation, "word_pop")

        self.assertTrue(project.audio_config.vocal_isolation_enabled)
        self.assertEqual(project.audio_config.target_lufs, -14.0)
        self.assertEqual(project.audio_config.max_tts_speed, 1.35)
        self.assertEqual(project.render_state.status, "success")
        self.assertEqual(project.render_state.progress_pct, 100.0)
        self.assertEqual(project.render_state.output_path, "C:/Videos/ep1.edited.mp4")

    def test_migrate_legacy_v2_project_without_mask(self) -> None:
        legacy = {
            "project_name": "Old Clip",
            "video": "C:/Old/clip.mp4",
            "crop_coords": {"crop_x": 0.1, "crop_y": 0.7, "crop_width": 0.8, "crop_height": 0.2},
            "editor_options": {"mask_mode": "none", "subtitle_position": "top", "subtitle_animation": "static",
                               "ducking_enabled": False},
        }
        project = migrate_v3_to_v4(legacy)
        self.assertTrue(project.project_id.startswith("legacy_"))
        self.assertEqual(len(project.ocr_zones), 1)
        self.assertEqual(project.blur_zones, [])
        self.assertEqual(project.subtitle_style_preset.alignment, 8)
        self.assertEqual(project.subtitle_style_preset.pop_in_animation, "none")
        self.assertEqual(project.audio_config.ducking_db, 0.0)

    def test_migrate_is_idempotent_on_v4_payload(self) -> None:
        v4 = sample_project_v4()
        migrated = migrate_v3_to_v4(v4.to_dict())
        self.assertEqual(migrated, v4)

    def test_migrate_rejects_future_v3_schema_version(self) -> None:
        manifest, _, _ = sample_v3_manifest()
        manifest["schema_version"] = 99
        with self.assertRaises(ContractValidationError):
            migrate_v3_to_v4(manifest)

    def test_migrate_v3_project_dir_is_strictly_read_only(self) -> None:
        manifest, _, _ = sample_v3_manifest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest["assets"]["video"] = str(root / "ep1.mp4")
            manifest["assets"]["raw_srt"] = str(root / "ep1.raw.srt")
            manifest["assets"]["translated_srt"] = str(root / "ep1.vi.srt")
            manifest_path = root / "ep1.project.json"
            raw_srt = root / "ep1.raw.srt"
            vi_srt = root / "ep1.vi.srt"

            manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            raw_bytes = "1\n00:00:01,000 --> 00:00:03,500\n你好世界\n".encode()
            vi_bytes = "1\n00:00:01,000 --> 00:00:03,500\nXin chào thế giới\n".encode()
            manifest_path.write_bytes(manifest_bytes)
            raw_srt.write_bytes(raw_bytes)
            vi_srt.write_bytes(vi_bytes)

            migrated = migrate_v3_project_dir(root)
            self.assertIsInstance(migrated, ProjectV4)
            self.assertEqual(len(migrated.cues), 1)
            self.assertEqual(migrated.cues[0].raw_text, "你好世界")
            self.assertEqual(migrated.cues[0].translated_text, "Xin chào thế giới")
            self.assertEqual(migrated.legacy_v3_manifest_path, str(manifest_path))

            # Verify zero bytes mutated on disk
            self.assertEqual(manifest_path.read_bytes(), manifest_bytes)
            self.assertEqual(raw_srt.read_bytes(), raw_bytes)
            self.assertEqual(vi_srt.read_bytes(), vi_bytes)
            self.assertFalse((root / "project.vss.json").exists())

    def test_migrate_v3_channel_preset_and_style_preset(self) -> None:
        manifest, _, _ = sample_v3_manifest()
        v3_preset = {
            "id": "chan_donghua",
            "name": "Kênh Tiên Hiệp",
            "description": "Preset gốc v3",
            "glossary_id": "g1",
            "editor_options": {**manifest["editor_options"], "crop_box": manifest["crop_box"]},
            "updated_at": "2026-12-01T00:00:00+00:00",
        }
        v3_glossary = {
            "id": "g1",
            "name": "Từ điển Tiên Hiệp",
            "style_note": "Xưng huynh đệ",
            "entries": [{"source": "萧炎", "target": "Tiêu Viêm", "note": "Main"}],
        }
        series = migrate_v3_channel_preset_to_series_profile(v3_preset, v3_glossary=v3_glossary)
        self.assertEqual(series.profile_id, "chan_donghua")
        self.assertEqual(series.series_name, "Kênh Tiên Hiệp")
        self.assertEqual(len(series.glossary), 1)
        self.assertEqual(series.glossary[0].target, "Tiêu Viêm")
        self.assertEqual(series.style_note, "Xưng huynh đệ")
        self.assertEqual(len(series.blur_zones), 1)

        style_file = migrate_v3_editor_options_to_style_preset(
            {**manifest["editor_options"], "crop_box": manifest["crop_box"]},
            name="Kênh Style",
            preset_id="style_chan",
        )
        self.assertEqual(style_file.preset_id, "style_chan")
        self.assertEqual(style_file.style.font, "Be Vietnam Pro")
        self.assertEqual(len(style_file.blur_zone_template), 1)


if __name__ == "__main__":
    unittest.main()
