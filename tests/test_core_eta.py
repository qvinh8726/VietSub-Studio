"""Job progress and remaining time: step spans, learned step rates and the estimate."""
import unittest

from vietsub.core.eta import StepRates, overall_fraction, remaining_seconds


class EtaTests(unittest.TestCase):
    def test_the_progress_bar_moves_inside_the_span_of_the_running_step(self):
        self.assertEqual(overall_fraction("resolve", None), 0.0)
        self.assertAlmostEqual(overall_fraction("download", 0.5), 0.11)
        self.assertAlmostEqual(overall_fraction("ocr", None), 0.2)
        self.assertAlmostEqual(overall_fraction("ocr", 1.0), 0.7)
        self.assertAlmostEqual(overall_fraction("translate", 0.5), 0.85)
        self.assertEqual(overall_fraction("done", None), 1.0)
        self.assertAlmostEqual(overall_fraction("ocr", 7), 0.7, msg="a fraction outside 0..1 is clamped")
        self.assertAlmostEqual(overall_fraction("ocr", float("nan")), 0.2)
        self.assertEqual(overall_fraction("unknown-step", 0.5), 0.0)

    def test_rates_are_a_moving_average_per_second_of_video_and_survive_a_round_trip(self):
        rates = StepRates()
        self.assertIsNone(rates.seconds("ocr", 60))
        rates.observe("ocr", 30, 60)                     # 0.5 s per second of video
        self.assertEqual(rates.seconds("ocr", 120), 60)
        rates.observe("ocr", 90, 60)                     # 1.5: the average moves 30% of the way
        self.assertAlmostEqual(rates.seconds("ocr", 100), 80)
        for step, seconds, video in (("render", 5, 5), ("ocr", 0, 60), ("ocr", 10, 0), ("ocr", float("inf"), 60)):
            rates.observe(step, seconds, video)          # ignored: unknown step or unusable numbers
        self.assertAlmostEqual(rates.seconds("ocr", 100), 80)
        restored = StepRates.load(rates.dump())
        self.assertAlmostEqual(restored.seconds("ocr", 100), 80)
        self.assertIsNone(restored.seconds("ocr", None))
        for broken in (None, "", "{broken", "[1, 2]", '{"ocr": "fast", "translate": true, "render": 2}'):
            self.assertIsNone(StepRates.load(broken).seconds("ocr", 60), broken)
        with self.assertRaises(ValueError):
            StepRates(weight=0)

    def test_the_running_step_is_extrapolated_and_later_steps_come_from_history(self):
        rates = StepRates({"download": 0.1, "ocr": 0.5, "translate": 0.2})
        # OCR 25% done after 20 s -> 60 s left, plus 0.2 * 100 s of translation.
        self.assertAlmostEqual(remaining_seconds("ocr", elapsed=20, fraction=0.25, video_seconds=100, rates=rates), 80)
        # No progress reported yet: history says OCR takes 50 s, 10 s of it are gone.
        self.assertAlmostEqual(remaining_seconds("ocr", elapsed=10, fraction=None, video_seconds=100, rates=rates), 60)
        self.assertAlmostEqual(remaining_seconds("ocr", elapsed=500, fraction=None, video_seconds=100, rates=rates), 20,
                               msg="a step that overran its history counts as about to end")
        self.assertAlmostEqual(remaining_seconds("translate", elapsed=30, fraction=0.75, video_seconds=None,
                                                 rates=StepRates()), 10, msg="the last step needs no history")
        self.assertEqual(remaining_seconds("translate", elapsed=30, fraction=1.0, video_seconds=None, rates=rates), 0)

    def test_without_a_basis_there_is_no_estimate(self):
        empty = StepRates()
        self.assertIsNone(remaining_seconds("ocr", elapsed=20, fraction=0.5, video_seconds=100, rates=empty),
                          "translation has never been timed")
        self.assertIsNone(remaining_seconds("download", elapsed=5, fraction=None, video_seconds=None, rates=empty))
        self.assertIsNone(remaining_seconds("ocr", elapsed=5, fraction=0.001, video_seconds=None,
                                            rates=StepRates({"translate": 0.2})), "too early to extrapolate")
        for step in ("resolve", "done", "render"):
            self.assertIsNone(remaining_seconds(step, elapsed=1, fraction=0.5, video_seconds=10,
                                                rates=StepRates({"download": 1, "ocr": 1, "translate": 1})))


if __name__ == "__main__":
    unittest.main()
