"""vietsub.core.subtitle_ops: export formats, editing operations and readability checks."""
import copy
import unittest

from vietsub.core import srt_utils
from vietsub.core import subtitle_ops as ops


def cue(index, start, end, text):
    return {"index": index, "start_ms": start, "end_ms": end, "text": text}


CUES = [cue(1, 1000, 3000, "Xin chào các bạn"), cue(2, 3500, 5000, "Hôm nay trời đẹp\nquá"), cue(3, 9000, 9400, "Tạm biệt")]


class ExportTests(unittest.TestCase):
    def test_webvtt_uses_dot_milliseconds_and_escapes_markup(self):
        text = ops.to_webvtt([cue(7, 3_723_004, 3_725_000, "a < b & <i>c</i>\ndòng hai")])
        self.assertEqual(text, "WEBVTT\n\n7\n01:02:03.004 --> 01:02:05.000\na &lt; b &amp; &lt;i&gt;c&lt;/i&gt;\ndòng hai\n")
        self.assertEqual(ops.to_webvtt([]), "WEBVTT\n")
        self.assertNotIn("-->", ops.to_webvtt([cue(1, 0, 1, "a --> b")]).split("\n")[4])

    def test_bilingual_puts_the_second_language_on_one_line_and_round_trips_as_srt(self):
        merged = ops.to_bilingual(CUES, ["大家好", "今天天气\n很好", ""])
        self.assertEqual([item["text"] for item in merged],
                         ["Xin chào các bạn\n大家好", "Hôm nay trời đẹp\nquá\n今天天气 很好", "Tạm biệt"])
        self.assertEqual(ops.to_bilingual(CUES[:1], ["大家好"], other_first=True)[0]["text"], "大家好\nXin chào các bạn")
        self.assertEqual(srt_utils.parse_srt_text(srt_utils.serialize_srt(merged)), merged)
        with self.assertRaisesRegex(ValueError, "không khớp"):
            ops.to_bilingual(CUES, ["chỉ một"])


