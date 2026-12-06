"""Real OCR progress: the lines VideOCR prints are turned into a fraction of the run."""
import unittest
from pathlib import Path

from vietsub.services.ocr.videocr import videocr_progress

RECORDED = Path(__file__).parent / "fixtures" / "videocr" / "stdout-ch-8s.txt"


class VideocrProgressTests(unittest.TestCase):
    def test_each_kind_of_progress_line_maps_into_the_span_of_its_step(self):
        self.assertEqual(videocr_progress("Step 1/3: Processing video... Current: 00:00:00 / 00:00:08, Frame: 1"), 0.0)
        self.assertAlmostEqual(videocr_progress("Step 1/3: Processing video... Current: 00:01:00 / 00:02:00, Frame: 9"), 0.225)
        self.assertAlmostEqual(videocr_progress("Step 2/3: Performing Text-Detection on image 1 of 2"), 0.5)
        self.assertAlmostEqual(videocr_progress("Step 3/3: Performing OCR on image 3 of 15"), 0.64)
        self.assertEqual(videocr_progress("Step 3/3: Performing OCR on image 15 of 15"), 1.0)
        self.assertEqual(videocr_progress("Step 3/3: Performing OCR on image 99 of 15"), 1.0, "never past the end")

    def test_other_lines_and_unusable_numbers_report_nothing(self):
        for line in ("Starting PaddleOCR...", "Analyzing frame 16 of 20", "Generating subtitles...", "",
                     "Step 1/3: Processing video... Current: 00:00:01 / 00:00:00, Frame: 3",
                     "Step 3/3: Performing OCR on image 1 of 0", "Step 4/3: Performing OCR on image 1 of 2"):
            self.assertIsNone(videocr_progress(line), line)

    def test_a_recorded_run_of_the_real_cli_moves_forward_from_start_to_end(self):
        lines = RECORDED.read_text(encoding="utf-8").splitlines()
        fractions = [value for value in (videocr_progress(line) for line in lines) if value is not None]
        self.assertGreater(len(fractions), 25, "most lines of a real run are progress lines")
        self.assertEqual(fractions, sorted(fractions), "progress never goes backwards")
        self.assertEqual((fractions[0], fractions[-1]), (0.0, 1.0))
        self.assertTrue(any(0.45 <= value <= 0.55 for value in fractions), "the text-detection step is seen")


if __name__ == "__main__":
    unittest.main()
