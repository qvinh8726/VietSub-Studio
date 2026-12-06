"""SRT files written by other tools, through the app's single reader and its three consumers."""
import unittest
from pathlib import Path

from vietsub.core import srt_utils
from vietsub.editor import alignment, subtitles

FIXTURES = Path(__file__).parent / "fixtures" / "srt"

#: file -> (number of cues, end of the last cue in ms, a text the reader must return unchanged)
ACCEPTED = {
    "ffmpeg-from-ass.srt": (4, 3_725_000, '<font size="48">{\\an8}Dòng ở trên cùng\nDòng thứ hai</font>'),
    "ffmpeg-from-webvtt.srt": (3, 9_000, "Dòng thứ nhất\nDòng thứ hai"),
    "ffmpeg-from-mp4-track.srt": (3, 9_000, "Có người nói"),
    "subtitle-edit-bom-crlf.srt": (3, 8_000, "<i>Dòng nghiêng</i>\nvà dòng thứ hai"),
    "whisper-lf-no-final-newline.srt": (3, 7_000, "Kết thúc."),
    "rolling-captions-overlap.srt": (3, 6_000, "phụ đề cuộn\ndòng kế tiếp"),
    "dot-separator-short-hours.srt": (2, 4_000, "Giờ một chữ số, dấu chấm"),
    "index-gaps-extra-blank-lines.srt": (3, 6_000, "Câu bốn (đã xoá câu 2 và 3)"),
}
#: file -> the code the reader refuses it with
REFUSED = {
    "refused-coordinates-after-timing.srt": "timing_invalid",
    "refused-cue-without-text.srt": "block_shape",
    "refused-starts-go-backwards.srt": "timing_order",
    "refused-duplicate-index.srt": "index_invalid",
    "refused-missing-blank-line.srt": "missing_separator",
    "refused-end-before-start.srt": "timing_order",
}


def read(name):
    return (FIXTURES / name).read_bytes().decode("utf-8-sig")


class ForeignToolSrtTests(unittest.TestCase):
    def test_every_fixture_is_listed(self):
        on_disk = {path.name for path in FIXTURES.glob("*.srt")}
        self.assertEqual(on_disk, set(ACCEPTED) | set(REFUSED))

    def test_the_byte_level_variants_really_are_in_the_files(self):
        raw = (FIXTURES / "subtitle-edit-bom-crlf.srt").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw, "BOM and CRLF survive the checkout")
        self.assertNotIn(b"\r", (FIXTURES / "whisper-lf-no-final-newline.srt").read_bytes())
        self.assertFalse((FIXTURES / "whisper-lf-no-final-newline.srt").read_bytes().endswith(b"\n"))

    def test_exports_of_other_tools_are_read_completely_and_identically_by_every_consumer(self):
        for name, (count, end_ms, text) in ACCEPTED.items():
            with self.subTest(name=name):
                cues = srt_utils.parse_cues(read(name))
                self.assertEqual((len(cues), cues[-1]["end_ms"]), (count, end_ms))
                self.assertIn(text, [cue["text"] for cue in cues])
                self.assertEqual(srt_utils.parse_srt_text(read(name)), cues, "the SRT editor")
                self.assertEqual([(cue["index"], cue["start_ms"], cue["end_ms"]) for cue in alignment.parse_srt(read(name))],
                                 [(cue["index"], cue["start_ms"], cue["end_ms"]) for cue in cues], "TTS alignment")
                self.assertEqual(subtitles._parse_srt(FIXTURES / name),
                                 [(cue["index"], cue["start_ms"], cue["end_ms"], cue["text"]) for cue in cues],
                                 "the ASS writer")
                # What the app writes back is canonical and reads back to the same cues.
                again = srt_utils.parse_cues(srt_utils.serialize_srt(srt_utils.validate_cues(cues)))
                self.assertEqual([(cue["start_ms"], cue["end_ms"], cue["text"]) for cue in again],
                                 [(cue["start_ms"], cue["end_ms"], cue["text"]) for cue in cues])

    def test_shapes_the_reader_cannot_trust_are_refused_by_every_consumer_with_the_cue_named(self):
        for name, code in REFUSED.items():
            with self.subTest(name=name):
                with self.assertRaises(srt_utils.SrtSyntaxError) as refused:
                    srt_utils.parse_cues(read(name))
                self.assertEqual(refused.exception.code, code)
                self.assertIsNotNone(refused.exception.position, "the message can point at the block")
                with self.assertRaises(ValueError):
                    srt_utils.parse_srt_text(read(name))
                with self.assertRaises(alignment.AlignmentError):
                    alignment.parse_srt(read(name))
                with self.assertRaises(ValueError):
                    subtitles._parse_srt(FIXTURES / name)


if __name__ == "__main__":
    unittest.main()
