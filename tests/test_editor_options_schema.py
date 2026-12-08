"""Auto Edit options are validated by one declarative schema, in a fixed reporting order."""
import unittest

from vietsub.editor import options
from vietsub.editor.options import normalize

CROP = {"x": 0.1, "y": 0.7, "width": 0.8, "height": 0.2}


class OptionsSchemaTests(unittest.TestCase):
    def test_every_option_except_the_crop_box_has_exactly_one_rule(self):
        keys = [key for key, _ in options.SCHEMA]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), set(options.DEFAULTS) - {"crop_box"})

    def test_the_defaults_satisfy_their_own_rules(self):
        for key, rule in options.SCHEMA:
            with self.subTest(key=key):
                rule.check(key, options.DEFAULTS[key])

    def test_each_kind_of_rule_rejects_a_wrong_value_with_its_own_message(self):
        cases = (
            ("encoder", "vp9", r"^encoder: giá trị không được hỗ trợ\.$"),
            ("encoder", 1, r"^encoder: giá trị không được hỗ trợ\.$"),
            ("font_size", 121, r"^font_size phải là số hữu hạn từ 12 đến 120\.$"),
            ("font_size", True, r"^font_size phải là số hữu hạn"),
            ("speed", float("nan"), r"^speed phải là số hữu hạn từ 0\.5 đến 2\.$"),
            ("bgm_volume", 10 ** 400, r"^bgm_volume phải là số hữu hạn"),
            ("ducking_enabled", "false", r"^ducking_enabled phải là boolean\.$"),
            ("output_height", 1080, r"^Chiều cao khung dọc phải là 720, 1280 hoặc 1920\.$"),
            ("output_height", 1280.0, r"^Chiều cao khung dọc"),
            ("subtitle_max_words_per_chunk", 9, r"^subtitle_max_words_per_chunk phải là số nguyên từ 2 đến 8\.$"),
            ("text_color", "#fff", r"^text_color phải là màu #RRGGBB\.$"),
            ("banner_text", "a" * 201, r"^banner_text: chuỗi không hợp lệ hoặc quá dài\.$"),
            ("tts_voice", "bell\x07", r"^tts_voice: chuỗi không hợp lệ hoặc quá dài\.$"),
        )
        for key, value, message in cases:
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, message):
                normalize({key: value}, inherited_crop=CROP)
        self.assertEqual(normalize({"banner_text": "dòng 1\n\tdòng 2"})["banner_text"], "dòng 1\n\tdòng 2")

    def test_problems_are_reported_in_schema_order_then_the_dependent_rules(self):
        several = {"text_color": "red", "font_size": 999, "encoder": "vp9", "tts_enabled": True}
        with self.assertRaisesRegex(ValueError, "^encoder:"):
            normalize(several, inherited_crop=CROP)
        del several["encoder"]
        with self.assertRaisesRegex(ValueError, "^font_size "):
            normalize(several, inherited_crop=CROP)
        del several["font_size"]
        with self.assertRaisesRegex(ValueError, "^text_color "):
            normalize(several, inherited_crop=CROP)
        del several["text_color"]
        with self.assertRaisesRegex(ValueError, "^Hãy chọn giọng đọc"):
            normalize(several, inherited_crop=CROP)

    def test_capcut_subtitle_defaults_aliases_and_legacy_compatibility(self):
        fresh = normalize({}, inherited_crop=CROP)
        self.assertEqual(fresh["font"], "Anton")
        self.assertEqual(fresh["subtitle_preset"], "capcut")
        self.assertEqual(fresh["case_mode"], "original")
        self.assertEqual(fresh["border_style"], "auto")
        self.assertEqual(fresh["outline_color"], "#000000")
        self.assertEqual(fresh["outline"], 3)

        aliased = normalize({"primary_color": "#ffee00", "outline_width": 4.5, "case_mode": "upper", "border_style": "outline"}, inherited_crop=CROP)
        self.assertEqual(aliased["text_color"], "#ffee00")
        self.assertEqual(aliased["outline"], 4.5)
        self.assertNotIn("primary_color", aliased)
        self.assertNotIn("outline_width", aliased)
        with self.assertRaisesRegex(ValueError, "primary_color và text_color"):
            normalize({"primary_color": "#ffffff", "text_color": "#000000"}, inherited_crop=CROP)
        with self.assertRaisesRegex(ValueError, "outline_width và outline"):
            normalize({"outline_width": 4, "outline": 2}, inherited_crop=CROP)

        # Old saved project manifests keep their font, preset, outline, and back_color-matched outline_color.
        legacy = normalize({}, base={"font": "Be Vietnam Pro", "subtitle_preset": "social", "outline": 2, "back_color": "#112233"}, inherited_crop=CROP)
        self.assertEqual(legacy["font"], "Be Vietnam Pro")
        self.assertEqual(legacy["subtitle_preset"], "social")
        self.assertEqual(legacy["outline"], 2)
        self.assertEqual(legacy["outline_color"], "#112233")

    def test_pitch_semitones_and_tts_pitch_share_single_source_of_truth(self):
        # Legacy divergent manifest (top=0, bottom=+4) reconciles cleanly to +4 on both fields.
        divergent = normalize({}, base={"pitch_semitones": 0, "tts_pitch": 4}, inherited_crop=CROP)
        self.assertEqual((divergent["pitch_semitones"], divergent["tts_pitch"]), (4, 4))
        # Explicitly setting pitch_semitones=0 clears both fields back to 0.
        cleared = normalize({"pitch_semitones": 0}, base=divergent, inherited_crop=CROP)
        self.assertEqual((cleared["pitch_semitones"], cleared["tts_pitch"]), (0, 0))
        # Legacy caller updating only tts_pitch stays synced with pitch_semitones.
        by_tts = normalize({"tts_pitch": -2}, base=cleared, inherited_crop=CROP)
        self.assertEqual((by_tts["pitch_semitones"], by_tts["tts_pitch"]), (-2, -2))
        # Incoming conflicting pair is rejected rather than silently stacking or diverging.
        with self.assertRaisesRegex(ValueError, "tts_pitch và pitch_semitones"):
            normalize({"pitch_semitones": 0, "tts_pitch": 4}, inherited_crop=CROP)


if __name__ == "__main__":
    unittest.main()
