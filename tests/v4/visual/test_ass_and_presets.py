"""Tests for CapCut-style AssSubtitleEngine and StylePresetManager (5 builtins, CRUD, JSON Import/Export, Font check)."""
from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from vietsub.v4.contracts.common import ContractValidationError
from vietsub.v4.contracts.project import (
    CueV4,
    KeywordHighlight,
    ProjectV4,
    SafeZone,
    SubtitleStylePreset,
    VideoMeta,
)
from vietsub.v4.contracts.style_preset import StylePresetFileV4
from vietsub.v4.interfaces.storage import IStylePresetRepository
from vietsub.v4.mocks.fixtures import sample_project_v4
from vietsub.v4.visual.ass_engine import (
    CAPCUT_POP_IN_TAG,
    FADE_ANIMATION_TAG,
    AssSubtitleEngine,
    apply_case_mode,
    compute_safe_zone_layout,
    escape_ass_text,
    format_ass_timestamp,
    hex_to_ass_bgr,
    hex_to_ass_style_color,
)
from vietsub.v4.visual.style_presets import (
    BUILTIN_PRESET_IDS,
    StylePresetManager,
    WindowsFontChecker,
    builtin_style_presets,
)


class AssSubtitleEngineTests(unittest.TestCase):
    def test_hex_to_ass_bgr_and_style_color_conversion(self) -> None:
        self.assertEqual(hex_to_ass_bgr("#ffffff"), "&H00FFFFFF&")
        self.assertEqual(hex_to_ass_bgr("#ffd54a"), "&H004AD5FF&")
        self.assertEqual(hex_to_ass_bgr("#ff0000"), "&H000000FF&")
        self.assertEqual(hex_to_ass_bgr("#00ff00"), "&H0000FF00&")
        self.assertEqual(hex_to_ass_bgr("#0000ff"), "&H00FF0000&")
        self.assertEqual(hex_to_ass_style_color("#ffd54a", alpha=0), "&H004AD5FF")
        self.assertEqual(hex_to_ass_style_color("#112233", alpha=0x55), "&H55332211")
        with self.assertRaises(ValueError):
            hex_to_ass_bgr("not-a-color")
        with self.assertRaises(ValueError):
            hex_to_ass_style_color("#12345")

    def test_escape_ass_text_timestamps_and_case_modes(self) -> None:
        self.assertEqual(escape_ass_text("a{b}c\\Nd\ne"), "a\\{b\\}c\\\u2060Nd\\Ne")
        with self.assertRaises(ValueError):
            escape_ass_text("bad\x07bell")
        self.assertEqual(format_ass_timestamp(0), "0:00:00.00")
        self.assertEqual(format_ass_timestamp(3_661_234, ceil_cs=False), "1:01:01.23")
        self.assertEqual(format_ass_timestamp(3_661_234, ceil_cs=True), "1:01:01.24")
        self.assertEqual(apply_case_mode("Xin chào", "upper"), "XIN CHÀO")
        self.assertEqual(apply_case_mode("Xin chào", "lower"), "xin chào")
        self.assertEqual(apply_case_mode("xin chào bạn", "sentence"), "Xin chào bạn")
        self.assertEqual(apply_case_mode("xin chào", "title"), "Xin Chào")

    def test_utf8_bom_pop_in_keyword_colors_and_rounded_box(self) -> None:
        project = sample_project_v4()
        engine = AssSubtitleEngine(enable_rounded_box_bg=True)
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "subtitles.ass"
            written = engine.write_ass_file(project, out_path)
            raw_bytes = Path(written).read_bytes()
            # MUST start with UTF-8 BOM for Windows libass compatibility.
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            text = raw_bytes.decode("utf-8-sig")

        self.assertIn("PlayResX: 1920", text)
        self.assertIn("PlayResY: 1080", text)
        self.assertIn(CAPCUT_POP_IN_TAG, text)
        # Highlight #ffd54a -> &H004AD5FF&, primary #ffffff -> &H00FFFFFF&.
        self.assertIn(r"{\c&H004AD5FF&}Hà Đông{\c&H00FFFFFF&}", text)

        # Animation toggle: fade, karaoke, none, and rounded box Layer 0.
        proj_box = copy.deepcopy(project)
        proj_box.subtitle_style_preset.border_style = "box"
        proj_box.subtitle_style_preset.pop_in_animation = "fade"
        box_ass = engine.render_ass_content(proj_box)
        self.assertIn(FADE_ANIMATION_TAG, box_ass)
        self.assertNotIn(CAPCUT_POP_IN_TAG, box_ass)
        self.assertIn("Dialogue: 0,", box_ass)  # Layer-0 rounded box background
        self.assertIn(r"\p1", box_ass)

        proj_karaoke = copy.deepcopy(project)
        proj_karaoke.subtitle_style_preset.pop_in_animation = "karaoke_highlight"
        karaoke_ass = engine.render_ass_content(proj_karaoke)
        self.assertIn(r"\kf", karaoke_ass)

        proj_none = copy.deepcopy(project)
        proj_none.subtitle_style_preset.pop_in_animation = "none"
        none_ass = engine.render_ass_content(proj_none)
        self.assertNotIn(CAPCUT_POP_IN_TAG, none_ass)
        self.assertNotIn(FADE_ANIMATION_TAG, none_ass)

    def test_safe_zone_automatic_16x9_vs_9x16(self) -> None:
        style = SubtitleStylePreset(
            margin_l=20,
            margin_r=20,
            margin_v=20,
            safe_zone=SafeZone(top_pct=0.05, bottom_pct=0.08, left_pct=0.04, right_pct=0.04),
        )
        landscape = compute_safe_zone_layout(VideoMeta(width=1920, height=1080), style)
        self.assertEqual(landscape.aspect_profile, "landscape_16x9")
        self.assertGreaterEqual(landscape.margin_v, round(1080 * 0.10))
        self.assertGreaterEqual(landscape.margin_l, round(1920 * 0.05))

        portrait = compute_safe_zone_layout(VideoMeta(width=1080, height=1920), style)
        self.assertEqual(portrait.aspect_profile, "portrait_9x16")
        # 9:16 TikTok/Reels/Shorts safe zone protects right icon rail (>=14%) and bottom UI (>=20%).
        self.assertGreaterEqual(portrait.margin_r, round(1080 * 0.14))
        self.assertGreaterEqual(portrait.margin_v, round(1920 * 0.20))

        square_top = compute_safe_zone_layout(
            VideoMeta(width=1080, height=1080),
            SubtitleStylePreset(alignment=8, margin_v=10),
        )
        self.assertEqual(square_top.aspect_profile, "square")
        self.assertGreaterEqual(square_top.margin_v, round(1080 * 0.08))

        # Verify keyword spanning across a newline still receives inline color tags.
        proj_wrap = ProjectV4(
            project_id="proj_kw_wrap",
            video_meta=VideoMeta(width=1920, height=1080),
            cues=[
                CueV4(
                    id="c1",
                    index=1,
                    start_ms=0,
                    end_ms=2000,
                    translated_text="Tuyệt kỹ Phật Nộ Hỏa Liên bùng nổ!",
                    formatted_lines=["Tuyệt kỹ Phật Nộ", "Hỏa Liên bùng nổ!"],
                    keywords=[KeywordHighlight(word="Phật Nộ Hỏa Liên", color="#ffd54a")],
                ),
            ],
            subtitle_style_preset=SubtitleStylePreset(case_mode="upper", pop_in_animation="none"),
        )
        wrapped_ass = AssSubtitleEngine().render_ass_content(proj_wrap)
        self.assertIn(r"{\c&H004AD5FF&}PHẬT NỘ\NHỎA LIÊN{\c&H00FFFFFF&}", wrapped_ass)

    def test_anti_overlap_stacking_and_speaker_outline_differentiation(self) -> None:
        project = ProjectV4(
            project_id="proj_overlap",
            video_meta=VideoMeta(width=1920, height=1080, fps=30.0, duration_ms=10_000),
            cues=[
                CueV4(
                    id="cue_1",
                    index=1,
                    start_ms=1000,
                    end_ms=4000,
                    translated_text="Tiêu Viêm: Ta sẽ không lùi bước!",
                    formatted_lines=["Tiêu Viêm: Ta sẽ không lùi bước!"],
                    speaker_id="SPK_01",
                    character_name="Tiêu Viêm",
                ),
                CueV4(
                    id="cue_2",
                    index=2,
                    start_ms=2000,
                    end_ms=4500,
                    translated_text="Dược Lão: Tiểu tử, bình tĩnh lại!",
                    formatted_lines=["Dược Lão: Tiểu tử, bình tĩnh lại!"],
                    speaker_id="SPK_02",
                    character_name="Dược Lão",
                ),
                CueV4(
                    id="cue_3",
                    index=3,
                    start_ms=5000,
                    end_ms=7000,
                    translated_text="Sau khi hết nói chồng, quay về tầng thấp nhất.",
                    formatted_lines=["Sau khi hết nói chồng, quay về tầng thấp nhất."],
                    speaker_id="SPK_01",
                    character_name="Tiêu Viêm",
                ),
            ],
            subtitle_style_preset=SubtitleStylePreset(
                font="Anton",
                size=52,
                alignment=2,
                pop_in_animation="none",
            ),
        )
        ass_text = AssSubtitleEngine().render_ass_content(project)
        dialogues = [line for line in ass_text.splitlines() if line.startswith("Dialogue: 1,")]
        self.assertEqual(len(dialogues), 3)

        # Parse MarginV (field index 7) for each Dialogue line.
        margin_v_0 = int(dialogues[0].split(",")[7])
        margin_v_1 = int(dialogues[1].split(",")[7])
        margin_v_2 = int(dialogues[2].split(",")[7])

        # Overlapping speaker 2 MUST be stacked vertically above speaker 1!
        self.assertGreater(margin_v_1, margin_v_0)
        # Non-overlapping cue 3 returns to base track!
        self.assertEqual(margin_v_2, margin_v_0)
        # Overlapping second speaker gets a distinct subtle outline tint (\3c&H...&).
        self.assertIn(r"\3c&H00", dialogues[1])

        # Also test middle-aligned overlap (\pos override).
        project_mid = copy.deepcopy(project)
        project_mid.subtitle_style_preset.alignment = 5
        mid_ass = AssSubtitleEngine().render_ass_content(project_mid)
        self.assertIn(r"\pos(", mid_ass)


