"""One SRT grammar for the editor, TTS alignment and the ASS writer; only capacity differs."""
import tempfile
import time
import unittest
from pathlib import Path

import app
from vietsub import srt_utils
from vietsub.editor import alignment, subtitles


def srt(*cues):
    return "\n\n".join(f"{index}\n{timing}\n{text}" for index, timing, text in cues) + "\n"


class SharedGrammarTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="vietsub-srt-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def consumers(self, text):
        """Outcome of each consumer for the same text: a cue list or the exception it raised."""
        path = self.root / "clip.srt"
        path.write_bytes(text.encode("utf-8"))
        outcomes = {}
        for name, call in (("editor", lambda: srt_utils.parse_srt_text(text)),
                           ("tts", lambda: alignment.parse_srt(text)),
                           ("ass", lambda: [dict(zip(("index", "start_ms", "end_ms", "text"), cue))
                                            for cue in subtitles._parse_srt(path)])):
            try:
                outcomes[name] = call()
            except ValueError as error:
                outcomes[name] = error
        return outcomes

    def test_all_consumers_accept_the_same_files_with_the_same_result(self):
        accepted = {
            "one digit hour": srt((1, "0:00:01,000 --> 0:00:02,500", "Xin chào")),
            "dot milliseconds, BOM and CRLF": "\ufeff" + srt((7, "00:00:01.000 --> 00:00:02.000", "Dòng một\nDòng hai")).replace("\n", "\r\n"),
            "twelve digit index": srt((123456789012, "00:00:01,000 --> 00:00:02,000", "x")),
            "tab around the arrow": srt((1, "00:00:01,000\t-->\t00:00:02,000", "x")),
        }
        for label, text in accepted.items():
            with self.subTest(label):
                outcomes = self.consumers(text)
                self.assertIsInstance(outcomes["editor"], list, outcomes)
                self.assertEqual(outcomes["tts"], outcomes["editor"])
                self.assertEqual(outcomes["ass"], outcomes["editor"])
        cues = self.consumers(accepted["one digit hour"])["editor"]
        self.assertEqual(cues, [{"index": 1, "start_ms": 1000, "end_ms": 2500, "text": "Xin chào"}])

    def test_all_consumers_refuse_the_same_malformed_files(self):
        refused = {
            "timing line inside the text": "1\n00:00:01,000 --> 00:00:02,000\nmột\n2\n00:00:03,000 --> 00:00:04,000\nhai\n",
            "DEL character": srt((1, "00:00:01,000 --> 00:00:02,000", "a\x7fb")),
            "no-break space around the arrow": srt((1, "00:00:01,000\u00a0-->\u00a000:00:02,000", "x")),
            "thirteen digit index": srt((1234567890123, "00:00:01,000 --> 00:00:02,000", "x")),
            "duplicate index": srt((1, "00:00:01,000 --> 00:00:02,000", "a"), (1, "00:00:03,000 --> 00:00:04,000", "b")),
            "end before start": srt((1, "00:00:02,000 --> 00:00:01,000", "a")),
            "start going backwards": srt((1, "00:00:05,000 --> 00:00:06,000", "a"), (2, "00:00:01,000 --> 00:00:02,000", "b")),
            "empty text": "1\n00:00:01,000 --> 00:00:02,000\n\n",
            "only whitespace": " \n\t\n",
        }
        for label, text in refused.items():
            with self.subTest(label):
                outcomes = self.consumers(text)
                self.assertIsInstance(outcomes["editor"], srt_utils.SrtSyntaxError, outcomes)
                self.assertIsInstance(outcomes["tts"], alignment.AlignmentError, outcomes)
                self.assertIsInstance(outcomes["ass"], ValueError, outcomes)

    def test_only_capacity_limits_differ_between_consumers(self):
        many = srt(*[(n, f"00:{n // 60:02d}:{n % 60:02d},000 --> 00:{n // 60:02d}:{n % 60:02d},500", f"Câu {n}")
                     for n in range(1, 1002)])
        outcomes = self.consumers(many)
        self.assertEqual(len(outcomes["editor"]), 1001)
        self.assertEqual(len(outcomes["ass"]), 1001)
        self.assertIsInstance(outcomes["tts"], alignment.AlignmentError)
        with self.assertRaisesRegex(alignment.AlignmentError, r"^SRT exceeds 1000 cues$"):
            alignment.parse_srt(many)
        self.assertEqual(len(alignment.parse_srt(many, max_cues=2000)), 1001)
        late = srt((1, "02:00:00,000 --> 02:00:01,000", "muộn"))
        self.assertEqual(len(srt_utils.parse_srt_text(late)), 1)
        with self.assertRaisesRegex(alignment.AlignmentError, "excessive timing"):
            alignment.parse_srt(late)

    def test_empty_cues_are_kept_only_on_request_and_tts_text_lines_are_stripped(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\n\n2\n00:00:03,000 --> 00:00:04,000\n  Dòng một  \n  Dòng hai\n"
        with self.assertRaises(ValueError):
            srt_utils.parse_srt_text(text)
        editor = srt_utils.parse_srt_text(text, allow_empty=True)
        self.assertEqual([cue["text"] for cue in editor], ["", "Dòng một\n  Dòng hai"])
        spoken = alignment.parse_srt(text, allow_empty=True)
        self.assertEqual([cue["text"] for cue in spoken], ["", "Dòng một\nDòng hai"])

    def test_each_consumer_keeps_its_own_wording_and_the_error_carries_a_code(self):
        bad = srt((1, "00:00:01,000 -> 00:00:02,000", "x"))
        with self.assertRaises(srt_utils.SrtSyntaxError) as raised:
            srt_utils.parse_cues(bad)
        self.assertEqual((raised.exception.code, raised.exception.cue), ("timing_invalid", 1))
        self.assertEqual(str(raised.exception), "Mốc thời gian không hợp lệ ở câu 1.")
        with self.assertRaisesRegex(alignment.AlignmentError, r"^Cue 1: invalid SRT timestamps$"):
            alignment.parse_srt(bad)
        path = self.root / "bad.srt"
        path.write_bytes(bad.encode("utf-8"))
        with self.assertRaisesRegex(ValueError, r"^Invalid SRT timing in cue 1$"):
            subtitles._parse_srt(path)


class TolerantBlockReaderTests(unittest.TestCase):
    def test_app_keeps_its_old_names_as_aliases_of_srt_utils(self):
        for old, new in (("parse_srt_blocks", "parse_blocks"), ("srt_timestamp_milliseconds", "timecode_ms"),
                         ("validate_srt_structure", "validate_blocks"), ("srt_block_times", "block_times"),
                         ("format_srt_blocks", "format_blocks"), ("format_srt_timestamp", "format_timestamp_clamped"),
                         ("SRT_TIMECODE_PATTERN", "TIMECODE_PATTERN"), ("SRT_TIMECODE_LINE_PATTERN", "TIMECODE_LINE_PATTERN")):
            self.assertIs(getattr(app, old), getattr(srt_utils, new), old)

    def test_machine_output_is_split_leniently_and_never_raises(self):
        text = "1\n00:00:01,000-->00:00:02,000 X1:10\nXin chào\n\n2\n00:00:03.000 --> 00:00:04.000\nTạm biệt\n"
        blocks = srt_utils.parse_blocks(text)
        self.assertEqual(blocks, [("1", "00:00:01,000-->00:00:02,000 X1:10", "Xin chào"),
                                  ("2", "00:00:03.000 --> 00:00:04.000", "Tạm biệt")])
        self.assertEqual(srt_utils.block_times(blocks), [(1000, 2000), (3000, 4000)])
        self.assertEqual(srt_utils.validate_blocks(text), blocks)
        self.assertEqual(srt_utils.parse_blocks(srt_utils.format_blocks(blocks)), blocks)
        for malformed in ("", "không phải SRT", "1\n0:00:01,000 --> 0:00:02,000\nmột chữ số giờ\n",
                          "1\n00:00:01,000 --> 00:00:02,000\n\n"):
            self.assertEqual(srt_utils.parse_blocks(malformed), [])
        with self.assertRaisesRegex(ValueError, "không tăng dần"):
            srt_utils.validate_blocks("2\n00:00:01,000 --> 00:00:02,000\na\n\n1\n00:00:03,000 --> 00:00:04,000\nb\n")
        self.assertEqual(srt_utils.format_timestamp_clamped(-5), "00:00:00,000")
        self.assertEqual(srt_utils.format_timestamp_clamped(3_723_004.9), "01:02:03,004")

    def test_parse_srt_supports_custom_max_chars(self):
        cue = srt((1, "00:00:01,000 --> 00:00:02,000", "Xin chào"))
        self.assertEqual(len(alignment.parse_srt(cue, max_chars=len(cue))), 1)
        with self.assertRaisesRegex(alignment.AlignmentError, "exceeds"):
            alignment.parse_srt(cue, max_chars=len(cue) - 1)
        for bad in (0, -1, True):
            with self.subTest(bad=bad), self.assertRaises(alignment.AlignmentError):
                alignment.parse_srt(cue, max_chars=bad)

    def test_match_raw_cues_sliding_window_matches_reference_and_scales_linearly(self):
        def reference(vi_cues, raw_cues):
            if not raw_cues:
                return ["" for _ in vi_cues]
            out = []
            same_length = len(vi_cues) == len(raw_cues)
            for idx, cue in enumerate(vi_cues):
                v_start, v_end = cue["start_ms"], cue["end_ms"]
                overlaps, best_ov, best_text = [], 0, ""
                for raw in raw_cues:
                    if raw["end_ms"] <= v_start:
                        continue
                    if raw["start_ms"] >= v_end:
                        break
                    ov = min(v_end, raw["end_ms"]) - max(v_start, raw["start_ms"])
                    if ov > 0:
                        overlaps.append((ov, max(1, raw["end_ms"] - raw["start_ms"]), raw["text"]))
                        if ov > best_ov:
                            best_ov, best_text = ov, raw["text"]
                if overlaps:
                    significant = [t for ov, dur, t in overlaps if ov / dur >= 0.4]
                    out.append(" / ".join(significant[:3]) if len(significant) > 1 else best_text)
                elif same_length:
                    out.append(raw_cues[idx]["text"])
                else:
                    out.append("")
            return out

        cases = (
            # Spanning long banner cue + normal short cues + overlapping shrinking vi_cues
            (
                [{"start_ms": 500, "end_ms": 4500}, {"start_ms": 1000, "end_ms": 2500}, {"start_ms": 3000, "end_ms": 4000}],
                [
                    {"start_ms": 0, "end_ms": 10000, "text": "Banner"},
                    {"start_ms": 1000, "end_ms": 2000, "text": "One"},
                    {"start_ms": 3000, "end_ms": 4000, "text": "Two"},
                ],
            ),
            # Same-length fallback when no overlap exists
            (
                [{"start_ms": 0, "end_ms": 1000}, {"start_ms": 5000, "end_ms": 6000}],
                [{"start_ms": 2000, "end_ms": 3000, "text": "A"}, {"start_ms": 7000, "end_ms": 8000, "text": "B"}],
            ),
            # Multi-cue merge (>1 significant overlaps capped at 3)
            (
                [{"start_ms": 0, "end_ms": 4000}],
                [{"start_ms": i * 1000, "end_ms": (i + 1) * 1000, "text": f"R{i}"} for i in range(4)],
            ),
            # Unsorted vi_cues fallback
            (
                [{"start_ms": 3000, "end_ms": 4000}, {"start_ms": 1000, "end_ms": 2000}],
                [{"start_ms": 1000, "end_ms": 2000, "text": "First"}, {"start_ms": 3000, "end_ms": 4000, "text": "Second"}],
            ),
        )
        for vi_cues, raw_cues in cases:
            self.assertEqual(srt_utils.match_raw_cues(vi_cues, raw_cues), reference(vi_cues, raw_cues))

        large_raw = [{"start_ms": i * 1000, "end_ms": i * 1000 + 800, "text": f"R{i}"} for i in range(10_000)]
        large_vi = [{"start_ms": i * 1000 + 100, "end_ms": i * 1000 + 700} for i in range(10_000)]
        started = time.monotonic()
        aligned = srt_utils.match_raw_cues(large_vi, large_raw)
        elapsed = time.monotonic() - started
        self.assertEqual((aligned[0], aligned[-1], len(aligned)), ("R0", "R9999", 10_000))
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