class EditingTests(unittest.TestCase):
    def setUp(self):
        self.before = copy.deepcopy(CUES)

    def tearDown(self):
        self.assertEqual(CUES, self.before, "operations must not change their input")

    def test_shift_moves_a_range_and_refuses_to_break_order_or_go_negative(self):
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in ops.shift(CUES, 250)],
                         [(1250, 3250), (3750, 5250), (9250, 9650)])
        self.assertEqual([c["start_ms"] for c in ops.shift(CUES, -400, first=1, last=1)], [1000, 3100, 9000])
        self.assertEqual(ops.shift([], 100), [])
        for arguments, message in (((-1001,), "trước mốc 0"), ((-3000, ), "trước mốc 0"), ((6000,), None)):
            if message:
                with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, message):
                    ops.shift(CUES, *arguments)
        with self.assertRaisesRegex(ValueError, "đảo thứ tự"):
            ops.shift(CUES, 6000, first=1, last=1)          # cue 2 would start after cue 3
        with self.assertRaisesRegex(ValueError, "đảo thứ tự"):
            ops.shift(CUES, -3000, first=1, last=1)         # cue 2 would start before cue 1
        with self.assertRaises(ValueError):
            ops.shift(CUES, 10, first=2, last=1)

    def test_split_divides_time_by_text_length_and_renumbers(self):
        result = ops.split_cue(CUES, 0, 8)                  # "Xin chào" | "các bạn"
        self.assertEqual([(c["index"], c["text"]) for c in result],
                         [(1, "Xin chào"), (2, "các bạn"), (3, "Hôm nay trời đẹp\nquá"), (4, "Tạm biệt")])
        self.assertEqual((result[0]["start_ms"], result[0]["end_ms"], result[1]["start_ms"], result[1]["end_ms"]),
                         (1000, 2067, 2067, 3000))
        timed = ops.split_cue(CUES, 0, 8, at_ms=1500)
        self.assertEqual((timed[0]["end_ms"], timed[1]["start_ms"]), (1500, 1500))
        for arguments in ((0, 0), (0, 16), (0, 8, 1000), (0, 8, 3000), (5, 2)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                ops.split_cue(CUES, arguments[0], arguments[1], at_ms=arguments[2] if len(arguments) > 2 else None)
        with self.assertRaisesRegex(ValueError, "quá ngắn"):
            ops.split_cue([cue(1, 10, 11, "ab cd")], 0, 2)

    def test_merge_joins_neighbours_and_split_then_merge_restores_the_cue(self):
        merged = ops.merge_cues(CUES, 0)
        self.assertEqual(merged, [cue(1, 1000, 5000, "Xin chào các bạn Hôm nay trời đẹp\nquá"), cue(2, 9000, 9400, "Tạm biệt")])
        self.assertEqual(ops.merge_cues(CUES, 0, 3, separator="\n")[0]["text"].count("\n"), 3)
        self.assertEqual(ops.merge_cues(ops.split_cue(CUES, 0, 8), 0), CUES)
        for arguments in ((2,), (0, 1), (0, 4), (-1,)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                ops.merge_cues(CUES, *arguments)
        with self.assertRaises(ValueError):
            ops.merge_cues(CUES, 0, separator=" | ")


class ReadabilityTests(unittest.TestCase):
    def test_reading_speed_ignores_tags_and_counts_a_line_break_as_one_space(self):
        self.assertEqual(ops.visible_length("<i>Xin</i> {\\an8}chào\ncác  bạn"), len("Xin chào các bạn"))
        self.assertEqual(ops.reading_speed(cue(1, 0, 2000, "Xin chào các bạn")), 8.0)
        with self.assertRaises(ValueError):
            ops.reading_speed(cue(1, 5, 5, "x"))

    def test_analysis_reports_each_kind_of_problem_and_nothing_for_good_cues(self):
        self.assertEqual(ops.analyze(CUES[:2]), [])
        problems = [cue(1, 0, 800, "Câu này dài quá nên không ai đọc kịp trong tám trăm mili giây"),
                    cue(2, 700, 1000, "ngắn"),
                    cue(3, 2000, 10000, "một\nhai\nba"),
                    cue(4, 20000, 23000, "x" * 43)]
        report = {entry["index"]: entry for entry in ops.analyze(problems)}
        self.assertEqual(report[1]["issues"], ["cps", "line_length", "overlap"])
        self.assertEqual(report[1]["cps"], 76.2)
        self.assertEqual(report[2]["issues"], ["too_short"])
        self.assertEqual(report[3]["issues"], ["line_count", "too_long"])
        self.assertEqual(report[4]["issues"], ["line_length"])
        self.assertEqual([entry["position"] for entry in ops.analyze(problems)], [0, 1, 2, 3])
        self.assertEqual(ops.analyze(problems[3:], max_line_chars=50), [])

    def test_extending_uses_only_the_silence_before_the_next_cue(self):
        fast = [cue(1, 0, 500, "x" * 40),        # needs 2000 ms at 20 cps; next starts at 1000
                cue(2, 1000, 1200, "y" * 40),    # needs 2000 ms; next starts at 10000
                cue(3, 10000, 10100, "z" * 400)]  # last cue: capped at the maximum duration
        result = ops.extend_for_reading_speed(fast)
        self.assertEqual([(c["start_ms"], c["end_ms"]) for c in result], [(0, 920), (1000, 3000), (10000, 17000)])
        self.assertEqual(ops.extend_for_reading_speed(CUES[:2]), CUES[:2], "comfortable cues are left alone")
        tight = [cue(1, 0, 500, "x" * 40), cue(2, 520, 900, "ok")]
        self.assertEqual(ops.extend_for_reading_speed(tight)[0]["end_ms"], 500, "no silence, no change")
        with self.assertRaises(ValueError):
            ops.extend_for_reading_speed(fast, max_cps=0)


if __name__ == "__main__":
    unittest.main()