class StylePresetManagerTests(unittest.TestCase):
    def test_five_builtin_presets_exist_and_validate(self) -> None:
        builtins = builtin_style_presets()
        self.assertGreaterEqual(len(builtins), 5)
        ids = {preset.preset_id for preset in builtins}
        for required_id in BUILTIN_PRESET_IDS:
            self.assertIn(required_id, ids)

    def test_crud_persistence_and_json_import_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_fonts_dir = Path(tmp) / "fonts"
            fake_fonts_dir.mkdir()
            (fake_fonts_dir / "Arial.ttf").write_bytes(b"fake-ttf")
            (fake_fonts_dir / "segoeui.ttf").write_bytes(b"fake-ttf")

            checker = WindowsFontChecker(font_dirs=[fake_fonts_dir], extra_font_names=["Be Vietnam Pro"])
            self.assertTrue(checker.is_font_available("Arial"))
            self.assertTrue(checker.is_font_available("Be Vietnam Pro"))
            checker.refresh()
            self.assertTrue(checker.is_font_available("Arial"))
            missing = checker.check_font("Anton")
            self.assertFalse(missing.available)
            self.assertTrue(len(missing.fallback_suggestions) >= 1)
            self.assertIn("Segoe UI", missing.fallback_suggestions)

            # System font checker default instantiation works cleanly on Windows.
            sys_checker = WindowsFontChecker()
            _ = sys_checker.check_font("Segoe UI")

            store_dir = Path(tmp) / "presets"
            manager = StylePresetManager(storage_dir=store_dir, font_checker=checker)
            self.assertIsInstance(manager, IStylePresetRepository)
            self.assertEqual(len(manager.list_all()), 5)
            self.assertFalse(manager.check_preset_font(manager.list_all()[0]).available)
            self.assertTrue(manager.check_preset_font(SubtitleStylePreset(font="Arial")).available)

            # Create brand-new preset via create().
            brand_new = copy.deepcopy(builtin_style_presets()[0])
            brand_new.preset_id = "brand_new_preset"
            brand_new.name = "Brand New"
            created = manager.create(brand_new)
            self.assertEqual(created.preset_id, "brand_new_preset")
            self.assertTrue(manager.delete("brand_new_preset"))

            # Export JSON string + re-import with new ID.
            exported_json = manager.export_json("donghua_gold_glow")
            exported_obj = StylePresetFileV4.from_json(exported_json)
            self.assertEqual(exported_obj.preset_id, "donghua_gold_glow")
            self.assertTrue(bool(exported_obj.exported_at))

            custom = copy.deepcopy(exported_obj)
            custom.preset_id = "my_custom_gold"
            custom.name = "My Custom Gold"
            import_res = manager.import_json(custom.to_json())
            self.assertEqual(import_res.preset.preset_id, "my_custom_gold")
            # Anton is missing in fake_fonts_dir -> emits helpful fallback warning!
            self.assertFalse(import_res.font_check.available)
            self.assertEqual(len(import_res.warnings), 1)
            self.assertTrue((store_dir / "my_custom_gold.style_preset.json").is_file())

            # Export to file + import from file round-trip.
            export_file = Path(tmp) / "shared.style_preset.json"
            manager.export_to_file("tiktok_9x16_safe", export_file)
            self.assertTrue(export_file.is_file())
            reimported = manager.import_from_file(export_file, overwrite=True)
            self.assertEqual(reimported.preset.preset_id, "tiktok_9x16_safe")

            # Duplicate create / overwrite=False rejected cleanly.
            with self.assertRaises(ContractValidationError):
                manager.create(custom)
            with self.assertRaises(ContractValidationError):
                manager.import_json(custom.to_json(), overwrite=False)

            # Update & reload from disk.
            custom.description = "Updated description"
            manager.update(custom)
            reloaded = StylePresetManager(storage_dir=store_dir, font_checker=checker, seed_builtins=False)
            loaded_custom = reloaded.get("my_custom_gold")
            self.assertIsNotNone(loaded_custom)
            if loaded_custom is not None:
                self.assertEqual(loaded_custom.description, "Updated description")

            # Delete removes from memory and disk.
            self.assertTrue(manager.delete("my_custom_gold"))
            self.assertIsNone(manager.get("my_custom_gold"))
            self.assertFalse((store_dir / "my_custom_gold.style_preset.json").exists())

            # Missing preset update / export raises KeyError; bad JSON raises ContractValidationError.
            with self.assertRaises(KeyError):
                manager.export_json("does_not_exist")
            with self.assertRaises(KeyError):
                manager.update(custom)
            with self.assertRaises(ContractValidationError):
                manager.import_json('{"format": "wrong", "version": "4.0"}')
            with self.assertRaises(ContractValidationError):
                manager.get("../traversal")


if __name__ == "__main__":
    unittest.main()
