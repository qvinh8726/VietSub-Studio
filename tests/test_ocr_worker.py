"""The resident OCR worker: OCR ahead for the next queued video, reuse for the same inputs only, one VideOCR at a time."""
import io
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

try:
    from . import _isolation
except ImportError:
    import _isolation

import app
from vietsub.services.ocr import worker as ocr_worker
from vietsub.services.ocr.worker import OcrWorker


def eventually(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached")
        time.sleep(0.01)


def no_cancel():
    return None


class FakeQueue:
    """next_job/plan/execute/still_wanted of a queue whose next job is ``job-<n>`` with key ``key-<n>``."""

    def __init__(self, jobs=("job-1",)):
        self.jobs = list(jobs)
        self.wanted = set(jobs)
        self.planned = []
        self.executed = []
        self.cancels = {}
        self.release = threading.Event()
        self.block = False

    def next_job(self):
        return (self.jobs[0], {"id": self.jobs[0]}) if self.jobs else None

    def plan(self, job):
        self.planned.append(job["id"])
        return "key-" + job["id"].split("-")[1], {"job": job["id"]}

    def execute(self, plan, output_srt, cancel, report):
        self.executed.append(plan["job"])
        self.cancels[plan["job"]] = cancel
        report(0.5)
        if self.block:
            while not (self.release.is_set() or cancel.is_set()):
                time.sleep(0.01)
            if cancel.is_set():
                raise RuntimeError("Đã huỷ")
        Path(output_srt).write_text(f"srt of {plan['job']}", encoding="utf-8")
        if self.jobs and self.jobs[0] == plan["job"]:
            self.jobs.pop(0)

    def still_wanted(self, job_id):
        return job_id in self.wanted


class OcrWorkerTests(unittest.TestCase):
    def setUp(self):
        poll = patch.object(ocr_worker, "WAIT_POLL_SECONDS", 0.01)
        poll.start()
        self.addCleanup(poll.stop)
        self.queue = FakeQueue()
        self.logs = []
        self.worker = OcrWorker(next_job=self.queue.next_job, plan=self.queue.plan, execute=self.queue.execute,
                                still_wanted=self.queue.still_wanted, log=self.logs.append, poll_seconds=0.01)
        self.addCleanup(self.worker.stop, 5)

    def test_a_job_takes_the_result_made_ahead_for_the_same_key_once(self):
        self.worker.start()
        eventually(lambda: self.queue.executed and self.worker.running_job() is None)
        with self.worker.foreground(lambda: "key-1", check_cancel=no_cancel) as staged:
            self.assertEqual(Path(staged).read_text(encoding="utf-8"), "srt of job-1")
        self.assertFalse(os.path.exists(staged), "a taken result is deleted")
        with self.worker.foreground(lambda: "key-1", check_cancel=no_cancel) as again:
            self.assertIsNone(again)

    def test_a_job_waits_for_a_run_with_its_key_and_sees_its_progress(self):
        self.queue.block = True
        self.worker.start()
        eventually(lambda: self.worker.running_job() == "job-1")
        waits, progress = [], []
        threading.Timer(0.1, self.queue.release.set).start()
        with self.worker.foreground(lambda: "key-1", check_cancel=no_cancel, on_wait=lambda: waits.append(1),
                                    on_progress=progress.append) as staged:
            self.assertEqual(Path(staged).read_text(encoding="utf-8"), "srt of job-1")
        self.assertEqual(waits, [1])
        self.assertIn(0.5, progress)

    def test_a_job_with_other_inputs_stops_the_run_and_ocrs_itself(self):
        self.queue.block = True
        self.worker.start()
        eventually(lambda: self.worker.running_job() == "job-1")
        with self.worker.foreground(lambda: "key-settings-changed", check_cancel=no_cancel) as staged:
            self.assertIsNone(staged)
            self.assertTrue(self.queue.cancels["job-1"].is_set())
            self.assertIsNone(self.worker.running_job(), "the GPU is free before the job's own VideOCR starts")
        self.assertTrue(any("Dừng OCR trước" in line for line in self.logs))

    def test_cancelling_the_waiting_job_stops_the_run_too(self):
        self.queue.block = True
        self.worker.start()
        eventually(lambda: self.worker.running_job() == "job-1")

        def cancelled():
            raise app.WorkflowCancelled("Đã huỷ quy trình theo yêu cầu.")

        with self.assertRaises(app.WorkflowCancelled), self.worker.foreground(lambda: "key-1", check_cancel=cancelled):
            self.fail("the wait was cancelled")
        self.assertTrue(self.queue.cancels["job-1"].is_set())
        self.assertIsNone(self.worker.running_job())

    def test_nothing_starts_while_a_job_ocrs_and_a_job_is_planned_once(self):
        with self.worker.foreground(lambda: "key-0", check_cancel=no_cancel):
            self.worker.start()
            time.sleep(0.1)
            self.assertEqual(self.queue.executed, [])
        eventually(lambda: self.queue.executed == ["job-1"])
        self.queue.jobs = ["job-1"]   # the same job is offered again
        time.sleep(0.1)
        self.assertEqual(self.queue.planned, ["job-1"])

    def test_a_run_whose_job_left_the_queue_is_stopped(self):
        self.queue.block = True
        self.worker.start()
        eventually(lambda: self.worker.running_job() == "job-1")
        self.queue.wanted.clear()
        eventually(lambda: self.worker.running_job() is None)
        self.assertTrue(self.queue.cancels["job-1"].is_set())
        with self.worker.foreground(lambda: "key-1", check_cancel=no_cancel) as staged:
            self.assertIsNone(staged)

    def test_a_failing_plan_is_logged_and_the_worker_goes_on(self):
        self.queue.jobs = ["job-1", "job-2"]
        plan = self.queue.plan

        def plan_fails_once(job):
            if job["id"] == "job-1":
                self.queue.jobs.pop(0)
                raise FileNotFoundError("Không tìm thấy VideOCR CLI")
            return plan(job)

        self.worker._plan = plan_fails_once
        self.worker.start()
        eventually(lambda: self.queue.executed == ["job-2"])
        self.assertTrue(any("Không tìm thấy VideOCR CLI" in line for line in self.logs))

    def test_old_results_are_dropped_and_stop_deletes_the_rest(self):
        self.queue.jobs = ["job-1", "job-2", "job-3"]
        self.queue.wanted = set(self.queue.jobs)
        self.worker.start()
        eventually(lambda: len(self.queue.executed) == 3 and self.worker.running_job() is None)
        staging = self.worker._staging
        self.assertEqual(sorted(os.listdir(staging)), ["key-2.srt", "key-3.srt"])
        self.worker.stop(5)
        self.assertFalse(os.path.exists(staging))
        self.worker.start()
        self.assertFalse(self.worker._thread.is_alive(), "a stopped worker does not start again")


class AheadWiringTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=_isolation.SANDBOX_DIR))
        self.video = self.directory / "next.mp4"
        self.video.write_bytes(b"video bytes")
        self.job = {"id": "next", "status": "queued", "source_video": str(self.video), "ocr_lang": "ch"}
        self.jobs = [{"id": "now", "status": "running"}, self.job]
        for active in (patch.object(app, "workflow_jobs", self.jobs), patch.object(app, "current_job_id", "now"),
                       patch.dict(app.progress_status, {"status": "running", "step": "translate"})):
            active.start()
            self.addCleanup(active.stop)

    def test_the_next_fresh_job_with_its_video_on_disk_is_offered_while_the_current_job_translates(self):
        self.assertEqual(app.ocr_ahead.next_job(), ("next", self.job))
        for change in ({"step": "ocr"}, {"status": "error"}):
            with self.subTest(change=change), patch.dict(app.progress_status, change):
                self.assertIsNone(app.ocr_ahead.next_job())
        for change in ({"resume_step": "ocr"}, {"source_video": str(self.directory / "missing.mp4")},
                       {"source_video": ""}):
            with self.subTest(change=change), patch.dict(self.job, change):
                self.assertIsNone(app.ocr_ahead.next_job())
        with patch.object(app, "current_job_id", "next"):
            self.assertIsNone(app.ocr_ahead.next_job())

    def test_a_run_is_wanted_while_its_job_is_queued_or_running(self):
        self.assertTrue(app.ocr_ahead.still_wanted("next"))
        with patch.object(app, "current_job_id", "next"), patch.dict(self.job, {"status": "running"}):
            self.assertTrue(app.ocr_ahead.still_wanted("next"))
        with patch.dict(self.job, {"status": "error"}):
            self.assertFalse(app.ocr_ahead.still_wanted("next"))
        self.assertFalse(app.ocr_ahead.still_wanted("deleted"))

    def test_the_worker_starts_with_the_queue_but_never_in_tests(self):
        worker = Mock()
        with patch.object(app, "OCR_WORKER", worker), patch.dict(app.app.config, {"TESTING": True}):
            app.start_ocr_worker()
        worker.start.assert_not_called()
        with patch.object(app, "OCR_WORKER", worker), patch.dict(app.app.config, {"TESTING": False}):
            app.start_ocr_worker()
        worker.start.assert_called_once_with()

    def test_the_worker_thread_stays_off_the_visible_job(self):
        seen = {}

        def probe():
            app.ocr_ahead.prepare_thread()
            seen.update(quiet=app.workflow_context.quiet, detached=app.workflow_context.detached)

        thread = threading.Thread(target=probe)
        thread.start()
        thread.join(5)
        self.assertEqual(seen, {"quiet": True, "detached": True})
        self.assertFalse(getattr(app.workflow_context, "quiet", False), "the test thread is untouched")


