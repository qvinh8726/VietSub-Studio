"""Parallel API translation: chunks run side by side within the provider's limit, keep their order and resume."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from . import _isolation
except ImportError:
    import _isolation

import app
from vietsub.core.ratelimit import RateLimit, RequestGate

RUNTIME = {"provider": "custom", "label": "Custom API", "base_url": "https://api.example.test/v1",
           "model": "test-model", "api_key": "sk-test"}
SOURCE_SRT = "1\n00:00:01,000 --> 00:00:02,000\nHello\n\n2\n00:00:03,000 --> 00:00:04,000\nWorld\n"
TRANSLATED_SRT = "1\n00:00:01,000 --> 00:00:02,000\nXin chao\n\n2\n00:00:03,000 --> 00:00:04,000\nThe gioi\n"
# A video this long is cut at 30-minute boundaries: one block per chunk, five chunks.
STARTS = ("00:01:00", "00:31:00", "01:01:00", "01:31:00", "02:01:00")
LONG_SRT = "\n\n".join(f"{n}\n{start},000 --> {start},500\nLine {n}" for n, start in enumerate(STARTS, 1)) + "\n"


def translated(source_chunk):
    return app.format_srt_blocks([(index, timecode, f"VI {text}")
                                  for index, timecode, text in app.parse_srt_blocks(source_chunk)])


class ParallelTranslationTests(unittest.TestCase):
    def setUp(self):
        app.cancel_event.clear()
        self.directory = Path(tempfile.mkdtemp(dir=_isolation.SANDBOX_DIR))
        self.raw_srt = self.directory / "video.raw.srt"
        self.output_srt = self.directory / "video.vi.srt"
        self.raw_srt.write_text(LONG_SRT, encoding="utf-8")
        self.progress = []
        self.messages = []
        patches = (patch.object(app, "report_step_progress", side_effect=lambda done, total: self.progress.append(done)),
                   patch.object(app, "log_to_app", side_effect=lambda message, *args, **kwargs: self.messages.append(message)))
        for active in patches:
            active.start()
            self.addCleanup(active.stop)

    def translate(self, fake_chunk, **limits):
        with patch.object(app, "translate_api_chunk", side_effect=fake_chunk):
            return app.translate_srt_via_api(str(self.raw_srt), {**RUNTIME, **limits}, output_srt=str(self.output_srt))

    def test_chunks_run_side_by_side_within_the_limit_and_keep_their_order(self):
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}
        context = {}

        def fake_chunk(runtime, source_chunk, chunk_index, chunk_count):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
                context[chunk_index] = (app.workflow_context.cancel_event, getattr(app.workflow_context, "quiet", None))
            time.sleep(0.05 * (6 - chunk_index))  # later chunks finish first
            with lock:
                state["now"] -= 1
            self.assertIsInstance(runtime["request_gate"], RequestGate)
            return translated(source_chunk)

        job_cancel = threading.Event()
        app.workflow_context.cancel_event, app.workflow_context.quiet = job_cancel, False
        try:
            result = self.translate(fake_chunk, max_concurrency=3)
        finally:
            app.workflow_context.cancel_event = None
            del app.workflow_context.quiet

        self.assertEqual(result, str(self.output_srt))
        self.assertEqual(state["peak"], 3)
        self.assertEqual(set(context.values()), {(job_cancel, False)}, "workers take over the job's cancel and console")
        blocks = app.parse_srt_blocks(self.output_srt.read_text(encoding="utf-8"))
        self.assertEqual([text for _, _, text in blocks], [f"VI Line {n}" for n in range(1, 6)])
        self.assertEqual(self.progress, [1, 2, 3, 4, 5])
        self.assertFalse(Path(str(self.output_srt) + ".parts").exists())
        self.assertTrue(any("song song 5 đoạn, tối đa 3 request" in message for message in self.messages))

    def test_a_failed_chunk_stops_the_rest_and_a_rerun_translates_only_what_is_missing(self):
        calls = []
        second_started = threading.Event()

        def fail_first(_runtime, source_chunk, chunk_index, _chunk_count):
            calls.append(chunk_index)
            if chunk_index == 1:
                second_started.wait(5)
                raise RuntimeError("chunk 1 failed")
            second_started.set()
            time.sleep(0.2)
            return translated(source_chunk)

        with self.assertRaisesRegex(RuntimeError, "chunk 1 failed"):
            self.translate(fail_first, max_concurrency=2)
        self.assertEqual(sorted(calls), [1, 2], "chunks 3-5 never start; chunk 2 was in flight and finishes")
        self.assertEqual(len(list(Path(str(self.output_srt) + ".parts").iterdir())), 1)

        calls.clear()
        self.translate(lambda _runtime, chunk, index, _count: calls.append(index) or translated(chunk),
                       max_concurrency=2)
        self.assertEqual(sorted(calls), [1, 3, 4, 5])
        self.assertTrue(any("Dùng lại đoạn dịch đã lưu 2/5" in message for message in self.messages))

    def test_a_cancellation_wins_over_another_failure(self):
        second_failed = threading.Event()

        def fake_chunk(_runtime, source_chunk, chunk_index, _chunk_count):
            if chunk_index == 1:
                second_failed.wait(5)
                raise RuntimeError("bad answer")
            if chunk_index == 2:
                second_failed.set()
                raise app.WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.")
            return translated(source_chunk)

        with self.assertRaises(app.WorkflowCancelled):
            self.translate(fake_chunk, max_concurrency=2)

    def test_without_a_limit_in_the_config_chunks_go_one_at_a_time(self):
        order = []
        self.translate(lambda _runtime, chunk, index, _count: order.append(index) or translated(chunk))
        self.assertEqual(order, [1, 2, 3, 4, 5])
        self.assertFalse(any("song song" in message for message in self.messages))


class SlowDownTests(unittest.TestCase):
    def setUp(self):
        app.cancel_event.clear()

    def chunk(self, errors, gate):
        replies = iter([*errors, TRANSLATED_SRT])

        def reply(*_args, **_kwargs):
            value = next(replies)
            if isinstance(value, Exception):
                raise value
            return value

        with (patch.object(app, "request_translation_completion", side_effect=reply),
              patch.object(app, "TRANSLATION_API_RETRY_DELAYS", (0,)),
              patch.object(app.time, "sleep"),
              patch.object(app, "log_to_app")):
            return app.translate_api_chunk({**RUNTIME, "request_gate": gate}, SOURCE_SRT, 1, 1)

    def test_a_rate_limit_pauses_the_job_and_halves_its_requests(self):
        gate = RequestGate(RateLimit(4))
        started = time.monotonic()
        limited = app.TranslationApiError("HTTP 429", retryable=True, status=429, retry_after=1)
        self.assertIn("Xin chao", self.chunk([limited], gate))
        self.assertEqual(gate.concurrency, 2)
        self.assertGreaterEqual(time.monotonic() - started, 0.9, "the retry waited for the shared pause")

    def test_an_overloaded_server_slows_the_job_and_other_errors_only_retry(self):
        gate = RequestGate(RateLimit(4))
        self.chunk([app.TranslationApiError("HTTP 500", retryable=True, status=500)], gate)
        self.assertEqual(gate.concurrency, 4)
        self.chunk([app.TranslationApiError("HTTP 503", retryable=True, status=503)], gate)
        self.assertEqual(gate.concurrency, 2)

    def test_parse_retry_after_seconds_rejects_non_finite_values(self):
        for raw in ("inf", "-inf", "nan", "1e999"):
            with self.subTest(raw=raw):
                self.assertIsNone(app.parse_retry_after_seconds({"Retry-After": raw}))
        self.assertEqual(app.parse_retry_after_seconds({"Retry-After": "3.7"}), 3)


if __name__ == "__main__":
    unittest.main()