class VideocrAheadIntegrationTests(unittest.TestCase):
    """run_videocr reuses what the worker made, through the real plan, key and VideOCR command code."""

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(dir=_isolation.SANDBOX_DIR))
        self.cli = self.directory / "videocr-cli.exe"
        self.cli.write_bytes(b"exe")
        self.popen_calls = []
        for active in (
            patch.object(app, "VIDEOCR_CLI", str(self.cli)),
            patch.object(app, "VIDEOCR_CONFIG", str(self.directory / "missing.ini")),
            patch.object(app, "load_app_config", return_value={}),
            patch.object(app, "get_saved_crop_coords", return_value={"crop_x": 0.1, "crop_y": 0.8,
                                                                     "crop_width": 0.8, "crop_height": 0.1}),
            patch.object(app, "get_video_resolution", return_value=(1280, 720)),
            patch.object(app, "get_video_duration_seconds", return_value=60),
            patch.object(app.subprocess, "Popen", side_effect=self.fake_popen),
            patch.object(app, "log_to_app"),
            patch.object(ocr_worker, "WAIT_POLL_SECONDS", 0.01),
        ):
            active.start()
            self.addCleanup(active.stop)
        self.addCleanup(setattr, app.workflow_context, "ocr_geometry", None)

    def fake_popen(self, cmd, **_kwargs):
        self.popen_calls.append(cmd)
        output = Path(cmd[cmd.index("--output") + 1])
        output.write_text("1\n00:00:01,000 --> 00:00:02,000\n你好\n", encoding="utf-8")
        process = Mock()
        process.poll.side_effect = [None, 0, 0, 0]
        process.returncode = 0
        process.stdout = io.StringIO("Step 3/3: Performing OCR on image 5 of 10\n")
        return process

    def video(self, name, content=b"the same video bytes"):
        path = self.directory / name
        path.write_bytes(content)
        return str(path)

    def test_the_next_job_reuses_the_ocr_made_while_the_previous_job_translated(self):
        queued = {"id": "next", "source_video": self.video("download.mp4"), "ocr_lang": "ch"}
        offered = [("next", queued)]
        worker = OcrWorker(next_job=lambda: offered.pop() if offered else None, plan=app.ocr_ahead.plan_job,
                           execute=app.ocr_ahead.run_plan, still_wanted=lambda _job_id: True,
                           prepare_thread=app.ocr_ahead.prepare_thread, poll_seconds=0.01)
        self.addCleanup(worker.stop, 5)
        worker.start()
        eventually(lambda: self.popen_calls and worker.running_job() is None)

        # The job's video moved into its project folder: same bytes, other path.
        project_video = self.video("project.mp4")
        output_srt = self.directory / "project.raw.srt"
        with patch.object(app, "OCR_WORKER", worker), patch.object(app, "report_step_progress") as progress:
            result = app.run_videocr(project_video, ocr_lang="ch", output_srt=str(output_srt))
        self.assertEqual(result, str(output_srt))
        self.assertIn("你好", output_srt.read_text(encoding="utf-8"))
        self.assertEqual(len(self.popen_calls), 1, "VideOCR ran once, ahead of time")
        progress.assert_called_with(1, 1)
        self.assertEqual(app.workflow_context.ocr_geometry["video_resolution"], {"width": 1280, "height": 720})

        # Other bytes, or another OCR language, are other inputs: VideOCR runs again.
        with patch.object(app, "OCR_WORKER", worker):
            app.run_videocr(self.video("other.mp4", b"other bytes"), ocr_lang="ch",
                            output_srt=str(self.directory / "other.raw.srt"))
        self.assertEqual(len(self.popen_calls), 2)

    def test_the_key_follows_the_bytes_and_the_settings_not_the_path(self):
        first = app.plan_videocr(self.video("a.mp4"), "ch")
        moved = app.plan_videocr(self.video("b.mp4"), "ch")
        self.assertEqual(app.videocr_plan_key(first), app.videocr_plan_key(moved))
        self.assertNotEqual(app.videocr_plan_key(first), app.videocr_plan_key(app.plan_videocr(self.video("a.mp4"), "ja")))
        big = self.video("big.mp4", b"h" * (2 * 1024 * 1024) + b"tail")
        self.assertNotEqual(app.videocr_plan_key(app.plan_videocr(big, "ch")),
                            app.videocr_plan_key(app.plan_videocr(self.video("big2.mp4", b"h" * (2 * 1024 * 1024) + b"TAIL"),
                                                                  "ch")))
        self.assertEqual(app.videocr_plan_key({**first, "video_path": str(self.directory / "gone.mp4")}), "")

    def test_videocr_progress_reaches_the_observer_of_an_ahead_run(self):
        output_srt = self.directory / "observed.raw.srt"
        seen = []
        app.workflow_context.ocr_progress_observer = seen.append
        try:
            app.execute_videocr_command([str(self.cli), "--output", str(output_srt)], str(output_srt))
        finally:
            app.workflow_context.ocr_progress_observer = None
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(seen[0], 0.55 + 0.45 * 0.5)


if __name__ == "__main__":
    unittest.main()
